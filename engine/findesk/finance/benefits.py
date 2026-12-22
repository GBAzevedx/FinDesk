"""Benefícios empresariais: categorias, beneficiários, lotes (competências), previsto × realizado.

Regras (docs/modules/BENEFITS.md):

* Identificadores (CPF/matrícula) são TEXTO; zeros à esquerda preservados; CPF mascarado
  (``***.456.789-**``) por padrão em telas e relatórios. Logs nunca contêm CPF.
* Chave de conferência: identificador + categoria, dentro de um lote.
* Toda linha prevista e todo crédito aparecem em exatamente um resultado (testado por propriedades).
* Diferença = creditado − previsto (com sinal). Totais mostram soma das diferenças positivas,
  das negativas e a líquida: uma não esconde a outra.
"""

from __future__ import annotations

import sqlite3
from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from typing import Any

from findesk.core.cancel import Progress
from findesk.core.errors import ConflictError, NotFoundError, ValidationError
from findesk.finance.common import (
    change_bps,
    check_date_order,
    clean_text,
    format_ident,
    get_cell,
    normalize_text,
    parse_amount_cell,
    parse_date_cell,
    parse_ident,
    resolve_columns,
    signed_totals,
    validate_month,
)
from findesk.finance.models import (
    BENEFIT_STATUS_LABELS,
    BENEFIT_STATUS_ORDER,
    MAX_CENTS,
    BenefitImportConfig,
)
from findesk.services.datasets import get_dataset, load_rows
from findesk.services.workspace import log_operation_end, log_operation_start
from findesk.storage.db import Database, utcnow

PREVIEW_LIMIT = 500
NO_DEPARTMENT = "Sem departamento"
UNREGISTERED_DEPARTMENT = "Sem cadastro"


# =============================================================================== categorias


def list_categories(db: Database) -> list[dict[str, Any]]:
    rows = db.query(
        """SELECT c.*, (SELECT COUNT(*) FROM fin_ben_expected e WHERE e.category_id = c.id)
                      + (SELECT COUNT(*) FROM fin_ben_credits k WHERE k.category_id = c.id) AS usage
           FROM fin_ben_categories c ORDER BY c.sort_order, c.name COLLATE NOCASE"""
    )
    return [
        {"id": r["id"], "name": r["name"], "active": bool(r["active"]), "sort_order": r["sort_order"], "usage": r["usage"]} for r in rows
    ]


def save_category(db: Database, cat_id: int | None, name: str, active: bool = True, sort_order: int = 0) -> dict[str, Any]:
    name = " ".join(name.split())
    if not name or len(name) > 80:
        raise ValidationError("O nome deve ter de 1 a 80 caracteres.", code="invalid_name")
    try:
        with db.transaction() as conn:
            if cat_id is None:
                cur = conn.execute(
                    "INSERT INTO fin_ben_categories(name, active, sort_order, created_at) VALUES (?,?,?,?)",
                    (name, int(active), sort_order, utcnow()),
                )
                cat_id = int(cur.lastrowid or 0)
            else:
                cur = conn.execute(
                    "UPDATE fin_ben_categories SET name=?, active=?, sort_order=? WHERE id=?", (name, int(active), sort_order, cat_id)
                )
                if cur.rowcount == 0:
                    raise NotFoundError("Categoria não encontrada.", code="category_not_found")
    except sqlite3.IntegrityError as exc:
        raise ConflictError(f"Já existe a categoria “{name}”.", code="category_exists") from exc
    return next(c for c in list_categories(db) if c["id"] == cat_id)


def delete_category(db: Database, cat_id: int) -> dict[str, Any]:
    cat = next((c for c in list_categories(db) if c["id"] == cat_id), None)
    if cat is None:
        raise NotFoundError("Categoria não encontrada.", code="category_not_found")
    if cat["usage"]:
        raise ConflictError(f"Categoria em uso em {cat['usage']} lançamento(s). Inative-a em vez de excluir.", code="category_in_use")
    try:
        with db.transaction() as conn:
            conn.execute("DELETE FROM fin_ben_categories WHERE id = ?", (cat_id,))
    except sqlite3.IntegrityError as exc:
        raise ConflictError("Categoria em uso.", code="category_in_use") from exc
    return {"deleted": True}


def _category_index(db: Database) -> dict[str, int]:
    return {normalize_text(r["name"]): int(r["id"]) for r in db.query("SELECT id, name FROM fin_ben_categories")}


def _category_names(db: Database) -> dict[int, str]:
    return {int(r["id"]): r["name"] for r in db.query("SELECT id, name FROM fin_ben_categories")}


# =============================================================================== beneficiários


def _benef(r: sqlite3.Row, reveal: bool) -> dict[str, Any]:
    return {
        "id": r["id"],
        "ident": format_ident(r["ident"], r["ident_kind"], reveal=reveal),
        "ident_kind": r["ident_kind"],
        "name": r["name"],
        "department": r["department"],
        "active": bool(r["active"]),
        "created_at": r["created_at"],
        "updated_at": r["updated_at"],
    }


def _ident_digits(search: str) -> str:
    """Busca por identificador só quando o termo é numérico (com pontuação de CPF opcional)."""
    text = search.strip()
    if not text or any(ch.isalpha() for ch in text):
        return ""
    return "".join(ch for ch in text if ch.isdigit())


def _like(term: str) -> str:
    return "%" + term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


def list_beneficiaries(
    db: Database, *, search: str | None = None, department: str | None = None, offset: int = 0, limit: int = 200, reveal: bool = False
) -> dict[str, Any]:
    where: list[str] = []
    params: list[Any] = []
    if search and search.strip():
        digits = _ident_digits(search)
        where.append("(name LIKE ? ESCAPE '\\' OR ident LIKE ? ESCAPE '\\'" + (" OR ident LIKE ? ESCAPE '\\')" if digits else ")"))
        params += [_like(search.strip()), _like(search.strip())] + ([_like(digits)] if digits else [])
    if department is not None:
        where.append("department = ?")
        params.append(department)
    clause = (" WHERE " + " AND ".join(where)) if where else ""
    total = db.query_one(f"SELECT COUNT(*) AS n FROM fin_ben_beneficiaries{clause}", tuple(params))  # noqa: S608 - cláusula interna
    rows = db.query(
        f"SELECT * FROM fin_ben_beneficiaries{clause} ORDER BY name COLLATE NOCASE, id LIMIT ? OFFSET ?",  # noqa: S608
        (*params, limit, offset),
    )
    depts = db.query("SELECT department, COUNT(*) AS n FROM fin_ben_beneficiaries GROUP BY department ORDER BY department COLLATE NOCASE")
    return {
        "rows": [_benef(r, reveal) for r in rows],
        "total": total["n"] if total else 0,
        "departments": [{"name": d["department"] or NO_DEPARTMENT, "value": d["department"], "count": d["n"]} for d in depts],
    }


def save_beneficiary(db: Database, benef_id: int, name: str, department: str, active: bool) -> dict[str, Any]:
    name, department = " ".join(name.split())[:160], " ".join(department.split())[:80]
    with db.transaction() as conn:
        cur = conn.execute(
            "UPDATE fin_ben_beneficiaries SET name=?, department=?, active=?, updated_at=? WHERE id=?",
            (name, department, int(active), utcnow(), benef_id),
        )
    if cur.rowcount == 0:
        raise NotFoundError("Beneficiário não encontrado.", code="beneficiary_not_found")
    row = db.query_one("SELECT * FROM fin_ben_beneficiaries WHERE id = ?", (benef_id,))
    assert row is not None
    return _benef(row, False)


def delete_beneficiary(db: Database, benef_id: int) -> dict[str, Any]:
    row = db.query_one("SELECT ident FROM fin_ben_beneficiaries WHERE id = ?", (benef_id,))
    if row is None:
        raise NotFoundError("Beneficiário não encontrado.", code="beneficiary_not_found")
    used = db.query_one(
        "SELECT (SELECT COUNT(*) FROM fin_ben_expected WHERE ident = ?) + (SELECT COUNT(*) FROM fin_ben_credits WHERE ident = ?) AS n",
        (row["ident"], row["ident"]),
    )
    if used and used["n"]:
        raise ConflictError(
            f"O beneficiário aparece em {used['n']} lançamento(s) de lotes. Inative-o em vez de excluir.", code="beneficiary_in_use"
        )
    with db.transaction() as conn:
        conn.execute("DELETE FROM fin_ben_beneficiaries WHERE id = ?", (benef_id,))
    return {"deleted": True}


# =============================================================================== lotes


def list_batches(db: Database) -> list[dict[str, Any]]:
    rows = db.query(
        """SELECT b.*,
                  (SELECT COUNT(*) FROM fin_ben_expected e WHERE e.batch_id = b.id) AS expected_rows,
                  (SELECT COALESCE(SUM(amount_cents), 0) FROM fin_ben_expected e WHERE e.batch_id = b.id) AS expected_cents,
                  (SELECT COUNT(*) FROM fin_ben_credits k WHERE k.batch_id = b.id) AS credit_rows,
                  (SELECT COALESCE(SUM(amount_cents), 0) FROM fin_ben_credits k WHERE k.batch_id = b.id) AS credited_cents
           FROM fin_ben_batches b ORDER BY b.competence DESC, b.id DESC"""
    )
    return [
        {
            "id": r["id"],
            "competence": r["competence"],
            "name": r["name"],
            "created_at": r["created_at"],
            "expected_rows": r["expected_rows"],
            "expected_cents": r["expected_cents"],
            "credit_rows": r["credit_rows"],
            "credited_cents": r["credited_cents"],
        }
        for r in rows
    ]


def _batch(db: Database, batch_id: int) -> dict[str, Any]:
    b = next((x for x in list_batches(db) if x["id"] == batch_id), None)
    if b is None:
        raise NotFoundError("Lote não encontrado.", code="batch_not_found")
    return b


def save_batch(db: Database, batch_id: int | None, competence: str, name: str) -> dict[str, Any]:
    validate_month(competence)
    name = " ".join(name.split())
    if not name or len(name) > 120:
        raise ValidationError("O nome do lote deve ter de 1 a 120 caracteres.", code="invalid_name")
    try:
        with db.transaction() as conn:
            if batch_id is None:
                cur = conn.execute("INSERT INTO fin_ben_batches(competence, name, created_at) VALUES (?,?,?)", (competence, name, utcnow()))
                batch_id = int(cur.lastrowid or 0)
            else:
                cur = conn.execute("UPDATE fin_ben_batches SET competence=?, name=? WHERE id=?", (competence, name, batch_id))
                if cur.rowcount == 0:
                    raise NotFoundError("Lote não encontrado.", code="batch_not_found")
    except sqlite3.IntegrityError as exc:
        raise ConflictError("Já existe um lote com esta competência e nome.", code="batch_exists") from exc
    return _batch(db, batch_id)


def delete_batch(db: Database, batch_id: int) -> dict[str, Any]:
    b = _batch(db, batch_id)
    with db.transaction() as conn:
        conn.execute("DELETE FROM fin_ben_batches WHERE id = ?", (batch_id,))  # cascata: previstos, créditos e importações
    return {"deleted": True, "expected_rows": b["expected_rows"], "credit_rows": b["credit_rows"]}


# =============================================================================== importação


@dataclass
class _Line:
    row: int
    ident: str | None
    values: dict[str, Any]
    reason: str | None
    raw: dict[str, str] = field(default_factory=dict)


def _parse(db: Database, cfg: BenefitImportConfig, progress: Progress) -> tuple[dict[str, Any], list[_Line], dict[str, Any]]:
    ds = get_dataset(db, cfg.dataset_id)
    columns, rows, _ = load_rows(db, cfg.dataset_id)
    mapping = cfg.mapping.model_dump()
    if cfg.kind == "beneficiaries":
        required: tuple[str, ...] = ("ident",)
    else:
        if cfg.batch_id is None:
            raise ValidationError("Selecione o lote (competência).", code="batch_required")
        _batch(db, cfg.batch_id)
        required = ("ident", "amount")
        if not mapping.get("category") and cfg.fixed_category_id is None:
            raise ValidationError("Mapeie a coluna de categoria ou escolha uma categoria fixa.", code="category_required")
    if (
        cfg.fixed_category_id is not None
        and db.query_one("SELECT 1 FROM fin_ben_categories WHERE id = ?", (cfg.fixed_category_id,)) is None
    ):
        raise ValidationError("Categoria fixa inexistente.", code="category_not_found")
    idx = resolve_columns(columns, mapping, required=required)
    if cfg.kind == "credits":
        check_date_order(rows, idx.get("date"), cfg.mapping.date or "")
    categories = _category_index(db)
    registered = {r["ident"] for r in db.query("SELECT ident FROM fin_ben_beneficiaries")}
    seen: dict[str, int] = {}
    seen_keys: dict[tuple[str, int], int] = {}
    lines: list[_Line] = []
    stats = {"file_duplicates": 0, "unregistered": 0, "updates": 0, "numeric_idents": 0}
    total = len(rows)
    for i, row in enumerate(rows):
        if i % 500 == 0:
            progress.update("Validando linhas", i, total)
        raw = {f: clean_text(get_cell(row, j), 120) for f, j in idx.items() if f != "ident"}
        reasons: list[str] = []
        ident_cell = get_cell(row, idx["ident"])
        ident, why = parse_ident(ident_cell, cfg.ident_kind)
        if why:
            reasons.append(why)
        elif not isinstance(ident_cell, str):
            stats["numeric_idents"] += 1
        values: dict[str, Any] = {}
        if cfg.kind == "beneficiaries":
            values["name"] = clean_text(get_cell(row, idx.get("name")), 160)
            values["department"] = clean_text(get_cell(row, idx.get("department")), 80)
            if ident and not reasons:
                if ident in seen:
                    reasons.append(f"Identificador repetido no arquivo (primeira ocorrência na linha {seen[ident] + 1}).")
                    stats["file_duplicates"] += 1
                else:
                    seen[ident] = i
                    if ident in registered:
                        stats["updates"] += 1
        else:
            amount, why = parse_amount_cell(get_cell(row, idx["amount"]), cfg.money_style)
            if why:
                reasons.append(why)
            elif amount == 0:
                reasons.append("Valor zero.")
            elif amount is not None and abs(amount) > MAX_CENTS:
                reasons.append("Valor fora do limite suportado.")
            elif amount is not None and amount < 0 and cfg.kind == "expected":
                reasons.append("Valor previsto negativo.")
            values["amount_cents"] = amount
            cat_name = clean_text(get_cell(row, idx.get("category")), 80) if "category" in idx else ""
            if cat_name:
                cat_id = categories.get(normalize_text(cat_name))
                if cat_id is None:
                    reasons.append(f"Categoria “{cat_name}” não cadastrada.")
            elif cfg.fixed_category_id is not None:
                cat_id = cfg.fixed_category_id
            else:
                cat_id = None
                reasons.append("Categoria vazia.")
            values["category_id"] = cat_id
            if cfg.kind == "credits":
                credit_date, why = parse_date_cell(get_cell(row, idx.get("date")), required=False)
                if why:
                    reasons.append(why)
                values["credit_date"] = credit_date
                values["reference"] = clean_text(get_cell(row, idx.get("reference")), 80)
            if ident and not reasons and cat_id is not None:
                key = (ident, cat_id)
                if key in seen_keys:
                    stats["file_duplicates"] += 1
                else:
                    seen_keys[key] = i
                if ident not in registered:
                    stats["unregistered"] += 1
        lines.append(_Line(i, ident, values, "; ".join(reasons) or None, raw))
    progress.update("Validando linhas", total, total, force=True)
    return ds, lines, stats


def _already_imported(db: Database, cfg: BenefitImportConfig) -> list[dict[str, Any]]:
    rows = db.query(
        "SELECT id, created_at, imported_rows FROM fin_ben_imports WHERE kind = ? AND dataset_id = ? AND IFNULL(batch_id, 0) = IFNULL(?, 0) ORDER BY id",
        (cfg.kind, cfg.dataset_id, cfg.batch_id),
    )
    return [{"import_id": r["id"], "created_at": r["created_at"], "rows": r["imported_rows"]} for r in rows]


def _line_view(line: _Line, kind: str, cat_names: dict[int, str]) -> dict[str, Any]:
    out: dict[str, Any] = {
        "row": line.row + 1,
        "ident": format_ident(
            line.ident or "", "cpf" if (line.ident or "").isdigit() and len(line.ident or "") == 11 else "matricula", reveal=False
        ),
    }
    if kind == "beneficiaries":
        out.update(name=line.values.get("name", ""), department=line.values.get("department", ""))
    else:
        out.update(amount_cents=line.values.get("amount_cents"), category=cat_names.get(line.values.get("category_id") or 0, ""))
    return out


def preview_import(db: Database, cfg: BenefitImportConfig, progress: Progress) -> dict[str, Any]:
    ds, lines, stats = _parse(db, cfg, progress)
    cat_names = _category_names(db)
    valid = [ln for ln in lines if ln.reason is None]
    rejected = [ln for ln in lines if ln.reason is not None]
    return {
        "kind": cfg.kind,
        "dataset": {"id": ds["id"], "name": ds["name"], "row_count": ds["row_count"]},
        "total_rows": len(lines),
        "valid_rows": len(valid),
        "rejected_rows": len(rejected),
        "valid_cents": sum(ln.values.get("amount_cents") or 0 for ln in valid),
        "file_duplicates": stats["file_duplicates"],
        "unregistered": stats["unregistered"],
        "updates": stats["updates"],
        "numeric_idents": stats["numeric_idents"],
        "already_imported": _already_imported(db, cfg),
        "valid": [_line_view(ln, cfg.kind, cat_names) for ln in valid[:PREVIEW_LIMIT]],
        "rejected": [{"row": ln.row + 1, "reason": ln.reason, "raw": ln.raw} for ln in rejected[:PREVIEW_LIMIT]],
        "truncated": len(valid) > PREVIEW_LIMIT or len(rejected) > PREVIEW_LIMIT,
    }


_KIND_TITLE = {"beneficiaries": "beneficiários", "expected": "valores previstos", "credits": "créditos realizados"}


def commit_import(db: Database, cfg: BenefitImportConfig, allow_reimport: bool, progress: Progress) -> dict[str, Any]:
    if _already_imported(db, cfg) and not allow_reimport:
        raise ConflictError(
            "Este conjunto já foi importado para este destino. Confirme a reimportação para continuar.", code="already_imported"
        )
    ds, lines, stats = _parse(db, cfg, progress)
    valid = [ln for ln in lines if ln.reason is None]
    rejected = len(lines) - len(valid)
    op = log_operation_start(db, "benefit_import", f"Importação de {_KIND_TITLE[cfg.kind]} — {ds['name']}")
    now = utcnow()
    try:
        with db.transaction() as conn:
            cur = conn.execute(
                "INSERT INTO fin_ben_imports(kind, batch_id, dataset_id, dataset_name, config_json, total_rows, imported_rows, rejected_rows, created_at) VALUES (?,?,?,?,?,?,?,?,?)",
                (cfg.kind, cfg.batch_id, cfg.dataset_id, ds["name"], cfg.model_dump_json(), len(lines), len(valid), rejected, now),
            )
            import_id = int(cur.lastrowid or 0)
            total = len(valid)
            for n, ln in enumerate(valid):
                if n % 500 == 0:
                    progress.update("Gravando", n, total)
                v = ln.values
                if cfg.kind == "beneficiaries":
                    # Atualiza apenas os campos mapeados; o identificador nunca muda.
                    conn.execute(
                        """INSERT INTO fin_ben_beneficiaries(ident, ident_kind, name, department, active, import_id, created_at, updated_at)
                           VALUES (?,?,?,?,1,?,?,?)
                           ON CONFLICT(ident) DO UPDATE SET
                             name = CASE WHEN ? THEN excluded.name ELSE name END,
                             department = CASE WHEN ? THEN excluded.department ELSE department END,
                             import_id = excluded.import_id, updated_at = excluded.updated_at""",
                        (
                            ln.ident,
                            cfg.ident_kind,
                            v["name"],
                            v["department"],
                            import_id,
                            now,
                            now,
                            int(bool(cfg.mapping.name)),
                            int(bool(cfg.mapping.department)),
                        ),
                    )
                elif cfg.kind == "expected":
                    conn.execute(
                        "INSERT INTO fin_ben_expected(batch_id, import_id, ident, category_id, amount_cents, source_row) VALUES (?,?,?,?,?,?)",
                        (cfg.batch_id, import_id, ln.ident, v["category_id"], v["amount_cents"], ln.row + 1),
                    )
                else:
                    conn.execute(
                        "INSERT INTO fin_ben_credits(batch_id, import_id, ident, category_id, amount_cents, credit_date, reference, source_row) VALUES (?,?,?,?,?,?,?,?)",
                        (
                            cfg.batch_id,
                            import_id,
                            ln.ident,
                            v["category_id"],
                            v["amount_cents"],
                            v["credit_date"],
                            v["reference"],
                            ln.row + 1,
                        ),
                    )
            progress.update("Gravando", total, total, force=True)
    except BaseException as exc:
        status = "cancelled" if exc.__class__.__name__ == "CancelledError" else "failed"
        log_operation_end(db, op, status, detail={"error": getattr(exc, "code", "internal_error")})
        raise
    # Sem identificadores nem valores no histórico: só contagens.
    log_operation_end(db, op, "completed", ref_id=import_id, detail={"kind": cfg.kind, "imported": len(valid), "rejected": rejected})
    return {"import_id": import_id, "kind": cfg.kind, "imported_rows": len(valid), "rejected_rows": rejected, **stats}


# =============================================================================== conferência (pura)


@dataclass(frozen=True)
class Line:
    id: int
    ident: str
    category_id: int
    amount_cents: int


@dataclass
class Result:
    ident: str
    category_id: int
    status: str
    expected_cents: int
    credited_cents: int
    expected_ids: list[int]
    credit_ids: list[int]
    registered: bool

    @property
    def difference_cents(self) -> int:
        return self.credited_cents - self.expected_cents


def classify(expected: Iterable[Line], credits: Iterable[Line], registered: set[str]) -> list[Result]:
    """Previsto × realizado por (identificador, categoria). Função pura e determinística.

    Precedência das situações (a primeira que se aplica):
      1. crédito para identificador sem cadastro → ``unregistered_credit``
      2. mais de uma previsão para a chave       → ``duplicate_expected``
      3. mais de um crédito para a chave         → ``duplicate_payment``
      4. previsto sem crédito                    → ``missing_credit``
      5. crédito sem previsão                    → ``unexpected_credit``
      6. valores iguais → ``ok``; diferentes → ``divergent``
    """
    e_map: dict[tuple[str, int], list[Line]] = defaultdict(list)
    c_map: dict[tuple[str, int], list[Line]] = defaultdict(list)
    for ln in expected:
        e_map[(ln.ident, ln.category_id)].append(ln)
    for ln in credits:
        c_map[(ln.ident, ln.category_id)].append(ln)
    out: list[Result] = []
    for key in sorted(set(e_map) | set(c_map)):
        e, c = e_map.get(key, []), c_map.get(key, [])
        is_registered = key[0] in registered
        if c and not is_registered:
            status = "unregistered_credit"
        elif len(e) > 1:
            status = "duplicate_expected"
        elif len(c) > 1:
            status = "duplicate_payment"
        elif e and not c:
            status = "missing_credit"
        elif c and not e:
            status = "unexpected_credit"
        else:
            status = "ok" if e[0].amount_cents == c[0].amount_cents else "divergent"
        out.append(
            Result(
                ident=key[0],
                category_id=key[1],
                status=status,
                expected_cents=sum(x.amount_cents for x in e),
                credited_cents=sum(x.amount_cents for x in c),
                expected_ids=[x.id for x in e],
                credit_ids=[x.id for x in c],
                registered=is_registered,
            )
        )
    return out


def _empty_bucket() -> dict[str, Any]:
    return {"keys": 0, "inconsistent": 0, "expected_cents": 0, "credited_cents": 0, "diffs": []}


def summarize(results: Sequence[Result], dept_of: dict[str, str], cat_names: dict[int, str]) -> dict[str, Any]:
    by_status: dict[str, dict[str, Any]] = {
        s: {"count": 0, "expected_cents": 0, "credited_cents": 0, "difference_cents": 0} for s in BENEFIT_STATUS_ORDER
    }
    by_dept: dict[str, dict[str, Any]] = defaultdict(_empty_bucket)
    by_cat: dict[int, dict[str, Any]] = defaultdict(_empty_bucket)
    for r in results:
        s = by_status[r.status]
        s["count"] += 1
        s["expected_cents"] += r.expected_cents
        s["credited_cents"] += r.credited_cents
        s["difference_cents"] += r.difference_cents
        dept = dept_of.get(r.ident, UNREGISTERED_DEPARTMENT) if r.registered else UNREGISTERED_DEPARTMENT
        for bucket in (by_dept[dept or NO_DEPARTMENT], by_cat[r.category_id]):
            bucket["keys"] += 1
            bucket["inconsistent"] += int(r.status != "ok")
            bucket["expected_cents"] += r.expected_cents
            bucket["credited_cents"] += r.credited_cents
            bucket["diffs"].append(r.difference_cents)

    def finish(name: str, b: dict[str, Any]) -> dict[str, Any]:
        t = signed_totals(b.pop("diffs"))
        return {"name": name, **b, **{f"difference_{k}": v for k, v in t.items()}}

    totals = signed_totals(r.difference_cents for r in results)
    return {
        "keys": len(results),
        "inconsistent": sum(1 for r in results if r.status != "ok"),
        "expected_cents": sum(r.expected_cents for r in results),
        "credited_cents": sum(r.credited_cents for r in results),
        "expected_lines": sum(len(r.expected_ids) for r in results),
        "credit_lines": sum(len(r.credit_ids) for r in results),
        "difference_positive_cents": totals["positive_cents"],
        "difference_negative_cents": totals["negative_cents"],
        "difference_net_cents": totals["net_cents"],
        "difference_abs_cents": totals["abs_cents"],
        "by_status": {k: {**v, "label": BENEFIT_STATUS_LABELS[k]} for k, v in by_status.items()},
        "by_department": sorted((finish(k, v) for k, v in by_dept.items()), key=lambda x: x["name"].casefold()),
        "by_category": sorted(
            (finish(cat_names.get(k, f"Categoria {k}"), v) for k, v in by_cat.items()), key=lambda x: x["name"].casefold()
        ),
    }


# =============================================================================== conferência (banco)


def _lines(db: Database, table: str, batch_id: int) -> list[Line]:
    assert table in ("fin_ben_expected", "fin_ben_credits")
    return [
        Line(r["id"], r["ident"], r["category_id"], r["amount_cents"])
        for r in db.query(f"SELECT id, ident, category_id, amount_cents FROM {table} WHERE batch_id = ? ORDER BY id", (batch_id,))  # noqa: S608
    ]


def _registry(db: Database) -> tuple[dict[str, dict[str, Any]], set[str]]:
    regs = {
        r["ident"]: {"name": r["name"], "department": r["department"], "kind": r["ident_kind"], "active": bool(r["active"])}
        for r in db.query("SELECT * FROM fin_ben_beneficiaries")
    }
    return regs, set(regs)


def compute(db: Database, batch_id: int) -> tuple[dict[str, Any], list[Result], dict[str, dict[str, Any]], dict[int, str]]:
    batch = _batch(db, batch_id)
    regs, registered = _registry(db)
    expected = _lines(db, "fin_ben_expected", batch_id)
    credits = _lines(db, "fin_ben_credits", batch_id)
    results = classify(expected, credits, registered)
    cat_names = _category_names(db)
    summary = summarize(results, {k: v["department"] for k, v in regs.items()}, cat_names)
    with_expected = {ln.ident for ln in expected}
    summary["registered_without_expected"] = sum(1 for k, v in regs.items() if v["active"] and k not in with_expected)
    summary["batch"] = batch
    return summary, results, regs, cat_names


def result_view(n: int, r: Result, regs: dict[str, dict[str, Any]], cat_names: dict[int, str], reveal: bool) -> dict[str, Any]:
    reg = regs.get(r.ident)
    kind = reg["kind"] if reg else ("cpf" if len(r.ident) == 11 and r.ident.isdigit() else "matricula")
    return {
        # Chave posicional (resultados em ordem determinística): nunca expõe o CPF completo.
        "key": f"r{n}",
        "ident": format_ident(r.ident, kind, reveal=reveal),
        "name": reg["name"] if reg else "",
        "department": (reg["department"] or NO_DEPARTMENT) if reg else UNREGISTERED_DEPARTMENT,
        "registered": r.registered,
        "category_id": r.category_id,
        "category": cat_names.get(r.category_id, ""),
        "status": r.status,
        "status_label": BENEFIT_STATUS_LABELS[r.status],
        "expected_cents": r.expected_cents,
        "credited_cents": r.credited_cents,
        "difference_cents": r.difference_cents,
        "abs_difference_cents": abs(r.difference_cents),
        "expected_lines": len(r.expected_ids),
        "credit_lines": len(r.credit_ids),
    }


_RESULT_SORTS = {
    "ident",
    "name",
    "department",
    "category",
    "status",
    "expected_cents",
    "credited_cents",
    "difference_cents",
    "abs_difference_cents",
}


def compare(
    db: Database,
    batch_id: int,
    *,
    statuses: Sequence[str] | None = None,
    search: str | None = None,
    department: str | None = None,
    sort: str = "abs_difference_cents",
    descending: bool = True,
    offset: int = 0,
    limit: int = 200,
    reveal: bool = False,
) -> dict[str, Any]:
    if sort not in _RESULT_SORTS:
        raise ValidationError("Ordenação inválida.", code="invalid_sort")
    summary, results, regs, cat_names = compute(db, batch_id)
    views = [result_view(n, r, regs, cat_names, reveal) for n, r in enumerate(results)]
    raw_idents = [r.ident for r in results]
    if statuses:
        keep = set(statuses)
        pairs = [(v, i) for v, i in zip(views, raw_idents, strict=True) if v["status"] in keep]
    else:
        pairs = list(zip(views, raw_idents, strict=True))
    if department is not None:
        pairs = [(v, i) for v, i in pairs if v["department"] == department]
    if search and search.strip():
        term = normalize_text(search)
        digits = _ident_digits(search)
        pairs = [(v, i) for v, i in pairs if term in normalize_text(v["name"]) or (digits and digits in i) or term == normalize_text(i)]
    filtered = [v for v, _ in pairs]
    filtered.sort(key=lambda v: (v[sort] if not isinstance(v[sort], str) else v[sort].casefold(), v["key"]), reverse=descending)
    return {"summary": summary, "total": len(filtered), "rows": filtered[offset : offset + limit]}


# =============================================================================== comparação de lotes


def compare_batches(
    db: Database,
    base_batch_id: int,
    batch_id: int,
    basis: str = "expected",
    *,
    reveal: bool = False,
    offset: int = 0,
    limit: int = 200,
    statuses: Sequence[str] | None = None,
) -> dict[str, Any]:
    """Competência × competência, por (identificador, categoria), com base no previsto ou no creditado."""
    if basis not in ("expected", "credited"):
        raise ValidationError("Base inválida.", code="invalid_basis")
    if base_batch_id == batch_id:
        raise ValidationError("Escolha dois lotes diferentes.", code="same_batch")
    base, cur = _batch(db, base_batch_id), _batch(db, batch_id)
    table = "fin_ben_expected" if basis == "expected" else "fin_ben_credits"
    regs, _ = _registry(db)
    cat_names = _category_names(db)

    def totals(bid: int) -> dict[tuple[str, int], int]:
        out: dict[tuple[str, int], int] = defaultdict(int)
        for ln in _lines(db, table, bid):
            out[(ln.ident, ln.category_id)] += ln.amount_cents
        return out

    a, b = totals(base_batch_id), totals(batch_id)
    rows: list[dict[str, Any]] = []
    by_cat: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    by_dept: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    counts = {"new": 0, "removed": 0, "changed": 0, "same": 0}
    for n, key in enumerate(sorted(set(a) | set(b))):
        va, vb = a.get(key), b.get(key)
        status = "new" if va is None else "removed" if vb is None else "same" if va == vb else "changed"
        counts[status] += 1
        reg = regs.get(key[0])
        dept = (reg["department"] or NO_DEPARTMENT) if reg else UNREGISTERED_DEPARTMENT
        cat = cat_names.get(key[1], "")
        for bucket in (by_cat[cat], by_dept[dept]):
            bucket[0] += va or 0
            bucket[1] += vb or 0
        if statuses and status not in statuses:
            continue
        kind = reg["kind"] if reg else ("cpf" if len(key[0]) == 11 and key[0].isdigit() else "matricula")
        rows.append(
            {
                "key": f"r{n}",
                "ident": format_ident(key[0], kind, reveal=reveal),
                "name": reg["name"] if reg else "",
                "department": dept,
                "category": cat,
                "status": status,
                "base_cents": va,
                "current_cents": vb,
                "delta_cents": (vb or 0) - (va or 0),
            }
        )
    rows.sort(key=lambda r: (-abs(r["delta_cents"]), r["key"]))

    def group(d: dict[str, list[int]]) -> list[dict[str, Any]]:
        return [
            {"name": k, "base_cents": v[0], "current_cents": v[1], "delta_cents": v[1] - v[0], "change_bps": change_bps(v[1], v[0])}
            for k, v in sorted(d.items(), key=lambda kv: kv[0].casefold())
        ]

    base_total, cur_total = sum(a.values()), sum(b.values())
    deltas = signed_totals((b.get(k, 0) - a.get(k, 0)) for k in set(a) | set(b))
    return {
        "base": base,
        "current": cur,
        "basis": basis,
        "counts": counts,
        "totals": {
            "base_cents": base_total,
            "current_cents": cur_total,
            "delta_cents": cur_total - base_total,
            "change_bps": change_bps(cur_total, base_total),
            "increase_cents": deltas["positive_cents"],
            "decrease_cents": deltas["negative_cents"],
        },
        "by_category": group(by_cat),
        "by_department": group(by_dept),
        "total": len(rows),
        "rows": rows[offset : offset + limit],
    }


def export_payload(db: Database, batch_id: int, reveal: bool) -> dict[str, Any]:
    summary, results, regs, cat_names = compute(db, batch_id)
    views = [result_view(n, r, regs, cat_names, reveal) for n, r in enumerate(results)]
    inconsistent = [v for v in views if v["status"] != "ok"]
    inconsistent.sort(key=lambda v: (BENEFIT_STATUS_ORDER.index(v["status"]), -v["abs_difference_cents"], v["key"]))
    return {"summary": summary, "rows": inconsistent, "reveal": reveal}
