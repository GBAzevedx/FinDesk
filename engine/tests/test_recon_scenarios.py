"""Cenários da revisão 2 do motor: 1:N, N:1, ambiguidade, estornos, atraso, ausência, tolerância."""

from __future__ import annotations

from typing import Any

import pytest

from findesk.reconciliation.engine import build_records, reconcile
from findesk.reconciliation.models import FeeRule, Group, ReconConfig, SideMapping, SplitRule, Status

L_COLS = ["id", "data", "valor", "taxa", "desconto", "status"]
R_COLS = ["id", "data", "valor"]


def cfg(**kw: Any) -> ReconConfig:
    strategy = kw.get("strategy", "id_amount")
    base = {"date": "data", "amount": "valor"}
    if strategy != "amount_date":
        base["key"] = "id"
    left_cols = kw.pop("left_cols", {**base, "status": "status"})
    right_cols = kw.pop("right_cols", dict(base))
    return ReconConfig(left=SideMapping(dataset_id=1, columns=left_cols), right=SideMapping(dataset_id=2, columns=right_cols), **kw)


def run(c: ReconConfig, lrows: list[list[str]], rrows: list[list[str]]) -> list[Group]:
    groups = reconcile(build_records("L", L_COLS, lrows, c.left, c), build_records("R", R_COLS, rrows, c.right, c), c)
    lseen = sorted(r.idx for g in groups for r in g.left)
    rseen = sorted(r.idx for g in groups for r in g.right)
    assert lseen == list(range(len(lrows))) and rseen == list(range(len(rrows)))  # cada registro em exatamente um grupo
    return groups


def L(id_: str, data: str, valor: str, taxa: str = "", desconto: str = "", status: str = "") -> list[str]:
    return [id_, data, valor, taxa, desconto, status]


def R(id_: str, data: str, valor: str) -> list[str]:
    return [id_, data, valor]


def only(groups: list[Group], status: Status) -> list[Group]:
    return [g for g in groups if g.status == status]


# ------------------------------------------------------------------ 1:N e N:1 por valor+data
AD = {"strategy": "amount_date", "date_tolerance_days": 1}


def test_one_to_many_unique_combination_is_reconciled_with_rule() -> None:
    c = cfg(**AD, split=SplitRule(one_to_many=True, window_days=5))
    groups = run(c, [L("", "01/03/2025", "100,00")], [R("", "02/03/2025", "60,00"), R("", "04/03/2025", "40,00")])
    assert len(groups) == 1
    g = groups[0]
    assert g.status == Status.RECONCILED and g.reason == "split_settlement" and g.rule == "split_1n"
    assert g.expected_cents == 10000 and g.actual_cents == 10000 and len(g.right) == 2 and g.confidence == "media"


def test_one_to_many_disabled_by_default() -> None:
    groups = run(cfg(**AD), [L("", "01/03/2025", "100,00")], [R("", "02/03/2025", "60,00"), R("", "04/03/2025", "40,00")])
    assert {g.status for g in groups} == {Status.PENDING, Status.UNEXPECTED}


def test_many_to_one_unique_combination() -> None:
    c = cfg(**AD, split=SplitRule(many_to_one=True, window_days=3))
    groups = run(
        c, [L("", "01/03/2025", "30,00"), L("", "02/03/2025", "20,00"), L("", "02/03/2025", "7,00")], [R("", "03/03/2025", "50,00")]
    )
    batch = only(groups, Status.RECONCILED)
    assert len(batch) == 1 and batch[0].reason == "batch_settlement" and batch[0].rule == "merge_n1"
    assert sorted(r.amount for r in batch[0].left) == [2000, 3000]  # type: ignore[type-var]
    assert only(groups, Status.PENDING)[0].left[0].amount == 700


def test_ambiguous_combination_goes_to_manual_review() -> None:
    """100 = 60+40 = 60+40' : duas combinações possíveis ⇒ nada é escolhido."""
    c = cfg(**AD, split=SplitRule(one_to_many=True, window_days=5))
    groups = run(
        c, [L("", "01/03/2025", "100,00")], [R("", "02/03/2025", "60,00"), R("", "03/03/2025", "40,00"), R("", "04/03/2025", "40,00")]
    )
    assert not only(groups, Status.RECONCILED)
    review = only(groups, Status.IN_REVIEW)
    assert len(review) == 1 and review[0].reason == "ambiguous_combination"
    assert len(review[0].left) == 1 and len(review[0].right) == 3


def test_conflicting_unique_solutions_are_not_chosen() -> None:
    """Duas referências de 100 disputam os mesmos repasses: cada uma tem solução única, mas em conflito."""
    c = cfg(**AD, split=SplitRule(one_to_many=True, window_days=5))
    groups = run(
        c, [L("", "01/03/2025", "100,00"), L("", "01/03/2025", "100,00")], [R("", "02/03/2025", "70,00"), R("", "02/03/2025", "30,00")]
    )
    assert not only(groups, Status.RECONCILED)
    assert sum(len(g.left) for g in only(groups, Status.IN_REVIEW)) == 2


def test_combination_budget_exhausted_goes_to_review() -> None:
    c = cfg(**AD, split=SplitRule(one_to_many=True, window_days=10, max_group_size=6, max_combinations=100))
    # 20 repasses entre 10,01 e 10,20: o limite superior permite explorar, mas nenhuma soma dá 59,99.
    rights = [R("", "02/03/2025", f"10,{i:02d}") for i in range(1, 21)]
    groups = run(c, [L("", "01/03/2025", "59,99")], rights)
    review = only(groups, Status.IN_REVIEW)
    assert len(review) == 1 and review[0].reason == "combination_limit" and review[0].left


def test_combination_respects_window_and_size() -> None:
    c = cfg(**AD, split=SplitRule(one_to_many=True, window_days=2, max_group_size=2))
    # 40 fora da janela; 3 partes excedem o tamanho máximo
    groups = run(c, [L("", "01/03/2025", "100,00")], [R("", "02/03/2025", "60,00"), R("", "10/03/2025", "40,00")])
    assert {g.status for g in groups} == {Status.PENDING, Status.UNEXPECTED}
    groups = run(
        c, [L("", "01/03/2025", "100,00")], [R("", "02/03/2025", "50,00"), R("", "02/03/2025", "30,00"), R("", "02/03/2025", "20,00")]
    )
    assert not only(groups, Status.RECONCILED)


# ------------------------------------------------------------------ 1:N e N:1 por chave
def test_key_split_settlement_when_enabled() -> None:
    lrows, rrows = [L("A", "01/03/2025", "100,00")], [R("A", "02/03/2025", "60,00"), R("A", "03/03/2025", "40,00")]
    assert run(cfg(), lrows, rrows)[0].reason == "split_candidate"  # padrão: só sugestão
    g = run(cfg(split=SplitRule(one_to_many=True)), lrows, rrows)[0]
    assert g.status == Status.RECONCILED and g.reason == "split_settlement"
    g = run(cfg(split=SplitRule(one_to_many=True, window_days=0)), lrows, rrows)[0]
    assert g.status == Status.IN_REVIEW and g.reason == "split_limit"


def test_key_partial_settlement_incomplete() -> None:
    g = run(
        cfg(split=SplitRule(one_to_many=True)),
        [L("A", "01/03/2025", "100,00")],
        [R("A", "02/03/2025", "30,00"), R("A", "03/03/2025", "20,00")],
    )[0]
    assert g.status == Status.PARTIAL and g.reason == "split_incomplete" and g.difference_cents == -5000


def test_key_identical_parts_summing_expected_are_ambiguous() -> None:
    lrows, rrows = [L("A", "01/03/2025", "100,00")], [R("A", "02/03/2025", "50,00"), R("A", "02/03/2025", "50,00")]
    assert run(cfg(), lrows, rrows)[0].status == Status.DUPLICATE
    g = run(cfg(split=SplitRule(one_to_many=True)), lrows, rrows)[0]
    assert g.status == Status.IN_REVIEW and g.reason == "split_or_duplicate"


def test_key_batch_settlement() -> None:
    lrows = [L("P1", "01/03/2025", "30,00"), L("P1", "02/03/2025", "70,00")]
    rrows = [R("P1", "03/03/2025", "100,00")]
    assert run(cfg(), lrows, rrows)[0].reason == "duplicate_key_left"
    g = run(cfg(split=SplitRule(many_to_one=True)), lrows, rrows)[0]
    assert g.status == Status.RECONCILED and g.reason == "batch_settlement" and len(g.left) == 2


# ------------------------------------------------------------------ duplicidade × mesmo valor
def test_same_amount_legit_payments_are_not_duplicates() -> None:
    groups = run(
        cfg(),
        [L("A", "01/03/2025", "50,00"), L("B", "01/03/2025", "50,00")],
        [R("A", "01/03/2025", "50,00"), R("B", "01/03/2025", "50,00")],
    )
    assert [g.status for g in groups] == [Status.RECONCILED, Status.RECONCILED]
    c = cfg(strategy="amount_date")
    groups = run(
        c, [L("", "01/03/2025", "50,00"), L("", "01/03/2025", "50,00")], [R("", "01/03/2025", "50,00"), R("", "01/03/2025", "50,00")]
    )
    assert all(g.status != Status.DUPLICATE for g in groups)
    assert groups[0].status == Status.IN_REVIEW and groups[0].reason == "ambiguous_candidates"


def test_true_duplicate_requires_same_key() -> None:
    groups = run(cfg(), [L("A", "01/03/2025", "50,00"), L("A", "01/03/2025", "50,00")], [R("A", "01/03/2025", "50,00")])
    assert groups[0].status == Status.DUPLICATE and groups[0].reason == "duplicate_left"


# ------------------------------------------------------------------ estornos
def test_partial_reversal_by_type_column() -> None:
    lrows = [L("A", "01/03/2025", "100,00"), L("A", "05/03/2025", "30,00", status="Estorno")]
    g = run(cfg(), lrows, [R("A", "06/03/2025", "70,00")])[0]
    assert g.status == Status.RECONCILED and g.reason == "reversal_partial"
    b = g.breakdown
    assert (b.gross, b.reversal, b.expected) == (10000, 3000, 7000)


def test_partial_reversal_by_negative_amount_option() -> None:
    lrows = [L("A", "01/03/2025", "100,00"), L("A", "05/03/2025", "-30,00")]
    assert run(cfg(), lrows, [R("A", "06/03/2025", "70,00")])[0].status == Status.DUPLICATE  # sem a opção
    g = run(cfg(negative_is_reversal=True), lrows, [R("A", "06/03/2025", "70,00")])[0]
    assert g.status == Status.RECONCILED and g.reason == "reversal_partial" and g.expected_cents == 7000


def test_total_reversal_entries_and_marker() -> None:
    lrows = [L("A", "01/03/2025", "100,00"), L("A", "05/03/2025", "100,00", status="estornado")]
    g = run(cfg(), lrows, [])[0]
    assert g.status == Status.REVERSED and g.reason == "reversal_total" and g.expected_cents == 0
    g = run(cfg(), lrows, [R("A", "02/03/2025", "100,00"), R("A", "06/03/2025", "-100,00")])[0]
    assert g.status == Status.RECONCILED and g.reason == "reversal_settled"
    g = run(cfg(), [L("B", "01/03/2025", "80,00", status="Estornado")], [])[0]
    assert g.status == Status.REVERSED and g.expected_cents == 0 and g.breakdown.reversal == 8000


def test_reversal_exceeding_payment_goes_to_review() -> None:
    g = run(cfg(), [L("A", "01/03/2025", "100,00"), L("A", "05/03/2025", "130,00", status="estorno")], [])[0]
    assert g.status == Status.IN_REVIEW and g.reason == "reversal_exceeds"


def test_partial_reversal_with_wrong_settlement_is_divergence() -> None:
    g = run(cfg(), [L("A", "01/03/2025", "100,00"), L("A", "05/03/2025", "30,00", status="estorno")], [R("A", "06/03/2025", "100,00")])[0]
    assert g.status == Status.AMOUNT_MISMATCH and g.difference_cents == 3000


# ------------------------------------------------------------------ liquidação atrasada e ausência
def test_late_settlement_key_strategy() -> None:
    c = cfg(strategy="id_amount_date", date_tolerance_days=2, late_settlement_days=10)
    assert run(c, [L("A", "01/03/2025", "10,00")], [R("A", "03/03/2025", "10,00")])[0].status == Status.RECONCILED
    g = run(c, [L("A", "01/03/2025", "10,00")], [R("A", "08/03/2025", "10,00")])[0]
    assert g.status == Status.LATE_SETTLEMENT and g.reason == "late_settlement"
    assert run(c, [L("A", "01/03/2025", "10,00")], [R("A", "20/03/2025", "10,00")])[0].status == Status.DATE_MISMATCH
    assert run(c, [L("A", "10/03/2025", "10,00")], [R("A", "01/03/2025", "10,00")])[0].status == Status.DATE_MISMATCH  # antes não é atraso


def test_late_settlement_amount_date_strategy() -> None:
    c = cfg(strategy="amount_date", date_tolerance_days=1, late_settlement_days=15)
    groups = run(
        c, [L("", "01/03/2025", "10,00"), L("", "01/03/2025", "20,00")], [R("", "02/03/2025", "10,00"), R("", "12/03/2025", "20,00")]
    )
    assert [g.status for g in groups] == [Status.RECONCILED, Status.LATE_SETTLEMENT]
    assert groups[1].rule == "amount_date_late"


def test_late_settlement_requires_date_strategy_and_limit_above_tolerance() -> None:
    with pytest.raises(ValueError, match="estratégia com data"):
        cfg(late_settlement_days=5)
    with pytest.raises(ValueError, match="maior que a tolerância"):
        cfg(strategy="id_amount_date", date_tolerance_days=5, late_settlement_days=5)


def test_missing_after_deadline_vs_pending() -> None:
    c = cfg(strategy="id_amount_date", missing_after_days=10)
    lrows = [L("A", "01/03/2025", "10,00"), L("B", "25/03/2025", "10,00"), L("Z", "01/03/2025", "5,00")]
    groups = {g.left[0].key: g for g in run(c, lrows, [R("Z", "01/03/2025", "5,00"), R("X", "30/03/2025", "1,00")]) if g.left}
    assert groups["a"].status == Status.MISSING and groups["a"].reason == "missing_past_deadline"
    assert groups["b"].status == Status.PENDING  # o prazo ainda não passou dentro do período coberto


# ------------------------------------------------------------------ taxas, descontos e tolerância
def test_percent_fee_with_discount_and_rounding() -> None:
    c = cfg(
        left_cols={"key": "id", "amount": "valor", "discount": "desconto"}, fee=FeeRule(mode="percent", percent_bps=299, fixed_cents=35)
    )
    # base 100,00 − 10,00 = 90,00; 2,99% = 2,691 → 2,69 (meio para cima); − 0,35 ⇒ 86,96
    g = run(c, [L("A", "01/03/2025", "100,00", desconto="10,00")], [R("A", "01/03/2025", "86,96")])[0]
    assert g.status == Status.RECONCILED
    b = g.breakdown
    assert (b.gross, b.discount, b.fee, b.expected) == (10000, 1000, 304, 8696)


def test_half_up_rounding_on_exact_half_cent() -> None:
    c = cfg(left_cols={"key": "id", "amount": "valor"}, fee=FeeRule(mode="percent", percent_bps=50))
    # 1,00 × 0,5% = 0,005 → 0,01 (ROUND_HALF_UP) ⇒ 0,99
    assert run(c, [L("A", "01/03/2025", "1,00")], [R("A", "01/03/2025", "0,99")])[0].status == Status.RECONCILED
    c2 = cfg(left_cols={"key": "id", "amount": "valor"}, fee=FeeRule(mode="percent", percent_bps=50, rounding="half_even"))
    assert run(c2, [L("A", "01/03/2025", "1,00")], [R("A", "01/03/2025", "1,00")])[0].status == Status.RECONCILED


def test_zero_tolerance_never_reconciles_different_amounts() -> None:
    for diff in ("10,01", "9,99"):
        g = run(cfg(), [L("A", "01/03/2025", "10,00")], [R("A", "01/03/2025", diff)])[0]
        assert g.status == Status.AMOUNT_MISMATCH


def test_signs_are_preserved() -> None:
    g = run(cfg(), [L("A", "01/03/2025", "-50,00")], [R("A", "01/03/2025", "50,00")])[0]
    assert g.status == Status.AMOUNT_MISMATCH and g.expected_cents == -5000 and g.difference_cents == 10000
