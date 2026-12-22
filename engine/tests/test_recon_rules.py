"""Regras de conciliação: casos de borda e estratégias."""

from findesk.reconciliation.engine import build_records, reconcile
from findesk.reconciliation.models import FeeRule, ReconConfig, SideMapping, Status

L_COLS = ["id", "data", "valor", "taxa", "liquido", "status", "moeda"]
R_COLS = ["id", "data", "valor", "moeda"]


def cfg(**kw) -> ReconConfig:  # type: ignore[no-untyped-def]
    left_cols = kw.pop("left_cols", {"key": "id", "date": "data", "amount": "valor"})
    right_cols = kw.pop("right_cols", {"key": "id", "date": "data", "amount": "valor"})
    return ReconConfig(left=SideMapping(dataset_id=1, columns=left_cols), right=SideMapping(dataset_id=2, columns=right_cols), **kw)


def run(c: ReconConfig, lrows: list[list[str]], rrows: list[list[str]]):  # type: ignore[no-untyped-def]
    left = build_records("L", L_COLS, lrows, c.left, c)
    right = build_records("R", R_COLS, rrows, c.right, c)
    return reconcile(left, right, c)


def L(id_: str, data: str, valor: str, taxa: str = "", liquido: str = "", status: str = "", moeda: str = "") -> list[str]:
    return [id_, data, valor, taxa, liquido, status, moeda]


def R(id_: str, data: str, valor: str, moeda: str = "") -> list[str]:
    return [id_, data, valor, moeda]


def test_unexpected_right_record() -> None:
    groups = run(cfg(), [L("1", "01/01/2025", "10,00")], [R("1", "01/01/2025", "10,00"), R("X", "01/01/2025", "5,00")])
    assert [g.status for g in groups] == [Status.RECONCILED, Status.UNEXPECTED]


def test_duplicate_left_key_goes_to_review() -> None:
    groups = run(cfg(), [L("1", "01/01/2025", "10,00"), L("1", "01/01/2025", "10,00")], [R("1", "01/01/2025", "10,00")])
    assert len(groups) == 1 and groups[0].status == Status.DUPLICATE and groups[0].reason == "duplicate_left"
    assert len(groups[0].left) == 2 and len(groups[0].right) == 1


def test_split_settlement_is_only_a_suggestion() -> None:
    groups = run(cfg(), [L("1", "01/01/2025", "100,00")], [R("1", "01/01/2025", "60,00"), R("1", "02/01/2025", "40,00")])
    assert groups[0].status == Status.IN_REVIEW and groups[0].reason == "split_candidate"


def test_keys_are_case_and_space_insensitive_by_default_but_keep_leading_zeros() -> None:
    groups = run(cfg(), [L(" 00123 ", "01/01/2025", "1,00")], [R("00123", "01/01/2025", "1,00")])
    assert groups[0].status == Status.RECONCILED
    groups = run(cfg(), [L("00123", "01/01/2025", "1,00")], [R("123", "01/01/2025", "1,00")])
    assert {g.status for g in groups} == {Status.PENDING, Status.UNEXPECTED}


def test_date_strategy_with_tolerance() -> None:
    c = cfg(strategy="id_amount_date", date_tolerance_days=1)
    assert run(c, [L("1", "01/01/2025", "1,00")], [R("1", "02/01/2025", "1,00")])[0].status == Status.RECONCILED
    assert run(c, [L("1", "01/01/2025", "1,00")], [R("1", "05/01/2025", "1,00")])[0].status == Status.DATE_MISMATCH


def test_no_silent_tolerance() -> None:
    groups = run(cfg(), [L("1", "01/01/2025", "10,00")], [R("1", "01/01/2025", "10,01")])
    assert groups[0].status == Status.AMOUNT_MISMATCH and groups[0].difference_cents == 1


def test_explicit_tolerance_is_flagged() -> None:
    groups = run(cfg(amount_tolerance_cents=1), [L("1", "01/01/2025", "10,00")], [R("1", "01/01/2025", "10,01")])
    assert groups[0].status == Status.RECONCILED and groups[0].reason == "within_tolerance"


def test_percent_fee_rule() -> None:
    c = cfg(fee=FeeRule(mode="percent", percent_bps=250, fixed_cents=10))
    # 100,00 - 2,5% (2,50) - 0,10 = 97,40
    groups = run(c, [L("1", "01/01/2025", "100,00")], [R("1", "01/01/2025", "97,40")])
    assert groups[0].status == Status.RECONCILED


def test_fee_formula_inconsistency_flagged() -> None:
    c = cfg(left_cols={"key": "id", "amount": "valor", "fee": "taxa", "net": "liquido"}, fee=FeeRule(mode="column"))
    groups = run(c, [L("1", "01/01/2025", "100,00", "2,00", "97,00")], [R("1", "01/01/2025", "97,00")])
    assert groups[0].status == Status.IN_REVIEW and groups[0].reason == "fee_formula_mismatch"
    assert len(groups) == 2  # o repasse fica como inesperado: nada some


def test_reversal_handled_explicitly() -> None:
    c = cfg(left_cols={"key": "id", "amount": "valor", "status": "status"})
    groups = run(c, [L("1", "01/01/2025", "10,00", status="Estornado")], [])
    assert groups[0].status == Status.REVERSED
    groups = run(c, [L("1", "01/01/2025", "10,00", status="ESTORNO")], [R("1", "01/01/2025", "10,00")])
    assert groups[0].status == Status.IN_REVIEW and groups[0].reason == "reversal_with_settlement"


def test_currency_mismatch_never_converted() -> None:
    c = cfg(
        left_cols={"key": "id", "amount": "valor", "currency": "moeda"}, right_cols={"key": "id", "amount": "valor", "currency": "moeda"}
    )
    groups = run(c, [L("1", "01/01/2025", "10,00", moeda="BRL")], [R("1", "01/01/2025", "10,00", moeda="USD")])
    assert groups[0].status == Status.IN_REVIEW and groups[0].reason == "currency_mismatch"


def test_invalid_amount_is_kept_for_review() -> None:
    groups = run(cfg(), [L("1", "01/01/2025", "dez reais")], [R("1", "01/01/2025", "10,00")])
    statuses = sorted((g.status, g.reason) for g in groups)
    assert (Status.IN_REVIEW, "invalid_amount") in statuses
    assert sum(len(g.left) for g in groups) == 1 and sum(len(g.right) for g in groups) == 1


def test_negative_values_supported() -> None:
    groups = run(cfg(), [L("1", "01/01/2025", "-50,00")], [R("1", "01/01/2025", "-50,00")])
    assert groups[0].status == Status.RECONCILED


def test_amount_date_strategy_mutual_unique() -> None:
    c = cfg(
        strategy="amount_date",
        date_tolerance_days=2,
        left_cols={"date": "data", "amount": "valor"},
        right_cols={"date": "data", "amount": "valor"},
    )
    groups = run(
        c,
        [L("", "01/01/2025", "10,00"), L("", "10/01/2025", "20,00"), L("", "10/01/2025", "20,00")],
        [R("", "02/01/2025", "10,00"), R("", "11/01/2025", "20,00")],
    )
    statuses = sorted(str(g.status) for g in groups)
    assert statuses == ["in_review", "reconciled"]
    review = next(g for g in groups if g.status == Status.IN_REVIEW)
    assert len(review.left) == 2 and len(review.right) == 1 and review.reason == "ambiguous_candidates"


def test_display_key_keeps_original_case() -> None:
    from findesk.reconciliation.engine import build_records
    from findesk.reconciliation.models import ReconConfig

    cfg = ReconConfig.model_validate(
        {
            "name": "t",
            "strategy": "id_amount",
            "left": {"dataset_id": 1, "columns": {"key": "id", "amount": "v"}},
            "right": {"dataset_id": 2, "columns": {"key": "id", "amount": "v"}},
        }
    )
    recs = build_records("L", ["id", "v"], [["  Abc-01 ", "10,00"]], cfg.left, cfg)
    assert recs[0].key == "abc-01"
    assert recs[0].display_key == "Abc-01"


def test_us_ordered_date_column_is_refused_instead_of_silently_misread() -> None:
    """'03/04/2025' seria lido como 3 de abril; '12/25/2025' prova que a coluna é mês/dia."""
    import pytest

    from findesk.core.errors import ValidationError

    c = cfg(strategy="id_amount_date")
    with pytest.raises(ValidationError) as exc:
        run(c, [L("A", "03/04/2025", "10,00"), L("B", "12/25/2025", "20,00")], [R("A", "03/04/2025", "10,00")])
    assert exc.value.code == "date_order_month_first"
    assert "12/25/2025" in exc.value.message


def test_brazilian_and_iso_date_columns_are_accepted() -> None:
    c = cfg(strategy="id_amount_date")
    groups = run(c, [L("A", "25/12/2025", "10,00"), L("B", "2025-12-26", "20,00")], [R("A", "25/12/2025", "10,00")])
    assert {g.status for g in groups} == {Status.RECONCILED, Status.PENDING}
