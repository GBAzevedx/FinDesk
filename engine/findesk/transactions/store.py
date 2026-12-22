"""Fontes de transações: registro, materialização em lotes, re-sincronização e remoção.

* A materialização roda numa única transação: se for cancelada ou falhar, as linhas
  normalizadas anteriores continuam intactas (rollback).
* Remover a fonte apaga só ``tx_transactions``/``tx_rejections`` dela; o conjunto
  importado (``datasets``/``dataset_rows``) nunca é tocado.
* Vínculo com a conciliação: cada linha aponta para o grupo da execução **concluída mais
  recente** que usa o conjunto. O vínculo é refeito sozinho quando surge uma execução nova
  (ou a anterior deixa de existir).
"""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import time
import unicodedata
from collections import Counter
from typing import Any

from findesk.core.cancel import Progress
from findesk.core.errors import ConflictError, NotFoundError, ValidationError
from findesk.core.money import detect_money_style
from findesk.services.datasets import cell_to_display, suggest_mapping
from findesk.services.workspace import log_operation_end, log_operation_start
from findesk.storage.db import Database, decode_row, utcnow
from findesk.transactions.models import FIELD_LABELS, ROLE_LABELS, TX_FIELDS, Role, SourceConfig
from findesk.transactions.normalize import Normalized, Normalizer, Rejected, rejection_label

SYNC_BATCH = 5000
PREVIEW_ROWS = 30
PREVIEW_SAMPLE = 2000

_INSERT_TX = """INSERT INTO tx_transactions(source_id, role, row_index, tx_date, tx_time, amount_cents, net_cents, fee_cents,
       effective_cents, identifier, identifier_norm, merchant, merchant_norm, category, status, status_norm, description,
       kind, fee_mismatch) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)"""

_CATEGORY_HINTS = ("categoria", "category", "segmento", "classificacao", "grupo", "forma_pagamento", "meio_pagamento", "bandeira", "produto")


def _slug(text: str) -> str:
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "_", text).strip("_")


def config_hash(cfg: SourceConfig) -> str:
    return hashlib.sha256(cfg.model_dump_json().encode()).hexdigest()


# ------------------------------------------------------------------ leitura de fontes


def _source_row(db: Database, source_id: int) -> sqlite3.Row:
    row = db.query_one("SELECT * FROM tx_sources WHERE id = ?", (source_id,))
    if row is None:
        raise NotFoundError("Fonte de transações não encontrada.", code="tx_source_not_found")
    return row


def _source_dict(r: Any) -> dict[str, Any]:
    cfg = json.loads(r["config_json"])
    return {
        "id": r["id"],
        "dataset_id": r["dataset_id"],
        "dataset_name": r["dataset_name"],
        "file_name": r["file_name"],
        "imported_at": r["imported_at"],
        "dataset_rows": r["dataset_rows"],
        "name": r["name"],
        "role": r["role"],
        "role_label": ROLE_LABELS.get(r["role"], r["role"]),
        "mapping": cfg["mapping"],
        "money_style": cfg["money_style"],
        "reversal_values": cfg["reversal_values"],
        "status": r["status"],
        "stale": r["synced_hash"] != r["config_hash"],
        "row_count": r["row_count"],
        "rejected_count": r["rejected_count"],
        "warning_count": r["warning_count"],
        "recon_run_id": r["recon_run_id"],
        "recon_run_name": r["recon_run_name"],
        "recon_run_at": r["recon_run_at"],
        "last_error": json.loads(r["last_error"]) if r["last_error"] else None,
        "sync_ms": r["sync_ms"],
        "created_at": r["created_at"],
        "updated_at": r["updated_at"],
        "synced_at": r["synced_at"],
    }


_SOURCES_SQL = """SELECT s.*, d.name AS dataset_name, d.source_name AS file_name, d.imported_at AS imported_at,
       d.row_count AS dataset_rows, r.name AS recon_run_name, r.created_at AS recon_run_at
    FROM tx_sources s JOIN datasets d ON d.id = s.dataset_id LEFT JOIN recon_runs r ON r.id = s.recon_run_id"""


def list_sources(db: Database) -> list[dict[str, Any]]:
    ensure_links(db)
    return [_source_dict(r) for r in db.query(_SOURCES_SQL + " ORDER BY s.id")]


def get_source(db: Database, source_id: int) -> dict[str, Any]:
    row = db.query_one(_SOURCES_SQL + " WHERE s.id = ?", (source_id,))
    if row is None:
        raise NotFoundError("Fonte de transações não encontrada.", code="tx_source_not_found")
    return _source_dict(row)


def _dataset(db: Database, dataset_id: int) -> sqlite3.Row:
    ds = db.query_one("SELECT id, name, source_name, columns_json, sha256, row_count, header_row FROM datasets WHERE id = ?", (dataset_id,))
    if ds is None:
        raise NotFoundError("Conjunto de dados não encontrado.", code="dataset_not_found")
    return ds


# ------------------------------------------------------------- sugestão e prévia


def suggest_source(db: Database, dataset_id: int, role: Role = "expected") -> dict[str, Any]:
    """Mapeamento sugerido por nome de coluna. Sempre revisado pelo usuário antes de gravar."""
    ds = _dataset(db, dataset_id)
    columns: list[str] = json.loads(ds["columns_json"])
    base = suggest_mapping(columns, side="R" if role == "settlement" else "L")
    mapping: dict[str, str] = {}
    rename = {"key": "identifier", "counterparty": "merchant"}
    for field, col in base.items():
        target = rename.get(field, field)
        if target in TX_FIELDS:
            mapping[target] = col
    used = set(mapping.values())
    slugs = {c: _slug(c) for c in columns}
    for hint in _CATEGORY_HINTS:
        match = next((c for c, s in slugs.items() if c not in used and (s == hint or hint in s.split("_"))), None)
        if match:
            mapping["category"] = match
            break
    sample = [decode_row(r["data_json"]) for r in db.query(
        "SELECT data_json FROM dataset_rows WHERE dataset_id = ? ORDER BY row_index LIMIT ?", (dataset_id, PREVIEW_SAMPLE)
    )]
    styles = {col: detect_money_style([row[i] if i < len(row) else None for row in sample]) for i, col in enumerate(columns)}
    money_cols = [mapping[f] for f in ("amount", "net", "fee") if f in mapping]
    detected = {styles[c] for c in money_cols} - {"unknown"}
    style: str | None
    if not detected:
        style = "br"  # sem valores em texto (só células numéricas): o estilo não interfere
    elif len(detected) == 1 and detected <= {"br", "us"}:
        style = next(iter(detected))
    else:
        style = None  # ambíguo ou colunas em estilos diferentes
    existing = db.query_one("SELECT id FROM tx_sources WHERE dataset_id = ?", (dataset_id,))
    return {
        "dataset_id": dataset_id,
        "dataset_name": ds["name"],
        "columns": columns,
        "mapping": mapping,
        "money_styles": styles,
        # None = ambíguo ou sem valores de texto: a interface exige escolha explícita.
        "suggested_money_style": style,
        "already_registered": existing["id"] if existing else None,
        "fields": [{"key": f, "label": FIELD_LABELS[f], "required": f in ("date", "amount")} for f in TX_FIELDS],
    }


def _normalized_preview(n: Normalized) -> dict[str, Any]:
    return {
        "row_index": n.row_index,
        "date": n.tx_date,
        "time": n.tx_time,
        "amount_cents": n.amount_cents,
        "net_cents": n.net_cents,
        "fee_cents": n.fee_cents,
        "effective_cents": n.effective_cents,
        "identifier": n.identifier,
        "merchant": n.merchant,
        "category": n.category,
        "status": n.status,
        "kind": n.kind,
        "fee_mismatch": n.fee_mismatch,
    }


def preview_source(db: Database, dataset_id: int, config: SourceConfig) -> dict[str, Any]:
    """Aplica o mapeamento a uma amostra (até 2.000 linhas) sem gravar nada."""
    ds = _dataset(db, dataset_id)
    columns: list[str] = json.loads(ds["columns_json"])
    normalizer = Normalizer(columns, config)
    raw = db.query("SELECT row_index, data_json FROM dataset_rows WHERE dataset_id = ? ORDER BY row_index LIMIT ?", (dataset_id, PREVIEW_SAMPLE))
    rows = [(r["row_index"], decode_row(r["data_json"])) for r in raw]
    error: dict[str, Any] | None = None
    try:
        normalizer.check_month_first([r for _, r in rows])
    except ValidationError as exc:
        error = exc.to_dict()
    accepted: list[dict[str, Any]] = []
    rejected: list[dict[str, Any]] = []
    reasons: Counter[str] = Counter()
    n_ok = n_rev = n_mismatch = 0
    for idx, row in rows:
        res = normalizer.normalize(idx, row)
        if isinstance(res, Rejected):
            reasons[res.reason] += 1
            if len(rejected) < PREVIEW_ROWS:
                rejected.append(
                    {
                        "row_index": idx,
                        "reason": res.reason,
                        "reason_label": rejection_label(res.reason, res.detail),
                        "cells": [cell_to_display(c) for c in row],
                    }
                )
        else:
            n_ok += 1
            n_rev += res.kind == "reversal"
            n_mismatch += res.fee_mismatch
            if len(accepted) < PREVIEW_ROWS:
                accepted.append(_normalized_preview(res))
    return {
        "columns": columns,
        "sampled": len(rows),
        "total_rows": ds["row_count"],
        "accepted": n_ok,
        "rejected": sum(reasons.values()),
        "reversals": n_rev,
        "fee_mismatches": n_mismatch,
        "reasons": [{"reason": k, "label": rejection_label(k, None), "count": v} for k, v in reasons.most_common()],
        "accepted_rows": accepted,
        "rejected_rows": rejected,
        "error": error,
    }


# ---------------------------------------------------------------- materialização


def _materialize(db: Database, source_id: int, progress: Progress) -> dict[str, Any]:
    src = _source_row(db, source_id)
    ds = _dataset(db, src["dataset_id"])
    cfg = SourceConfig.model_validate_json(src["config_json"])
    columns: list[str] = json.loads(ds["columns_json"])
    normalizer = Normalizer(columns, cfg)
    total = int(ds["row_count"])
    started = time.perf_counter()
    reasons: Counter[str] = Counter()
    accepted = mismatches = 0
    progress.update("Normalizando transações", 0, total, force=True)
    with db.transaction() as conn:
        conn.execute("DELETE FROM tx_transactions WHERE source_id = ?", (source_id,))
        conn.execute("DELETE FROM tx_rejections WHERE source_id = ?", (source_id,))
        last = -1
        done = 0
        while True:
            batch = conn.execute(
                "SELECT row_index, data_json FROM dataset_rows WHERE dataset_id = ? AND row_index > ? ORDER BY row_index LIMIT ?",
                (src["dataset_id"], last, SYNC_BATCH),
            ).fetchall()
            if not batch:
                break
            rows = [(int(r["row_index"]), decode_row(r["data_json"])) for r in batch]
            last = rows[-1][0]
            normalizer.check_month_first([r for _, r in rows])  # recusa a fonte inteira (rollback)
            ok: list[tuple[Any, ...]] = []
            bad: list[tuple[Any, ...]] = []
            for idx, row in rows:
                res = normalizer.normalize(idx, row)
                if isinstance(res, Rejected):
                    reasons[res.reason] += 1
                    bad.append((source_id, idx, res.reason, res.field, res.detail))
                else:
                    ok.append(res.as_db_tuple(source_id, src["role"]))
                    mismatches += res.fee_mismatch
            conn.executemany(_INSERT_TX, ok)
            if bad:
                conn.executemany("INSERT INTO tx_rejections(source_id, row_index, reason, field, detail) VALUES (?,?,?,?,?)", bad)
            accepted += len(ok)
            done += len(rows)
            progress.update("Normalizando transações", done, total)  # pode cancelar: rollback automático
        progress.token.check()  # último ponto de cancelamento: ainda dá rollback
        elapsed_ms = int((time.perf_counter() - started) * 1000)
        conn.execute(
            """UPDATE tx_sources SET status='ready', synced_hash=config_hash, dataset_sha256=?, row_count=?, rejected_count=?,
                   warning_count=?, last_error=NULL, sync_ms=?, synced_at=?, updated_at=?, recon_run_id=NULL WHERE id=?""",
            (ds["sha256"], accepted, sum(reasons.values()), mismatches, elapsed_ms, utcnow(), utcnow(), source_id),
        )
    # Já gravado: daqui em diante não há ponto de cancelamento (o resultado ficaria inconsistente com o aviso).
    ensure_links(db, only_source=source_id)
    return {
        "accepted": accepted,
        "rejected": sum(reasons.values()),
        "fee_mismatches": mismatches,
        "reasons": [{"reason": k, "label": rejection_label(k, None), "count": v} for k, v in reasons.most_common()],
        "elapsed_ms": elapsed_ms,
    }


def sync_source(db: Database, source_id: int, progress: Progress) -> dict[str, Any]:
    src = _source_row(db, source_id)
    op = log_operation_start(db, "transactions_sync", f"Transações: sincronização de “{src['name']}”")
    try:
        result = _materialize(db, source_id, progress)
    except BaseException as exc:
        status = "cancelled" if exc.__class__.__name__ == "CancelledError" else "failed"
        err = {"code": getattr(exc, "code", "internal_error"), "message": getattr(exc, "message", "Falha inesperada na sincronização.")}
        with db.transaction() as conn:
            # As linhas anteriores (se houver) foram preservadas pelo rollback.
            conn.execute(
                "UPDATE tx_sources SET status = CASE WHEN synced_at IS NULL THEN 'failed' ELSE 'ready' END, last_error=?, updated_at=? WHERE id=?",
                (json.dumps(err, ensure_ascii=False) if status == "failed" else None, utcnow(), source_id),
            )
        log_operation_end(db, op, status, ref_id=source_id, detail={"error": err["code"]})
        raise
    log_operation_end(
        db, op, "completed", ref_id=source_id, detail={"accepted": result["accepted"], "rejected": result["rejected"], "ms": result["elapsed_ms"]}
    )
    out = get_source(db, source_id)
    out["sync"] = result
    return out


def add_source(db: Database, dataset_id: int, name: str | None, role: Role, config: SourceConfig, progress: Progress) -> dict[str, Any]:
    ds = _dataset(db, dataset_id)
    Normalizer(json.loads(ds["columns_json"]), config)  # valida colunas antes de gravar
    now = utcnow()
    try:
        with db.transaction() as conn:
            cur = conn.execute(
                """INSERT INTO tx_sources(dataset_id, name, role, config_json, config_hash, status, created_at, updated_at)
                   VALUES (?,?,?,?,?,?,?,?)""",
                (dataset_id, (name or ds["name"]).strip()[:120] or ds["name"], role, config.model_dump_json(), config_hash(config), "pending", now, now),
            )
            source_id = int(cur.lastrowid or 0)
    except sqlite3.IntegrityError as exc:
        raise ConflictError(
            "Este conjunto de dados já está registrado como fonte de transações. Edite a fonte existente.", code="tx_source_exists"
        ) from exc
    return sync_source(db, source_id, progress)


def update_source(
    db: Database,
    source_id: int,
    *,
    name: str | None,
    role: Role | None,
    config: SourceConfig | None,
    progress: Progress,
) -> dict[str, Any]:
    """Atualiza a fonte. Se o mapeamento mudar, re-sincroniza (o papel não exige re-sincronizar)."""
    src = _source_row(db, source_id)
    if config is not None:
        Normalizer(json.loads(_dataset(db, src["dataset_id"])["columns_json"]), config)
    with db.transaction() as conn:
        if name is not None and name.strip():
            conn.execute("UPDATE tx_sources SET name=?, updated_at=? WHERE id=?", (name.strip()[:120], utcnow(), source_id))
        if role is not None and role != src["role"]:
            conn.execute("UPDATE tx_sources SET role=?, updated_at=? WHERE id=?", (role, utcnow(), source_id))
            conn.execute("UPDATE tx_transactions SET role=? WHERE source_id=?", (role, source_id))
        if config is not None:
            conn.execute(
                "UPDATE tx_sources SET config_json=?, config_hash=?, updated_at=? WHERE id=?",
                (config.model_dump_json(), config_hash(config), utcnow(), source_id),
            )
    after = _source_row(db, source_id)
    if after["config_hash"] != after["synced_hash"]:
        return sync_source(db, source_id, progress)
    return get_source(db, source_id)


def remove_source(db: Database, source_id: int) -> dict[str, Any]:
    src = _source_row(db, source_id)
    with db.transaction() as conn:
        n = conn.execute("SELECT COUNT(*) FROM tx_transactions WHERE source_id = ?", (source_id,)).fetchone()[0]
        conn.execute("DELETE FROM tx_sources WHERE id = ?", (source_id,))  # cascata: transações e rejeições
        now = utcnow()
        conn.execute(
            "INSERT INTO operations(kind, title, status, ref_id, detail_json, started_at, finished_at) VALUES (?,?,?,?,?,?,?)",
            (
                "transactions_source",
                f"Transações: fonte “{src['name']}” removida (conjunto original mantido)",
                "completed",
                src["dataset_id"],
                json.dumps({"removed_rows": n}),
                now,
                now,
            ),
        )
    return {"removed": True, "removed_rows": n, "dataset_id": src["dataset_id"]}


def list_rejections(db: Database, source_id: int, offset: int, limit: int) -> dict[str, Any]:
    src = _source_row(db, source_id)
    ds = _dataset(db, src["dataset_id"])
    total = db.query_one("SELECT COUNT(*) n FROM tx_rejections WHERE source_id = ?", (source_id,))
    rows = db.query(
        """SELECT r.row_index, r.reason, r.field, r.detail, d.data_json FROM tx_rejections r
           LEFT JOIN dataset_rows d ON d.dataset_id = ? AND d.row_index = r.row_index
           WHERE r.source_id = ? ORDER BY r.row_index LIMIT ? OFFSET ?""",
        (src["dataset_id"], source_id, limit, offset),
    )
    return {
        "columns": json.loads(ds["columns_json"]),
        "total": total["n"] if total else 0,
        "rows": [
            {
                "row_index": r["row_index"],
                "reason": r["reason"],
                "reason_label": rejection_label(r["reason"], r["detail"]),
                "field": r["field"],
                "field_label": FIELD_LABELS.get(r["field"] or "", "—"),
                "cells": [cell_to_display(c) for c in decode_row(r["data_json"])] if r["data_json"] else [],
            }
            for r in rows
        ],
    }


# ----------------------------------------------------------------- conciliação


def _latest_run(db: Database, dataset_id: int) -> sqlite3.Row | None:
    return db.query_one(
        """SELECT id, left_dataset_id, right_dataset_id FROM recon_runs
           WHERE status = 'completed' AND (left_dataset_id = ? OR right_dataset_id = ?) ORDER BY id DESC LIMIT 1""",
        (dataset_id, dataset_id),
    )


def ensure_links(db: Database, *, only_source: int | None = None) -> int:
    """Mantém o vínculo linha → grupo e a cópia da situação atual (``recon_status``).

    * Execução concluída mais recente do conjunto mudou (nova ou apagada) ⇒ revincula tudo.
    * Mesma execução, mas há decisões manuais novas (``recon_decisions`` é somente inserção)
      ⇒ atualiza só os grupos decididos depois da última marca.

    Custo quando nada mudou: duas consultas pequenas por fonte. Devolve quantas fontes mudaram.
    """
    sql = "SELECT id, dataset_id, recon_run_id, recon_decision_seen FROM tx_sources WHERE status = 'ready'"
    params: tuple[Any, ...] = ()
    if only_source is not None:
        sql += " AND id = ?"
        params = (only_source,)
    changed = 0
    for s in db.query(sql, params):
        run = _latest_run(db, s["dataset_id"])
        run_id = int(run["id"]) if run else None
        mark_row = db.query_one("SELECT COALESCE(MAX(id), 0) m FROM recon_decisions WHERE run_id = ?", (run_id,)) if run_id else None
        mark = int(mark_row["m"]) if mark_row else 0
        relink = only_source is not None or run_id != s["recon_run_id"]
        if not relink and mark == s["recon_decision_seen"]:
            continue
        with db.transaction() as conn:
            if relink:
                conn.execute(
                    """UPDATE tx_transactions SET recon_run_id = NULL, recon_group_no = NULL, recon_status = NULL
                       WHERE source_id = ? AND recon_run_id IS NOT NULL""",
                    (s["id"],),
                )
                if run is not None:
                    side = "left_rows_json" if run["left_dataset_id"] == s["dataset_id"] else "right_rows_json"
                    # Pares (grupo, linha) lidos uma vez; cada UPDATE usa o índice único (source_id, row_index).
                    pairs = conn.execute(
                        f"SELECT g.group_no, g.status, CAST(j.value AS INTEGER) FROM recon_groups g, json_each(g.{side}) j WHERE g.run_id = ?",  # noqa: S608 - coluna de conjunto fixo
                        (run_id,),
                    ).fetchall()
                    conn.executemany(
                        """UPDATE tx_transactions SET recon_run_id = ?, recon_group_no = ?, recon_status = ?
                           WHERE source_id = ? AND row_index = ?""",
                        [(run_id, int(p[0]), p[1], s["id"], int(p[2])) for p in pairs],
                    )
            else:
                groups = conn.execute(
                    """SELECT g.group_no, g.status FROM recon_groups g
                       WHERE g.run_id = ? AND g.group_no IN (SELECT DISTINCT group_no FROM recon_decisions WHERE run_id = ? AND id > ?)""",
                    (run_id, run_id, s["recon_decision_seen"]),
                ).fetchall()
                conn.executemany(
                    "UPDATE tx_transactions SET recon_status = ? WHERE source_id = ? AND recon_run_id = ? AND recon_group_no = ?",
                    [(g[1], s["id"], run_id, int(g[0])) for g in groups],
                )
            conn.execute("UPDATE tx_sources SET recon_run_id = ?, recon_decision_seen = ? WHERE id = ?", (run_id, mark, s["id"]))
        changed += 1
    return changed
