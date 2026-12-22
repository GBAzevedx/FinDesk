"""Motor de conciliação determinístico.

Garantias (verificadas por testes de propriedade em ``tests/test_recon_properties.py``):

1. Todo registro de entrada (de ambos os lados) aparece em **exatamente um**
   grupo de resultado. Nada desaparece, nada é contado duas vezes.
2. O resultado é determinístico: mesma entrada e configuração ⇒ mesma saída.
3. Sugestões (1:N, candidatos ambíguos) nunca são confirmadas
   automaticamente: viram ``in_review``.
4. Não há tolerância monetária implícita. A tolerância padrão é zero.
"""

from __future__ import annotations

import bisect
from collections import defaultdict
from collections.abc import Sequence
from datetime import datetime
from decimal import Decimal

from findesk.core.cancel import Progress
from findesk.core.dates import DateParseError, find_month_first_example, parse_date
from findesk.core.errors import ValidationError
from findesk.core.money import MoneyParseError, apply_percentage, parse_money
from findesk.ingestion.reader import Cell
from findesk.reconciliation.models import Group, ReconConfig, Record, SideMapping, Status


def _text(cell: Cell) -> str | None:
    if cell is None:
        return None
    if isinstance(cell, Decimal):
        return str(int(cell)) if cell == cell.to_integral_value() else format(cell.normalize(), "f")
    if isinstance(cell, datetime):
        return cell.strftime("%d/%m/%Y")
    text = str(cell).strip()
    return text or None


def _normalize_key(cell: Cell, case_sensitive: bool) -> str | None:
    text = _text(cell)
    if text is None:
        return None
    text = " ".join(text.split())
    return text if case_sensitive else text.casefold()


def build_records(
    side: str,
    columns: Sequence[str],
    rows: Sequence[Sequence[Cell]],
    mapping: SideMapping,
    config: ReconConfig,
) -> list[Record]:
    """Extrai os campos mapeados de cada linha. Erros ficam anotados no registro."""
    index = {name: i for i, name in enumerate(columns)}
    missing = [col for col in mapping.columns.values() if col not in index]
    if missing:
        raise ValueError(f"Colunas não encontradas no conjunto de dados: {missing}")
    col = {f: index[c] for f, c in mapping.columns.items()}
    if "date" in col:
        pos = col["date"]
        example = find_month_first_example(row[pos] for row in rows if pos < len(row))
        if example is not None:
            raise ValidationError(
                f"A coluna de data “{mapping.columns['date']}” parece usar o padrão mês/dia (ex.: {example}). "
                "O FinDesk só aceita dd/mm/aaaa ou aaaa-mm-dd para não ler datas trocadas: corrija a planilha de origem.",
                code="date_order_month_first",
                details={"column": mapping.columns["date"], "example": example},
            )
    is_left = side == "L"
    needs_date = config.strategy in ("id_amount_date", "amount_date")
    needs_key = config.strategy in ("id_amount", "id_amount_date")
    records: list[Record] = []

    for i, row in enumerate(rows):
        rec = Record(side="L" if is_left else "R", idx=i)

        def get(field: str, row: Sequence[Cell] = row) -> Cell:
            pos = col.get(field)
            return row[pos] if pos is not None and pos < len(row) else None

        raw_key = _normalize_key(get("key"), case_sensitive=True)
        rec.display_key = raw_key
        rec.key = raw_key if (raw_key is None or config.case_sensitive_keys) else raw_key.casefold()
        rec.description = _text(get("description"))
        rec.counterparty = _text(get("counterparty"))
        rec.status = _text(get("status"))
        cur = _text(get("currency"))
        rec.currency = cur.upper() if cur else None

        try:
            rec.date = parse_date(get("date"))
        except DateParseError:
            rec.errors.append("invalid_date")
        if needs_date and rec.date is None and "invalid_date" not in rec.errors:
            rec.errors.append("missing_date")
        if needs_key and rec.key is None:
            rec.errors.append("missing_key")

        try:
            rec.gross = parse_money(get("amount"), style=mapping.money_style)
            rec.fee = parse_money(get("fee"), style=mapping.money_style)
            rec.net = parse_money(get("net"), style=mapping.money_style)
        except MoneyParseError:
            rec.errors.append("invalid_amount")

        if "invalid_amount" not in rec.errors:
            if is_left:
                rec.amount = _expected_amount(rec, config)
                if rec.gross is not None and rec.fee is not None and rec.net is not None and rec.gross - rec.fee != rec.net:
                    rec.errors.append("fee_formula_mismatch")
            else:
                rec.amount = rec.gross if rec.gross is not None else rec.net
            if rec.amount is None:
                rec.errors.append("invalid_amount")
        records.append(rec)
    return records


def _expected_amount(rec: Record, config: ReconConfig) -> int | None:
    if rec.net is not None:
        return rec.net
    if rec.gross is None:
        return None
    fee = config.fee
    if fee.mode == "column":
        return rec.gross - (rec.fee or 0)
    if fee.mode == "percent":
        return rec.gross - apply_percentage(rec.gross, fee.percent_bps, rounding=fee.rounding) - fee.fixed_cents
    return rec.gross


def _is_reversal(rec: Record, config: ReconConfig) -> bool:
    if not rec.status:
        return False
    values = {v.strip().casefold() for v in config.reversal_values if v.strip()}
    return rec.status.strip().casefold() in values


def _identical(records: Sequence[Record]) -> bool:
    first = records[0]
    return all(
        (r.amount, r.date, r.currency, r.description, r.counterparty)
        == (first.amount, first.date, first.currency, first.description, first.counterparty)
        for r in records[1:]
    )


def _days_between(a: datetime, b: datetime) -> int:
    return abs((a.date() - b.date()).days)


def _compare_pair(left: Record, right: Record, config: ReconConfig) -> Group:
    if left.currency and right.currency and left.currency != right.currency:
        return Group(Status.IN_REVIEW, "currency_mismatch", [left], [right])
    diff = (right.amount or 0) - (left.amount or 0)
    if abs(diff) > config.amount_tolerance_cents:
        return Group(Status.AMOUNT_MISMATCH, "amount_differs", [left], [right], confidence="alta")
    if config.strategy == "id_amount_date":
        assert left.date is not None and right.date is not None  # garantido por build_records
        if _days_between(left.date, right.date) > config.date_tolerance_days:
            return Group(Status.DATE_MISMATCH, "date_differs", [left], [right], confidence="alta")
    reason = "exact" if diff == 0 else "within_tolerance"
    return Group(Status.RECONCILED, reason, [left], [right], confidence="alta")


def _reconcile_by_key(left: list[Record], right: list[Record], config: ReconConfig, progress: Progress) -> list[Group]:
    groups: list[Group] = []
    by_left: dict[str, list[Record]] = defaultdict(list)
    by_right: dict[str, list[Record]] = defaultdict(list)
    for rec in left:
        by_left[rec.key].append(rec)  # type: ignore[index]
    for rec in right:
        by_right[rec.key].append(rec)  # type: ignore[index]
    keys = sorted(set(by_left) | set(by_right))
    total = len(keys)
    for n, key in enumerate(keys, 1):
        if n % 2000 == 0:
            progress.update("Comparando registros", n, total)
        lrecs, rrecs = by_left.get(key, []), by_right.get(key, [])
        if len(lrecs) > 1:
            groups.append(Group(Status.DUPLICATE, "duplicate_left", lrecs, rrecs))
            continue
        if not lrecs:
            reason = "no_reference"
            status = Status.UNEXPECTED
            if len(rrecs) > 1 and _identical(rrecs):
                status, reason = Status.DUPLICATE, "duplicate_right"
            groups.append(Group(status, reason, [], rrecs))
            continue
        lrec = lrecs[0]
        if _is_reversal(lrec, config):
            if rrecs:
                groups.append(Group(Status.IN_REVIEW, "reversal_with_settlement", lrecs, rrecs))
            else:
                groups.append(Group(Status.REVERSED, "reversal", lrecs, []))
            continue
        if not rrecs:
            groups.append(Group(Status.PENDING, "no_settlement", lrecs, []))
        elif len(rrecs) == 1:
            groups.append(_compare_pair(lrec, rrecs[0], config))
        elif _identical(rrecs):
            groups.append(Group(Status.DUPLICATE, "duplicate_right", lrecs, rrecs))
        elif sum(r.amount or 0 for r in rrecs) == lrec.amount:
            groups.append(Group(Status.IN_REVIEW, "split_candidate", lrecs, rrecs, confidence="media"))
        else:
            groups.append(Group(Status.IN_REVIEW, "multiple_candidates", lrecs, rrecs, confidence="baixa"))
    progress.update("Comparando registros", total, total, force=True)
    return groups


class _UnionFind:
    def __init__(self) -> None:
        self.parent: dict[tuple[str, int], tuple[str, int]] = {}

    def find(self, x: tuple[str, int]) -> tuple[str, int]:
        self.parent.setdefault(x, x)
        root = x
        while self.parent[root] != root:
            root = self.parent[root]
        while self.parent[x] != root:  # compressão de caminho
            self.parent[x], x = root, self.parent[x]
        return root

    def union(self, a: tuple[str, int], b: tuple[str, int]) -> None:
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.parent[max(ra, rb)] = min(ra, rb)


def _reconcile_by_amount_date(left: list[Record], right: list[Record], config: ReconConfig, progress: Progress) -> list[Group]:
    """Correspondência por valor e janela de datas.

    Somente pares **mutuamente únicos** são conciliados automaticamente. Qualquer
    ambiguidade forma um componente conectado enviado para revisão humana.
    """
    window = config.date_tolerance_days
    left_active: list[Record] = []
    groups: list[Group] = []
    for rec in left:
        if _is_reversal(rec, config):
            groups.append(Group(Status.REVERSED, "reversal", [rec], []))
        else:
            left_active.append(rec)

    def bucketize(records: list[Record]) -> dict[tuple[int, str | None], tuple[list[int], list[Record]]]:
        buckets: dict[tuple[int, str | None], list[Record]] = defaultdict(list)
        for r in records:
            buckets[(r.amount, r.currency)].append(r)  # type: ignore[index]
        out: dict[tuple[int, str | None], tuple[list[int], list[Record]]] = {}
        for k, recs in buckets.items():
            recs.sort(key=lambda r: (r.date, r.idx))
            out[k] = ([r.date.toordinal() for r in recs], recs)  # type: ignore[union-attr]
        return out

    lb, rb = bucketize(left_active), bucketize(right)
    uf = _UnionFind()
    left_count: dict[int, int] = {}
    right_count: dict[int, int] = defaultdict(int)
    left_single: dict[int, Record] = {}

    total = len(left_active)
    done = 0
    for bkey, (lords, lrecs) in lb.items():
        rords, rrecs = rb.get(bkey, ([], []))
        linked_upto = 0
        for lord, lrec in zip(lords, lrecs, strict=True):
            done += 1
            if done % 2000 == 0:
                progress.update("Comparando por valor e data", done, total)
            lo = bisect.bisect_left(rords, lord - window)
            hi = bisect.bisect_right(rords, lord + window)
            left_count[lrec.idx] = hi - lo
            if hi - lo == 1:
                left_single[lrec.idx] = rrecs[lo]
            if hi > lo:
                uf.union(("L", lrec.idx), ("R", rrecs[lo].idx))
                for j in range(max(lo, linked_upto), hi - 1):
                    uf.union(("R", rrecs[j].idx), ("R", rrecs[j + 1].idx))
                linked_upto = max(linked_upto, hi - 1)
                for j in range(lo, hi):
                    right_count[rrecs[j].idx] += 1
    progress.update("Comparando por valor e data", total, total, force=True)

    components: dict[tuple[str, int], tuple[list[Record], list[Record]]] = {}
    consumed_right: set[int] = set()
    for lrec in left_active:
        if left_count.get(lrec.idx, 0) == 0:
            groups.append(Group(Status.PENDING, "no_settlement", [lrec], []))
            continue
        rrec = left_single.get(lrec.idx)
        if rrec is not None and right_count[rrec.idx] == 1:
            assert lrec.date is not None and rrec.date is not None
            same_day = lrec.date.date() == rrec.date.date()
            groups.append(Group(Status.RECONCILED, "exact", [lrec], [rrec], confidence="alta" if same_day else "media"))
            consumed_right.add(rrec.idx)
            continue
        root = uf.find(("L", lrec.idx))
        components.setdefault(root, ([], []))[0].append(lrec)
    for rrec in right:
        if rrec.idx in consumed_right:
            continue
        if right_count.get(rrec.idx, 0) == 0:
            groups.append(Group(Status.UNEXPECTED, "no_reference", [], [rrec]))
            continue
        root = uf.find(("R", rrec.idx))
        components.setdefault(root, ([], []))[1].append(rrec)
    for _root, (lrecs, rrecs) in sorted(components.items()):
        groups.append(Group(Status.IN_REVIEW, "ambiguous_candidates", lrecs, rrecs, confidence="baixa"))
    return groups


def reconcile(
    left: list[Record],
    right: list[Record],
    config: ReconConfig,
    progress: Progress | None = None,
) -> list[Group]:
    """Executa a conciliação e devolve os grupos em ordem determinística."""
    progress = progress or Progress()
    groups: list[Group] = []
    valid_left: list[Record] = []
    valid_right: list[Record] = []

    for rec in left:
        if rec.errors:
            reason = rec.errors[0]
            groups.append(Group(Status.IN_REVIEW, reason, [rec], []))
        else:
            valid_left.append(rec)
    for rec in right:
        if rec.errors:
            groups.append(Group(Status.IN_REVIEW, rec.errors[0], [], [rec]))
        else:
            valid_right.append(rec)

    if config.strategy == "amount_date":
        groups.extend(_reconcile_by_amount_date(valid_left, valid_right, config, progress))
    else:
        groups.extend(_reconcile_by_key(valid_left, valid_right, config, progress))

    def sort_key(g: Group) -> tuple[int, int]:
        first = g.left[0] if g.left else g.right[0]
        return (0 if g.left else 1, first.idx)

    groups.sort(key=sort_key)
    return groups
