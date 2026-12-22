"""Consultas, detalhe e indicadores das transações normalizadas.

Regra anti-dupla-contagem (ver docs/modules/TRANSACTIONS.md):

* **Base de volume** = linhas de fontes "pagamentos esperados" e "movimentações gerais".
  Linhas de "repasses recebidos" **nunca** entram no volume, na quantidade nem no ticket
  médio: elas são o outro lado do mesmo dinheiro.
* **Valor recebido** = soma do valor efetivo das linhas de "repasses recebidos".
* **Valor pendente** = soma do valor efetivo das linhas de "pagamentos esperados" cuja
  situação atual na conciliação é "pendente" (sem repasse).

Estornos (situação ∈ valores de estorno da fonte) ficam fora do volume e são contados à parte.
"""

from __future__ import annotations

import json
from datetime import UTC, date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from findesk.core.errors import LimitExceededError, NotFoundError, ValidationError
from findesk.services.datasets import cell_to_display
from findesk.storage.db import Database, decode_row
from findesk.transactions.models import FIELD_LABELS, RECON_STATUSES, ROLE_LABELS, TxFilters
from findesk.transactions.store import ensure_links

MAX_SAFE_INT = 2**53 - 1
DIVERGENCE_STATUSES = ("amount_mismatch", "date_mismatch", "duplicate", "unexpected", "missing")
RECON_LABELS: dict[str, str] = {
    "reconciled": "Conciliado",
    "pending": "Pendente",
    "amount_mismatch": "Divergência de valor",
    "date_mismatch": "Divergência de data",
    "duplicate": "Registro duplicado",
    "missing": "Registro ausente",
    "unexpected": "Registro inesperado",
    "partial": "Conciliação parcial",
    "in_review": "Em revisão",
    "rejected": "Rejeitado",
    "reversed": "Estornado",
    "none": "Sem conciliação",
}

SORT_SQL: dict[str, str] = {
    "date": "t.tx_date {d}, t.tx_time {d}",
    "amount": "t.amount_cents {d}",
    "net": "t.effective_cents {d}",
    "identifier": "t.identifier_norm {d}",
    "merchant": "t.merchant_norm {d}",
    "category": "t.category {d}",
    "status": "t.status_norm {d}",
    "source": "t.source_id {d}, t.row_index {d}",
    "recon_status": "t.recon_status {d}",
    "row": "t.source_id {d}, t.row_index {d}",
}

# Uma única tabela: papel e situação de conciliação são copiados para tx_transactions (ver store.ensure_links).
FROM_SQL = "FROM tx_transactions t"


# --------------------------------------------------------------------- períodos


def local_today(tz_offset_minutes: int | None) -> date:
    if tz_offset_minutes is None:
        return datetime.now().date()
    return (datetime.now(UTC) + timedelta(minutes=tz_offset_minutes)).date()


def resolve_period(f: TxFilters, today: date) -> tuple[date, date] | None:
    """Período [início, fim] em datas de negócio (data da transação). ``None`` = todo o histórico."""
    p = f.period
    if p == "all":
        return None
    if p == "this_month":
        return today.replace(day=1), today
    if p == "prev_month":
        last = today.replace(day=1) - timedelta(days=1)
        return last.replace(day=1), last
    if p == "last_30":
        return today - timedelta(days=29), today
    if p == "last_90":
        return today - timedelta(days=89), today
    try:
        s, e = date.fromisoformat(f.start or ""), date.fromisoformat(f.end or "")
    except ValueError as exc:
        raise ValidationError("Informe as datas inicial e final do período personalizado.", code="invalid_period") from exc
    if e < s or (e - s).days > 36600:
        raise ValidationError("Período personalizado inválido.", code="invalid_period")
    return s, e


def previous_period(rng: tuple[date, date]) -> tuple[date, date]:
    """Período imediatamente anterior, com o mesmo número de dias."""
    s, e = rng
    span = (e - s).days + 1
    return s - timedelta(days=span), s - timedelta(days=1)


# ---------------------------------------------------------------------- filtros


def build_where(f: TxFilters, rng: tuple[date, date] | None, *, ids: list[int] | None = None) -> tuple[str, list[Any]]:
    where: list[str] = ["1"]
    params: list[Any] = []
    if rng is not None:
        where.append("t.tx_date BETWEEN ? AND ?")
        params += [rng[0].isoformat(), rng[1].isoformat()]
    if f.min_cents is not None:
        where.append("t.amount_cents >= ?")
        params.append(f.min_cents)
    if f.max_cents is not None:
        where.append("t.amount_cents <= ?")
        params.append(f.max_cents)
    if f.min_cents is not None and f.max_cents is not None and f.min_cents > f.max_cents:
        raise ValidationError("O valor mínimo é maior que o máximo.", code="invalid_range")
    if f.categories:
        cats = [c for c in f.categories if c != ""]
        parts = []
        if cats:
            parts.append(f"t.category IN ({','.join('?' * len(cats))})")
            params += cats
        if "" in f.categories:
            parts.append("t.category IS NULL")
        where.append("(" + " OR ".join(parts) + ")")
    if f.statuses:
        sts = [x.casefold() for x in f.statuses if x != ""]
        parts = []
        if sts:
            parts.append(f"t.status_norm IN ({','.join('?' * len(sts))})")
            params += sts
        if "" in f.statuses:
            parts.append("t.status_norm IS NULL")
        where.append("(" + " OR ".join(parts) + ")")
    if f.recon_statuses:
        rs = [x for x in f.recon_statuses if x != "none"]
        parts = []
        if rs:
            parts.append(f"t.recon_status IN ({','.join('?' * len(rs))})")
            params += rs
        if "none" in f.recon_statuses:
            parts.append("t.recon_status IS NULL")
        where.append("(" + " OR ".join(parts) + ")")
    if f.source_ids:
        where.append(f"t.source_id IN ({','.join('?' * len(f.source_ids))})")
        params += f.source_ids
    if f.roles:
        where.append(f"t.role IN ({','.join('?' * len(f.roles))})")
        params += f.roles
    if f.kinds:
        where.append(f"t.kind IN ({','.join('?' * len(f.kinds))})")
        params += f.kinds
    if f.search and f.search.strip():
        term = " ".join(f.search.split()).casefold()
        where.append("(instr(t.identifier_norm, ?) > 0 OR instr(t.merchant_norm, ?) > 0)")
        params += [term, term]
    if ids is not None:
        if not ids:
            where.append("0")
        else:
            where.append(f"t.id IN ({','.join('?' * len(ids))})")
            params += ids
    return " AND ".join(where), params


def _source_names(db: Database) -> dict[int, str]:
    return {int(r["id"]): r["name"] for r in db.query("SELECT id, name FROM tx_sources")}


def _row_dict(r: Any, names: dict[int, str]) -> dict[str, Any]:
    st = r["recon_status"]
    return {
        "id": r["id"],
        "source_id": r["source_id"],
        "source_name": names.get(int(r["source_id"]), "—"),
        "role": r["role"],
        "row_index": r["row_index"],
        "date": r["tx_date"],
        "time": r["tx_time"],
        "amount_cents": r["amount_cents"],
        "net_cents": r["net_cents"],
        "fee_cents": r["fee_cents"],
        "effective_cents": r["effective_cents"],
        "identifier": r["identifier"],
        "merchant": r["merchant"],
        "category": r["category"],
        "status": r["status"],
        "description": r["description"],
        "kind": r["kind"],
        "fee_mismatch": bool(r["fee_mismatch"]),
        "recon_status": st or "none",
        "recon_status_label": RECON_LABELS.get(st or "none", st),
        "recon_run_id": r["recon_run_id"] if st else None,
        "recon_group_no": r["recon_group_no"] if st else None,
    }


SELECT_COLS = """t.id, t.source_id, t.role, t.row_index, t.tx_date, t.tx_time, t.amount_cents,
    t.net_cents, t.fee_cents, t.effective_cents, t.identifier, t.merchant, t.category, t.status, t.description, t.kind,
    t.fee_mismatch, t.recon_run_id, t.recon_group_no, t.recon_status"""


def query(
    db: Database,
    f: TxFilters,
    *,
    sort: str = "date",
    descending: bool = True,
    offset: int = 0,
    limit: int = 200,
    ids: list[int] | None = None,
    today: date | None = None,
    count: bool = True,
    links: bool = True,
) -> dict[str, Any]:
    """Página de transações. Ordenação sempre desempatada por ``t.id`` (paginação estável)."""
    if links:
        ensure_links(db)
    rng = resolve_period(f, today or local_today(f.tz_offset_minutes))
    clause, params = build_where(f, rng, ids=ids)
    d = "DESC" if descending else "ASC"
    order = SORT_SQL.get(sort, SORT_SQL["date"]).format(d=d) + f", t.id {d}"
    total = None
    if count:
        row = db.query_one(f"SELECT COUNT(*) AS n {FROM_SQL} WHERE {clause}", tuple(params))
        total = row["n"] if row else 0
    rows = db.query(
        f"SELECT {SELECT_COLS} {FROM_SQL} WHERE {clause} ORDER BY {order} LIMIT ? OFFSET ?",
        (*params, max(1, limit), max(0, offset)),
    )
    names = _source_names(db)
    return {
        "total": total,
        "offset": offset,
        "rows": [_row_dict(r, names) for r in rows],
        "period": {"start": rng[0].isoformat(), "end": rng[1].isoformat()} if rng else None,
    }


def iter_all(db: Database, f: TxFilters, *, sort: str, descending: bool, ids: list[int] | None, today: date | None = None, max_rows: int) -> list[dict[str, Any]]:
    """Todas as linhas do filtro (para exportação), em lotes, respeitando ``max_rows``."""
    first = query(db, f, sort=sort, descending=descending, offset=0, limit=1, ids=ids, today=today)
    total = int(first["total"] or 0)
    if total > max_rows:
        raise LimitExceededError(
            f"O resultado tem {total:,} linhas; o limite da exportação é {max_rows:,}. Refine os filtros.".replace(",", "."),
            code="export_too_large",
        )
    out: list[dict[str, Any]] = []
    while len(out) < total:
        page = query(db, f, sort=sort, descending=descending, offset=len(out), limit=5000, ids=ids, today=today, count=False, links=False)
        if not page["rows"]:
            break
        out.extend(page["rows"])
    return out


# ---------------------------------------------------------------------- facetas


def facets(db: Database, f: TxFilters) -> dict[str, Any]:
    """Valores disponíveis para os filtros (dentro do período escolhido) e intervalo de datas."""
    ensure_links(db)
    rng = resolve_period(f, local_today(f.tz_offset_minutes))
    base = TxFilters(period=f.period, start=f.start, end=f.end, tz_offset_minutes=f.tz_offset_minutes)
    clause, params = build_where(base, rng)
    p = tuple(params)
    cats = db.query(
        f"SELECT t.category AS v, COUNT(*) AS n {FROM_SQL} WHERE {clause} GROUP BY t.category ORDER BY n DESC LIMIT 200", p
    )
    sts = db.query(
        f"SELECT MIN(t.status) AS label, t.status_norm AS v, COUNT(*) AS n {FROM_SQL} WHERE {clause} GROUP BY t.status_norm ORDER BY n DESC LIMIT 200",
        p,
    )
    recon = db.query(f"SELECT COALESCE(t.recon_status, 'none') AS v, COUNT(*) AS n {FROM_SQL} WHERE {clause} GROUP BY 1 ORDER BY n DESC", p)
    info = {int(r["id"]): r for r in db.query("SELECT id, name, role FROM tx_sources")}
    srcs = db.query(f"SELECT t.source_id AS id, COUNT(*) AS n {FROM_SQL} WHERE {clause} GROUP BY t.source_id ORDER BY t.source_id", p)
    span = db.query_one("SELECT MIN(tx_date) lo, MAX(tx_date) hi, COUNT(*) n FROM tx_transactions")
    return {
        "categories": [{"value": r["v"] or "", "label": r["v"] or "(sem categoria)", "count": r["n"]} for r in cats],
        "statuses": [{"value": r["v"] or "", "label": r["label"] or "(sem status)", "count": r["n"]} for r in sts],
        "recon_statuses": [{"value": r["v"], "label": RECON_LABELS.get(r["v"], r["v"]), "count": r["n"]} for r in recon],
        "sources": [
            {"id": r["id"], "name": info[r["id"]]["name"], "role": info[r["id"]]["role"], "role_label": ROLE_LABELS[info[r["id"]]["role"]], "count": r["n"]}
            for r in srcs
            if r["id"] in info
        ],
        "date_range": {"min": span["lo"], "max": span["hi"]} if span and span["n"] else None,
        "total_transactions": span["n"] if span else 0,
    }


# ---------------------------------------------------------------------- detalhe


def get_transaction(db: Database, tx_id: int) -> dict[str, Any]:
    ensure_links(db)
    r = db.query_one(f"SELECT {SELECT_COLS} {FROM_SQL} WHERE t.id = ?", (tx_id,))
    if r is None:
        raise NotFoundError("Transação não encontrada.", code="tx_not_found")
    out = _row_dict(r, _source_names(db))
    src = db.query_one(
        """SELECT s.dataset_id, s.config_json, s.synced_at, d.name, d.source_name, d.imported_at, d.columns_json, d.header_row,
                  d.warnings_json, d.sheet FROM tx_sources s JOIN datasets d ON d.id = s.dataset_id WHERE s.id = ?""",
        (r["source_id"],),
    )
    assert src is not None
    raw = db.query_one("SELECT data_json FROM dataset_rows WHERE dataset_id = ? AND row_index = ?", (src["dataset_id"], r["row_index"]))
    columns: list[str] = json.loads(src["columns_json"])
    cells = [cell_to_display(c) for c in decode_row(raw["data_json"])] if raw else []
    mapping: dict[str, str] = json.loads(src["config_json"])["mapping"]
    by_col = {c: f for f, c in mapping.items()}
    warnings = json.loads(src["warnings_json"] or "[]")
    skipped_blank = any(isinstance(w, dict) and w.get("code") == "empty_rows" for w in warnings)
    header_row = int(src["header_row"])
    out["original"] = [
        {"column": c, "value": cells[i] if i < len(cells) else "", "field": by_col.get(c), "field_label": FIELD_LABELS.get(by_col.get(c, ""))}
        for i, c in enumerate(columns)
    ]
    out["origin"] = {
        "dataset_id": src["dataset_id"],
        "dataset_name": src["name"],
        "file_name": src["source_name"],
        "sheet": src["sheet"],
        "imported_at": src["imported_at"],
        "synced_at": src["synced_at"],
        "data_row_number": r["row_index"] + 1,
        "header_row": header_row,
        # Linha física no arquivo só é exata se nenhuma linha vazia foi ignorada na importação.
        "file_line": None if skipped_blank else header_row + r["row_index"] + 1,
        "file_line_exact": not skipped_blank,
    }
    out["recon"] = None
    if r["recon_status"]:
        g = db.query_one(
            """SELECT g.run_id, g.group_no, g.status, g.computed_status, g.reason, g.expected_cents, g.actual_cents, g.difference_cents,
                      json_array_length(g.left_rows_json) nl, json_array_length(g.right_rows_json) nr, ru.name, ru.created_at
               FROM recon_groups g JOIN recon_runs ru ON ru.id = g.run_id WHERE g.run_id = ? AND g.group_no = ?""",
            (r["recon_run_id"], r["recon_group_no"]),
        )
        if g is not None:
            out["recon"] = {
                "run_id": g["run_id"],
                "run_name": g["name"],
                "run_created_at": g["created_at"],
                "group_no": g["group_no"],
                "status": g["status"],
                "status_label": RECON_LABELS.get(g["status"], g["status"]),
                "computed_status": g["computed_status"],
                "manual": g["status"] != g["computed_status"],
                "expected_cents": g["expected_cents"],
                "actual_cents": g["actual_cents"],
                "difference_cents": g["difference_cents"],
                "left_count": g["nl"],
                "right_count": g["nr"],
            }
    return out


# ------------------------------------------------------------------ indicadores


def _sum(v: Any) -> int:
    n = int(v or 0)
    if abs(n) > MAX_SAFE_INT:
        raise LimitExceededError("Os totais excedem o limite numérico seguro de exibição.", code="total_too_large")
    return n


def _metrics(db: Database, f: TxFilters, rng: tuple[date, date] | None) -> dict[str, Any]:
    clause, params = build_where(f, rng)
    div = ",".join(f"'{s}'" for s in DIVERGENCE_STATUSES)  # constantes internas
    r = db.query_one(
        f"""SELECT
            COUNT(*) AS rows_total,
            SUM(CASE WHEN t.role <> 'settlement' AND t.kind = 'normal' THEN 1 ELSE 0 END) AS n,
            SUM(CASE WHEN t.role <> 'settlement' AND t.kind = 'normal' THEN t.amount_cents ELSE 0 END) AS volume,
            SUM(CASE WHEN t.role <> 'settlement' AND t.kind = 'reversal' THEN 1 ELSE 0 END) AS reversals,
            SUM(CASE WHEN t.role <> 'settlement' AND t.kind = 'reversal' THEN t.amount_cents ELSE 0 END) AS reversals_cents,
            SUM(CASE WHEN t.role <> 'settlement' AND t.kind = 'normal' AND t.recon_status IS NOT NULL THEN 1 ELSE 0 END) AS linked,
            SUM(CASE WHEN t.role <> 'settlement' AND t.kind = 'normal' AND t.recon_status IN ({div}) THEN 1 ELSE 0 END) AS divergent,
            SUM(CASE WHEN t.role = 'expected' AND t.kind = 'normal' AND t.recon_status = 'pending' THEN 1 ELSE 0 END) AS pending,
            SUM(CASE WHEN t.role = 'expected' AND t.kind = 'normal' AND t.recon_status = 'pending' THEN t.effective_cents ELSE 0 END) AS pending_cents,
            SUM(CASE WHEN t.role = 'expected' AND t.kind = 'normal' AND t.recon_status IS NULL THEN 1 ELSE 0 END) AS unreconciled,
            SUM(CASE WHEN t.role = 'expected' AND t.kind = 'normal' AND t.recon_status IS NULL THEN t.effective_cents ELSE 0 END) AS unreconciled_cents,
            SUM(CASE WHEN t.role = 'expected' AND t.kind = 'normal' THEN 1 ELSE 0 END) AS expected_rows,
            SUM(CASE WHEN t.role = 'settlement' AND t.kind = 'normal' THEN 1 ELSE 0 END) AS received_n,
            SUM(CASE WHEN t.role = 'settlement' AND t.kind = 'normal' THEN t.effective_cents ELSE 0 END) AS received_cents,
            SUM(CASE WHEN t.role = 'settlement' THEN 1 ELSE 0 END) AS settlement_rows
        {FROM_SQL} WHERE {clause}""",
        tuple(params),
    )
    assert r is not None
    n = int(r["n"] or 0)
    volume = _sum(r["volume"])
    linked = int(r["linked"] or 0)
    divergent = int(r["divergent"] or 0)
    ticket = int((Decimal(volume) / Decimal(n)).quantize(Decimal(1), rounding=ROUND_HALF_UP)) if n else None
    # Percentual em pontos-base (inteiro, arredondamento half-up): 1234 = 12,34%.
    div_bps = int((Decimal(divergent) * 10000 / Decimal(linked)).quantize(Decimal(1), rounding=ROUND_HALF_UP)) if linked else None
    return {
        "rows": int(r["rows_total"] or 0),
        "count": n,
        "volume_cents": volume,
        "ticket_cents": ticket,
        "reversals": int(r["reversals"] or 0),
        "reversals_cents": _sum(r["reversals_cents"]),
        "linked": linked,
        "divergent": divergent,
        "divergence_bps": div_bps,
        "pending": int(r["pending"] or 0),
        "pending_cents": _sum(r["pending_cents"]),
        "unreconciled": int(r["unreconciled"] or 0),
        "unreconciled_cents": _sum(r["unreconciled_cents"]),
        "expected_rows": int(r["expected_rows"] or 0),
        "received_count": int(r["received_n"] or 0),
        "received_cents": _sum(r["received_cents"]),
        "settlement_rows": int(r["settlement_rows"] or 0),
    }


def _delta(cur: int | None, prev: int | None, has_base: bool) -> dict[str, Any]:
    """Variação vs. período anterior. Sem base (ou anterior = 0) ⇒ ``None``: nunca crescimento enganoso."""
    if not has_base or cur is None or prev is None or prev == 0:
        return {"previous": prev if has_base else None, "pct_bps": None}
    bps = int((Decimal(cur - prev) * 10000 / Decimal(abs(prev))).quantize(Decimal(1), rounding=ROUND_HALF_UP))
    return {"previous": prev, "pct_bps": bps}


METHODOLOGY: dict[str, str] = {
    "volume": "Soma do valor bruto das transações de fontes “Pagamentos esperados” e “Movimentações gerais” no período (data da "
    "transação), sem estornos. Repasses recebidos nunca entram no volume: são o outro lado do mesmo dinheiro.",
    "ticket": "Volume processado ÷ quantidade de transações, arredondado ao centavo (meio para cima).",
    "count": "Número de transações de fontes “Pagamentos esperados” e “Movimentações gerais” no período, sem estornos.",
    "divergence": "Transações da base de volume ligadas a uma conciliação cuja situação atual é divergência de valor, de data, "
    "duplicidade, ausente ou inesperado ÷ transações da base ligadas a alguma conciliação. Sem conciliação ⇒ sem percentual.",
    "reversals": "Transações cuja coluna de status/tipo é um dos valores de estorno configurados na fonte (padrão: estorno, "
    "estornado, estornada). Não entram no volume.",
    "pending": "Soma do valor efetivo (líquido informado; senão bruto − taxa; senão bruto) dos pagamentos esperados cuja situação "
    "atual na conciliação mais recente é “Pendente” (sem repasse). Pagamentos ainda não conciliados aparecem à parte.",
    "received": "Soma do valor efetivo das linhas de fontes “Repasses recebidos” no período (data do repasse), sem estornos.",
    "comparison": "Período anterior imediatamente antes, com o mesmo número de dias e os mesmos filtros. Sem dados que cubram "
    "todo o período anterior, a variação não é calculada (“sem base”).",
}


def summary(db: Database, f: TxFilters, *, today: date | None = None) -> dict[str, Any]:
    ensure_links(db)
    rng = resolve_period(f, today or local_today(f.tz_offset_minutes))
    cur = _metrics(db, f, rng)

    comparison: dict[str, Any] = {"status": "not_applicable", "period": None}
    prev: dict[str, Any] | None = None
    if rng is not None:
        prng = previous_period(rng)
        comparison["period"] = {"start": prng[0].isoformat(), "end": prng[1].isoformat()}
        # "Tem base" só se há transações (no mesmo escopo, sem o filtro de período) desde o início do período anterior.
        scope = f.model_copy(update={"period": "all", "start": None, "end": None})
        clause, params = build_where(scope, None)
        first = db.query_one(f"SELECT MIN(t.tx_date) d {FROM_SQL} WHERE {clause}", tuple(params))
        first_date = date.fromisoformat(first["d"]) if first and first["d"] else None
        prev = _metrics(db, f, prng)
        if prev["rows"] == 0:
            comparison["status"] = "no_base"
        elif first_date is None or first_date > prng[0]:
            comparison["status"] = "partial_base"
        else:
            comparison["status"] = "ok"
        comparison["first_date"] = first_date.isoformat() if first_date else None
    has_base = comparison["status"] == "ok"
    p = prev or {}
    deltas = {
        k: _delta(cur[k], p.get(k), has_base)
        for k in ("volume_cents", "ticket_cents", "count", "divergence_bps", "reversals", "pending_cents", "received_cents")
    }

    sources = db.query("SELECT id, name, role, dataset_id, recon_run_id FROM tx_sources WHERE status = 'ready' ORDER BY id")
    warnings: list[dict[str, Any]] = []
    by_run: dict[int, list[Any]] = {}
    for s in sources:
        if s["recon_run_id"] is not None:
            by_run.setdefault(int(s["recon_run_id"]), []).append(s)
    for run_id, items in by_run.items():
        if len(items) < 2:
            continue
        roles = sorted(i["role"] for i in items)
        if roles != ["expected", "settlement"]:
            warnings.append(
                {
                    "code": "possible_double_count",
                    "message": "As fontes "
                    + " e ".join(f"“{i['name']}”" for i in items)
                    + f" participam da mesma conciliação (nº {run_id}), mas não estão marcadas como “Pagamentos esperados” "
                    "e “Repasses recebidos”: os valores podem estar contados duas vezes no volume.",
                    "run_id": run_id,
                }
            )
    roles_present = {s["role"] for s in sources}
    return {
        "period": {"start": rng[0].isoformat(), "end": rng[1].isoformat()} if rng else None,
        "current": cur,
        "previous": prev,
        "comparison": comparison,
        "deltas": deltas,
        "methodology": METHODOLOGY,
        "warnings": warnings,
        "has_expected_source": "expected" in roles_present,
        "has_settlement_source": "settlement" in roles_present,
        "has_sources": bool(sources),
        "recon_statuses": list(RECON_STATUSES),
    }
