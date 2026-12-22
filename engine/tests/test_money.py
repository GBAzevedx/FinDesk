from decimal import Decimal

import pytest
from hypothesis import given
from hypothesis import strategies as st

from findesk.core.money import MoneyParseError, apply_percentage, detect_money_style, format_brl, parse_money


@pytest.mark.parametrize(
    ("raw", "cents"),
    [
        ("1.234,56", 123456),
        ("1234,56", 123456),
        ("R$ 1.234,56", 123456),
        ("R$\u00a01.234,56", 123456),
        ("-1.234,56", -123456),
        ("-R$ 10,00", -1000),
        ("R$ -10,00", -1000),
        ("(10,00)", -1000),
        ("10,00-", -1000),
        ("10,5", 1050),
        ("0,00", 0),
        ("0", 0),
        ("1.000.000,00", 100000000),
        ("+5,00", 500),
        ("  98,00 ", 9800),
    ],
)
def test_parse_br(raw: str, cents: int) -> None:
    assert parse_money(raw, style="br") == cents


@pytest.mark.parametrize(("raw", "cents"), [("1,234.56", 123456), ("1234.56", 123456), ("-0.01", -1)])
def test_parse_us(raw: str, cents: int) -> None:
    assert parse_money(raw, style="us") == cents


@pytest.mark.parametrize("raw", ["1,234", "10,123", "abc", "1.23,45", "1..000,00", "R$", "10,00,00", "1.2345"])
def test_rejects_invalid_or_ambiguous_br(raw: str) -> None:
    with pytest.raises(MoneyParseError):
        parse_money(raw, style="br")


def test_rejects_ambiguous_dot_decimal_in_br_style() -> None:
    # "100.50" sob padrão brasileiro não é aceito: seria 10050 ou 100,50?
    with pytest.raises(MoneyParseError):
        parse_money("100.50", style="br")


def test_empty_is_none() -> None:
    assert parse_money("", style="br") is None
    assert parse_money("   ", style="br") is None
    assert parse_money(None) is None


def test_excel_float_noise_is_tolerated_but_real_precision_is_not() -> None:
    assert parse_money(0.1 + 0.2) == 30  # 0.30000000000000004
    assert parse_money(Decimal(repr(98.0))) == 9800
    with pytest.raises(MoneyParseError):
        parse_money(Decimal("10.005"))
    with pytest.raises(MoneyParseError):
        parse_money(10.005)


def test_bool_rejected() -> None:
    with pytest.raises(MoneyParseError):
        parse_money(True)


def test_detect_style() -> None:
    assert detect_money_style(["1.234,56", "10,00", "100"]) == "br"
    assert detect_money_style(["1,234.56", "10.00", "100"]) == "us"
    assert detect_money_style(["100", "200"]) == "ambiguous"
    assert detect_money_style([None, ""]) == "unknown"


def test_percentage_rounding_is_explicit() -> None:
    # 2,5% de R$ 10,05 = 25,125 centavos
    assert apply_percentage(1005, 250, rounding="half_up") == 25
    assert apply_percentage(1003, 250, rounding="half_up") == 25  # 25,075 -> 25
    assert apply_percentage(1010, 250, rounding="half_up") == 25  # 25,25
    assert apply_percentage(1020, 250, rounding="half_up") == 26  # 25,5 -> 26
    assert apply_percentage(1020, 250, rounding="half_even") == 26  # 25,5 -> 26 (par)
    assert apply_percentage(1060, 250, rounding="half_even") == 26  # 26,5 -> 26 (par)


def test_format_brl() -> None:
    assert format_brl(123456) == "R$ 1.234,56"
    assert format_brl(-1000) == "-R$ 10,00"
    assert format_brl(0) == "R$ 0,00"
    assert format_brl(100000000000) == "R$ 1.000.000.000,00"


@given(st.integers(min_value=-(10**13), max_value=10**13))
def test_roundtrip_format_parse(cents: int) -> None:
    assert parse_money(format_brl(cents), style="br") == cents
