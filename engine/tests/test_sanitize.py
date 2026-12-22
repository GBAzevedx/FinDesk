import pytest

from findesk.security.sanitize import neutralize_formula


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ('=HYPERLINK("http://x")', '\'=HYPERLINK("http://x")'),
        ("+cmd|' /C calc'!A0", "'+cmd|' /C calc'!A0"),
        ("@SUM(A1)", "'@SUM(A1)"),
        ("-2+3", "'-2+3"),
        ("\t=1", "'\t=1"),
        ("-10,50", "-10,50"),
        ("+5", "+5"),
        ("Loja comum", "Loja comum"),
        ("", ""),
    ],
)
def test_neutralize(raw: str, expected: str) -> None:
    assert neutralize_formula(raw) == expected
