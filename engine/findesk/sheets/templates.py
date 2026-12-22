"""Modelos reutilizáveis: uma configuração de ferramenta salva com nome (tabela ``sheets_templates``).

Um modelo guarda a operação e os parâmetros **sem** os conjuntos escolhidos: ao reaplicar,
o usuário escolhe os conjuntos de novo. Os parâmetros são revalidados ao salvar.
"""

from __future__ import annotations

import json
import sqlite3
from typing import Any

from findesk.core.errors import ConflictError, NotFoundError, ValidationError
from findesk.storage.db import Database, utcnow

_SOURCE_KEYS = ("dataset_id", "dataset_ids", "left_id", "right_id")


def strip_sources(params: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in params.items() if k not in _SOURCE_KEYS}


def _row(r: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": r["id"],
        "name": r["name"],
        "operation": r["operation"],
        "params": json.loads(r["params_json"]),
        "created_at": r["created_at"],
        "updated_at": r["updated_at"],
    }


def list_templates(db: Database, operation: str | None = None) -> list[dict[str, Any]]:
    if operation:
        rows = db.query("SELECT * FROM sheets_templates WHERE operation = ? ORDER BY name COLLATE NOCASE", (operation,))
    else:
        rows = db.query("SELECT * FROM sheets_templates ORDER BY name COLLATE NOCASE")
    return [_row(r) for r in rows]


def save_template(db: Database, name: str, operation: str, params: dict[str, Any], template_id: int | None = None) -> dict[str, Any]:
    clean = name.strip()
    if not clean:
        raise ValidationError("Dê um nome ao modelo.", code="template_name_required")
    payload = json.dumps(strip_sources(params), ensure_ascii=False, sort_keys=True)
    if len(payload) > 200_000:
        raise ValidationError("A configuração do modelo é grande demais.", code="template_too_large")
    now = utcnow()
    try:
        with db.transaction() as conn:
            if template_id is None:
                cur = conn.execute(
                    "INSERT INTO sheets_templates(name, operation, params_json, created_at, updated_at) VALUES (?,?,?,?,?)",
                    (clean, operation, payload, now, now),
                )
                template_id = int(cur.lastrowid or 0)
            else:
                cur = conn.execute(
                    "UPDATE sheets_templates SET name = ?, operation = ?, params_json = ?, updated_at = ? WHERE id = ?",
                    (clean, operation, payload, now, template_id),
                )
                if cur.rowcount == 0:
                    raise NotFoundError("Modelo não encontrado.", code="template_not_found")
    except sqlite3.IntegrityError as exc:
        raise ConflictError(f"Já existe um modelo chamado “{clean}”.", code="template_name_taken") from exc
    row = db.query_one("SELECT * FROM sheets_templates WHERE id = ?", (template_id,))
    assert row is not None
    return _row(row)


def delete_template(db: Database, template_id: int) -> dict[str, Any]:
    with db.transaction() as conn:
        cur = conn.execute("DELETE FROM sheets_templates WHERE id = ?", (template_id,))
    if cur.rowcount == 0:
        raise NotFoundError("Modelo não encontrado.", code="template_not_found")
    return {"deleted": template_id}
