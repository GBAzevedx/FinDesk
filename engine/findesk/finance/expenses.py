"""Despesas corporativas: cadastros, lançamentos, importação, comprovantes, orçamento, limites e alertas.

Regras (docs/modules/EXPENSES.md):

* Dinheiro em centavos ``int``; sinais preservados (valor negativo = estorno/crédito no extrato).
* Importação a partir de um conjunto já importado em Planilhas, com mapeamento explícito
  de colunas, estilo de separadores escolhido e prévia (válidas, rejeitadas com motivo,
  duplicadas prováveis). Nada ambíguo é convertido em silêncio.
* Duplicidade provável: valor idêntico + mesmo fornecedor (normalizado) + datas dentro da
  janela configurada (padrão: mesma data). Nunca apenas por valor igual.
* Comprovantes são COPIADOS para ``<dados>/receipts/<ambiente>/``; o original nunca é alterado.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import uuid
from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date
from itertools import pairwise
from pathlib import Path
from typing import Any

from findesk.core.cancel import Progress
from findesk.core.errors import ConflictError, FileAccessError, NotFoundError, UnsupportedFileError, ValidationError
from findesk.finance.common import (
    change_bps,
    check_date_order,
    clean_text,
    get_cell,
    month_bounds,
    normalize_text,
    parse_amount_cell,
    parse_date_cell,
    previous_month,
    ratio_bps,
    resolve_columns,
    signed_totals,
    validate_iso_date,
    validate_month,
)
from findesk.finance.models import (
    EXPENSE_STATUS_LABELS,
    MAX_CENTS,
    DuplicateRule,
    ExpenseData,
    ExpenseFilter,
    ExpenseImportConfig,
)
from findesk.security.paths import IMAGE_EXTENSIONS, MB, PDF_EXTENSIONS, _is_link_or_reparse, display_name, validate_input_file
from findesk.services.datasets import get_dataset, load_rows
from findesk.services.workspace import log_operation_end, log_operation_start
from findesk.storage.db import Database, utcnow

# Nomes de tabela/coluna vêm SEMPRE destas constantes (nunca da interface).
REGISTRY_TABLES: dict[str, str] = {
    "category": "fin_exp_categories",
    "cost_center": "fin_exp_cost_centers",
    "department": "fin_exp_departments",
    "owner": "fin_exp_owners",
}
REGISTRY_FK: dict[str, str] = {
    "category": "category_id",
    "cost_center": "cost_center_id",
    "department": "department_id",
    "owner": "owner_id",
}
RECEIPT_EXTENSIONS = PDF_EXTENSIONS | IMAGE_EXTENSIONS
MAX_RECEIPT_BYTES = 25 * MB
MAX_RECEIPTS_PER_EXPENSE = 20
_STORED_NAME = re.compile(r"^\d+-[0-9a-f]{12}\.[a-z]{3,4}$")
_MAGIC: dict[str, tuple[bytes, ...]] = {
    ".pdf": (b"%PDF",),
    ".png": (b"\x89PNG",),
    ".jpg": (b"\xff\xd8\xff",),
    ".jpeg": (b"\xff\xd8\xff",),
    ".tif": (b"II*\x00", b"MM\x00*"),
    ".tiff": (b"II*\x00", b"MM\x00*"),
    ".bmp": (b"BM",),
}
DUPLICATE_RULE_KEY = "expense_duplicate_rule"
PREVIEW_LIMIT = 500
COUNTED = "e.status <> 'rejected'"  # despesas rejeitadas não consomem orçamento nem limite


# =============================================================================== cadastros


def _registry_table(kind: str) -> str:
    if kind not in REGISTRY_TABLES:
        raise ValidationError("Tipo de cadastro inválido.", code="invalid_registry")
    return REGISTRY_TABLES[kind]


def _usage_sql(kind: str) -> str:
    fk = REGISTRY_FK[kind]
    parts = [f"(SELECT COUNT(*) FROM fin_expenses x WHERE x.{fk} = t.id)"]  # noqa: S608 - fk interno
    if kind in ("category", "department"):
        parts.append(f"(SELECT COUNT(*) FROM fin_exp_budgets b WHERE b.{fk} = t.id)")  # noqa: S608
    if kind in ("category", "department", "owner"):
        parts.append(f"(SELECT COUNT(*) FROM fin_exp_limits l WHERE l.{fk} = t.id)")  # noqa: S608
    return " + ".join(parts)


def list_registry(db: Database, kind: str) -> list[dict[str, Any]]:
    table = _registry_table(kind)
    rows = db.query(
        f"SELECT t.id, t.name, t.code, t.active, t.created_at, {_usage_sql(kind)} AS usage, "  # noqa: S608 - nomes internos
        f"(SELECT COUNT(*) FROM fin_expenses x WHERE x.{REGISTRY_FK[kind]} = t.id) AS expenses "
        f"FROM {table} t ORDER BY t.name COLLATE NOCASE"
    )
    return [
        {
            "id": r["id"],
            "name": r["name"],
            "code": r["code"],
            "active": bool(r["active"]),
            "usage": r["usage"],
            "expenses": r["expenses"],
            "created_at": r["created_at"],
        }
        for r in rows
    ]


def save_registry(db: Database, kind: str, item_id: int | None, name: str, code: str = "", active: bool = True) -> dict[str, Any]:
    table = _registry_table(kind)
    name = " ".join(name.split())
    code = code.strip()
    if not name:
        raise ValidationError("Informe o nome.", code="name_required")
    if len(name) > 80 or len(code) > 30:
        raise ValidationError("Nome (até 80) ou código (até 30 caracteres) muito longo.", code="too_long")
    try:
        with db.transaction() as conn:
            if item_id is None:
                cur = conn.execute(
                    f"INSERT INTO {table}(name, code, active, created_at) VALUES (?,?,?,?)",  # noqa: S608
                    (name, code, int(active), utcnow()),
                )
                item_id = int(cur.lastrowid or 0)
            else:
                cur = conn.execute(f"UPDATE {table} SET name=?, code=?, active=? WHERE id=?", (name, code, int(active), item_id))  # noqa: S608
                if cur.rowcount == 0:
                    raise NotFoundError("Cadastro não encontrado.", code="registry_not_found")
    except sqlite3.IntegrityError as exc:
        raise ConflictError(f"Já existe um cadastro com o nome “{name}”.", code="registry_exists") from exc
    return next(r for r in list_registry(db, kind) if r["id"] == item_id)


def delete_registry(db: Database, kind: str, item_id: int) -> dict[str, Any]:
    table = _registry_table(kind)
    row = db.query_one(f"SELECT t.id, {_usage_sql(kind)} AS usage FROM {table} t WHERE t.id = ?", (item_id,))  # noqa: S608
    if row is None:
        raise NotFoundError("Cadastro não encontrado.", code="registry_not_found")
    if row["usage"]:
        raise ConflictError(
            f"Este cadastro está em uso em {row['usage']} registro(s). Inative-o em vez de excluir.",
            code="registry_in_use",
            details={"usage": row["usage"]},
        )
    try:
        with db.transaction() as conn:
            conn.execute(f"DELETE FROM {table} WHERE id = ?", (item_id,))  # noqa: S608
    except sqlite3.IntegrityError as exc:  # defesa em profundidade: ON DELETE RESTRICT
        raise ConflictError("Este cadastro está em uso.", code="registry_in_use") from exc
    return {"deleted": True}


def _registry_index(db: Database, kind: str) -> dict[str, int]:
    table = REGISTRY_TABLES[kind]
    return {normalize_text(r["name"]): int(r["id"]) for r in db.query(f"SELECT id, name FROM {table}")}  # noqa: S608


def _check_fks(db: Database, data: dict[str, int | None]) -> None:
    for kind, fk in REGISTRY_FK.items():
        value = data.get(fk)
        if value is None:
            continue
        if db.query_one(f"SELECT 1 FROM {REGISTRY_TABLES[kind]} WHERE id = ?", (value,)) is None:  # noqa: S608
            raise ValidationError(
                "Cadastro selecionado não existe mais. Atualize a tela.", code="registry_not_found", details={"field": fk}
            )


# =============================================================================== duplicidade


@dataclass(frozen=True)
class DupItem:
    key: str
    expense_date: str
    amount_cents: int
    supplier: str
    owner_id: int | None = None
    description: str = ""


def _days_between(a: str, b: str) -> int:
    return abs((date.fromisoformat(b) - date.fromisoformat(a)).days)


def duplicate_groups(items: Iterable[DupItem], rule: DuplicateRule) -> tuple[list[list[DupItem]], int]:
    """Agrupa duplicidades prováveis. Devolve (grupos, itens não avaliados por falta de fornecedor).

    Mesmo valor e mesmo fornecedor normalizado são obrigatórios; datas encadeadas dentro da
    janela formam um grupo (ligação simples: A~B e B~C ⇒ A, B, C).
    """
    buckets: dict[tuple[Any, ...], list[DupItem]] = defaultdict(list)
    skipped = 0
    for it in items:
        supplier = normalize_text(it.supplier)
        if not supplier:
            skipped += 1
            continue
        key = (
            it.amount_cents,
            supplier,
            it.owner_id if rule.match_owner else None,
            normalize_text(it.description) if rule.match_description else None,
        )
        buckets[key].append(it)
    groups: list[list[DupItem]] = []
    for bucket in buckets.values():
        if len(bucket) < 2:
            continue
        bucket.sort(key=lambda x: (x.expense_date, x.key))
        current = [bucket[0]]
        for prev, it in pairwise(bucket):
            if _days_between(prev.expense_date, it.expense_date) <= rule.date_window_days:
                current.append(it)
            else:
                if len(current) > 1:
                    groups.append(current)
                current = [it]
        if len(current) > 1:
            groups.append(current)
    groups.sort(key=lambda g: (g[0].expense_date, g[0].key))
    return groups, skipped


def get_duplicate_rule(db: Database) -> DuplicateRule:
    row = db.query_one("SELECT value FROM fin_settings WHERE key = ?", (DUPLICATE_RULE_KEY,))
    if row is None:
        return DuplicateRule()
    try:
        return DuplicateRule.model_validate_json(row["value"])
    except ValueError:
        return DuplicateRule()


def set_duplicate_rule(db: Database, rule: DuplicateRule) -> dict[str, Any]:
    with db.transaction() as conn:
        conn.execute(
            "INSERT INTO fin_settings(key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (DUPLICATE_RULE_KEY, rule.model_dump_json()),
        )
    return rule.model_dump()


def _all_dup_items(db: Database, start: str | None = None, end: str | None = None) -> list[DupItem]:
    where, params = [], []
    if start:
        where.append("expense_date >= ?")
        params.append(start)
    if end:
        where.append("expense_date <= ?")
        params.append(end)
    sql = "SELECT id, expense_date, amount_cents, supplier, owner_id, description FROM fin_expenses"
    if where:
        sql += " WHERE " + " AND ".join(where)
    return [
        DupItem(str(r["id"]), r["expense_date"], r["amount_cents"], r["supplier"], r["owner_id"], r["description"])
        for r in db.query(sql, tuple(params))
    ]


def duplicate_index(db: Database, rule: DuplicateRule | None = None) -> dict[int, int]:
    """id da despesa → número do grupo de duplicidade provável (1, 2, …)."""
    groups, _ = duplicate_groups(_all_dup_items(db), rule or get_duplicate_rule(db))
    return {int(it.key): n for n, g in enumerate(groups, 1) for it in g}


def find_duplicates(db: Database, start: str | None = None, end: str | None = None) -> dict[str, Any]:
    rule = get_duplicate_rule(db)
    groups, skipped = duplicate_groups(_all_dup_items(db, start, end), rule)
    ids = [int(it.key) for g in groups for it in g]
    rows = {r["id"]: r for r in _expense_rows(db, "e.id IN (SELECT value FROM json_each(?))", [json.dumps(ids)])}
    out_groups = []
    for n, g in enumerate(groups, 1):
        members = [rows[int(it.key)] for it in g if int(it.key) in rows]
        out_groups.append(
            {
                "group": n,
                "amount_cents": g[0].amount_cents,
                "supplier": members[0]["supplier"] if members else g[0].supplier,
                "count": len(g),
                "excess_cents": g[0].amount_cents * (len(g) - 1),
                "expenses": members,
            }
        )
    return {
        "rule": rule.model_dump(),
        "groups": out_groups,
        "group_count": len(groups),
        "expense_count": len(ids),
        "not_evaluated_no_supplier": skipped,
    }


# =============================================================================== lançamentos

_SELECT = """
SELECT e.*, c.name AS category_name, cc.name AS cost_center_name, d.name AS department_name, o.name AS owner_name,
       (SELECT COUNT(*) FROM fin_exp_receipts r WHERE r.expense_id = e.id) AS receipt_count,
       (SELECT COUNT(*) FROM fin_exp_notes n WHERE n.expense_id = e.id) AS note_count
FROM fin_expenses e
LEFT JOIN fin_exp_categories c ON c.id = e.category_id
LEFT JOIN fin_exp_cost_centers cc ON cc.id = e.cost_center_id
LEFT JOIN fin_exp_departments d ON d.id = e.department_id
LEFT JOIN fin_exp_owners o ON o.id = e.owner_id
"""
SORTS: dict[str, str] = {
    "date": "e.expense_date",
    "amount": "e.amount_cents",
    "description": "e.description COLLATE NOCASE",
    "supplier": "e.supplier COLLATE NOCASE",
    "status": "e.status",
    "category": "category_name COLLATE NOCASE",
    "department": "department_name COLLATE NOCASE",
    "owner": "owner_name COLLATE NOCASE",
    "id": "e.id",
}


def _row(r: sqlite3.Row, dup: dict[int, int] | None = None) -> dict[str, Any]:
    return {
        "id": r["id"],
        "expense_date": r["expense_date"],
        "description": r["description"],
        "amount_cents": r["amount_cents"],
        "category_id": r["category_id"],
        "category_name": r["category_name"],
        "cost_center_id": r["cost_center_id"],
        "cost_center_name": r["cost_center_name"],
        "department_id": r["department_id"],
        "department_name": r["department_name"],
        "owner_id": r["owner_id"],
        "owner_name": r["owner_name"],
        "supplier": r["supplier"],
        "payment_method": r["payment_method"],
        "status": r["status"],
        "status_label": EXPENSE_STATUS_LABELS[r["status"]],
        "notes": r["notes"],
        "source": r["source"],
        "import_id": r["import_id"],
        "source_row": r["source_row"],
        "receipt_count": r["receipt_count"],
        "note_count": r["note_count"],
        "duplicate_group": (dup or {}).get(r["id"]),
        "created_at": r["created_at"],
        "updated_at": r["updated_at"],
    }


def _expense_rows(
    db: Database, where: str, params: list[Any], order: str = "e.expense_date, e.id", limit: int | None = None, offset: int = 0
) -> list[dict[str, Any]]:
    sql = _SELECT + (f" WHERE {where}" if where else "") + f" ORDER BY {order}"
    p: list[Any] = list(params)
    if limit is not None:
        sql += " LIMIT ? OFFSET ?"
        p += [limit, offset]
    return [_row(r) for r in db.query(sql, tuple(p))]


def _filter_sql(db: Database, f: ExpenseFilter) -> tuple[str, list[Any]]:
    where: list[str] = []
    params: list[Any] = []
    if f.start:
        where.append("e.expense_date >= ?")
        params.append(validate_iso_date(f.start))
    if f.end:
        where.append("e.expense_date <= ?")
        params.append(validate_iso_date(f.end))
    if f.statuses:
        where.append("e.status IN (SELECT value FROM json_each(?))")
        params.append(json.dumps(list(f.statuses)))
    for fk in ("category_id", "cost_center_id", "department_id", "owner_id"):
        value = getattr(f, fk)
        if value is not None:
            where.append(f"e.{fk} = ?")
            params.append(value)
    if f.search and f.search.strip():
        term = "%" + f.search.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        where.append(
            "(e.description LIKE ? ESCAPE '\\' OR e.supplier LIKE ? ESCAPE '\\' OR e.notes LIKE ? ESCAPE '\\' OR CAST(e.id AS TEXT) = ?)"
        )
        params += [term, term, term, f.search.strip()]
    if f.only_missing_receipt:
        where.append("NOT EXISTS (SELECT 1 FROM fin_exp_receipts r WHERE r.expense_id = e.id)")
    if f.only_duplicates:
        where.append("e.id IN (SELECT value FROM json_each(?))")
        params.append(json.dumps(sorted(duplicate_index(db))))
    return " AND ".join(where), params


def list_expenses(
    db: Database, f: ExpenseFilter, *, sort: str = "date", descending: bool = True, offset: int = 0, limit: int = 200
) -> dict[str, Any]:
    if sort not in SORTS:
        raise ValidationError("Ordenação inválida.", code="invalid_sort")
    where, params = _filter_sql(db, f)
    order = f"{SORTS[sort]} {'DESC' if descending else 'ASC'}, e.id {'DESC' if descending else 'ASC'}"
    dup = duplicate_index(db)
    rows = _expense_rows(db, where, params, order, limit, offset)
    for r in rows:
        r["duplicate_group"] = dup.get(r["id"])
    agg = db.query_one(
        "SELECT COUNT(*) AS n, COALESCE(SUM(e.amount_cents), 0) AS total, "  # noqa: S608 - where montado com constantes
        "COALESCE(SUM(CASE WHEN e.amount_cents > 0 THEN e.amount_cents ELSE 0 END), 0) AS pos, "
        "COALESCE(SUM(CASE WHEN e.amount_cents < 0 THEN e.amount_cents ELSE 0 END), 0) AS neg, "
        "COALESCE(SUM(CASE WHEN NOT EXISTS (SELECT 1 FROM fin_exp_receipts r WHERE r.expense_id = e.id) THEN 1 ELSE 0 END), 0) AS no_receipt "
        "FROM fin_expenses e" + (f" WHERE {where}" if where else ""),
        tuple(params),
    )
    assert agg is not None
    return {
        "rows": rows,
        "total": agg["n"],
        "totals": {
            "count": agg["n"],
            "net_cents": agg["total"],
            "positive_cents": agg["pos"],
            "negative_cents": agg["neg"],
            "without_receipt": agg["no_receipt"],
        },
    }


def get_expense(db: Database, expense_id: int) -> dict[str, Any]:
    rows = _expense_rows(db, "e.id = ?", [expense_id])
    if not rows:
        raise NotFoundError("Despesa não encontrada.", code="expense_not_found")
    out = rows[0]
    dup = duplicate_index(db)
    group = dup.get(expense_id)
    out["duplicate_group"] = group
    out["duplicate_of"] = sorted(i for i, g in dup.items() if g == group and i != expense_id) if group else []
    out["receipts"] = list_receipts(db, expense_id)
    out["notes_log"] = [
        {"id": n["id"], "body": n["body"], "created_at": n["created_at"]}
        for n in db.query("SELECT id, body, created_at FROM fin_exp_notes WHERE expense_id = ? ORDER BY id", (expense_id,))
    ]
    return out


def _clean_expense(data: ExpenseData) -> dict[str, Any]:
    validate_iso_date(data.expense_date)
    description = " ".join(data.description.split())
    if not description:
        raise ValidationError("Informe a descrição.", code="description_required")
    if data.amount_cents == 0:
        raise ValidationError("O valor não pode ser zero.", code="amount_zero")
    if abs(data.amount_cents) > MAX_CENTS:
        raise ValidationError("Valor fora do limite suportado.", code="amount_out_of_range")
    return {
        "expense_date": data.expense_date,
        "description": description,
        "amount_cents": data.amount_cents,
        "category_id": data.category_id,
        "cost_center_id": data.cost_center_id,
        "department_id": data.department_id,
        "owner_id": data.owner_id,
        "supplier": " ".join(data.supplier.split()),
        "payment_method": " ".join(data.payment_method.split()),
        "status": data.status,
        "notes": data.notes.strip(),
    }


def save_expense(db: Database, expense_id: int | None, data: ExpenseData) -> dict[str, Any]:
    values = _clean_expense(data)
    _check_fks(db, values)
    now = utcnow()
    cols = list(values)
    try:
        with db.transaction() as conn:
            if expense_id is None:
                cur = conn.execute(
                    f"INSERT INTO fin_expenses({', '.join(cols)}, source, created_at, updated_at) VALUES ({', '.join('?' * len(cols))}, 'manual', ?, ?)",  # noqa: S608
                    (*values.values(), now, now),
                )
                expense_id = int(cur.lastrowid or 0)
            else:
                cur = conn.execute(
                    f"UPDATE fin_expenses SET {', '.join(f'{c} = ?' for c in cols)}, updated_at = ? WHERE id = ?",  # noqa: S608
                    (*values.values(), now, expense_id),
                )
                if cur.rowcount == 0:
                    raise NotFoundError("Despesa não encontrada.", code="expense_not_found")
    except sqlite3.IntegrityError as exc:
        raise ValidationError("Dados da despesa inválidos.", code="expense_invalid") from exc
    return get_expense(db, expense_id)


def set_status(db: Database, ids: Sequence[int], status: str) -> dict[str, Any]:
    if status not in EXPENSE_STATUS_LABELS:
        raise ValidationError("Situação inválida.", code="invalid_status")
    with db.transaction() as conn:
        cur = conn.execute(
            "UPDATE fin_expenses SET status = ?, updated_at = ? WHERE id IN (SELECT value FROM json_each(?))",
            (status, utcnow(), json.dumps(list(ids))),
        )
    return {"updated": cur.rowcount}


def delete_expense(db: Database, receipts_dir: Path, expense_id: int) -> dict[str, Any]:
    """Exclui a despesa, suas anotações e seus anexos (somente as cópias internas)."""
    if db.query_one("SELECT 1 FROM fin_expenses WHERE id = ?", (expense_id,)) is None:
        raise NotFoundError("Despesa não encontrada.", code="expense_not_found")
    stored = [r["stored_name"] for r in db.query("SELECT stored_name FROM fin_exp_receipts WHERE expense_id = ?", (expense_id,))]
    with db.transaction() as conn:
        conn.execute("DELETE FROM fin_expenses WHERE id = ?", (expense_id,))  # cascata: notas e anexos
    removed, failed = 0, 0
    for name in stored:
        if _unlink_copy(receipts_dir, name):
            removed += 1
        else:
            failed += 1
    return {"deleted": True, "receipts_removed": removed, "receipts_not_removed": failed}


# =============================================================================== anotações


def add_note(db: Database, expense_id: int, body: str) -> dict[str, Any]:
    body = body.strip()
    if not body or len(body) > 2000:
        raise ValidationError("A anotação deve ter de 1 a 2.000 caracteres.", code="invalid_note")
    if db.query_one("SELECT 1 FROM fin_expenses WHERE id = ?", (expense_id,)) is None:
        raise NotFoundError("Despesa não encontrada.", code="expense_not_found")
    with db.transaction() as conn:
        cur = conn.execute("INSERT INTO fin_exp_notes(expense_id, body, created_at) VALUES (?,?,?)", (expense_id, body, utcnow()))
    return {"id": int(cur.lastrowid or 0), "expense_id": expense_id, "body": body}


def delete_note(db: Database, note_id: int) -> dict[str, Any]:
    with db.transaction() as conn:
        cur = conn.execute("DELETE FROM fin_exp_notes WHERE id = ?", (note_id,))
    if cur.rowcount == 0:
        raise NotFoundError("Anotação não encontrada.", code="note_not_found")
    return {"deleted": True}


# =============================================================================== comprovantes


def receipts_dir(data_dir: Path, workspace: str) -> Path:
    if workspace not in ("personal", "demo"):
        raise ValidationError("Ambiente inválido.", code="invalid_workspace")
    return data_dir / "receipts" / workspace


def _safe_receipts_dir(rdir: Path) -> Path:
    for p in (rdir.parent, rdir):
        if _is_link_or_reparse(p):
            raise FileAccessError("A pasta interna de comprovantes é um link; operação recusada.", code="symlink_rejected")
    rdir.mkdir(parents=True, exist_ok=True)
    return rdir


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while chunk := fh.read(1024 * 1024):
            h.update(chunk)
    return h.hexdigest()


def list_receipts(db: Database, expense_id: int) -> list[dict[str, Any]]:
    return [
        {
            "id": r["id"],
            "original_name": r["original_name"],
            "extension": r["extension"],
            "sha256": r["sha256"],
            "byte_size": r["byte_size"],
            "created_at": r["created_at"],
        }
        for r in db.query("SELECT * FROM fin_exp_receipts WHERE expense_id = ? ORDER BY id", (expense_id,))
    ]


def add_receipt(db: Database, rdir: Path, expense_id: int, source_path: str) -> dict[str, Any]:
    """Copia o arquivo (PDF/imagem) para a pasta interna e registra o SHA-256. O original só é lido."""
    if db.query_one("SELECT 1 FROM fin_expenses WHERE id = ?", (expense_id,)) is None:
        raise NotFoundError("Despesa não encontrada.", code="expense_not_found")
    count = db.query_one("SELECT COUNT(*) AS n FROM fin_exp_receipts WHERE expense_id = ?", (expense_id,))
    if count is not None and count["n"] >= MAX_RECEIPTS_PER_EXPENSE:
        raise ValidationError(f"Limite de {MAX_RECEIPTS_PER_EXPENSE} comprovantes por despesa.", code="too_many_receipts")
    src = validate_input_file(source_path, allowed_extensions=RECEIPT_EXTENSIONS, max_bytes=MAX_RECEIPT_BYTES)
    ext = src.suffix.lower()
    with src.open("rb") as fh:
        head = fh.read(8)
    if not head.startswith(_MAGIC[ext]):
        raise UnsupportedFileError("O conteúdo do arquivo não corresponde à extensão informada.", code="content_mismatch")
    rdir = _safe_receipts_dir(rdir)
    stored = f"{expense_id}-{uuid.uuid4().hex[:12]}{ext}"
    target = rdir / stored
    tmp = rdir / f".{stored}.tmp"
    h = hashlib.sha256()
    size = 0
    try:
        with src.open("rb") as fi, tmp.open("xb") as fo:
            while chunk := fi.read(1024 * 1024):
                h.update(chunk)
                fo.write(chunk)
                size += len(chunk)
        digest = h.hexdigest()
        if _sha256_file(tmp) != digest:
            raise FileAccessError("A cópia do comprovante não confere com o original.", code="copy_mismatch")
        if db.query_one("SELECT 1 FROM fin_exp_receipts WHERE expense_id = ? AND sha256 = ?", (expense_id, digest)) is not None:
            raise ConflictError("Este arquivo já está anexado a esta despesa.", code="receipt_exists")
        os.replace(tmp, target)
    except OSError as exc:
        raise FileAccessError("Não foi possível copiar o comprovante.", code="copy_failed") from exc
    finally:
        tmp.unlink(missing_ok=True)
    others = [
        r["expense_id"]
        for r in db.query("SELECT DISTINCT expense_id FROM fin_exp_receipts WHERE sha256 = ? AND expense_id <> ?", (digest, expense_id))
    ]
    try:
        with db.transaction() as conn:
            cur = conn.execute(
                "INSERT INTO fin_exp_receipts(expense_id, original_name, stored_name, extension, sha256, byte_size, created_at) VALUES (?,?,?,?,?,?,?)",
                (expense_id, display_name(src)[:200], stored, ext, digest, size, utcnow()),
            )
    except BaseException:
        _unlink_copy(rdir, stored)
        raise
    return {
        "id": int(cur.lastrowid or 0),
        "expense_id": expense_id,
        "original_name": display_name(src),
        "sha256": digest,
        "byte_size": size,
        "also_attached_to": others,
    }


def _unlink_copy(rdir: Path, stored_name: str) -> bool:
    if not _STORED_NAME.match(stored_name):
        return False
    target = rdir / stored_name
    if target.parent != rdir or _is_link_or_reparse(target):
        return False
    try:
        target.unlink(missing_ok=True)
    except OSError:
        return False
    return True


def remove_receipt(db: Database, rdir: Path, receipt_id: int) -> dict[str, Any]:
    """Remove o anexo: apaga o registro e a CÓPIA interna. O arquivo original nunca é tocado."""
    row = db.query_one("SELECT stored_name FROM fin_exp_receipts WHERE id = ?", (receipt_id,))
    if row is None:
        raise NotFoundError("Comprovante não encontrado.", code="receipt_not_found")
    with db.transaction() as conn:
        conn.execute("DELETE FROM fin_exp_receipts WHERE id = ?", (receipt_id,))
    return {"deleted": True, "copy_removed": _unlink_copy(rdir, row["stored_name"])}


def verify_receipt(db: Database, rdir: Path, receipt_id: int) -> dict[str, Any]:
    """Confere se a cópia interna existe e mantém o SHA-256 registrado."""
    row = db.query_one("SELECT stored_name, sha256 FROM fin_exp_receipts WHERE id = ?", (receipt_id,))
    if row is None:
        raise NotFoundError("Comprovante não encontrado.", code="receipt_not_found")
    target = rdir / row["stored_name"]
    if not target.is_file():
        return {"exists": False, "intact": False}
    return {"exists": True, "intact": _sha256_file(target) == row["sha256"]}


# =============================================================================== importação


@dataclass
class _Parsed:
    row: int
    values: dict[str, Any]
    reason: str | None
    raw: dict[str, str]
    to_create: dict[str, str]


_REG_FIELDS = ("category", "cost_center", "department", "owner")


def _parse_import(db: Database, cfg: ExpenseImportConfig, progress: Progress) -> tuple[dict[str, Any], list[_Parsed], dict[str, set[str]]]:
    ds = get_dataset(db, cfg.dataset_id)
    columns, rows, _ = load_rows(db, cfg.dataset_id)
    mapping = cfg.mapping.model_dump()
    idx = resolve_columns(columns, mapping, required=("date", "description", "amount"))
    check_date_order(rows, idx.get("date"), cfg.mapping.date)
    defaults = {
        "category": cfg.default_category_id,
        "cost_center": cfg.default_cost_center_id,
        "department": cfg.default_department_id,
        "owner": cfg.default_owner_id,
    }
    _check_fks(db, {REGISTRY_FK[k]: v for k, v in defaults.items()})
    registries = {k: _registry_index(db, k) for k in _REG_FIELDS}
    to_create: dict[str, set[str]] = {k: set() for k in _REG_FIELDS}
    parsed: list[_Parsed] = []
    total = len(rows)
    for i, row in enumerate(rows):
        if i % 500 == 0:
            progress.update("Validando linhas", i, total)
        raw = {f: clean_text(get_cell(row, j), 120) for f, j in idx.items()}
        reasons: list[str] = []
        exp_date, why = parse_date_cell(get_cell(row, idx["date"]), required=True)
        if why:
            reasons.append(why)
        amount, why = parse_amount_cell(get_cell(row, idx["amount"]), cfg.money_style)
        if why:
            reasons.append(why)
        elif amount == 0:
            reasons.append("Valor zero.")
        elif amount is not None:
            if cfg.invert_sign:
                amount = -amount
            if abs(amount) > MAX_CENTS:
                reasons.append("Valor fora do limite suportado.")
        description = clean_text(get_cell(row, idx["description"]), 300)
        if not description:
            reasons.append("Descrição vazia.")
        values: dict[str, Any] = {
            "expense_date": exp_date,
            "description": description,
            "amount_cents": amount,
            "supplier": clean_text(get_cell(row, idx.get("supplier")), 160),
            "payment_method": clean_text(get_cell(row, idx.get("payment_method")), 60),
            "notes": clean_text(get_cell(row, idx.get("notes")), 2000),
        }
        creating: dict[str, str] = {}
        for kind in _REG_FIELDS:
            name = clean_text(get_cell(row, idx.get(kind)), 80)
            fk = REGISTRY_FK[kind]
            if not name:
                values[fk] = defaults[kind]
                continue
            found = registries[kind].get(normalize_text(name))
            if found is not None:
                values[fk] = found
            elif cfg.create_missing_registries:
                values[fk] = None
                creating[kind] = name
            else:
                reasons.append(f"{_REG_LABEL[kind]} “{name}” não cadastrado(a).")
        parsed.append(_Parsed(i, values, "; ".join(reasons) or None, raw, creating))
        if not reasons:
            for kind, name in creating.items():
                to_create[kind].add(name)
    progress.update("Validando linhas", total, total, force=True)
    return ds, parsed, to_create


_REG_LABEL = {"category": "Categoria", "cost_center": "Centro de custo", "department": "Departamento", "owner": "Responsável"}


def _import_duplicates(db: Database, parsed: list[_Parsed]) -> dict[int, str]:
    """Linha do arquivo → descrição da duplicidade provável (contra existentes ou entre linhas)."""
    rule = get_duplicate_rule(db)
    valid = [p for p in parsed if p.reason is None]
    if not valid:
        return {}
    dates = [p.values["expense_date"] for p in valid]
    lo = date.fromisoformat(min(dates)).toordinal() - rule.date_window_days
    hi = date.fromisoformat(max(dates)).toordinal() + rule.date_window_days
    existing = _all_dup_items(db, date.fromordinal(lo).isoformat(), date.fromordinal(hi).isoformat())
    file_items = [
        DupItem(
            f"r{p.row}",
            p.values["expense_date"],
            p.values["amount_cents"],
            p.values["supplier"],
            p.values.get("owner_id"),
            p.values["description"],
        )
        for p in valid
    ]
    groups, _ = duplicate_groups([*existing, *file_items], rule)
    out: dict[int, str] = {}
    for g in groups:
        db_ids = [it.key for it in g if not it.key.startswith("r")]
        file_rows = [int(it.key[1:]) for it in g if it.key.startswith("r")]
        if not file_rows:
            continue
        # A primeira linha do arquivo de um grupo sem despesas existentes é mantida; as demais são suspeitas.
        suspects = file_rows if db_ids else file_rows[1:]
        for r in suspects:
            if db_ids:
                out[r] = "Coincide com despesa(s) já cadastrada(s): " + ", ".join(f"#{i}" for i in db_ids)
            else:
                out[r] = f"Coincide com a linha {file_rows[0] + 1} deste arquivo"
    return out


def preview_import(db: Database, cfg: ExpenseImportConfig, progress: Progress) -> dict[str, Any]:
    ds, parsed, to_create = _parse_import(db, cfg, progress)
    dups = _import_duplicates(db, parsed)
    valid = [p for p in parsed if p.reason is None]
    rejected = [p for p in parsed if p.reason is not None]
    previous = db.query("SELECT id, created_at, imported_rows FROM fin_exp_imports WHERE dataset_id = ? ORDER BY id", (cfg.dataset_id,))
    ok_rows = [p for p in valid if p.row not in dups]
    return {
        "dataset": {"id": ds["id"], "name": ds["name"], "row_count": ds["row_count"]},
        "total_rows": len(parsed),
        "valid_rows": len(valid),
        "rejected_rows": len(rejected),
        "duplicate_rows": len(dups),
        "valid_cents": sum(p.values["amount_cents"] for p in ok_rows),
        "duplicate_cents": sum(p.values["amount_cents"] for p in valid if p.row in dups),
        "to_create": {k: sorted(v) for k, v in to_create.items() if v},
        "already_imported": [{"import_id": r["id"], "created_at": r["created_at"], "rows": r["imported_rows"]} for r in previous],
        "valid": [_preview_row(p) for p in ok_rows[:PREVIEW_LIMIT]],
        "rejected": [{"row": p.row + 1, "reason": p.reason, "raw": p.raw} for p in rejected[:PREVIEW_LIMIT]],
        "duplicates": [{**_preview_row(p), "reason": dups[p.row]} for p in valid if p.row in dups][:PREVIEW_LIMIT],
        "truncated": len(rejected) > PREVIEW_LIMIT or len(ok_rows) > PREVIEW_LIMIT or len(dups) > PREVIEW_LIMIT,
    }


def _preview_row(p: _Parsed) -> dict[str, Any]:
    v = p.values
    return {
        "row": p.row + 1,
        "expense_date": v["expense_date"],
        "description": v["description"],
        "amount_cents": v["amount_cents"],
        "supplier": v["supplier"],
        "category": p.raw.get("category", ""),
        "department": p.raw.get("department", ""),
        "owner": p.raw.get("owner", ""),
    }


def commit_import(db: Database, cfg: ExpenseImportConfig, include_duplicates: bool, progress: Progress) -> dict[str, Any]:
    ds, parsed, to_create = _parse_import(db, cfg, progress)
    dups = _import_duplicates(db, parsed)
    chosen = [p for p in parsed if p.reason is None and (include_duplicates or p.row not in dups)]
    rejected = sum(1 for p in parsed if p.reason is not None)
    skipped = sum(1 for p in parsed if p.reason is None and p.row in dups and not include_duplicates)
    op = log_operation_start(db, "expense_import", f"Importação de despesas — {ds['name']}")
    now = utcnow()
    try:
        with db.transaction() as conn:
            created: dict[str, dict[str, int]] = {k: {} for k in _REG_FIELDS}
            for kind, names in to_create.items():
                for name in sorted(names):
                    cur = conn.execute(
                        f"INSERT INTO {REGISTRY_TABLES[kind]}(name, code, active, created_at) VALUES (?, '', 1, ?)",  # noqa: S608
                        (name, now),
                    )
                    created[kind][normalize_text(name)] = int(cur.lastrowid or 0)
            cur = conn.execute(
                "INSERT INTO fin_exp_imports(dataset_id, dataset_name, config_json, total_rows, imported_rows, rejected_rows, skipped_duplicates, created_at) VALUES (?,?,?,?,?,?,?,?)",
                (cfg.dataset_id, ds["name"], cfg.model_dump_json(), len(parsed), len(chosen), rejected, skipped, now),
            )
            import_id = int(cur.lastrowid or 0)
            total = len(chosen)
            for n, p in enumerate(chosen):
                if n % 500 == 0:
                    progress.update("Gravando despesas", n, total)
                v = dict(p.values)
                for kind, name in p.to_create.items():
                    v[REGISTRY_FK[kind]] = created[kind][normalize_text(name)]
                conn.execute(
                    """INSERT INTO fin_expenses(expense_date, description, amount_cents, category_id, cost_center_id, department_id,
                           owner_id, supplier, payment_method, status, notes, source, import_id, source_row, created_at, updated_at)
                       VALUES (?,?,?,?,?,?,?,?,?,'pending',?,'import',?,?,?,?)""",
                    (
                        v["expense_date"],
                        v["description"],
                        v["amount_cents"],
                        v.get("category_id"),
                        v.get("cost_center_id"),
                        v.get("department_id"),
                        v.get("owner_id"),
                        v["supplier"],
                        v["payment_method"],
                        v["notes"],
                        import_id,
                        p.row + 1,
                        now,
                        now,
                    ),
                )
            progress.update("Gravando despesas", total, total, force=True)
    except BaseException as exc:
        status = "cancelled" if exc.__class__.__name__ == "CancelledError" else "failed"
        log_operation_end(db, op, status, detail={"error": getattr(exc, "code", "internal_error")})
        raise
    log_operation_end(
        db, op, "completed", ref_id=import_id, detail={"imported": len(chosen), "rejected": rejected, "skipped_duplicates": skipped}
    )
    return {
        "import_id": import_id,
        "imported_rows": len(chosen),
        "rejected_rows": rejected,
        "skipped_duplicates": skipped,
        "created_registries": {k: sorted(v) for k, v in to_create.items() if v},
    }


# =============================================================================== orçamento e limites


def _spent(
    db: Database,
    start: str,
    end_excl: str,
    *,
    category_id: int | None = None,
    department_id: int | None = None,
    owner_id: int | None = None,
) -> int:
    where = [COUNTED, "e.expense_date >= ?", "e.expense_date < ?"]
    params: list[Any] = [start, end_excl]
    for col, value in (("category_id", category_id), ("department_id", department_id), ("owner_id", owner_id)):
        if value is not None:
            where.append(f"e.{col} = ?")
            params.append(value)
    row = db.query_one(f"SELECT COALESCE(SUM(e.amount_cents), 0) AS s FROM fin_expenses e WHERE {' AND '.join(where)}", tuple(params))  # noqa: S608
    return int(row["s"]) if row else 0


def list_budgets(db: Database, month: str) -> list[dict[str, Any]]:
    validate_month(month)
    start, end = month_bounds(month)
    out = []
    for r in db.query(
        """SELECT b.*, c.name AS category_name, d.name AS department_name FROM fin_exp_budgets b
           LEFT JOIN fin_exp_categories c ON c.id = b.category_id LEFT JOIN fin_exp_departments d ON d.id = b.department_id
           WHERE b.month = ? ORDER BY c.name COLLATE NOCASE, d.name COLLATE NOCASE""",
        (month,),
    ):
        spent = _spent(db, start, end, category_id=r["category_id"], department_id=r["department_id"])
        out.append(
            {
                "id": r["id"],
                "month": r["month"],
                "category_id": r["category_id"],
                "category_name": r["category_name"],
                "department_id": r["department_id"],
                "department_name": r["department_name"],
                "amount_cents": r["amount_cents"],
                "spent_cents": spent,
                "remaining_cents": r["amount_cents"] - spent,
                "used_bps": ratio_bps(spent, r["amount_cents"]),
                "over": spent > r["amount_cents"],
            }
        )
    return out


def save_budget(
    db: Database, budget_id: int | None, month: str, category_id: int | None, department_id: int | None, amount_cents: int
) -> dict[str, Any]:
    validate_month(month)
    if category_id is None and department_id is None:
        raise ValidationError("Escolha uma categoria e/ou um departamento.", code="budget_scope_required")
    if amount_cents <= 0 or amount_cents > MAX_CENTS:
        raise ValidationError("O orçamento deve ser maior que zero.", code="invalid_amount")
    _check_fks(db, {"category_id": category_id, "department_id": department_id})
    try:
        with db.transaction() as conn:
            if budget_id is None:
                cur = conn.execute(
                    "INSERT INTO fin_exp_budgets(month, category_id, department_id, amount_cents, created_at) VALUES (?,?,?,?,?)",
                    (month, category_id, department_id, amount_cents, utcnow()),
                )
                budget_id = int(cur.lastrowid or 0)
            else:
                cur = conn.execute(
                    "UPDATE fin_exp_budgets SET month=?, category_id=?, department_id=?, amount_cents=? WHERE id=?",
                    (month, category_id, department_id, amount_cents, budget_id),
                )
                if cur.rowcount == 0:
                    raise NotFoundError("Orçamento não encontrado.", code="budget_not_found")
    except sqlite3.IntegrityError as exc:
        raise ConflictError("Já existe orçamento para este mês e escopo.", code="budget_exists") from exc
    return next(b for b in list_budgets(db, month) if b["id"] == budget_id)


def delete_budget(db: Database, budget_id: int) -> dict[str, Any]:
    with db.transaction() as conn:
        cur = conn.execute("DELETE FROM fin_exp_budgets WHERE id = ?", (budget_id,))
    if cur.rowcount == 0:
        raise NotFoundError("Orçamento não encontrado.", code="budget_not_found")
    return {"deleted": True}


def list_limits(db: Database) -> list[dict[str, Any]]:
    rows = db.query(
        """SELECT l.*, c.name AS category_name, d.name AS department_name, o.name AS owner_name FROM fin_exp_limits l
           LEFT JOIN fin_exp_categories c ON c.id = l.category_id LEFT JOIN fin_exp_departments d ON d.id = l.department_id
           LEFT JOIN fin_exp_owners o ON o.id = l.owner_id ORDER BY l.period, l.id"""
    )
    out = []
    for r in rows:
        scope = "category" if r["category_id"] else "department" if r["department_id"] else "owner"
        out.append(
            {
                "id": r["id"],
                "period": r["period"],
                "scope": scope,
                "ref_id": r["category_id"] or r["department_id"] or r["owner_id"],
                "ref_name": r["category_name"] or r["department_name"] or r["owner_name"],
                "amount_cents": r["amount_cents"],
            }
        )
    return out


def save_limit(db: Database, limit_id: int | None, period: str, scope: str, ref_id: int, amount_cents: int) -> dict[str, Any]:
    if period not in ("monthly", "per_expense"):
        raise ValidationError("Período inválido.", code="invalid_period")
    if scope not in ("category", "department", "owner"):
        raise ValidationError("Escopo inválido.", code="invalid_scope")
    if amount_cents <= 0 or amount_cents > MAX_CENTS:
        raise ValidationError("O limite deve ser maior que zero.", code="invalid_amount")
    fks: dict[str, int | None] = {"category_id": None, "department_id": None, "owner_id": None}
    fks[REGISTRY_FK[scope]] = ref_id
    _check_fks(db, fks)
    try:
        with db.transaction() as conn:
            if limit_id is None:
                cur = conn.execute(
                    "INSERT INTO fin_exp_limits(period, category_id, department_id, owner_id, amount_cents, created_at) VALUES (?,?,?,?,?,?)",
                    (period, fks["category_id"], fks["department_id"], fks["owner_id"], amount_cents, utcnow()),
                )
                limit_id = int(cur.lastrowid or 0)
            else:
                cur = conn.execute(
                    "UPDATE fin_exp_limits SET period=?, category_id=?, department_id=?, owner_id=?, amount_cents=? WHERE id=?",
                    (period, fks["category_id"], fks["department_id"], fks["owner_id"], amount_cents, limit_id),
                )
                if cur.rowcount == 0:
                    raise NotFoundError("Limite não encontrado.", code="limit_not_found")
    except sqlite3.IntegrityError as exc:
        raise ConflictError("Já existe limite para este escopo e período.", code="limit_exists") from exc
    return next(x for x in list_limits(db) if x["id"] == limit_id)


def delete_limit(db: Database, limit_id: int) -> dict[str, Any]:
    with db.transaction() as conn:
        cur = conn.execute("DELETE FROM fin_exp_limits WHERE id = ?", (limit_id,))
    if cur.rowcount == 0:
        raise NotFoundError("Limite não encontrado.", code="limit_not_found")
    return {"deleted": True}


def limit_violations(db: Database, month: str) -> list[dict[str, Any]]:
    start, end = month_bounds(month)
    out: list[dict[str, Any]] = []
    for lim in list_limits(db):
        kwargs: dict[str, int | None] = {REGISTRY_FK[lim["scope"]]: lim["ref_id"]}
        if lim["period"] == "monthly":
            spent = _spent(db, start, end, **kwargs)
            if spent > lim["amount_cents"]:
                out.append({**lim, "spent_cents": spent, "excess_cents": spent - lim["amount_cents"], "expense_ids": []})
        else:
            col = REGISTRY_FK[lim["scope"]]
            rows = db.query(
                f"SELECT e.id, e.amount_cents FROM fin_expenses e WHERE {COUNTED} AND e.expense_date >= ? AND e.expense_date < ? "  # noqa: S608
                f"AND e.{col} = ? AND e.amount_cents > ? ORDER BY e.amount_cents DESC",
                (start, end, lim["ref_id"], lim["amount_cents"]),
            )
            if rows:
                out.append(
                    {
                        **lim,
                        "spent_cents": sum(r["amount_cents"] for r in rows),
                        "excess_cents": sum(r["amount_cents"] - lim["amount_cents"] for r in rows),
                        "expense_ids": [r["id"] for r in rows],
                    }
                )
    return out


# =============================================================================== alertas e comparação


def alerts(db: Database, month: str) -> dict[str, Any]:
    validate_month(month)
    start, end_excl = month_bounds(month)
    end_iso = date.fromordinal(date.fromisoformat(end_excl).toordinal() - 1).isoformat()
    missing = _expense_rows(
        db,
        f"{COUNTED} AND e.expense_date >= ? AND e.expense_date < ? AND NOT EXISTS (SELECT 1 FROM fin_exp_receipts r WHERE r.expense_id = e.id)",  # noqa: S608
        [start, end_excl],
        "e.amount_cents DESC, e.id",
    )
    dups = find_duplicates(db, start, end_iso)
    budgets = list_budgets(db, month)
    violations = limit_violations(db, month)
    return {
        "month": month,
        "missing_receipts": {"count": len(missing), "total_cents": sum(r["amount_cents"] for r in missing), "rows": missing[:200]},
        "duplicates": dups,
        "budgets_over": [b for b in budgets if b["over"]],
        "budgets": budgets,
        "limit_violations": violations,
    }


def _group_sql(by: str) -> tuple[str, str]:
    if by == "category":
        return "e.category_id", "(SELECT name FROM fin_exp_categories WHERE id = e.category_id)"
    if by == "department":
        return "e.department_id", "(SELECT name FROM fin_exp_departments WHERE id = e.department_id)"
    if by == "owner":
        return "e.owner_id", "(SELECT name FROM fin_exp_owners WHERE id = e.owner_id)"
    if by == "cost_center":
        return "e.cost_center_id", "(SELECT name FROM fin_exp_cost_centers WHERE id = e.cost_center_id)"
    raise ValidationError("Agrupamento inválido.", code="invalid_group")


NO_GROUP_LABEL = {
    "category": "Sem categoria",
    "department": "Sem departamento",
    "owner": "Sem responsável",
    "cost_center": "Sem centro de custo",
}


def _totals_by(db: Database, by: str, start: str, end_excl: str, statuses: Sequence[str] | None = None) -> dict[int | None, dict[str, Any]]:
    col, name = _group_sql(by)
    where = ["e.expense_date >= ?", "e.expense_date < ?"]
    params: list[Any] = [start, end_excl]
    if statuses:
        where.append("e.status IN (SELECT value FROM json_each(?))")
        params.append(json.dumps(list(statuses)))
    else:
        where.append(COUNTED)
    rows = db.query(
        f"SELECT {col} AS gid, {name} AS gname, COUNT(*) AS n, SUM(e.amount_cents) AS total, "  # noqa: S608 - expressões internas
        "SUM(CASE WHEN e.amount_cents > 0 THEN e.amount_cents ELSE 0 END) AS pos, "
        "SUM(CASE WHEN e.amount_cents < 0 THEN e.amount_cents ELSE 0 END) AS neg, "
        "SUM(CASE WHEN NOT EXISTS (SELECT 1 FROM fin_exp_receipts r WHERE r.expense_id = e.id) THEN 1 ELSE 0 END) AS no_receipt "
        f"FROM fin_expenses e WHERE {' AND '.join(where)} GROUP BY {col}",
        tuple(params),
    )
    return {
        r["gid"]: {
            "name": r["gname"] or NO_GROUP_LABEL[by],
            "count": r["n"],
            "total_cents": r["total"],
            "positive_cents": r["pos"],
            "negative_cents": r["neg"],
            "without_receipt": r["no_receipt"],
        }
        for r in rows
    }


def monthly_comparison(db: Database, month: str, by: str) -> dict[str, Any]:
    """Mês × mês anterior. Sem despesas no mês anterior (ou grupo zerado) ⇒ ``sem base`` (sem variação inventada)."""
    validate_month(month)
    prev = previous_month(month)
    cur_totals = _totals_by(db, by, *month_bounds(month))
    prev_totals = _totals_by(db, by, *month_bounds(prev))
    has_prev = bool(prev_totals)
    keys = sorted(set(cur_totals) | set(prev_totals), key=lambda k: (cur_totals.get(k) or prev_totals[k])["name"].casefold())
    rows = []
    for k in keys:
        c = cur_totals.get(k, {}).get("total_cents", 0)
        p_entry = prev_totals.get(k)
        p = p_entry["total_cents"] if p_entry else 0
        bps = change_bps(c, p) if has_prev else None
        rows.append(
            {
                "group_id": k,
                "name": (cur_totals.get(k) or prev_totals[k])["name"],
                "current_cents": c,
                "previous_cents": p if has_prev else None,
                "delta_cents": c - p if has_prev else None,
                "change_bps": bps,
                "base": "ok" if bps is not None else "none",
                "current_count": cur_totals.get(k, {}).get("count", 0),
                "previous_count": p_entry["count"] if p_entry else 0,
            }
        )
    cur_sum = sum(v["total_cents"] for v in cur_totals.values())
    prev_sum = sum(v["total_cents"] for v in prev_totals.values())
    return {
        "month": month,
        "previous_month": prev,
        "by": by,
        "has_previous": has_prev,
        "rows": rows,
        "totals": {
            "current_cents": cur_sum,
            "previous_cents": prev_sum if has_prev else None,
            "delta_cents": cur_sum - prev_sum if has_prev else None,
            "change_bps": change_bps(cur_sum, prev_sum) if has_prev else None,
        },
        "methodology": "Soma das despesas não rejeitadas por data da despesa. Variação = (atual − anterior) ÷ |anterior|; sem base quando o mês anterior não tem despesas ou o grupo era zero.",
    }


def overview(db: Database, month: str) -> dict[str, Any]:
    """Indicadores da aba Lançamentos (mês selecionado)."""
    validate_month(month)
    start, end_excl = month_bounds(month)
    row = db.query_one(
        f"SELECT COUNT(*) AS n, COALESCE(SUM(e.amount_cents),0) AS total, "  # noqa: S608
        "COALESCE(SUM(CASE WHEN e.amount_cents > 0 THEN e.amount_cents ELSE 0 END),0) AS pos, "
        "COALESCE(SUM(CASE WHEN e.amount_cents < 0 THEN e.amount_cents ELSE 0 END),0) AS neg, "
        "COALESCE(SUM(CASE WHEN e.status IN ('pending','submitted') THEN 1 ELSE 0 END),0) AS open_n, "
        "COALESCE(SUM(CASE WHEN NOT EXISTS (SELECT 1 FROM fin_exp_receipts r WHERE r.expense_id = e.id) THEN 1 ELSE 0 END),0) AS no_receipt "
        f"FROM fin_expenses e WHERE {COUNTED} AND e.expense_date >= ? AND e.expense_date < ?",
        (start, end_excl),
    )
    assert row is not None
    prev = monthly_comparison(db, month, "category")["totals"]
    a = alerts(db, month)
    return {
        "month": month,
        "count": row["n"],
        "net_cents": row["total"],
        "positive_cents": row["pos"],
        "negative_cents": row["neg"],
        "open_count": row["open_n"],
        "without_receipt": row["no_receipt"],
        "previous_cents": prev["previous_cents"],
        "change_bps": prev["change_bps"],
        "duplicate_groups": a["duplicates"]["group_count"],
        "budgets_over": len(a["budgets_over"]),
        "limit_violations": len(a["limit_violations"]),
    }


# =============================================================================== dados de relatório


def report_data(db: Database, by: str, start: str, end: str, statuses: Sequence[str] | None) -> dict[str, Any]:
    validate_iso_date(start)
    validate_iso_date(end)
    if end < start:
        raise ValidationError("A data final é anterior à inicial.", code="invalid_period")
    if by not in ("category", "department"):
        raise ValidationError("Relatório disponível por categoria ou por departamento.", code="invalid_group")
    end_excl = date.fromordinal(date.fromisoformat(end).toordinal() + 1).isoformat()
    groups = _totals_by(db, by, start, end_excl, statuses)
    # model_validate também rejeita situações desconhecidas vindas de chamadas internas.
    f = ExpenseFilter.model_validate({"start": start, "end": end, "statuses": list(statuses) if statuses else None})
    where, params = _filter_sql(db, f)
    if not statuses:
        where = f"{where} AND {COUNTED}" if where else COUNTED
    rows = _expense_rows(db, where, params, "e.expense_date, e.id")
    dup = duplicate_index(db)
    for r in rows:
        r["duplicate_group"] = dup.get(r["id"])
    total = sum(g["total_cents"] for g in groups.values())
    group_list = sorted(groups.values(), key=lambda g: (-g["total_cents"], g["name"].casefold()))
    for g in group_list:
        g["share_bps"] = ratio_bps(g["total_cents"], total)
    sums = signed_totals(r["amount_cents"] for r in rows)
    return {
        "by": by,
        "start": start,
        "end": end,
        "statuses": list(statuses) if statuses else None,
        "groups": group_list,
        "rows": rows,
        "summary": {
            "count": len(rows),
            "total_cents": total,
            "positive_cents": sums["positive_cents"],
            "negative_cents": sums["negative_cents"],
            "without_receipt": sum(1 for r in rows if r["receipt_count"] == 0),
            "duplicate_expenses": sum(1 for r in rows if r["duplicate_group"]),
            "groups": len(group_list),
        },
    }
