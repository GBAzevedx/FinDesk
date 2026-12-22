"""Perfil de colunas: tipos detectados, valores ausentes e inconsistências.

A detecção é **informativa**: nenhum valor é convertido aqui. Ela orienta a
pré-visualização da importação e as ferramentas de planilha, que sempre pedem
escolha explícita quando o tipo é ambíguo.

Tipos:

* ``empty`` — coluna sem valores;
* ``identifier`` — códigos com zeros à esquerda, CPF/CNPJ ou sequências longas de
  dígitos (preservados como texto, nunca como número);
* ``integer`` / ``number`` — números inteiros / com casas decimais;
* ``money_br`` / ``money_us`` / ``money_ambiguous`` — valores monetários em texto;
  ``money_ambiguous`` exige que o usuário escolha o padrão de separadores
  (ex.: uma coluna só com ``1.234`` pode ser mil duzentos e trinta e quatro ou
  um vírgula dois três quatro);
* ``date`` / ``date_ambiguous`` — datas; ambíguas têm ano com 2 dígitos ou
  valores que só fazem sentido como mês/dia;
* ``text`` — qualquer outro conteúdo.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from datetime import datetime
from decimal import Decimal
from typing import Any, Literal

from findesk.core.dates import DateParseError, find_month_first_example, parse_date
from findesk.core.money import MoneyParseError, detect_money_style, parse_money

ColumnType = Literal[
    "empty", "identifier", "integer", "number", "money_br", "money_us", "money_ambiguous", "date", "date_ambiguous", "text"
]

TYPE_LABELS: dict[str, str] = {
    "empty": "Vazia",
    "identifier": "Identificador",
    "integer": "Inteiro",
    "number": "Número",
    "money_br": "Dinheiro BR (1.234,56)",
    "money_us": "Dinheiro US (1,234.56)",
    "money_ambiguous": "Dinheiro — separador ambíguo",
    "date": "Data",
    "date_ambiguous": "Data ambígua",
    "text": "Texto",
}

PROFILE_SAMPLE = 5000
_MAJORITY = 0.9
_INT = re.compile(r"^[+-]?\d+$")
_CPF = re.compile(r"^\d{3}\.\d{3}\.\d{3}-\d{2}$")
_CNPJ = re.compile(r"^\d{2}\.\d{3}\.\d{3}/\d{4}-\d{2}$")
_DOT_GROUPS_ONLY = re.compile(r"^\(?[+-]?\s*(?:R\$)?\s*[+-]?\d{1,3}(?:\.\d{3})+\)?-?$", re.IGNORECASE)
_PLAIN_INT_MONEY = re.compile(r"^\(?[+-]?\s*(?:R\$)?\s*[+-]?\d+\)?-?$", re.IGNORECASE)
_TWO_DIGIT_YEAR = re.compile(r"^\d{1,2}[/.-]\d{1,2}[/.-]\d{2}(?:\s|$)")
_DATE_SHAPE = re.compile(r"^\d{1,4}[/.-]\d{1,2}[/.-]\d{1,4}")


def is_empty(cell: object) -> bool:
    return cell is None or (isinstance(cell, str) and cell.strip() == "")


def is_identifier_text(text: str) -> bool:
    t = text.strip()
    if _CPF.match(t) or _CNPJ.match(t):
        return True
    return t.isdigit() and len(t) > 1 and (t.startswith("0") or len(t) >= 11)


def strict_money_style(values: Iterable[object]) -> Literal["br", "us", "ambiguous", "unknown"]:
    """Como ``detect_money_style``, mas também trata como ambígua uma coluna cuja única
    evidência de estilo são valores do tipo ``1.234`` (ponto como milhar, sem decimais)."""
    texts = [v.strip() for v in values if isinstance(v, str) and v.strip() != ""]
    base = detect_money_style(texts)
    if base == "br" and texts:
        dot_groups = [t for t in texts if _DOT_GROUPS_ONLY.match(t)]
        if dot_groups and all(_DOT_GROUPS_ONLY.match(t) or _PLAIN_INT_MONEY.match(t) for t in texts):
            return "ambiguous"
    return base


def _example(v: object) -> str:
    text = v.strftime("%d/%m/%Y") if isinstance(v, datetime) else format(v, "f") if isinstance(v, Decimal) else str(v)
    return text if len(text) <= 40 else text[:39] + "…"


def profile_values(values: Sequence[object]) -> dict[str, Any]:
    """Perfil de uma coluna a partir de uma amostra de células (``str``/``Decimal``/``datetime``/``None``)."""
    total = len(values)
    non_empty = [v for v in values if not is_empty(v)]
    n = len(non_empty)
    out: dict[str, Any] = {"sampled": total, "empty": total - n, "type": "empty", "invalid": 0, "examples_invalid": []}
    if n == 0:
        out["type_label"] = TYPE_LABELS["empty"]
        return out

    texts = [v.strip() for v in non_empty if isinstance(v, str)]
    decimals = [v for v in non_empty if isinstance(v, Decimal)]
    dates = [v for v in non_empty if isinstance(v, datetime)]

    def finish(kind: str, ok: Iterable[bool]) -> dict[str, Any]:
        bad = [v for v, good in zip(non_empty, ok, strict=True) if not good]
        out.update(type=kind, type_label=TYPE_LABELS[kind], invalid=len(bad), examples_invalid=[_example(v) for v in bad[:3]])
        return out

    # Identificadores: zeros à esquerda / CPF / CNPJ / sequências longas. Nunca numéricos.
    if texts and any(is_identifier_text(t) for t in texts):
        ident_ok = [isinstance(v, str) and (is_identifier_text(v) or v.strip().isdigit()) for v in non_empty]
        if sum(ident_ok) >= _MAJORITY * n:
            return finish("identifier", ident_ok)

    # Datas (células nativas ou texto).
    def date_ok(v: object) -> bool:
        if isinstance(v, datetime):
            return True
        if not isinstance(v, str):
            return False
        try:
            parse_date(v)
            return True
        except DateParseError:
            return False

    shaped = sum(1 for v in non_empty if isinstance(v, datetime) or (isinstance(v, str) and _DATE_SHAPE.match(v.strip())))
    if shaped >= _MAJORITY * n:
        ambiguous = any(_TWO_DIGIT_YEAR.match(t) for t in texts) or find_month_first_example(texts) is not None
        flags = [date_ok(v) or (isinstance(v, str) and bool(_TWO_DIGIT_YEAR.match(v.strip()))) for v in non_empty]
        result = finish("date_ambiguous" if ambiguous else "date", flags)
        if ambiguous:
            example = find_month_first_example(texts)
            result["ambiguity"] = (
                f"Valores como “{_example(example)}” só fazem sentido como mês/dia." if example else "Há datas com ano de 2 dígitos."
            )
        return result
    if dates and len(dates) >= _MAJORITY * n:
        return finish("date", [date_ok(v) for v in non_empty])

    # Inteiros e números.
    def int_ok(v: object) -> bool:
        if isinstance(v, Decimal):
            return v == v.to_integral_value()
        return isinstance(v, str) and bool(_INT.match(v.strip()))

    int_flags = [int_ok(v) for v in non_empty]
    if all(int_flags) and not texts:
        return finish("integer", int_flags)
    if decimals and len(decimals) >= _MAJORITY * n:
        return finish("number", [isinstance(v, Decimal) for v in non_empty])
    if texts and all(int_flags):
        return finish("integer", int_flags)

    # Dinheiro em texto (células numéricas do Excel contam como compatíveis com os dois padrões).
    fits_br = [_fits(v, "br") for v in non_empty]
    fits_us = [_fits(v, "us") for v in non_empty]
    br_n, us_n = sum(fits_br), sum(fits_us)
    if texts and max(br_n, us_n) >= _MAJORITY * n:
        br_texts = [t for t, ok in zip(non_empty, fits_br, strict=True) if ok and isinstance(t, str)]
        only_groups = bool(br_texts) and any(_DOT_GROUPS_ONLY.match(t) for t in br_texts) and all(
            _DOT_GROUPS_ONLY.match(t) or _PLAIN_INT_MONEY.match(t) for t in br_texts
        )
        if (br_n >= _MAJORITY * n and us_n >= _MAJORITY * n) or (br_n >= _MAJORITY * n and only_groups):
            result = finish("money_ambiguous", [a or b for a, b in zip(fits_br, fits_us, strict=True)])
            result["ambiguity"] = "Os valores servem para os dois padrões de separadores; escolha BR (1.234,56) ou US (1,234.56)."
            return result
        if br_n >= us_n:
            return finish("money_br", fits_br)
        return finish("money_us", fits_us)
    out.update(type="text", type_label=TYPE_LABELS["text"])
    return out


def _fits(v: object, style: Literal["br", "us"]) -> bool:
    if isinstance(v, Decimal):
        return True
    if not isinstance(v, str):
        return False
    try:
        parse_money(v, style=style)
        return True
    except MoneyParseError:
        return False


def profile_table(columns: Sequence[str], rows: Sequence[Sequence[object]]) -> list[dict[str, Any]]:
    """Perfil de todas as colunas de uma amostra de linhas."""
    out = []
    for i, name in enumerate(columns):
        values = [r[i] if i < len(r) else None for r in rows]
        p = profile_values(values)
        p["name"] = name
        out.append(p)
    return out
