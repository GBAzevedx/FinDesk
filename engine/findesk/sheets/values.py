"""Conversões tipadas de células para as ferramentas de planilha.

Regras (iguais às do restante do FinDesk — docs/FINANCIAL_RULES.md):

* dinheiro em centavos ``int`` (``core.money.parse_money``), estilo de separadores explícito;
* datas por ``core.dates.parse_date`` (dd/mm/aaaa ou ISO); ordem mês/dia só quando o usuário escolhe;
* nada ambíguo é convertido por palpite: quem chama recebe ``ValueError``/erros de domínio e decide
  (rejeitar a linha, manter o valor e avisar…).
"""

from __future__ import annotations

import re
import unicodedata
from datetime import datetime
from decimal import Decimal, InvalidOperation
from typing import Literal

from findesk.core.dates import DateParseError, parse_date
from findesk.core.money import MoneyParseError, MoneyStyle, parse_money
from findesk.ingestion.profile import is_empty
from findesk.ingestion.reader import Cell
from findesk.services.datasets import cell_to_display

ValueType = Literal["text", "number", "money", "date"]
DateOrder = Literal["dmy", "mdy"]

_NUMBER = re.compile(r"^[+-]?\d+(?:\.\d+)?$")
_MDY = re.compile(r"^(?P<m>\d{1,2})[/.-](?P<d>\d{1,2})[/.-](?P<y>\d{4})(?:[ T](?P<H>\d{1,2}):(?P<M>\d{2})(?::(?P<S>\d{2}))?)?$")
_SPACES = re.compile(r"\s+")

__all__ = [
    "DateOrder",
    "ValueType",
    "cell_text",
    "fold",
    "is_empty",
    "key_text",
    "parse_date_ordered",
    "parse_number",
    "parse_typed",
    "strip_accents",
]


class TypedParseError(ValueError):
    """Valor incompatível com o tipo pedido (a mensagem é exibida ao usuário)."""


def cell_text(cell: Cell, col_type: str | None = None) -> str:
    return cell_to_display(cell, col_type)


def strip_accents(text: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c))


def fold(text: str) -> str:
    """Chave textual sem diferenciar maiúsculas/minúsculas nem acentos (ordenação e comparação)."""
    return strip_accents(text).casefold()


def key_text(cell: Cell, *, case_sensitive: bool = False, trim: bool = True) -> str:
    """Texto normalizado de uma célula para uso como chave (duplicidade, PROCV, comparação).

    Números inteiros do Excel (``Decimal('123')``/``Decimal('123.0')``) viram ``"123"``;
    textos são preservados (``"00123"`` continua diferente de ``"123"``: zeros à esquerda importam).
    """
    if isinstance(cell, Decimal) and cell.is_finite() and cell == cell.to_integral_value():
        text = str(int(cell))
    else:
        text = cell_to_display(cell)
    if trim:
        text = _SPACES.sub(" ", text.replace("\u00a0", " ")).strip()
    return text if case_sensitive else text.casefold()


def parse_number(cell: Cell, style: MoneyStyle = "br") -> Decimal | None:
    """Número (sem limite de casas): célula numérica ou texto no padrão de separadores informado."""
    if is_empty(cell):
        return None
    if isinstance(cell, Decimal):
        return cell
    if isinstance(cell, datetime):
        raise TypedParseError("Data não é um número.")
    text = str(cell).replace("\u00a0", "").replace(" ", "").strip()
    text = text.replace("R$", "").replace("r$", "")
    if style == "br":
        if "." in text and "," not in text and not re.fullmatch(r"[+-]?\d{1,3}(?:\.\d{3})+", text):
            raise TypedParseError("Ponto decimal não é aceito no padrão BR.")
        text = text.replace(".", "").replace(",", ".")
    else:
        if "," in text and not re.fullmatch(r"[+-]?\d{1,3}(?:,\d{3})+(?:\.\d+)?", text):
            raise TypedParseError("Vírgula decimal não é aceita no padrão US.")
        text = text.replace(",", "")
    if not _NUMBER.match(text):
        raise TypedParseError("Número em formato não reconhecido.")
    try:
        return Decimal(text)
    except InvalidOperation as exc:  # pragma: no cover - regex garante o formato
        raise TypedParseError("Número inválido.") from exc


def parse_date_ordered(cell: Cell, order: DateOrder = "dmy") -> datetime | None:
    """Data com ordem dia/mês escolhida pelo usuário. ``dmy`` usa as regras padrão do FinDesk."""
    if order == "dmy" or not isinstance(cell, str):
        try:
            return parse_date(cell)
        except DateParseError as exc:
            raise TypedParseError(exc.message) from exc
    text = cell.strip()
    if text == "":
        return None
    m = _MDY.match(text)
    if not m:
        try:  # ISO continua aceito
            return parse_date(text)
        except DateParseError as exc:
            raise TypedParseError(exc.message) from exc
    try:
        return datetime(int(m["y"]), int(m["m"]), int(m["d"]), int(m["H"] or 0), int(m["M"] or 0), int(m["S"] or 0))
    except ValueError as exc:
        raise TypedParseError("Data inexistente no calendário.") from exc


def parse_typed(cell: Cell, kind: ValueType, *, style: MoneyStyle = "br", order: DateOrder = "dmy") -> object:
    """Valor comparável conforme o tipo. ``None`` para vazio; ``TypedParseError`` se incompatível."""
    if is_empty(cell):
        return None
    if kind == "money":
        try:
            return parse_money(cell, style=style)
        except MoneyParseError as exc:
            raise TypedParseError(exc.message) from exc
    if kind == "number":
        return parse_number(cell, style)
    if kind == "date":
        return parse_date_ordered(cell, order)
    return fold(cell_text(cell).strip())
