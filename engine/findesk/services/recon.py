"""Execução persistida, idempotente e auditável da conciliação."""

from __future__ import annotations

import hashlib
import json
from typing import Any

from findesk import RECON_ALGORITHM_VERSION, __version__
from findesk.core.cancel import Progress
from findesk.core.errors import NotFoundError, ValidationError
from findesk.reconciliation.engine import build_records, reconcile
from findesk.reconciliation.models import REASON_LABELS, STATUS_LABELS, Group, ReconConfig, Status
from findesk.services.datasets import get_rows_by_index, load_rows
from findesk.services.workspace import log_operation_end, log_operation_start
from findesk.storage.db import Database, utcnow

DIVERGENCE_STATUSES = (Status.AMOUNT_MISMATCH, Status.DATE_MISMATCH, Status.DUPLICATE, Status.UNEXPECTED, Status.MISSING)
OPEN_STATUSES = (Status.PENDING, Status.IN_REVIEW, Status.PARTIAL)
MANUAL_TARGETS = {Status.RECONCILED, Status.REJECTED, Status.IN_REVIEW}
SORTABLE = {
    "group_no": "group_no",
    "status": "status",
    "key": "match_key",
    "date": "COALESCE(left_date, right_date)",
    "expected": "expected_cents",
    "actual": "actual_cents",
    "difference": "difference_cents",
    "abs_difference": "ABS(difference_cents)",
    "counterparty": "counterparty",
}


def _fingerprint(config: ReconConfig, left_sha: str, right_sha: str) -> str:
    payload = config.model_dump(exclude={"name"})
    payload["left"].pop("dataset_id")
    payload["right"].pop("dataset_id")
    blob = json.dumps({"cfg": payload, "l": left_sha, "r": right_sha, "algo": RECON_ALGORITHM_VERSION}, sort_keys=True)
    return hashlib.sha256(blob.encode()).hexdigest()


def _first_date(records: list[Any]) -> str | None:
    dates = [r.date for r in records if r.date is not None]
    return min(dates).date().isoformat() if dates else None


def _group_row(run_id: int, n: int, g: Group) -> tuple[Any, ...]:
    first = (g.left or g.right)[0]
    counterparty = next((r.counterparty for r in g.left + g.right if r.counterparty), None)
    description = next((r.description for r in g.left + g.right if r.description), None)
    return (
        run_id,
        n,
        g.status.value,
        g.status.value,
        g.reason,
        g.confidence,
        first.display_key or first.key,
        json.dumps([r.idx for r in g.left]),
        json.dumps([r.idx for r in g.right]),
        _first_date(g.left),
        _first_date(g.right),
        counterparty,
        description,
        g.expected_cents,
        g.actual_cents,
        g.difference_cents,
    )


def compute_summary(db: Database, run_id: int) -> dict[str, Any]:
    rows = db.query(
        """SELECT status, COUNT(*) AS n, SUM(expected_cents) AS exp, SUM(actual_cents) AS act,
                  SUM(ABS(difference_cents)) AS absdiff,
                  SUM(json_array_length(left_rows_json)) AS nl, SUM(json_array_length(right_rows_json)) AS nr
           FROM recon_groups WHERE run_id = ? GROUP BY status""",
        (run_id,),
    )
    by_status = {
        r["status"]: {
            "groups": r["n"],
            "expected_cents": r["exp"] or 0,
            "actual_cents": r["act"] or 0,
            "abs_difference_cents": r["absdiff"] or 0,
            "left_records": r["nl"] or 0,
            "right_records": r["nr"] or 0,
        }
        for r in rows
    }
    total_groups = sum(v["groups"] for v in by_status.values())
    reconciled = by_status.get(Status.RECONCILED, {})
    return {
        "by_status": by_status,
        "groups": total_groups,
        "left_records": sum(v["left_records"] for v in by_status.values()),
        "right_records": sum(v["right_records"] for v in by_status.values()),
        "expected_cents": sum(v["expected_cents"] for v in by_status.values()),
        "actual_cents": sum(v["actual_cents"] for v in by_status.values()),
        "reconciled_cents": reconciled.get("expected_cents", 0),
        "reconciled_groups": reconciled.get("groups", 0),
        "divergent_groups": sum(by_status.get(s, {}).get("groups", 0) for s in DIVERGENCE_STATUSES),
        "open_groups": sum(by_status.get(s, {}).get("groups", 0) for s in OPEN_STATUSES),
        "divergence_abs_cents": sum(by_status.get(s, {}).get("abs_difference_cents", 0) for s in DIVERGENCE_STATUSES),
    }


def run_reconciliation(db: Database, config: ReconConfig, progress: Progress) -> dict[str, Any]:
    progress.update("Carregando dados", 0, 0, force=True)
    lcols, lrows, lsha = load_rows(db, config.left.dataset_id)
    rcols, rrows, rsha = load_rows(db, config.right.dataset_id)
    fingerprint = _fingerprint(config, lsha, rsha)

    existing = db.query_one("SELECT id FROM recon_runs WHERE fingerprint = ? AND status = 'completed'", (fingerprint,))
    if existing is not None:
        # Reprocessamento idempotente: mesmo insumo e mesma regra ⇒ mesmo resultado,
        # preservando as decisões manuais já registradas.
        result = get_run(db, int(existing["id"]))
        result["reused"] = True
        return result

    op = log_operation_start(db, "reconciliation", f"Conciliação: {config.name}")
    try:
        with db.transaction() as conn:
            # Remove tentativas anteriores interrompidas/falhas com a mesma impressão digital.
            conn.execute("DELETE FROM recon_runs WHERE fingerprint = ? AND status != 'completed'", (fingerprint,))
            cur = conn.execute(
                """INSERT INTO recon_runs(name, left_dataset_id, right_dataset_id, config_json, fingerprint, status,
                       engine_version, created_at) VALUES (?,?,?,?,?,?,?,?)""",
                (
                    config.name,
                    config.left.dataset_id,
                    config.right.dataset_id,
                    config.model_dump_json(),
                    fingerprint,
                    "running",
                    __version__,
                    utcnow(),
                ),
            )
            run_id = int(cur.lastrowid or 0)

        progress.update("Interpretando registros", 0, 0, force=True)
        try:
            left = build_records("L", lcols, lrows, config.left, config)
            right = build_records("R", rcols, rrows, config.right, config)
        except ValueError as exc:
            raise ValidationError(str(exc), code="invalid_mapping") from exc
        groups = reconcile(left, right, config, progress)

        # Invariante verificada também em produção, não só em testes.
        if sum(len(g.left) for g in groups) != len(left) or sum(len(g.right) for g in groups) != len(right):
            raise RuntimeError("Invariante violada: contagem de registros divergente.")

        progress.update("Gravando resultados", 0, len(groups), force=True)
        with db.transaction() as conn:
            conn.executemany(
                """INSERT INTO recon_groups(run_id, group_no, computed_status, status, reason, confidence, match_key,
                       left_rows_json, right_rows_json, left_date, right_date, counterparty, description,
                       expected_cents, actual_cents, difference_cents)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                [_group_row(run_id, n, g) for n, g in enumerate(groups, 1)],
            )
            conn.execute("UPDATE recon_runs SET status='completed', finished_at=? WHERE id=?", (utcnow(), run_id))
        summary = compute_summary(db, run_id)
        with db.transaction() as conn:
            conn.execute("UPDATE recon_runs SET summary_json=? WHERE id=?", (json.dumps(summary), run_id))
    except BaseException as exc:
        status = "cancelled" if exc.__class__.__name__ == "CancelledError" else "failed"
        with db.transaction() as conn:
            conn.execute(
                "UPDATE recon_runs SET status='failed', finished_at=? WHERE fingerprint=? AND status='running'", (utcnow(), fingerprint)
            )
        log_operation_end(db, op, status, detail={"error": getattr(exc, "code", "internal_error")})
        raise
    log_operation_end(db, op, "completed", ref_id=run_id, detail={"groups": summary["groups"]})
    result = get_run(db, run_id)
    result["reused"] = False
    return result


def _run_dict(row: Any) -> dict[str, Any]:
    return {
        "id": row["id"],
        "name": row["name"],
        "left_dataset_id": row["left_dataset_id"],
        "right_dataset_id": row["right_dataset_id"],
        "config": json.loads(row["config_json"]),
        "status": row["status"],
        "summary": json.loads(row["summary_json"]),
        "engine_version": row["engine_version"],
        "created_at": row["created_at"],
        "finished_at": row["finished_at"],
    }


def get_run(db: Database, run_id: int) -> dict[str, Any]:
    row = db.query_one("SELECT * FROM recon_runs WHERE id = ?", (run_id,))
    if row is None:
        raise NotFoundError("Conciliação não encontrada.", code="run_not_found")
    out = _run_dict(row)
    names = {
        r["id"]: r["name"]
        for r in db.query("SELECT id, name FROM datasets WHERE id IN (?, ?)", (row["left_dataset_id"], row["right_dataset_id"]))
    }
    out["left_name"] = names.get(row["left_dataset_id"], "—")
    out["right_name"] = names.get(row["right_dataset_id"], "—")
    return out


def list_runs(db: Database, limit: int = 100) -> list[dict[str, Any]]:
    rows = db.query(
        """SELECT r.*, l.name AS left_name, d.name AS right_name FROM recon_runs r
           LEFT JOIN datasets l ON l.id = r.left_dataset_id LEFT JOIN datasets d ON d.id = r.right_dataset_id
           ORDER BY r.id DESC LIMIT ?""",
        (limit,),
    )
    out = []
    for r in rows:
        item = _run_dict(r)
        item["left_name"], item["right_name"] = r["left_name"], r["right_name"]
        out.append(item)
    return out


def _group_dict(r: Any) -> dict[str, Any]:
    return {
        "group_no": r["group_no"],
        "status": r["status"],
        "status_label": STATUS_LABELS.get(r["status"], r["status"]),
        "computed_status": r["computed_status"],
        "reason": r["reason"],
        "reason_label": REASON_LABELS.get(r["reason"], r["reason"]),
        "confidence": r["confidence"],
        "key": r["match_key"],
        "left_date": r["left_date"],
        "right_date": r["right_date"],
        "counterparty": r["counterparty"],
        "description": r["description"],
        "expected_cents": r["expected_cents"],
        "actual_cents": r["actual_cents"],
        "difference_cents": r["difference_cents"],
        "left_count": len(json.loads(r["left_rows_json"])),
        "right_count": len(json.loads(r["right_rows_json"])),
    }


def list_groups(
    db: Database,
    run_id: int,
    *,
    statuses: list[str] | None = None,
    search: str | None = None,
    sort: str = "group_no",
    descending: bool = False,
    offset: int = 0,
    limit: int = 200,
) -> dict[str, Any]:
    get_run(db, run_id)
    where = ["run_id = ?"]
    params: list[Any] = [run_id]
    if statuses:
        valid = [s for s in statuses if s in {st.value for st in Status}]
        where.append(f"status IN ({','.join('?' * len(valid))})" if valid else "0")
        params.extend(valid)
    if search:
        term = f"%{search.strip().casefold().replace('%', '').replace('_', '')}%"
        where.append("(match_key LIKE ? OR LOWER(counterparty) LIKE ? OR LOWER(description) LIKE ?)")
        params.extend([term, term, term])
    order = SORTABLE.get(sort, "group_no")
    direction = "DESC" if descending else "ASC"
    clause = " AND ".join(where)
    total = db.query_one(f"SELECT COUNT(*) AS n FROM recon_groups WHERE {clause}", tuple(params))  # noqa: S608
    rows = db.query(
        f"SELECT * FROM recon_groups WHERE {clause} ORDER BY {order} {direction}, group_no LIMIT ? OFFSET ?",  # noqa: S608
        (*params, min(max(limit, 1), 1000), max(offset, 0)),
    )
    return {"total": total["n"] if total else 0, "groups": [_group_dict(r) for r in rows]}


def get_group(db: Database, run_id: int, group_no: int) -> dict[str, Any]:
    run = get_run(db, run_id)
    r = db.query_one("SELECT * FROM recon_groups WHERE run_id = ? AND group_no = ?", (run_id, group_no))
    if r is None:
        raise NotFoundError("Registro de conciliação não encontrado.", code="group_not_found")
    out = _group_dict(r)
    left_ds = db.query_one("SELECT columns_json FROM datasets WHERE id = ?", (run["left_dataset_id"],))
    right_ds = db.query_one("SELECT columns_json FROM datasets WHERE id = ?", (run["right_dataset_id"],))
    out["left_columns"] = json.loads(left_ds["columns_json"]) if left_ds else []
    out["right_columns"] = json.loads(right_ds["columns_json"]) if right_ds else []
    out["left_rows"] = get_rows_by_index(db, run["left_dataset_id"], json.loads(r["left_rows_json"]))
    out["right_rows"] = get_rows_by_index(db, run["right_dataset_id"], json.loads(r["right_rows_json"]))
    out["decisions"] = [
        dict(d)
        for d in db.query(
            "SELECT previous_status, new_status, justification, decided_at FROM recon_decisions WHERE run_id=? AND group_no=? ORDER BY id",
            (run_id, group_no),
        )
    ]
    return out


def decide(db: Database, run_id: int, group_nos: list[int], new_status: str, justification: str) -> dict[str, Any]:
    """Registra decisão manual. Exige justificativa e grava trilha de auditoria."""
    justification = justification.strip()
    if len(justification) < 5:
        raise ValidationError("Informe uma justificativa com pelo menos 5 caracteres.", code="justification_required")
    if len(justification) > 1000:
        raise ValidationError("A justificativa deve ter no máximo 1000 caracteres.", code="justification_too_long")
    revert = new_status == "revert"
    if not revert and new_status not in MANUAL_TARGETS:
        raise ValidationError("Status de decisão não permitido.", code="invalid_status")
    if not group_nos or len(group_nos) > 5000:
        raise ValidationError("Selecione entre 1 e 5000 registros.", code="invalid_selection")
    get_run(db, run_id)
    changed = 0
    now = utcnow()
    with db.transaction() as conn:
        for no in sorted(set(group_nos)):
            row = conn.execute("SELECT status, computed_status FROM recon_groups WHERE run_id=? AND group_no=?", (run_id, no)).fetchone()
            if row is None:
                raise NotFoundError(f"Registro {no} não encontrado.", code="group_not_found")
            target = row["computed_status"] if revert else new_status
            if target == row["status"]:
                continue
            conn.execute("UPDATE recon_groups SET status=? WHERE run_id=? AND group_no=?", (target, run_id, no))
            conn.execute(
                "INSERT INTO recon_decisions(run_id, group_no, previous_status, new_status, justification, decided_at) VALUES (?,?,?,?,?,?)",
                (run_id, no, row["status"], target, justification, now),
            )
            changed += 1
    summary = compute_summary(db, run_id)
    with db.transaction() as conn:
        conn.execute("UPDATE recon_runs SET summary_json=? WHERE id=?", (json.dumps(summary), run_id))
        if changed:
            conn.execute(
                "INSERT INTO operations(kind, title, status, ref_id, detail_json, started_at, finished_at) VALUES (?,?,?,?,?,?,?)",
                (
                    "decision",
                    f"Revisão manual de {changed} registro(s)",
                    "completed",
                    run_id,
                    json.dumps({"new_status": new_status, "count": changed}),
                    now,
                    now,
                ),
            )
    return {"changed": changed, "summary": summary}


def list_decisions(db: Database, run_id: int) -> list[dict[str, Any]]:
    return [
        dict(r)
        for r in db.query(
            "SELECT group_no, previous_status, new_status, justification, decided_at FROM recon_decisions WHERE run_id=? ORDER BY id",
            (run_id,),
        )
    ]
