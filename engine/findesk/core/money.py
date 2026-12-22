"""Representação e conversão de valores monetários.

Regras (ver docs/FINANCIAL_RULES.md):

* Valores são armazenados como **centavos inteiros** (int). Nunca float.
* Strings são interpretadas segundo um estilo explícito de separadores:
  - ``br``: ponto para milhar, vírgula para decimal  -> ``1.234,56``
  - ``us``: vírgula para milhar, ponto para decimal  -> ``1,234.56``
* Mais de 2 casas decimais é **rejeitado** (não há arredondamento silencioso).
* Separadores incompatíveis com o estilo são rejeitados (não há "adivinhação").
* Números vindos de células numéricas do Excel chegam como ``Decimal``
  construído a partir de ``repr(float)``. Para eles — e somente para eles —
  ruído de representação binária abaixo de 1e-6 é descartado. Isso não é
  tolerância monetária: 1e-6 é 10.000 vezes menor que um centavo.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from decimal import ROUND_HALF_EVEN, ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Literal

from findesk.core.errors import ValidationError

MoneyStyle = Literal["br", "us"]
RoundingMode = Literal["half_up", "half_even"]

_ROUNDING = {"half_up": ROUND_HALF_UP, "half_even": ROUND_HALF_EVEN}
_CENT = Decimal("0.01")
_BINARY_NOISE = Decimal("0.000001")

_PATTERNS: dict[MoneyStyle, tuple[re.Pattern[str], ...]] = {
    "br": (
        re.compile(r"^\d{1,3}(?:\.\d{3})+(?:,\d{1,2})?$"),
        re.compile(r"^\d+(?:,\d{1,2})?$"),
    ),
    "us": (
        re.compile(r"^\d{1,3}(?:,\d{3})+(?:\.\d{1,2})?$"),
        re.compile(r"^\d+(?:\.\d{1,2})?$"),
    ),
}
_CURRENCY_TOKEN = re.compile(r"(R\$|BRL)", re.IGNORECASE)
_EXCESS_DECIMALS = {
    "br": re.compile(r"^[\d.]*,\d{3,}$"),
    "us": re.compile(r"^[\d,]*\.\d{3,}$"),
}


class MoneyParseError(ValidationError):
    code = "invalid_amount"


def _decimal_to_cents(value: Decimal, *, tolerate_binary_noise: bool) -> int:
    if not value.is_finite():
        raise MoneyParseError("Valor numérico inválido.", details={"reason": "not_finite"})
    quantized = value.quantize(_CENT)
    residue = abs(value - quantized)
    if residue != 0 and not (tolerate_binary_noise and residue < _BINARY_NOISE):
        raise MoneyParseError(
            "O valor possui mais de 2 casas decimais. Ajuste a planilha ou defina uma regra de arredondamento.",
            details={"reason": "excess_precision"},
        )
    return int(quantized * 100)


def parse_money(raw: object, *, style: MoneyStyle = "br") -> int | None:
    """Converte um valor bruto em centavos inteiros.

    Retorna ``None`` para valores vazios. Levanta ``MoneyParseError`` para
    valores inválidos ou ambíguos.
    """
    if raw is None:
        return None
    if isinstance(raw, bool):  # bool é subclasse de int — rejeitar explicitamente
        raise MoneyParseError("Valor booleano não é um valor monetário.", details={"reason": "bool"})
    if isinstance(raw, int):
        return raw * 100
    if isinstance(raw, Decimal):
        return _decimal_to_cents(raw, tolerate_binary_noise=True)
    if isinstance(raw, float):
        # Floats só deveriam chegar de bibliotecas de planilha. Converte via repr
        # (representação mais curta que reproduz o float) e trata o ruído.
        return _decimal_to_cents(Decimal(repr(raw)), tolerate_binary_noise=True)
    if not isinstance(raw, str):
        raise MoneyParseError("Tipo de valor não suportado.", details={"reason": "type"})

    text = raw.replace("\u00a0", " ").strip()
    if text == "":
        return None

    negative = False
    if text.startswith("(") and text.endswith(")"):
        negative = True
        text = text[1:-1].strip()
    if text.endswith("-"):
        negative = not negative
        text = text[:-1].strip()
    if text.startswith("-"):
        negative = not negative
        text = text[1:].strip()
    elif text.startswith("+"):
        text = text[1:].strip()

    text, n_currency = _CURRENCY_TOKEN.subn("", text, count=1)
    text = text.strip()
    if n_currency and text.startswith("-"):  # "R$ -10,00"
        negative = not negative
        text = text[1:].strip()
    text = text.replace(" ", "")

    if text == "":
        raise MoneyParseError("Valor monetário vazio após remover símbolos.", details={"reason": "empty"})

    if _EXCESS_DECIMALS[style].match(text):
        raise MoneyParseError("O valor possui mais de 2 casas decimais.", details={"reason": "excess_precision", "style": style})
    if not any(p.match(text) for p in _PATTERNS[style]):
        raise MoneyParseError(
            "Formato monetário não reconhecido para o padrão de separadores selecionado.",
            details={"reason": "format", "style": style},
        )

    if style == "br":
        normalized = text.replace(".", "").replace(",", ".")
    else:
        normalized = text.replace(",", "")
    try:
        value = Decimal(normalized)
    except InvalidOperation as exc:  # pragma: no cover - regex já garante formato
        raise MoneyParseError("Valor monetário inválido.", details={"reason": "decimal"}) from exc
    cents = _decimal_to_cents(value, tolerate_binary_noise=False)
    return -cents if negative else cents


def detect_money_style(values: Iterable[object], *, sample: int = 2000) -> Literal["br", "us", "ambiguous", "unknown"]:
    """Detecta o padrão de separadores de uma coluna analisando várias linhas.

    Retorna ``br`` ou ``us`` somente quando todas as amostras de texto são
    compatíveis com um único padrão e ao menos uma é incompatível com o outro.
    Caso contrário retorna ``ambiguous`` (exige escolha do usuário) ou
    ``unknown`` (nenhum valor textual analisável).
    """
    fits = {"br": 0, "us": 0}
    fails = {"br": 0, "us": 0}
    seen = 0
    for raw in values:
        if seen >= sample:
            break
        if not isinstance(raw, str) or raw.strip() == "":
            continue
        seen += 1
        for style in ("br", "us"):
            try:
                parse_money(raw, style=style)
                fits[style] += 1
            except MoneyParseError:
                fails[style] += 1
    if seen == 0:
        return "unknown"
    br_ok = fails["br"] == 0
    us_ok = fails["us"] == 0
    if br_ok and not us_ok:
        return "br"
    if us_ok and not br_ok:
        return "us"
    return "ambiguous"


def apply_percentage(cents: int, basis_points: int, *, rounding: RoundingMode = "half_up") -> int:
    """Calcula ``cents * basis_points / 10000`` com arredondamento explícito.

    1 ponto-base (bp) = 0,01%. Ex.: taxa de 2,5% = 250 bps.
    """
    value = (Decimal(cents) * Decimal(basis_points) / Decimal(10000)).quantize(Decimal(1), rounding=_ROUNDING[rounding])
    return int(value)


def format_brl(cents: int) -> str:
    """Formata centavos no padrão brasileiro: ``R$ 1.234,56`` / ``-R$ 10,00``."""
    sign = "-" if cents < 0 else ""
    reais, centavos = divmod(abs(cents), 100)
    reais_txt = f"{reais:,}".replace(",", ".")
    return f"{sign}R$ {reais_txt},{centavos:02d}"


def cents_to_decimal(cents: int) -> Decimal:
    return (Decimal(cents) / 100).quantize(_CENT)
