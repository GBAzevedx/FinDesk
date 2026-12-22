from datetime import date, datetime

import pytest

from findesk.core.dates import DateParseError, format_br_date, parse_date


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("05/03/2025", datetime(2025, 3, 5)),
        ("5/3/2025", datetime(2025, 3, 5)),
        ("05-03-2025", datetime(2025, 3, 5)),
        ("05.03.2025", datetime(2025, 3, 5)),
        ("05/03/2025 14:30", datetime(2025, 3, 5, 14, 30)),
        ("05/03/2025 14:30:15", datetime(2025, 3, 5, 14, 30, 15)),
        ("2025-03-05", datetime(2025, 3, 5)),
        ("2025-03-05T14:30:00", datetime(2025, 3, 5, 14, 30)),
        ("2025-03-05T14:30:00Z", datetime(2025, 3, 5, 14, 30)),
        (date(2025, 3, 5), datetime(2025, 3, 5)),
    ],
)
def test_parse(raw: object, expected: datetime) -> None:
    assert parse_date(raw) == expected


@pytest.mark.parametrize("raw", ["31/02/2025", "05/03/25", "2025/13/01", "março 5", "13/13/2025"])
def test_rejects(raw: str) -> None:
    with pytest.raises(DateParseError):
        parse_date(raw)


def test_empty() -> None:
    assert parse_date("") is None
    assert parse_date(None) is None


def test_format() -> None:
    assert format_br_date(datetime(2025, 3, 5)) == "05/03/2025"


def test_month_first_detection() -> None:
    from findesk.core.dates import find_month_first_example

    assert find_month_first_example(["03/04/2025", "12/25/2025", None]) == "12/25/2025"
    assert find_month_first_example(["25/12/2025", "03/04/2025", "2025-12-31", ""]) is None
    assert find_month_first_example(["1-13-2025 10:00"]) == "1-13-2025 10:00"
