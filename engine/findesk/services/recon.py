"""Execução persistida, idempotente e auditável da conciliação."""

from __future__ import annotations

import hashlib
import json
import sqlite3
from typing import Any

from findesk import RECON_ALGORITHM_VERSION, __version__
from findesk.core.cancel import Progress
from findesk.core.errors import ConflictError, NotFoundError, ValidationError
from findesk.reconciliation.engine import build_records, reconcile
from findesk.reconciliation.explain import explain_group
from findesk.reconciliation.models import ENGINE_REVISION, REASON_LABELS, RULE_LABELS, STATUS_LABELS, Group, ReconConfig, Record, Status
from findesk.services.datasets import get_rows_by_index, load_rows
from findesk.services.workspace import log_operation_end, log_operation_start
from findesk.storage.db import Database, utcnow

DIVERGENCE_STATUSES = (
    Status.AMOUNT_MISMATCH,
    Status.DATE_MISMATCH,
    Status.DUPLICATE,
    Status.UNEXPECTED,
    Status.MISSING,
    Status.LATE_SETTLEMENT,
)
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
    "rule": "rule",
}
NOTE_MAX = 2000


def _fingerprint(config: ReconConfig, left_sha: str, right_sha: str) -> str:
    payload = config.model_dump(exclude={"name"})
    payload["left"].pop("dataset_id")
    payload["right"].pop("dataset_id")
    blob = json.dumps(
        {"cfg": payload, "l": left_sha, "r": right_sha, "algo": RECON_ALGORITHM_VERSION, "rev": ENGINE_REVISION}, sort_keys=True
    )
    return hashlib.sha256(blob.encode()).hexdigest()


def _first_date(records: list[Any]) -> str | None:
    dates = [r.date for r in records if r.date is not None]
    return min(dates).date().isoformat() if dates else None


def _group_row(run_id: int, n: int, g: Group) -> tuple[Any, ...]:
    first = (g.left or g.right)[0]
    b = g.breakdown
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
        b.expected,
        g.actual_cents,
        g.actual_cents - b.expected,
        b.gross,
        b.discount,
        b.fee,
        b.reversal,
        g.rule or None,
    )


def _period(records: list[Record]) -> list[str | None]:
    dates = [r.date for r in records if r.date is not None]
    if not dates:
        return [None, None]
    return [min(dates).date().isoformat(), max(dates).date().isoformat()]


def compute_summary(db: Database, run_id: int) -> dict[str, Any]:
    """Totais por situação. Diferenças positivas, negativas e líquidas são somadas separadamente:
    uma diferença positiva nunca esconde uma negativa."""
    rows = db.query(
        """SELECT status, COUNT(*) AS n, SUM(expected_cents) AS exp, SUM(actual_cents) AS act,
                  SUM(ABS(difference_cents)) AS absdiff,
                  SUM(CASE WHEN difference_cents > 0 THEN difference_cents ELSE 0 END) AS pos,
                  SUM(CASE WHEN difference_cents < 0 THEN difference_cents ELSE 0 END) AS neg,
                  SUM(difference_cents) AS net,
                  SUM(COALESCE(gross_cents, 0)) AS gross, SUM(COALESCE(discount_cents, 0)) AS disc,
                  SUM(COALESCE(fee_cents, 0)) AS fee, SUM(COALESCE(reversal_cents, 0)) AS rev,
                  SUM(gross_cents IS NULL) AS legacy,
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
            "positive_difference_cents": r["pos"] or 0,
            "negative_difference_cents": r["neg"] or 0,
            "net_difference_cents": r["net"] or 0,
            "left_records": r["nl"] or 0,
            "right_records": r["nr"] or 0,
        }
        for r in rows
    }
    total_groups = sum(v["groups"] for v in by_status.values())
    reconciled = by_status.get(Status.RECONCILED, {})
    run = db.query_one("SELECT config_json, summary_json FROM recon_runs WHERE id = ?", (run_id,))
    cfg = json.loads(run["config_json"]) if run else {}
    previous = json.loads(run["summary_json"] or "{}") if run else {}
    tol_row = db.query_one(
        """SELECT COUNT(*) AS n, SUM(ABS(difference_cents)) AS c FROM recon_groups
           WHERE run_id = ? AND reason = 'within_tolerance'""",
        (run_id,),
    )
    rules = {
        r["rule"]: r["n"]
        for r in db.query("SELECT COALESCE(rule, '') AS rule, COUNT(*) AS n FROM recon_groups WHERE run_id = ? GROUP BY 1", (run_id,))
        if r["rule"]
    }
    out: dict[str, Any] = {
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
        # Campos da revisão 2 (só acréscimos; nada acima mudou de nome ou significado).
        "abs_difference_cents": sum(r["absdiff"] or 0 for r in rows),
        "positive_difference_cents": sum(r["pos"] or 0 for r in rows),
        "negative_difference_cents": sum(r["neg"] or 0 for r in rows),
        "net_difference_cents": sum(r["net"] or 0 for r in rows),
        "gross_cents": sum(r["gross"] or 0 for r in rows),
        "discount_cents": sum(r["disc"] or 0 for r in rows),
        "fee_cents": sum(r["fee"] or 0 for r in rows),
        "reversal_cents": sum(r["rev"] or 0 for r in rows),
        "breakdown_available": all((r["legacy"] or 0) == 0 for r in rows),
        "tolerance": {
            "amount_tolerance_cents": int(cfg.get("amount_tolerance_cents", 0)),
            "date_tolerance_days": int(cfg.get("date_tolerance_days", 0)),
            "late_settlement_days": int(cfg.get("late_settlement_days", 0) or 0),
            "applied_groups": tol_row["n"] if tol_row else 0,
            "applied_abs_cents": (tol_row["c"] or 0) if tol_row else 0,
        },
        "by_rule": rules,
        "manual_decisions": (db.query_one("SELECT COUNT(*) AS n FROM recon_decisions WHERE run_id = ?", (run_id,)) or {"n": 0})["n"],
    }
    if "period" in previous:  # calculado a partir dos registros na execução; preservado nas decisões
        out["period"] = previous["period"]
    return out


def run_reconciliation(db: Database, config: ReconConfig, progress: Progress) -> dict[str, Any]:
    progress.update("Carregando dados", 0, 0, force=True)
    lcols, lrows, lsha = load_rows(db, config.left.dataset_id)
    rcols, rrows, rsha = load_rows(db, config.right.dataset_id)
    fingerprint = _fingerprint(config, lsha, rsha)

    existing = db.query_one(
        "SELECT id, status FROM recon_runs WHERE fingerprint = ? AND status IN ('completed', 'running')", (fingerprint,)
    )
    if existing is not None:
        if existing["status"] == "running":
            raise ConflictError("Uma conciliação idêntica já está em execução. Aguarde o término.", code="run_in_progress")
        # Reprocessamento idempotente: mesmo insumo e mesma regra ⇒ mesmo resultado,
        # preservando as decisões manuais já registradas.
        result = get_run(db, int(existing["id"]))
        result["reused"] = True
        return result

    op = log_operation_start(db, "reconciliation", f"Conciliação: {config.name}")
    run_id: int | None = None
    try:
        try:
            with db.transaction() as conn:
                # Remove tentativas anteriores interrompidas/falhas com a mesma impressão digital.
                conn.execute("DELETE FROM recon_runs WHERE fingerprint = ? AND status NOT IN ('completed', 'running')", (fingerprint,))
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
        except sqlite3.IntegrityError as exc:  # corrida com outra execução idêntica
            raise ConflictError("Uma conciliação idêntica já está em execução. Aguarde o término.", code="run_in_progress") from exc

        progress.update("Interpretando registros", 0, 0, force=True)
        try:
            left = build_records("L", lcols, lrows, config.left, config)
            right = build_records("R", rcols, rrows, config.right, config)
        except ValueError as exc:
            raise ValidationError(str(exc), code="invalid_mapping") from exc
        groups = reconcile(left, right, config, progress)

        # Invariantes verificadas também em produção, não só em testes.
        lseen = [r.idx for g in groups for r in g.left]
        rseen = [r.idx for g in groups for r in g.right]
        if len(lseen) != len(left) or len(rseen) != len(right) or len(set(lseen)) != len(left) or len(set(rseen)) != len(right):
            raise RuntimeError("Invariante violada: registro ausente ou repetido entre os grupos.")
        if sum(g.actual_cents for g in groups) != sum(r.amount or 0 for r in right):
            raise RuntimeError("Invariante violada: soma da fonte de confirmação divergente.")

        progress.update("Gravando resultados", 0, len(groups), force=True)
        with db.transaction() as conn:
            conn.executemany(
                """INSERT INTO recon_groups(run_id, group_no, computed_status, status, reason, confidence, match_key,
                       left_rows_json, right_rows_json, left_date, right_date, counterparty, description,
                       expected_cents, actual_cents, difference_cents, gross_cents, discount_cents, fee_cents,
                       reversal_cents, rule)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                [_group_row(run_id, n, g) for n, g in enumerate(groups, 1)],
            )
            conn.execute("UPDATE recon_runs SET status='completed', finished_at=? WHERE id=?", (utcnow(), run_id))
        summary = compute_summary(db, run_id)
        summary["period"] = {"left": _period(left), "right": _period(right)}
        with db.transaction() as conn:
            conn.execute("UPDATE recon_runs SET summary_json=? WHERE id=?", (json.dumps(summary), run_id))
    except BaseException as exc:
        status = "cancelled" if exc.__class__.__name__ == "CancelledError" else "failed"
        if run_id is not None:
            with db.transaction() as conn:
                conn.execute("UPDATE recon_runs SET status='failed', finished_at=? WHERE id=? AND status='running'", (utcnow(), run_id))
        log_operation_end(db, op, status, detail={"error": getattr(exc, "code", "internal_error")})
        raise
    log_operation_end(db, op, "completed", ref_id=run_id, detail={"groups": summary["groups"]})
    result = get_run(db, run_id)
    result["reused"] = False
    return result


RERUN_MAX_DATASETS = 20


def rerun_with(db: Database, run_id: int, side: str, dataset_ids: list[int], progress: Progress) -> dict[str, Any]:
    """Repete a conciliação ``run_id`` com a mesma configuração, trocando só o conjunto de um lado.

    Usado pela automação "Conciliar depois de importar": cada planilha nova importada vira uma
    conciliação nova; a original e as decisões manuais dela não mudam. As colunas mapeadas
    precisam existir no conjunto novo (planilha com outro layout ⇒ erro claro, nada é gravado).
    """
    if side not in ("left", "right"):
        raise ValidationError("Lado inválido: use pagamentos (left) ou repasses (right).", code="invalid_side")
    if not 1 <= len(dataset_ids) <= RERUN_MAX_DATASETS:
        raise ValidationError(f"Informe de 1 a {RERUN_MAX_DATASETS} conjuntos.", code="invalid_datasets")
    base = get_run(db, run_id)
    if base["status"] != "completed":
        raise ConflictError("A conciliação de referência não terminou.", code="run_not_completed")
    config = ReconConfig.model_validate(base["config"])
    mapping = getattr(config, side)
    runs: list[dict[str, Any]] = []
    for ds_id in dataset_ids:
        progress.token.check()
        row = db.query_one("SELECT name, columns_json FROM datasets WHERE id = ?", (ds_id,))
        if row is None:
            raise NotFoundError("Conjunto de dados não encontrado.", code="dataset_not_found")
        cols = set(json.loads(row["columns_json"]))
        missing = sorted({c for c in mapping.columns.values() if c and c not in cols})
        if missing:
            raise ValidationError(
                f"A planilha “{row['name']}” não tem as colunas usadas na conciliação de referência: {', '.join(missing)}.",
                code="rerun_missing_columns",
            )
        new_side = mapping.model_copy(update={"dataset_id": ds_id})
        name = f"{config.name} · {row['name']}"[:120]
        cfg = config.model_copy(update={side: new_side, "name": name})
        runs.append(run_reconciliation(db, cfg, progress))
    return {
        "base_run_id": run_id,
        "count": len(runs),
        "run_ids": [r["id"] for r in runs],
        "reused": sum(1 for r in runs if r.get("reused")),
    }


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


def _opt(r: Any, col: str) -> Any:
    return r[col] if col in r.keys() else None


def _group_dict(r: Any) -> dict[str, Any]:
    rule = _opt(r, "rule")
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
        # Revisão 2 (NULL em execuções anteriores à migração 10).
        "gross_cents": _opt(r, "gross_cents"),
        "discount_cents": _opt(r, "discount_cents"),
        "fee_cents": _opt(r, "fee_cents"),
        "reversal_cents": _opt(r, "reversal_cents"),
        "rule": rule,
        "rule_label": RULE_LABELS.get(rule, rule) if rule else None,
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


def _source(db: Database, dataset_id: int, side_label: str) -> dict[str, Any]:
    ds = db.query_one("SELECT id, name, source_name, header_row, columns_json, warnings_json FROM datasets WHERE id = ?", (dataset_id,))
    if ds is None:
        return {"dataset_id": dataset_id, "name": "—", "source_name": None, "header_row": 0, "exact_lines": False, "side": side_label}
    warnings = json.loads(ds["warnings_json"] or "[]")
    skipped = any(isinstance(w, dict) and w.get("code") == "empty_rows" for w in warnings)
    return {
        "dataset_id": ds["id"],
        "name": ds["name"],
        "source_name": ds["source_name"],
        "header_row": ds["header_row"],
        # Linhas totalmente vazias são ignoradas na importação: nesse caso o nº da linha é aproximado.
        "exact_lines": not skipped,
        "side": side_label,
    }


def _with_lines(rows: list[dict[str, Any]], header_row: int) -> list[dict[str, Any]]:
    for r in rows:
        r["line"] = r["index"] + header_row + 1
    return rows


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
    out["left_source"] = _source(db, run["left_dataset_id"], "referência")
    out["right_source"] = _source(db, run["right_dataset_id"], "confirmação")
    out["left_rows"] = _with_lines(
        get_rows_by_index(db, run["left_dataset_id"], json.loads(r["left_rows_json"])), out["left_source"]["header_row"]
    )
    out["right_rows"] = _with_lines(
        get_rows_by_index(db, run["right_dataset_id"], json.loads(r["right_rows_json"])), out["right_source"]["header_row"]
    )
    cfg = run["config"]
    out["left_mapping"] = cfg.get("left", {}).get("columns", {})
    out["right_mapping"] = cfg.get("right", {}).get("columns", {})
    out["decisions"] = [
        dict(d)
        for d in db.query(
            "SELECT previous_status, new_status, justification, decided_at FROM recon_decisions WHERE run_id=? AND group_no=? ORDER BY id",
            (run_id, group_no),
        )
    ]
    out["notes"] = list_notes(db, run_id, group_no)
    period = (run["summary"].get("period") or {}).get("right") or [None, None]
    out["explanation"] = explain_group(out, cfg, right_max_date=period[1])
    return out


def list_notes(db: Database, run_id: int, group_no: int | None = None) -> list[dict[str, Any]]:
    if group_no is None:
        rows = db.query("SELECT group_no, note, created_at FROM recon_notes WHERE run_id = ? ORDER BY id", (run_id,))
    else:
        rows = db.query(
            "SELECT group_no, note, created_at FROM recon_notes WHERE run_id = ? AND group_no = ? ORDER BY id", (run_id, group_no)
        )
    return [dict(n) for n in rows]


def add_note(db: Database, run_id: int, group_no: int, note: str) -> dict[str, Any]:
    """Acrescenta uma observação manual ao grupo. Observações nunca são editadas nem apagadas."""
    text = note.strip()
    if not text:
        raise ValidationError("Escreva a observação antes de salvar.", code="note_required")
    if len(text) > NOTE_MAX:
        raise ValidationError(f"A observação deve ter no máximo {NOTE_MAX} caracteres.", code="note_too_long")
    get_run(db, run_id)
    if db.query_one("SELECT 1 FROM recon_groups WHERE run_id = ? AND group_no = ?", (run_id, group_no)) is None:
        raise NotFoundError("Registro de conciliação não encontrado.", code="group_not_found")
    now = utcnow()
    with db.transaction() as conn:
        conn.execute("INSERT INTO recon_notes(run_id, group_no, note, created_at) VALUES (?,?,?,?)", (run_id, group_no, text, now))
        conn.execute(
            "INSERT INTO operations(kind, title, status, ref_id, detail_json, started_at, finished_at) VALUES (?,?,?,?,?,?,?)",
            ("decision", f"Observação no registro nº {group_no}", "completed", run_id, json.dumps({"group_no": group_no}), now, now),
        )
    return {"notes": list_notes(db, run_id, group_no)}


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
