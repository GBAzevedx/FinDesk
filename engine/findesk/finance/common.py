"""Funções puras compartilhadas por Despesas e Benefícios.

Nada aqui converte por palpite: valores e datas usam ``parse_money``/``parse_date``
(core), e qualquer valor que não possa ser interpretado vira uma rejeição com motivo.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable, Mapping, Sequence
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Literal

from findesk.core.dates import DateParseError, find_month_first_example, parse_date
from findesk.core.errors import ValidationError
from findesk.core.money import MoneyParseError, MoneyStyle, parse_money

IdentKind = Literal["cpf", "matricula"]

_MONTH = re.compile(r"^(\d{4})-(0[1-9]|1[0-2])$")
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_CPF_PUNCT = re.compile(r"[.\-\s/]")


# ------------------------------------------------------------------------------ texto


def normalize_text(value: str) -> str:
    """Comparação tolerante a acentos, caixa, pontuação e espaços (ex.: fornecedores)."""
    text = unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode().casefold()
    return " ".join(re.sub(r"[^a-z0-9]+", " ", text).split())


def clean_text(value: object, max_len: int) -> str:
    """Texto livre de uma célula: espaços colapsados e limite de tamanho."""
    text = cell_text(value)
    return " ".join(text.split())[:max_len]


def cell_text(cell: object) -> str:
    """Representação textual de uma célula importada, sem perder zeros nem inventar casas."""
    if cell is None:
        return ""
    if isinstance(cell, str):
        return cell.strip()
    if isinstance(cell, Decimal):
        if cell == cell.to_integral_value():
            return str(int(cell))
        return format(cell, "f")
    if isinstance(cell, datetime):
        return cell.date().isoformat()
    return str(cell).strip()


# ------------------------------------------------------------------------------ mapeamento


def resolve_columns(columns: Sequence[str], mapping: Mapping[str, str | None], required: Iterable[str]) -> dict[str, int]:
    """Converte ``campo → nome da coluna`` em ``campo → índice``. Recusa colunas inexistentes."""
    index = {name: i for i, name in enumerate(columns)}
    out: dict[str, int] = {}
    for field, col in mapping.items():
        if not col:
            continue
        if col not in index:
            raise ValidationError(f"A coluna “{col}” não existe no conjunto selecionado.", code="unknown_column", details={"field": field})
        out[field] = index[col]
    missing = [f for f in required if f not in out]
    if missing:
        raise ValidationError("Mapeie todas as colunas obrigatórias.", code="mapping_incomplete", details={"missing": missing})
    return out


def get_cell(row: Sequence[Any], idx: int | None) -> Any:
    if idx is None or idx >= len(row):
        return None
    return row[idx]


def check_date_order(rows: Sequence[Sequence[Any]], idx: int | None, column: str) -> None:
    """Recusa a coluna inteira se algum valor só fizer sentido como mês/dia (ver FINANCIAL_RULES)."""
    if idx is None:
        return
    example = find_month_first_example(get_cell(r, idx) for r in rows)
    if example is not None:
        raise ValidationError(
            f"A coluna “{column}” parece estar no padrão mês/dia (ex.: {example}). Converta para dd/mm/aaaa antes de importar.",
            code="date_order_month_first",
            details={"column": column, "example": example},
        )


def parse_amount_cell(cell: object, style: MoneyStyle) -> tuple[int | None, str | None]:
    """(centavos, motivo da rejeição). Vazio é rejeitado: valor é sempre obrigatório aqui."""
    try:
        cents = parse_money(cell, style=style)
    except MoneyParseError as exc:
        return None, f"Valor inválido: {exc.message}"
    if cents is None:
        return None, "Valor vazio."
    return cents, None


def parse_date_cell(cell: object, *, required: bool) -> tuple[str | None, str | None]:
    """(data ISO aaaa-mm-dd, motivo da rejeição)."""
    try:
        value = parse_date(cell)
    except DateParseError as exc:
        return None, f"Data inválida: {exc.message}"
    if value is None:
        return None, ("Data vazia." if required else None)
    return value.date().isoformat(), None


# ------------------------------------------------------------------------------ identificadores


def cpf_check_digits_ok(digits: str) -> bool:
    if len(digits) != 11 or not digits.isdigit() or digits == digits[0] * 11:
        return False
    for n in (9, 10):
        total = sum(int(digits[i]) * (n + 1 - i) for i in range(n))
        check = (total * 10) % 11 % 10
        if check != int(digits[n]):
            return False
    return True


def parse_ident(cell: object, kind: IdentKind) -> tuple[str | None, str | None]:
    """Identificador de beneficiário como TEXTO (zeros à esquerda preservados).

    * CPF: aceita com ou sem pontuação; exige 11 dígitos e dígitos verificadores válidos.
      Uma célula numérica do Excel com menos de 11 dígitos perdeu zeros à esquerda:
      é rejeitada (não completamos em silêncio).
    * Matrícula: texto aparado; célula numérica inteira é aceita como está.
    """
    if cell is None or (isinstance(cell, str) and cell.strip() == ""):
        return None, "Identificador vazio."
    if isinstance(cell, Decimal) and cell != cell.to_integral_value():
        return None, "Identificador numérico com casas decimais."
    text = cell_text(cell)
    if kind == "cpf":
        digits = _CPF_PUNCT.sub("", text)
        if not digits.isdigit():
            return None, "CPF com caracteres inválidos."
        if isinstance(cell, Decimal) and len(digits) < 11:
            return None, "CPF numérico perdeu zeros à esquerda. Formate a coluna como texto na planilha de origem."
        if len(digits) != 11:
            return None, "CPF deve ter 11 dígitos."
        if not cpf_check_digits_ok(digits):
            return None, "CPF com dígitos verificadores inválidos."
        return digits, None
    if len(text) > 40:
        return None, "Matrícula com mais de 40 caracteres."
    return " ".join(text.split()), None


def mask_ident(ident: str, kind: str) -> str:
    """CPF mascarado ``***.456.789-**``; matrícula exibida como está."""
    if kind == "cpf" and len(ident) == 11 and ident.isdigit():
        return f"***.{ident[3:6]}.{ident[6:9]}-**"
    return ident


def format_ident(ident: str, kind: str, *, reveal: bool) -> str:
    if kind == "cpf" and len(ident) == 11 and ident.isdigit():
        return f"{ident[:3]}.{ident[3:6]}.{ident[6:9]}-{ident[9:]}" if reveal else mask_ident(ident, kind)
    return ident


# ------------------------------------------------------------------------------ meses e datas


def validate_month(value: str) -> str:
    if not isinstance(value, str) or not _MONTH.match(value):
        raise ValidationError("Mês inválido. Use aaaa-mm.", code="invalid_month")
    return value


def validate_iso_date(value: str) -> str:
    if not isinstance(value, str) or not _DATE.match(value):
        raise ValidationError("Data inválida. Use aaaa-mm-dd.", code="invalid_date")
    try:
        datetime.strptime(value, "%Y-%m-%d")
    except ValueError as exc:
        raise ValidationError("Data inexistente no calendário.", code="invalid_date") from exc
    return value


def previous_month(month: str) -> str:
    y, m = (int(x) for x in validate_month(month).split("-"))
    return f"{y - 1}-12" if m == 1 else f"{y}-{m - 1:02d}"


def month_bounds(month: str) -> tuple[str, str]:
    """Primeiro dia do mês e primeiro dia do mês seguinte (intervalo semiaberto)."""
    y, m = (int(x) for x in validate_month(month).split("-"))
    nxt = f"{y + 1}-01" if m == 12 else f"{y}-{m + 1:02d}"
    return f"{month}-01", f"{nxt}-01"


def br_date(iso: str | None) -> str:
    if not iso:
        return ""
    y, m, d = iso[:10].split("-")
    return f"{d}/{m}/{y}"


def br_month(month: str) -> str:
    y, m = month.split("-")
    return f"{m}/{y}"


# ------------------------------------------------------------------------------ somatórios


def signed_totals(differences: Iterable[int]) -> dict[str, int]:
    """Soma das diferenças positivas, das negativas e líquida (uma não esconde a outra)."""
    pos = neg = 0
    for d in differences:
        if d > 0:
            pos += d
        elif d < 0:
            neg += d
    return {"positive_cents": pos, "negative_cents": neg, "net_cents": pos + neg, "abs_cents": pos - neg}


def ratio_bps(part: int, whole: int) -> int | None:
    """``part / whole`` em pontos-base (1 bp = 0,01%), ROUND_HALF_UP. ``None`` sem base."""
    if whole == 0:
        return None
    value = (Decimal(part) * Decimal(10000) / Decimal(abs(whole))).quantize(Decimal(1), rounding=ROUND_HALF_UP)
    return int(value)


def change_bps(current: int, previous: int | None) -> int | None:
    """Variação percentual em pontos-base; ``None`` quando não há base (anterior ausente ou zero)."""
    if previous is None or previous == 0:
        return None
    return ratio_bps(current - previous, previous)


def format_bps(bps: int | None) -> str:
    """1234 → ``12,34%``; ``None`` → ``sem base``."""
    if bps is None:
        return "sem base"
    sign = "-" if bps < 0 else ""
    whole, frac = divmod(abs(bps), 100)
    return f"{sign}{whole:,}".replace(",", ".") + f",{frac:02d}%"
