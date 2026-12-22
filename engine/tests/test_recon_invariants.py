"""Invariantes financeiras da revisão 2 (Hypothesis), com todas as opções do motor ligadas."""

from __future__ import annotations

import random
from collections import Counter
from typing import Any

from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from findesk.core.money import format_brl
from findesk.reconciliation.engine import build_records, reconcile
from findesk.reconciliation.models import FeeRule, Group, ReconConfig, SideMapping, SplitRule, Status

COLS = ["id", "data", "valor", "taxa", "status"]
keys = st.sampled_from(["A", "B", "C", "D", "E", ""])
days = st.integers(min_value=1, max_value=28)
cents = st.integers(min_value=-300_00, max_value=300_00)
small = st.sampled_from([10_00, 20_00, 30_00, 50_00, 60_00, 40_00, 100_00, -10_00])
amount = st.one_of(cents, small).map(format_brl)
fees = st.one_of(st.just(""), st.integers(min_value=0, max_value=5_00).map(format_brl))
statuses = st.sampled_from(["", "", "", "estorno"])
row = st.tuples(keys, days, amount, fees, statuses).map(lambda t: [t[0], f"{t[1]:02d}/02/2025", t[2], t[3], t[4]])
rows = st.lists(row, max_size=25)


def make(strategy: str, tol_days: int, tol_cents: int, split: bool, neg: bool, late: int, fee_mode: str) -> ReconConfig:
    cols = {"date": "data", "amount": "valor", "status": "status"}
    if strategy != "amount_date":
        cols["key"] = "id"
    lcols = dict(cols)
    if fee_mode == "column":
        lcols["fee"] = "taxa"
    return ReconConfig(
        strategy=strategy,  # type: ignore[arg-type]
        left=SideMapping(dataset_id=1, columns=lcols),
        right=SideMapping(dataset_id=2, columns=cols),
        fee=FeeRule(mode=fee_mode),  # type: ignore[arg-type]
        date_tolerance_days=tol_days,
        amount_tolerance_cents=tol_cents,
        split=SplitRule(one_to_many=split, many_to_one=split, window_days=5, max_group_size=3, max_combinations=500),
        negative_is_reversal=neg,
        late_settlement_days=(tol_days + late) if late and strategy != "id_amount" else 0,
        missing_after_days=10 if strategy != "id_amount" else 0,
    )


configs = st.builds(
    make,
    st.sampled_from(["id_amount", "id_amount_date", "amount_date"]),
    st.integers(min_value=0, max_value=3),
    st.sampled_from([0, 0, 0, 1, 50]),
    st.booleans(),
    st.booleans(),
    st.sampled_from([0, 4]),
    st.sampled_from(["none", "column"]),
)


def run(c: ReconConfig, lrows: list[list[str]], rrows: list[list[str]]) -> list[Group]:
    return reconcile(build_records("L", COLS, lrows, c.left, c), build_records("R", COLS, rrows, c.right, c), c)


def signature(groups: list[Group], lrows: list[list[str]], rrows: list[list[str]]) -> Counter[Any]:
    """Resultado em termos de conteúdo (independe da posição das linhas)."""
    return Counter(
        (
            g.status,
            g.reason,
            tuple(sorted(tuple(lrows[r.idx]) for r in g.left)),
            tuple(sorted(tuple(rrows[r.idx]) for r in g.right)),
            g.expected_cents,
            g.actual_cents,
        )
        for g in groups
    )


@settings(max_examples=400, suppress_health_check=[HealthCheck.too_slow], deadline=None)
@given(rows, rows, configs, st.randoms(use_true_random=False))
def test_financial_invariants(lrows: list[list[str]], rrows: list[list[str]], c: ReconConfig, rnd: random.Random) -> None:
    groups = run(c, lrows, rrows)
    right_records = build_records("R", COLS, rrows, c.right, c)

    # 1. cada registro em exatamente um grupo; nenhum reutilizado
    lseen = Counter(r.idx for g in groups for r in g.left)
    rseen = Counter(r.idx for g in groups for r in g.right)
    assert sorted(lseen) == list(range(len(lrows))) and set(lseen.values()) <= {1}
    assert sorted(rseen) == list(range(len(rrows))) and set(rseen.values()) <= {1}

    # 2. soma por lado preservada e identidade da composição
    assert sum(g.actual_cents for g in groups) == sum(r.amount or 0 for r in right_records)
    for g in groups:
        b = g.breakdown
        assert g.expected_cents == b.gross - b.discount - b.fee - b.reversal
        assert g.difference_cents == g.actual_cents - g.expected_cents
        assert g.left or g.right
        # 3. tolerância (zero por padrão) nunca concilia valores diferentes além dela
        if g.status in (Status.RECONCILED, Status.LATE_SETTLEMENT):
            assert abs(g.difference_cents) <= c.amount_tolerance_cents
            if g.reason in ("split_settlement", "batch_settlement", "exact", "reversal_settled"):
                assert g.difference_cents == 0
        if g.status in (Status.PENDING, Status.MISSING):
            assert g.right == []
        if g.status == Status.UNEXPECTED:
            assert g.left == []
        # duplicidade exige mesma chave
        if g.status == Status.DUPLICATE:
            assert len({r.key for r in g.left + g.right}) == 1

    # 4. determinismo e invariância por permutação da entrada
    lp = list(range(len(lrows)))
    rp = list(range(len(rrows)))
    rnd.shuffle(lp)
    rnd.shuffle(rp)
    lrows2 = [lrows[i] for i in lp]
    rrows2 = [rrows[i] for i in rp]
    assert signature(run(c, lrows2, rrows2), lrows2, rrows2) == signature(groups, lrows, rrows)
    assert signature(run(c, lrows, rrows), lrows, rrows) == signature(groups, lrows, rrows)


@settings(max_examples=200, deadline=None)
@given(
    st.lists(st.tuples(st.integers(min_value=1, max_value=100_000), st.integers(min_value=-500, max_value=500)), min_size=1, max_size=30)
)
def test_zero_tolerance_never_reconciles_different_values(pairs: list[tuple[int, int]]) -> None:
    c = make("id_amount", 0, 0, False, False, 0, "none")
    lrows = [[f"K{i}", "01/02/2025", format_brl(v), "", ""] for i, (v, _d) in enumerate(pairs)]
    rrows = [[f"K{i}", "01/02/2025", format_brl(v + d), "", ""] for i, (v, d) in enumerate(pairs)]
    for g in run(c, lrows, rrows):
        assert (g.status == Status.RECONCILED) == (g.difference_cents == 0)
