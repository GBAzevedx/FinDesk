"""Inspeção e importação de planilhas para o banco local."""

from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from findesk.core.cancel import Progress
from findesk.core.errors import NotFoundError
from findesk.core.money import detect_money_style
from findesk.ingestion.reader import ENCODING_LABELS, Cell, ReadOptions, Table, read_table
from findesk.security.paths import display_name, validate_input_file
from findesk.services.workspace import log_operation_end, log_operation_start
from findesk.storage.db import Database, decode_row, encode_row, utcnow

PREVIEW_ROWS = 100
INSERT_BATCH = 2000


def cell_to_display(cell: Cell) -> str:
    if cell is None:
        return ""
    if isinstance(cell, Decimal):
        return format(cell, "f")
    if isinstance(cell, datetime):
        return cell.strftime("%d/%m/%Y %H:%M") if (cell.hour or cell.minute) else cell.strftime("%d/%m/%Y")
    return str(cell)


def _slug(text: str) -> str:
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "_", text).strip("_")


_HINTS: dict[str, tuple[str, ...]] = {
    "key": (
        "id_transacao",
        "id",
        "identificador",
        "nsu",
        "referencia",
        "ref",
        "codigo",
        "cod",
        "transacao",
        "pedido",
        "txid",
        "autorizacao",
    ),
    "date": ("data", "data_pagamento", "data_repasse", "data_transacao", "dt", "data_liquidacao", "vencimento"),
    "amount": ("valor_bruto", "valor", "valor_pago", "valor_repasse", "valor_liquido", "montante", "total", "amount"),
    "fee": ("taxa", "tarifa", "mdr", "fee", "desconto"),
    "net": ("valor_liquido", "liquido", "net"),
    "currency": ("moeda", "currency"),
    "status": ("status", "situacao", "estado"),
    "description": ("descricao", "historico", "observacao", "description"),
    "counterparty": ("estabelecimento", "fornecedor", "cliente", "loja", "favorecido", "nome", "merchant"),
}


def suggest_mapping(columns: list[str], *, side: str) -> dict[str, str]:
    """Sugestão de mapeamento por nome de coluna. Sempre revisada pelo usuário."""
    slugs = {c: _slug(c) for c in columns}
    mapping: dict[str, str] = {}
    used: set[str] = set()
    order = ["key", "date", "fee", "net", "amount", "currency", "status", "description", "counterparty"]
    for field in order:
        if side == "R" and field in ("fee", "net"):
            continue
        for hint in _HINTS[field]:
            match = next((c for c, s in slugs.items() if c not in used and (s == hint or s.startswith(hint + "_"))), None)
            if match is None:
                match = next((c for c, s in slugs.items() if c not in used and hint in s.split("_")), None)
            if match is not None:
                if field == "net" and side == "L" and "amount" not in mapping:
                    # Só trata "líquido" como líquido se houver também coluna de bruto
                    if not any("bruto" in s for s in slugs.values()):
                        break
                mapping[field] = match
                used.add(match)
                break
    return mapping


def _column_profiles(table: Table) -> list[dict[str, Any]]:
    profiles = []
    for i, name in enumerate(table.columns):
        values = [r[i] for r in table.rows]
        non_empty = [v for v in values if v is not None and not (isinstance(v, str) and v.strip() == "")]
        numeric = sum(1 for v in non_empty if isinstance(v, Decimal))
        dates = sum(1 for v in non_empty if isinstance(v, datetime))
        profiles.append(
            {
                "name": name,
                "empty": len(values) - len(non_empty),
                "money_style": detect_money_style(values),
                "numeric_cells": numeric,
                "date_cells": dates,
                "leading_zeros": any(isinstance(v, str) and len(v) > 1 and v.startswith("0") and v.isdigit() for v in non_empty),
            }
        )
    return profiles


def _file_digest(path: Path, options: ReadOptions) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while chunk := fh.read(1024 * 1024):
            h.update(chunk)
    h.update(json.dumps(options.__dict__, sort_keys=True).encode())
    return h.hexdigest()


def inspect_file(path_str: str, options: ReadOptions, progress: Progress) -> dict[str, Any]:
    path = validate_input_file(path_str)
    progress.update("Analisando arquivo", 0, 0, force=True)
    table, total = read_table(path, options, progress, preview_limit=PREVIEW_ROWS)
    return {
        "file_name": display_name(path),
        "kind": table.kind,
        "size_bytes": path.stat().st_size,
        "encoding": table.encoding,
        "encoding_label": ENCODING_LABELS.get(table.encoding or "", table.encoding),
        "delimiter": table.delimiter,
        "sheet": table.sheet,
        "sheets": table.sheets,
        "header_row": table.header_row,
        "columns": table.columns,
        "column_profiles": _column_profiles(table),
        "preview": [[cell_to_display(c) for c in r] for r in table.rows],
        "total_rows": total,
        "truncated": table.truncated,
        "warnings": table.warnings,
        "suggested_mapping": {"L": suggest_mapping(table.columns, side="L"), "R": suggest_mapping(table.columns, side="R")},
    }


def import_file(db: Database, path_str: str, options: ReadOptions, name: str | None, progress: Progress) -> dict[str, Any]:
    path = validate_input_file(path_str)
    op = log_operation_start(db, "import", f"Importação de {display_name(path)}")
    try:
        progress.update("Lendo arquivo", 0, 0, force=True)
        table, total = read_table(path, options, progress)
        digest = _file_digest(path, options)
        dataset_id = store_table(db, table, name or path.stem, display_name(path), table.kind, digest, progress)
    except BaseException as exc:
        status = "cancelled" if exc.__class__.__name__ == "CancelledError" else "failed"
        log_operation_end(db, op, status, detail={"error": getattr(exc, "code", "internal_error")})
        raise
    log_operation_end(db, op, "completed", ref_id=dataset_id, detail={"rows": total, "columns": len(table.columns)})
    return get_dataset(db, dataset_id)


def store_table(db: Database, table: Table, name: str, source_name: str, kind: str, digest: str, progress: Progress) -> int:
    total = len(table.rows)
    with db.transaction() as conn:
        cur = conn.execute(
            """INSERT INTO datasets(name, source_name, source_kind, sha256, row_count, columns_json, encoding,
                   delimiter, sheet, header_row, warnings_json, imported_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                name[:120],
                source_name,
                kind,
                digest,
                total,
                json.dumps(table.columns, ensure_ascii=False),
                table.encoding,
                table.delimiter,
                table.sheet,
                table.header_row,
                json.dumps(table.warnings, ensure_ascii=False),
                utcnow(),
            ),
        )
        dataset_id = int(cur.lastrowid or 0)
        for start in range(0, total, INSERT_BATCH):
            progress.update("Gravando registros", start, total)  # pode cancelar: rollback automático
            batch = table.rows[start : start + INSERT_BATCH]
            conn.executemany(
                "INSERT INTO dataset_rows(dataset_id, row_index, data_json) VALUES (?,?,?)",
                [(dataset_id, start + i, encode_row(r)) for i, r in enumerate(batch)],
            )
        progress.update("Gravando registros", total, total, force=True)
    return dataset_id


def _dataset_dict(row: Any) -> dict[str, Any]:
    return {
        "id": row["id"],
        "name": row["name"],
        "source_name": row["source_name"],
        "source_kind": row["source_kind"],
        "row_count": row["row_count"],
        "columns": json.loads(row["columns_json"]),
        "encoding": row["encoding"],
        "delimiter": row["delimiter"],
        "sheet": row["sheet"],
        "header_row": row["header_row"],
        "warnings": json.loads(row["warnings_json"]),
        "imported_at": row["imported_at"],
    }


def get_dataset(db: Database, dataset_id: int) -> dict[str, Any]:
    row = db.query_one("SELECT * FROM datasets WHERE id = ?", (dataset_id,))
    if row is None:
        raise NotFoundError("Conjunto de dados não encontrado.", code="dataset_not_found")
    return _dataset_dict(row)


def list_datasets(db: Database) -> list[dict[str, Any]]:
    return [_dataset_dict(r) for r in db.query("SELECT * FROM datasets ORDER BY id DESC LIMIT 500")]


def load_rows(db: Database, dataset_id: int) -> tuple[list[str], list[list[Cell]], str]:
    ds = db.query_one("SELECT columns_json, sha256 FROM datasets WHERE id = ?", (dataset_id,))
    if ds is None:
        raise NotFoundError("Conjunto de dados não encontrado.", code="dataset_not_found")
    rows = [
        decode_row(r["data_json"])
        for r in db.query("SELECT data_json FROM dataset_rows WHERE dataset_id = ? ORDER BY row_index", (dataset_id,))
    ]
    return json.loads(ds["columns_json"]), rows, ds["sha256"]


def page_rows(db: Database, dataset_id: int, offset: int, limit: int) -> dict[str, Any]:
    ds = get_dataset(db, dataset_id)
    rows = db.query(
        "SELECT row_index, data_json FROM dataset_rows WHERE dataset_id = ? AND row_index >= ? ORDER BY row_index LIMIT ?",
        (dataset_id, offset, limit),
    )
    return {
        "columns": ds["columns"],
        "total": ds["row_count"],
        "rows": [{"index": r["row_index"], "cells": [cell_to_display(c) for c in decode_row(r["data_json"])]} for r in rows],
    }


def get_rows_by_index(db: Database, dataset_id: int, indexes: list[int]) -> list[dict[str, Any]]:
    if not indexes:
        return []
    out = []
    for i in indexes[:200]:
        r = db.query_one("SELECT data_json FROM dataset_rows WHERE dataset_id = ? AND row_index = ?", (dataset_id, i))
        if r is not None:
            out.append({"index": i, "cells": [cell_to_display(c) for c in decode_row(r["data_json"])]})
    return out


def suggest(db: Database, dataset_id: int) -> dict[str, Any]:
    """Sugestões de mapeamento e de padrão de separadores para um conjunto importado.

    São apenas sugestões: a interface sempre exige confirmação do usuário.
    """
    ds = get_dataset(db, dataset_id)
    sample = [
        decode_row(r["data_json"])
        for r in db.query("SELECT data_json FROM dataset_rows WHERE dataset_id = ? ORDER BY row_index LIMIT 2000", (dataset_id,))
    ]
    styles = {}
    for i, col in enumerate(ds["columns"]):
        styles[col] = detect_money_style([row[i] if i < len(row) else None for row in sample])
    return {
        "columns": ds["columns"],
        "mapping": {"L": suggest_mapping(ds["columns"], side="L"), "R": suggest_mapping(ds["columns"], side="R")},
        "money_styles": styles,
    }
