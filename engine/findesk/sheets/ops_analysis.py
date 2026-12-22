"""Analisar: agrupar com totais (soma, média, contagem, mínimo, máximo, percentual) e SOMASE/CONT.SE.

Arredondamento (documentado em docs/modules/SHEETS.md):

* somas, mínimos e máximos de dinheiro são exatos (centavos ``int``);
* média de dinheiro = soma em centavos ÷ quantidade de valores preenchidos, arredondada ao
  centavo com ``ROUND_HALF_UP``;
* média de número = ``Decimal`` arredondado a 2 casas com ``ROUND_HALF_UP``;
* percentual = soma do grupo ÷ soma total × 100, 2 casas, ``ROUND_HALF_UP``. Total zero → vazio.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from findesk.core.errors import ValidationError
from findesk.core.money import cents_to_decimal
from findesk.ingestion.reader import Cell
from findesk.sheets.conditions import compile_condition, describe, evaluate
from findesk.sheets.context import Ctx, Source
from findesk.sheets.models import Aggregation, ConditionalParams, GroupParams, SumColumn
from findesk.sheets.values import TypedParseError, cell_text, fold, is_empty, key_text, parse_typed

FUNC_LABELS = {
    "sum": "Soma de",
    "avg": "Média de",
    "min": "Mínimo de",
    "max": "Máximo de",
    "count_non_empty": "Preenchidos em",
    "pct": "% de",
}
MAX_GROUPS = 100_000
_Q2 = Decimal("0.01")


@dataclass
class Acc:
    rows: int = 0
    values: int = 0
    total: Any = 0  # centavos (int) ou Decimal
    lo: Any = None
    hi: Any = None

    def add(self, v: Any) -> None:
        self.values += 1
        self.total += v
        self.lo = v if self.lo is None or v < self.lo else self.lo
        self.hi = v if self.hi is None or v > self.hi else self.hi

    def merge(self, o: Acc) -> None:
        self.rows += o.rows
        self.values += o.values
        self.total += o.total
        if o.lo is not None:
            self.lo = o.lo if self.lo is None or o.lo < self.lo else self.lo
        if o.hi is not None:
            self.hi = o.hi if self.hi is None or o.hi > self.hi else self.hi


@dataclass
class GroupState:
    label: list[str]
    rows: int = 0
    accs: list[Acc] = field(default_factory=list)


def _parse_value(v: Cell, a: Aggregation | SumColumn) -> Any:
    parsed = parse_typed(v, "money" if a.type == "money" else "number", style=a.money_style)
    return parsed


def _as_cell(value: Any, kind: str) -> Cell:
    if value is None:
        return None
    if kind == "money":
        return cents_to_decimal(int(value))
    return Decimal(value)


def _agg_columns(src: Source, aggs: list[Aggregation]) -> list[tuple[int, Aggregation]]:
    out = []
    for a in aggs:
        if a.func == "count":
            out.append((-1, a))
            continue
        if not a.column:
            raise ValidationError("Escolha a coluna de cada cálculo (exceto Contagem).", code="aggregation_column_required")
        out.append((src.index_of(a.column), a))
    return out


def _agg_header(a: Aggregation) -> str:
    if a.func == "count":
        return "Contagem de linhas"
    return f"{FUNC_LABELS[a.func]} {a.column}"


def _finish(acc: Acc, a: Aggregation, grand: Acc | None, rows: int) -> Cell:
    if a.func == "count":
        return Decimal(rows)
    if a.func == "count_non_empty":
        return Decimal(acc.values)
    if a.func == "sum":
        return _as_cell(acc.total, a.type)
    if a.func == "min":
        return _as_cell(acc.lo, a.type)
    if a.func == "max":
        return _as_cell(acc.hi, a.type)
    if a.func == "avg":
        if acc.values == 0:
            return None
        if a.type == "money":
            cents = (Decimal(acc.total) / Decimal(acc.values)).quantize(Decimal(1), rounding=ROUND_HALF_UP)
            return cents_to_decimal(int(cents))
        return (Decimal(acc.total) / Decimal(acc.values)).quantize(_Q2, rounding=ROUND_HALF_UP)
    # pct
    if grand is None or grand.total == 0:
        return None
    return (Decimal(acc.total) * 100 / Decimal(grand.total)).quantize(_Q2, rounding=ROUND_HALF_UP)


def op_group(ctx: Ctx, p: GroupParams) -> None:
    src = ctx.sources[0]
    gidx = [src.index_of(c) for c in p.group_by]
    if len(set(gidx)) != len(gidx):
        raise ValidationError("Uma coluna de agrupamento foi escolhida duas vezes.", code="duplicate_column")
    aggs = _agg_columns(src, p.aggregations)
    ctx.reject_columns = list(src.columns)
    groups: dict[tuple[str, ...], GroupState] = {}
    grand_accs = [Acc() for _ in aggs]
    grand_rows = 0
    ctx.begin("Agrupando", src.row_count)
    for batch in src.batches():
        for _, row in batch:
            ctx.stats.input_rows += 1
            parsed: list[Any] = []
            bad: str | None = None
            for i, a in aggs:
                if i < 0 or a.func == "count":
                    parsed.append(None)
                    continue
                v = row[i]
                if is_empty(v):
                    parsed.append(None)
                    continue
                if a.func == "count_non_empty":
                    parsed.append(1)
                    continue
                try:
                    parsed.append(_parse_value(v, a))
                except TypedParseError as exc:
                    bad = f"{a.column}: {exc}"
                    break
            if bad is not None:
                ctx.reject(row, bad)
                continue
            k = tuple(key_text(row[i], case_sensitive=p.case_sensitive) for i in gidx)
            g = groups.get(k)
            if g is None:
                if len(groups) >= MAX_GROUPS:
                    raise ValidationError(f"O agrupamento passou de {MAX_GROUPS:,} grupos.".replace(",", "."), code="too_many_groups")
                g = GroupState([cell_text(row[i]).strip() for i in gidx], accs=[Acc() for _ in aggs])
                groups[k] = g
            g.rows += 1
            grand_rows += 1
            for n, val in enumerate(parsed):
                if val is not None:
                    g.accs[n].add(val)
                    grand_accs[n].add(val)
        ctx.advance(len(batch))
    for n in range(len(aggs)):
        grand_accs[n].rows = grand_rows

    headers = [*p.group_by, *(_agg_header(a) for _, a in aggs)]
    if len(set(headers)) != len(headers):
        raise ValidationError("Dois cálculos geram a mesma coluna; remova o repetido.", code="duplicate_column")
    types: dict[str, str] = {}
    for _, a in aggs:
        h = _agg_header(a)
        if a.func in ("sum", "avg", "min", "max") and a.type == "money":
            types[h] = "money"
        elif a.func == "pct":
            types[h] = "percent"
    out = ctx.output("main", ctx.default_name("agrupado"), headers, types)

    items = list(groups.items()) if gidx else []  # sem agrupamento: só a linha de total
    if p.order == "key":
        items.sort(key=lambda kv: tuple(fold(x) for x in kv[1].label))

    def emit(label: list[Cell], st_rows: int, accs: list[Acc]) -> None:
        out.write([*label, *(_finish(accs[n], a, grand_accs[n], st_rows) for n, (_, a) in enumerate(aggs))])

    sub_label: str | None = None
    sub_accs: list[Acc] = []
    sub_rows = 0
    use_sub = p.subtotals and len(gidx) >= 2
    for k, g in items:
        if use_sub and sub_label is not None and fold(g.label[0]) != fold(sub_label):
            emit([sub_label, "Subtotal", *([None] * (len(gidx) - 2))], sub_rows, sub_accs)
            sub_accs, sub_rows = [], 0
        if use_sub:
            if not sub_accs:
                sub_accs = [Acc() for _ in aggs]
            sub_label = g.label[0]
            for n, acc in enumerate(g.accs):
                sub_accs[n].merge(acc)
            sub_rows += g.rows
        emit(list(g.label), g.rows, g.accs)
        _ = k
    if use_sub and sub_label is not None:
        emit([sub_label, "Subtotal", *([None] * (len(gidx) - 2))], sub_rows, sub_accs)
    if p.include_total and gidx:
        emit(["Total geral", *([None] * (len(gidx) - 1))], grand_rows, grand_accs)
    elif not gidx:
        emit([], grand_rows, grand_accs)
    ctx.summary["groups"] = len(groups)
    ctx.summary["grand_total"] = {
        _agg_header(a): (
            int(grand_accs[n].total) if a.type == "money" and a.func == "sum" else None
        )
        for n, (_, a) in enumerate(aggs)
        if a.func == "sum"
    }


# ------------------------------------------------------------------ SOMASE / CONT.SE


def op_conditional(ctx: Ctx, p: ConditionalParams) -> None:
    src = ctx.sources[0]
    conds = [compile_condition(src, c) for c in p.conditions]
    sums = [(src.index_of(s.column), s) for s in p.sum_columns]
    gi = src.index_of(p.group_by) if p.group_by else None
    ctx.reject_columns = list(src.columns)
    groups: dict[str, tuple[str, int, list[Any]]] = {}
    count = 0
    totals: list[Any] = [0 if s.type == "money" else Decimal(0) for _, s in sums]
    ctx.begin("Calculando", src.row_count)
    for batch in src.batches():
        for _, row in batch:
            ctx.stats.input_rows += 1
            ok, col = evaluate(conds, row, p.combinator)
            if ok is None:
                ctx.reject(row, f"{col}: valor incompatível com o tipo da comparação")
                continue
            if not ok:
                continue
            vals: list[Any] = []
            bad: str | None = None
            for i, s in sums:
                if is_empty(row[i]):
                    vals.append(0 if s.type == "money" else Decimal(0))
                    continue
                try:
                    vals.append(_parse_value(row[i], s))
                except TypedParseError as exc:
                    bad = f"{s.column}: {exc}"
                    break
            if bad is not None:
                ctx.reject(row, bad)
                continue
            count += 1
            for n, v in enumerate(vals):
                totals[n] += v
            if gi is not None:
                label = cell_text(row[gi]).strip()
                k = fold(label)
                cur = groups.get(k)
                if cur is None:
                    cur = (label, 0, [0 if s.type == "money" else Decimal(0) for _, s in sums])
                acc = list(cur[2])
                for n, v in enumerate(vals):
                    acc[n] += v
                groups[k] = (cur[0], cur[1] + 1, acc)
        ctx.advance(len(batch))

    sum_headers = [f"Soma de {s.column}" for _, s in sums]
    types = {h: "money" for h, (_, s) in zip(sum_headers, sums, strict=True) if s.type == "money"}
    criteria = describe(conds, p.combinator)
    if gi is not None:
        assert p.group_by is not None
        headers = [p.group_by, "Contagem", *sum_headers]
        out = ctx.output("main", ctx.default_name("SOMASE por grupo"), headers, types)
        for _, (label, n, acc) in sorted(groups.items(), key=lambda kv: kv[0]):
            out.write([label, Decimal(n), *(_as_cell(v, s.type) for v, (_, s) in zip(acc, sums, strict=True))])
        out.write(["Total", Decimal(count), *(_as_cell(v, s.type) for v, (_, s) in zip(totals, sums, strict=True))])
    else:
        headers = ["Critérios", "Contagem", *sum_headers]
        out = ctx.output("main", ctx.default_name("SOMASE"), headers, types)
        out.write([criteria, Decimal(count), *(_as_cell(v, s.type) for v, (_, s) in zip(totals, sums, strict=True))])
    ctx.summary["criteria"] = criteria
    ctx.summary["count"] = count
    ctx.summary["sums"] = [
        {"column": s.column, "type": s.type, "cents": int(v) if s.type == "money" else None, "value": None if s.type == "money" else format(v, "f")}
        for v, (_, s) in zip(totals, sums, strict=True)
    ]
