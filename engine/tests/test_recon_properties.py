"""Testes baseados em propriedades das invariantes financeiras (Hypothesis)."""

from collections import Counter

from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from findesk.core.money import format_brl
from findesk.reconciliation.engine import build_records, reconcile
from findesk.reconciliation.models import FeeRule, ReconConfig, SideMapping, Status

COLS = ["id", "data", "valor", "taxa", "status"]

keys = st.sampled_from(["A", "B", "C", "D", "E", "F", "G", ""])
days = st.integers(min_value=1, max_value=28)
cents = st.integers(min_value=-500_00, max_value=2_000_00)
fees = st.one_of(st.just(""), st.integers(min_value=0, max_value=50_00).map(format_brl))
statuses = st.sampled_from(["", "", "", "estornado"])
amount_text = st.one_of(cents.map(format_brl), st.sampled_from(["", "abc", "1,234"]))

row = st.tuples(keys, days, amount_text, fees, statuses).map(lambda t: [t[0], f"{t[1]:02d}/01/2025", t[2], t[3], t[4]])
rows = st.lists(row, max_size=40)
strategy = st.sampled_from(["id_amount", "id_amount_date", "amount_date"])


def make_config(strat: str, tol_days: int, fee_mode: str) -> ReconConfig:
    cols = {"date": "data", "amount": "valor", "status": "status"}
    if strat != "amount_date":
        cols["key"] = "id"
    left_cols = dict(cols)
    if fee_mode == "column":
        left_cols["fee"] = "taxa"
    return ReconConfig(
        strategy=strat,  # type: ignore[arg-type]
        left=SideMapping(dataset_id=1, columns=left_cols),
        right=SideMapping(dataset_id=2, columns=cols),
        fee=FeeRule(mode=fee_mode),  # type: ignore[arg-type]
        date_tolerance_days=tol_days,
    )


@settings(max_examples=300, suppress_health_check=[HealthCheck.too_slow], deadline=None)
@given(rows, rows, strategy, st.integers(min_value=0, max_value=5), st.sampled_from(["none", "column"]))
def test_invariants(lrows, rrows, strat, tol, fee_mode) -> None:  # type: ignore[no-untyped-def]
    cfg = make_config(strat, tol, fee_mode)
    left = build_records("L", COLS, lrows, cfg.left, cfg)
    right = build_records("R", COLS, rrows, cfg.right, cfg)
    groups = reconcile(left, right, cfg)

    # 1. Nenhum registro desaparece e nenhum é contado duas vezes.
    lseen = Counter(r.idx for g in groups for r in g.left)
    rseen = Counter(r.idx for g in groups for r in g.right)
    assert sorted(lseen) == list(range(len(lrows))) and all(v == 1 for v in lseen.values())
    assert sorted(rseen) == list(range(len(rrows))) and all(v == 1 for v in rseen.values())

    # 2. A soma das categorias corresponde ao universo analisado.
    by_status = Counter(g.status for g in groups)
    assert sum(by_status.values()) == len(groups)
    assert sum(len(g.left) + len(g.right) for g in groups) == len(lrows) + len(rrows)

    # 3. Nenhum grupo vazio; diferença coerente com esperado/recebido.
    for g in groups:
        assert g.left or g.right
        assert g.difference_cents == g.actual_cents - g.expected_cents
        if g.status == Status.RECONCILED:
            # Revisão 2: lançamentos de estorno com a mesma chave acompanham o original (estorno parcial)
            # e um estorno total pode ser anulado por repasse + débito na confirmação.
            originals, _entries, markers = g.roles()
            assert len(originals) == 1 and not markers
            assert len(g.right) == 1 or g.reason == "reversal_settled"
            assert abs(g.difference_cents) <= cfg.amount_tolerance_cents
        if g.status == Status.PENDING:
            assert g.right == []
        if g.status == Status.UNEXPECTED:
            assert g.left == []

    # 4. Determinismo: reprocessar produz exatamente o mesmo resultado.
    again = reconcile(build_records("L", COLS, lrows, cfg.left, cfg), build_records("R", COLS, rrows, cfg.right, cfg), cfg)
    assert [(g.status, g.reason, [r.idx for r in g.left], [r.idx for r in g.right]) for g in groups] == [
        (g.status, g.reason, [r.idx for r in g.left], [r.idx for r in g.right]) for g in again
    ]


@settings(max_examples=200, deadline=None)
@given(st.lists(st.tuples(cents, st.integers(min_value=0, max_value=50_00)), min_size=1, max_size=30))
def test_gross_fee_net_formula(pairs) -> None:  # type: ignore[no-untyped-def]
    """Esperado = bruto − taxa, exatamente, para qualquer combinação."""
    cfg = make_config("id_amount", 0, "column")
    lrows = [[f"K{i}", "01/01/2025", format_brl(g), format_brl(f), ""] for i, (g, f) in enumerate(pairs)]
    rrows = [[f"K{i}", "01/01/2025", format_brl(g - f), "", ""] for i, (g, f) in enumerate(pairs)]
    groups = reconcile(build_records("L", COLS, lrows, cfg.left, cfg), build_records("R", COLS, rrows, cfg.right, cfg), cfg)
    assert all(g.status == Status.RECONCILED for g in groups)
    assert len(groups) == len(pairs)
