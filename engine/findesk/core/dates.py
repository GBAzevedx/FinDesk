"""Conversão de datas no padrão brasileiro.

Formatos aceitos (sem adivinhação de ordem dia/mês):

* ``dd/mm/aaaa``, ``dd-mm-aaaa``, ``dd.mm.aaaa`` (opcionalmente com ``HH:MM[:SS]``)
* ISO 8601: ``aaaa-mm-dd`` (opcionalmente com ``THH:MM[:SS]`` ou espaço)
* objetos ``datetime``/``date`` vindos de células do Excel

Anos com 2 dígitos e o padrão americano ``mm/dd/aaaa`` são rejeitados por
serem ambíguos.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from datetime import date, datetime

from findesk.core.errors import ValidationError

_BR = re.compile(
    r"^(?P<d>\d{1,2})[/.-](?P<m>\d{1,2})[/.-](?P<y>\d{4})"
    r"(?:[ T](?P<H>\d{1,2}):(?P<M>\d{2})(?::(?P<S>\d{2}))?)?$"
)
_ISO = re.compile(
    r"^(?P<y>\d{4})-(?P<m>\d{1,2})-(?P<d>\d{1,2})"
    r"(?:[ T](?P<H>\d{1,2}):(?P<M>\d{2})(?::(?P<S>\d{2})(?:\.\d+)?)?(?:Z|[+-]\d{2}:?\d{2})?)?$"
)
_TWO_DIGIT_YEAR = re.compile(r"^\d{1,2}[/.-]\d{1,2}[/.-]\d{2}(?:\s|$)")


class DateParseError(ValidationError):
    code = "invalid_date"


def parse_date(raw: object) -> datetime | None:
    """Converte para ``datetime`` (meia-noite quando não há hora). ``None`` se vazio."""
    if raw is None:
        return None
    if isinstance(raw, datetime):
        return raw.replace(tzinfo=None)
    if isinstance(raw, date):
        return datetime(raw.year, raw.month, raw.day)
    if not isinstance(raw, str):
        raise DateParseError("Tipo de data não suportado.", details={"reason": "type"})
    text = raw.strip()
    if text == "":
        return None
    if _TWO_DIGIT_YEAR.match(text):
        raise DateParseError("Ano com 2 dígitos é ambíguo. Use o ano completo (aaaa).", details={"reason": "two_digit_year"})
    match = _BR.match(text) or _ISO.match(text)
    if not match:
        raise DateParseError("Data em formato não reconhecido. Use dd/mm/aaaa.", details={"reason": "format"})
    parts = match.groupdict()
    try:
        return datetime(
            int(parts["y"]),
            int(parts["m"]),
            int(parts["d"]),
            int(parts["H"] or 0),
            int(parts["M"] or 0),
            int(parts["S"] or 0),
        )
    except ValueError as exc:
        raise DateParseError("Data inexistente no calendário.", details={"reason": "calendar"}) from exc


def find_month_first_example(values: Iterable[object]) -> str | None:
    """Devolve um valor que só faz sentido como mês/dia (ex.: ``12/25/2025``), ou ``None``.

    Uma coluna assim está no padrão americano: os demais valores dela (``03/04/2025``)
    seriam lidos errado em silêncio como dia/mês. Quem chama deve recusar a coluna.
    """
    for raw in values:
        if not isinstance(raw, str):
            continue
        m = _BR.match(raw.strip())
        if m and int(m["d"]) <= 12 < int(m["m"]) <= 31:
            return raw.strip()
    return None


def format_br_date(value: datetime | date | None) -> str:
    if value is None:
        return ""
    return value.strftime("%d/%m/%Y")
