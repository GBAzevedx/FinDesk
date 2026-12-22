"""Motor de conciliação determinístico.

Garantias (verificadas por testes de propriedade em ``tests/test_recon_properties.py`` e
``tests/test_recon_invariants.py``):

1. Todo registro de entrada (de ambos os lados) aparece em **exatamente um** grupo de
   resultado. Nada desaparece, nada é contado duas vezes, nenhum registro é reutilizado.
2. O resultado é determinístico: mesma entrada e configuração ⇒ mesma saída; permutar as
   linhas da entrada não muda a classificação nem o conteúdo dos grupos.
3. Ambiguidades (candidatos múltiplos, mais de uma combinação, limite de busca atingido)
   nunca são resolvidas automaticamente: viram ``in_review``.
4. Não há tolerância monetária implícita. A tolerância padrão é zero, e combinações 1:N/N:1
   exigem soma exata.
5. Em todo grupo: ``diferença = recebido − esperado`` e
   ``esperado = bruto − desconto − taxa − estorno``.
"""

from __future__ import annotations

import bisect
from collections import Counter, defaultdict
from collections.abc import Sequence
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Literal

from findesk.core.cancel import Progress
from findesk.core.dates import DateParseError, find_month_first_example, parse_date
from findesk.core.errors import ValidationError
from findesk.core.money import MoneyParseError, apply_percentage, parse_money
from findesk.ingestion.reader import Cell
from findesk.reconciliation.models import Group, ReconConfig, Record, SideMapping, Status

# Teto global de nós visitados pela busca de combinações (1:N e N:1) numa execução.
# Com o teto atingido, os registros restantes vão para revisão ("combination_limit").
GLOBAL_COMBINATION_BUDGET = 2_000_000

RecId = tuple[str, int]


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


def _reversal_values(config: ReconConfig) -> set[str]:
    return {v.strip().casefold() for v in config.reversal_values if v.strip()}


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
    reversal_values = _reversal_values(config)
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
            rec.discount = parse_money(get("discount"), style=mapping.money_style)
        except MoneyParseError:
            rec.errors.append("invalid_amount")

        if "invalid_amount" not in rec.errors:
            if is_left:
                rec.amount = _expected_amount(rec, config)
                if (
                    rec.gross is not None
                    and rec.fee is not None
                    and rec.net is not None
                    and rec.gross - (rec.discount or 0) - rec.fee != rec.net
                ):
                    rec.errors.append("fee_formula_mismatch")
            else:
                rec.amount = rec.gross if rec.gross is not None else rec.net
            if rec.amount is None:
                rec.errors.append("invalid_amount")
        if is_left:
            rec.rev_status = bool(rec.status) and rec.status.strip().casefold() in reversal_values  # type: ignore[union-attr]
            rec.rev_negative = config.negative_is_reversal and rec.amount is not None and rec.amount < 0
        records.append(rec)
    return records


def _expected_amount(rec: Record, config: ReconConfig) -> int | None:
    """Valor líquido esperado: líquido informado; senão (bruto − desconto) − taxa conforme a regra."""
    if rec.net is not None:
        return rec.net
    if rec.gross is None:
        return None
    base = rec.gross - (rec.discount or 0)
    fee = config.fee
    if fee.mode == "column":
        return base - (rec.fee or 0)
    if fee.mode == "percent":
        return base - apply_percentage(base, fee.percent_bps, rounding=fee.rounding) - fee.fixed_cents
    return base


def _identical(records: Sequence[Record]) -> bool:
    def sig(r: Record) -> tuple[object, ...]:
        return (r.amount, r.date, r.currency, r.description, r.counterparty, r.status, r.gross)

    first = sig(records[0])
    return all(sig(r) == first for r in records[1:])


def _days(a: datetime, b: datetime) -> int:
    """Dias de ``a`` até ``b`` (positivo se ``b`` é depois)."""
    return (b.date() - a.date()).days


def _currencies_conflict(records: Sequence[Record]) -> bool:
    return len({r.currency for r in records if r.currency}) > 1


def _within_window(anchor: Record, others: Sequence[Record], window: int) -> bool:
    """Registros sem data não limitam a janela (estratégia por identificador sem datas)."""
    if anchor.date is None:
        return True
    return all(r.date is None or abs(_days(anchor.date, r.date)) <= window for r in others)


def _set(
    g: Group, status: Status, reason: str, confidence: Literal["alta", "media", "baixa"] | None = None, rule: str | None = None
) -> Group:
    g.status, g.reason, g.confidence = status, reason, confidence
    if rule is not None:
        g.rule = rule
    return g


def _unmatched(g: Group, anchor: Record, config: ReconConfig, right_max_date: datetime | None) -> Group:
    """Pendente — ou ausente, se o prazo configurado já passou dentro do período coberto."""
    if config.missing_after_days and anchor.date is not None and right_max_date is not None:
        deadline = anchor.date + timedelta(days=config.missing_after_days)
        if right_max_date.date() >= deadline.date():
            return _set(g, Status.MISSING, "missing_past_deadline")
    return _set(g, Status.PENDING, "no_settlement")


def _compare_pair(g: Group, anchor: Record, right: Record, config: ReconConfig) -> Group:
    """Compara o esperado do grupo com um único repasse."""
    if _currencies_conflict(g.left + g.right):
        return _set(g, Status.IN_REVIEW, "currency_mismatch")
    diff = g.difference_cents
    if abs(diff) > config.amount_tolerance_cents:
        return _set(g, Status.AMOUNT_MISMATCH, "amount_differs", "alta")
    if config.strategy == "id_amount_date":
        assert anchor.date is not None and right.date is not None  # garantido por build_records
        delay = _days(anchor.date, right.date)
        if abs(delay) > config.date_tolerance_days:
            if config.late_settlement_days and config.date_tolerance_days < delay <= config.late_settlement_days:
                return _set(g, Status.LATE_SETTLEMENT, "late_settlement", "alta")
            return _set(g, Status.DATE_MISMATCH, "date_differs", "alta")
    return _set(g, Status.RECONCILED, "exact" if diff == 0 else "within_tolerance", "alta")


def _partial_parts(expected: int, rights: Sequence[Record], max_size: int) -> bool:
    """Repasses parciais: todos do mesmo sinal do esperado e soma ainda menor que ele."""
    if expected == 0 or len(rights) > max_size:
        return False
    sign = 1 if expected > 0 else -1
    amounts = [(r.amount or 0) * sign for r in rights]
    return all(a > 0 for a in amounts) and sum(amounts) < expected * sign


def _classify_key(lrecs: list[Record], rrecs: list[Record], config: ReconConfig, right_max_date: datetime | None) -> Group:
    split = config.split
    g = Group(Status.IN_REVIEW, "", lrecs, rrecs, rule=config.strategy, net_reversals=True)
    originals, entries, markers = g.roles()
    if not originals:  # só marcações de estorno: o próprio pagamento foi estornado
        g.rule = "reversal"
        if len(markers) > 1:
            return _set(g, Status.DUPLICATE, "duplicate_left" if _identical(markers) else "duplicate_key_left")
        if rrecs:
            return _set(g, Status.IN_REVIEW, "reversal_with_settlement")
        return _set(g, Status.REVERSED, "reversal")

    expected, actual = g.expected_cents, g.actual_cents
    if len(originals) > 1:
        if _identical(originals):
            return _set(g, Status.DUPLICATE, "duplicate_left")
        if split.many_to_one and rrecs:
            if len(rrecs) > 1:
                return _set(g, Status.IN_REVIEW, "many_to_many", "baixa", rule="merge_n1")
            if actual == expected:
                ok = (
                    len(originals) <= split.max_group_size
                    and not _currencies_conflict(lrecs + rrecs)
                    and _within_window(rrecs[0], originals, split.window_days)
                )
                if ok:
                    return _set(g, Status.RECONCILED, "batch_settlement", "media", rule="merge_n1")
                return _set(g, Status.IN_REVIEW, "batch_candidate", "media", rule="merge_n1")
        return _set(g, Status.DUPLICATE, "duplicate_key_left")

    anchor = originals[0]
    if entries:
        if expected < 0:
            return _set(g, Status.IN_REVIEW, "reversal_exceeds", rule="reversal")
        if expected == 0:
            g.rule = "reversal"
            if not rrecs:
                return _set(g, Status.REVERSED, "reversal_total")
            if actual == 0:
                return _set(g, Status.RECONCILED, "reversal_settled", "media")
            return _set(g, Status.IN_REVIEW, "reversal_with_settlement")

    if not rrecs:
        return _unmatched(g, anchor, config, right_max_date)
    if len(rrecs) == 1:
        _compare_pair(g, anchor, rrecs[0], config)
        if entries and g.status == Status.RECONCILED:
            g.reason = "reversal_partial"
        return g
    if _identical(rrecs):
        if split.one_to_many and actual == expected:
            return _set(g, Status.IN_REVIEW, "split_or_duplicate", "baixa", rule="split_1n")
        return _set(g, Status.DUPLICATE, "duplicate_right")
    if actual == expected:
        if not split.one_to_many:
            return _set(g, Status.IN_REVIEW, "split_candidate", "media")
        ok = (
            len(rrecs) <= split.max_group_size
            and not _currencies_conflict(lrecs + rrecs)
            and _within_window(anchor, rrecs, split.window_days)
        )
        if ok:
            return _set(g, Status.RECONCILED, "split_settlement", "media", rule="split_1n")
        return _set(g, Status.IN_REVIEW, "split_limit", "media", rule="split_1n")
    if split.one_to_many and not _currencies_conflict(lrecs + rrecs) and _partial_parts(expected, rrecs, split.max_group_size):
        return _set(g, Status.PARTIAL, "split_incomplete", "media", rule="split_1n")
    return _set(g, Status.IN_REVIEW, "multiple_candidates", "baixa")


def _reconcile_by_key(
    left: list[Record], right: list[Record], config: ReconConfig, progress: Progress, right_max_date: datetime | None
) -> list[Group]:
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
        if not lrecs:
            status, reason = Status.UNEXPECTED, "no_reference"
            if len(rrecs) > 1 and _identical(rrecs):
                status, reason = Status.DUPLICATE, "duplicate_right"
            groups.append(Group(status, reason, [], rrecs, rule=config.strategy))
            continue
        groups.append(_classify_key(lrecs, rrecs, config, right_max_date))
    progress.update("Comparando registros", total, total, force=True)
    return groups


class _UnionFind:
    def __init__(self) -> None:
        self.parent: dict[RecId, RecId] = {}

    def find(self, x: RecId) -> RecId:
        self.parent.setdefault(x, x)
        root = x
        while self.parent[root] != root:
            root = self.parent[root]
        while self.parent[x] != root:  # compressão de caminho
            self.parent[x], x = root, self.parent[x]
        return root

    def union(self, a: RecId, b: RecId) -> None:
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.parent[max(ra, rb)] = min(ra, rb)


def _rid(r: Record) -> RecId:
    return (r.side, r.idx)


def _window_pass(
    lefts: list[Record], rights: list[Record], lo: int, hi: int, progress: Progress, stage: str
) -> tuple[list[tuple[Record, Record]], list[tuple[list[Record], list[Record]]], list[Record], list[Record]]:
    """Pareia por (valor, moeda) com a data do repasse em ``[data + lo, data + hi]``.

    Só pares **mutuamente únicos** são aceitos. Candidatos múltiplos formam componentes
    conectados (revisão). Devolve (pares, componentes, sobras da referência, sobras da confirmação).
    """

    def bucketize(records: list[Record]) -> dict[tuple[int, str | None], tuple[list[int], list[Record]]]:
        buckets: dict[tuple[int, str | None], list[Record]] = defaultdict(list)
        for r in records:
            buckets[(r.amount, r.currency)].append(r)  # type: ignore[index]
        out: dict[tuple[int, str | None], tuple[list[int], list[Record]]] = {}
        for k, recs in buckets.items():
            recs.sort(key=lambda r: (r.date, r.idx))
            out[k] = ([r.date.toordinal() for r in recs], recs)  # type: ignore[union-attr]
        return out

    lb, rb = bucketize(lefts), bucketize(rights)
    uf = _UnionFind()
    left_count: dict[int, int] = {}
    right_count: dict[int, int] = defaultdict(int)
    left_single: dict[int, Record] = {}

    total = len(lefts)
    done = 0
    for bkey, (lords, lrecs) in lb.items():
        rords, rrecs = rb.get(bkey, ([], []))
        linked_upto = 0
        for lord, lrec in zip(lords, lrecs, strict=True):
            done += 1
            if done % 2000 == 0:
                progress.update(stage, done, total)
            a = bisect.bisect_left(rords, lord + lo)
            b = bisect.bisect_right(rords, lord + hi)
            left_count[lrec.idx] = b - a
            if b - a == 1:
                left_single[lrec.idx] = rrecs[a]
            if b > a:
                uf.union(("L", lrec.idx), ("R", rrecs[a].idx))
                for j in range(max(a, linked_upto), b - 1):
                    uf.union(("R", rrecs[j].idx), ("R", rrecs[j + 1].idx))
                linked_upto = max(linked_upto, b - 1)
                for j in range(a, b):
                    right_count[rrecs[j].idx] += 1
    progress.update(stage, total, total, force=True)

    pairs: list[tuple[Record, Record]] = []
    components: dict[RecId, tuple[list[Record], list[Record]]] = {}
    rest_left: list[Record] = []
    rest_right: list[Record] = []
    consumed: set[int] = set()
    for lrec in lefts:
        if left_count.get(lrec.idx, 0) == 0:
            rest_left.append(lrec)
            continue
        rrec = left_single.get(lrec.idx)
        if rrec is not None and right_count[rrec.idx] == 1:
            pairs.append((lrec, rrec))
            consumed.add(rrec.idx)
            continue
        components.setdefault(uf.find(("L", lrec.idx)), ([], []))[0].append(lrec)
    for rrec in rights:
        if rrec.idx in consumed:
            continue
        if right_count.get(rrec.idx, 0) == 0:
            rest_right.append(rrec)
            continue
        components.setdefault(uf.find(("R", rrec.idx)), ([], []))[1].append(rrec)
    return pairs, [components[k] for k in sorted(components)], rest_left, rest_right


def _subset_search(values: list[int], target: int, max_size: int, budget: int) -> tuple[list[tuple[int, ...]], int, bool]:
    """Procura subconjuntos (2..max_size itens) de ``values`` com soma exata ``target``.

    ``values`` são positivos e em ordem decrescente. Para na segunda solução (ambiguidade) ou
    quando ``budget`` nós forem visitados. Devolve (soluções, nós visitados, limite atingido).
    """
    n = len(values)
    neg = [-v for v in values]
    prefix = [0]
    for v in values:
        prefix.append(prefix[-1] + v)
    sols: list[tuple[int, ...]] = []
    state = {"nodes": 0, "exhausted": False}

    def rec(start: int, remaining: int, chosen: tuple[int, ...]) -> None:
        slots = max_size - len(chosen)
        i = bisect.bisect_left(neg, -remaining, lo=start)  # primeiro valor ≤ restante
        while i < n:
            if len(sols) >= 2 or state["exhausted"]:
                return
            if prefix[min(n, i + slots)] - prefix[i] < remaining:
                return  # nem os maiores valores restantes alcançam o alvo
            state["nodes"] += 1
            if state["nodes"] > budget:
                state["exhausted"] = True
                return
            v = values[i]
            if v == remaining:
                if chosen:
                    sols.append((*chosen, i))
            elif slots > 1:
                rec(i + 1, remaining - v, (*chosen, i))
            i += 1

    if target > 0 and n >= 2:
        rec(0, target, ())
    return sols, int(state["nodes"]), bool(state["exhausted"])


def _sign(v: int) -> int:
    return 1 if v > 0 else -1 if v < 0 else 0


def _combination_pass(
    lefts: list[Record], rights: list[Record], config: ReconConfig, progress: Progress
) -> tuple[list[Group], list[Record], list[Record]]:
    """Repasses parciais (1:N) e agrupados (N:1) entre sobras, com busca limitada.

    Uma combinação só é aceita se for a **única** do registro dono, se nenhum dos seus
    registros aparecer em outra combinação encontrada e se nenhum deles estiver no conjunto de
    candidatos de um registro ambíguo ou que estourou o limite. O resto vai para revisão.
    """
    split = config.split
    window = split.window_days

    def index(records: list[Record]) -> dict[tuple[str | None, int], tuple[list[int], list[Record]]]:
        buckets: dict[tuple[str | None, int], list[Record]] = defaultdict(list)
        for r in records:
            if r.date is not None and r.amount:
                buckets[(r.currency, _sign(r.amount))].append(r)
        out: dict[tuple[str | None, int], tuple[list[int], list[Record]]] = {}
        for k, recs in buckets.items():
            recs.sort(key=lambda r: (r.date, r.content(), r.idx))
            out[k] = ([r.date.toordinal() for r in recs], recs)  # type: ignore[union-attr]
        return out

    found: list[tuple[str, Record, list[list[Record]], str]] = []  # (tipo, dono, soluções, situação)
    contested: set[RecId] = set()
    used = 0

    def search(kind: str, owners: list[Record], pool_side: list[Record]) -> None:
        nonlocal used
        idx = index(pool_side)
        ordered = sorted(owners, key=lambda r: (r.content(), r.idx))
        for n, owner in enumerate(ordered, 1):
            if n % 500 == 0:
                progress.update("Buscando repasses parciais e agrupados", n, len(ordered))
            if owner.date is None or not owner.amount:
                continue
            ords, recs = idx.get((owner.currency, _sign(owner.amount)), ([], []))
            d = owner.date.toordinal()
            a, b = bisect.bisect_left(ords, d - window), bisect.bisect_right(ords, d + window)
            target = abs(owner.amount)
            pool = [r for r in recs[a:b] if abs(r.amount or 0) < target]
            if len(pool) < 2:
                continue
            pool.sort(key=lambda r: (-abs(r.amount or 0), r.content(), r.idx))
            budget = max(0, min(split.max_combinations, GLOBAL_COMBINATION_BUDGET - used))
            sols, nodes, exhausted = _subset_search([abs(r.amount or 0) for r in pool], target, split.max_group_size, budget)
            used += nodes
            if not sols and not exhausted:
                continue
            state = "limit" if exhausted else ("unique" if len(sols) == 1 else "ambiguous")
            found.append((kind, owner, [[pool[i] for i in s] for s in sols], state))
            if state != "unique":
                contested.add(_rid(owner))
                contested.update(_rid(r) for r in pool)

    if split.one_to_many:
        search("1n", lefts, rights)
    if split.many_to_one:
        search("n1", rights, lefts)

    occurrences: Counter[RecId] = Counter()
    for _kind, owner, sols, _state in found:
        for s in sols:
            occurrences[_rid(owner)] += 1
            occurrences.update(_rid(r) for r in s)

    groups: list[Group] = []
    taken: set[RecId] = set()
    uf = _UnionFind()
    review: dict[RecId, Record] = {}
    limit_ids: set[RecId] = set()
    for kind, owner, sols, state in found:
        if state == "unique":
            members = [owner, *sols[0]]
            if all(occurrences[_rid(r)] == 1 and _rid(r) not in contested for r in members):
                parts = sorted(sols[0], key=lambda r: r.idx)
                if kind == "1n":
                    groups.append(Group(Status.RECONCILED, "split_settlement", [owner], parts, "media", rule="split_1n"))
                else:
                    groups.append(Group(Status.RECONCILED, "batch_settlement", parts, [owner], "media", rule="merge_n1"))
                taken.update(_rid(r) for r in members)
                continue
        if state == "limit":
            limit_ids.add(_rid(owner))
        review[_rid(owner)] = owner
        uf.find(_rid(owner))
        for s in sols:
            for r in s:
                review[_rid(r)] = r
                uf.union(_rid(owner), _rid(r))

    components: dict[RecId, list[Record]] = defaultdict(list)
    for rid, rec in review.items():
        if rid not in taken:
            components[uf.find(rid)].append(rec)
    for root in sorted(components):
        members = components[root]
        ls = sorted((r for r in members if r.side == "L"), key=lambda r: r.idx)
        rs = sorted((r for r in members if r.side == "R"), key=lambda r: r.idx)
        reason = "combination_limit" if any(_rid(r) in limit_ids for r in members) else "ambiguous_combination"
        rule = "split_1n" if len(ls) <= len(rs) else "merge_n1"
        groups.append(Group(Status.IN_REVIEW, reason, ls, rs, "baixa", rule=rule))
        taken.update(_rid(r) for r in members)
    return groups, [r for r in lefts if _rid(r) not in taken], [r for r in rights if _rid(r) not in taken]


def _reconcile_by_amount_date(
    left: list[Record], right: list[Record], config: ReconConfig, progress: Progress, right_max_date: datetime | None
) -> list[Group]:
    """Correspondência por valor e janela de datas (sem identificador).

    1. pares mutuamente únicos dentro da tolerância de data → conciliado;
    2. (opcional) pares mutuamente únicos com repasse depois da janela, até o limite de atraso → liquidação atrasada;
    3. (opcional) combinações únicas 1:N / N:1 → conciliado (regra registrada);
    4. sobras → pendente/ausente ou inesperado. Toda ambiguidade → revisão.
    """
    tol = config.date_tolerance_days
    groups: list[Group] = []
    active: list[Record] = []
    for rec in left:
        if rec.rev_status:
            groups.append(Group(Status.REVERSED, "reversal", [rec], [], rule="reversal"))
        else:
            active.append(rec)

    pairs, comps, rest_l, rest_r = _window_pass(active, right, -tol, tol, progress, "Comparando por valor e data")
    for lrec, rrec in pairs:
        assert lrec.date is not None and rrec.date is not None
        conf: Literal["alta", "media"] = "alta" if lrec.date.date() == rrec.date.date() else "media"
        groups.append(Group(Status.RECONCILED, "exact", [lrec], [rrec], conf, rule="amount_date"))
    for ls, rs in comps:
        groups.append(Group(Status.IN_REVIEW, "ambiguous_candidates", ls, rs, "baixa", rule="amount_date"))

    if config.late_settlement_days and rest_l and rest_r:
        pairs, comps, rest_l, rest_r = _window_pass(
            rest_l, rest_r, tol + 1, config.late_settlement_days, progress, "Procurando liquidações atrasadas"
        )
        for lrec, rrec in pairs:
            groups.append(Group(Status.LATE_SETTLEMENT, "late_settlement", [lrec], [rrec], "media", rule="amount_date_late"))
        for ls, rs in comps:
            groups.append(Group(Status.IN_REVIEW, "ambiguous_late_candidates", ls, rs, "baixa", rule="amount_date_late"))

    if (config.split.one_to_many or config.split.many_to_one) and rest_l and rest_r:
        extra, rest_l, rest_r = _combination_pass(rest_l, rest_r, config, progress)
        groups.extend(extra)

    for lrec in rest_l:
        groups.append(_unmatched(Group(Status.PENDING, "", [lrec], [], rule="amount_date"), lrec, config, right_max_date))
    for rrec in rest_r:
        groups.append(Group(Status.UNEXPECTED, "no_reference", [], [rrec], rule="amount_date"))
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
            groups.append(Group(Status.IN_REVIEW, rec.errors[0], [rec], [], rule="validation"))
        else:
            valid_left.append(rec)
    for rec in right:
        if rec.errors:
            groups.append(Group(Status.IN_REVIEW, rec.errors[0], [], [rec], rule="validation"))
        else:
            valid_right.append(rec)

    dates = [r.date for r in valid_right if r.date is not None]
    right_max_date = max(dates) if dates else None
    if config.strategy == "amount_date":
        groups.extend(_reconcile_by_amount_date(valid_left, valid_right, config, progress, right_max_date))
    else:
        groups.extend(_reconcile_by_key(valid_left, valid_right, config, progress, right_max_date))

    for g in groups:
        g.left.sort(key=lambda r: r.idx)
        g.right.sort(key=lambda r: r.idx)

    def sort_key(g: Group) -> tuple[int, int]:
        first = g.left[0] if g.left else g.right[0]
        return (0 if g.left else 1, first.idx)

    groups.sort(key=sort_key)
    return groups
