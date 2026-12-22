"""Normalização pura de uma linha importada para uma transação (sem banco).

Nada ambíguo é convertido: datas com ano de 2 dígitos, datas inexistentes, valores
com mais de 2 casas ou separadores incompatíveis com o estilo escolhido viram
**rejeição com motivo**. Uma coluna de data no padrão mês/dia recusa a fonte inteira
(mesma regra da conciliação — ver docs/FINANCIAL_RULES.md).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Any

from findesk.core.dates import DateParseError, find_month_first_example, parse_date
from findesk.core.errors import ValidationError
from findesk.core.money import MoneyParseError, parse_money
from findesk.transactions.models import FIELD_LABELS, SourceConfig

# Limite por linha: R$ 10 bilhões. Mantém somas de milhões de linhas dentro do inteiro
# seguro do JavaScript (2^53 − 1), usado pela interface para exibir centavos.
MAX_ABS_CENTS = 10**12
MIN_YEAR, MAX_YEAR = 1900, 2100

REJECTION_LABELS: dict[str, str] = {
    "missing_date": "Data ausente.",
    "invalid_date": "Data inválida ou ambígua.",
    "date_out_of_range": f"Data fora do intervalo aceito ({MIN_YEAR}–{MAX_YEAR}).",
    "missing_amount": "Valor bruto ausente.",
    "invalid_amount": "Valor bruto inválido ou ambíguo.",
    "invalid_net": "Valor líquido inválido ou ambíguo.",
    "invalid_fee": "Taxa inválida ou ambígua.",
    "amount_too_large": "Valor acima do limite aceito (R$ 10 bilhões por linha).",
}
DETAIL_LABELS: dict[str, str] = {
    "two_digit_year": "ano com 2 dígitos",
    "format": "formato não reconhecido",
    "calendar": "data inexistente no calendário",
    "type": "tipo de célula não suportado",
    "excess_precision": "mais de 2 casas decimais",
    "not_finite": "número inválido",
    "bool": "valor lógico",
    "empty": "vazio após remover símbolos",
}


@dataclass(frozen=True)
class Normalized:
    row_index: int
    tx_date: str
    tx_time: str | None
    amount_cents: int
    net_cents: int | None
    fee_cents: int | None
    effective_cents: int
    identifier: str | None
    identifier_norm: str | None
    merchant: str | None
    merchant_norm: str | None
    category: str | None
    status: str | None
    status_norm: str | None
    description: str | None
    kind: str
    fee_mismatch: bool

    def as_db_tuple(self, source_id: int, role: str) -> tuple[Any, ...]:
        return (
            source_id,
            role,
            self.row_index,
            self.tx_date,
            self.tx_time,
            self.amount_cents,
            self.net_cents,
            self.fee_cents,
            self.effective_cents,
            self.identifier,
            self.identifier_norm,
            self.merchant,
            self.merchant_norm,
            self.category,
            self.status,
            self.status_norm,
            self.description,
            self.kind,
            1 if self.fee_mismatch else 0,
        )


@dataclass(frozen=True)
class Rejected:
    row_index: int
    reason: str
    field: str | None
    detail: str | None


def clean_text(cell: object) -> str | None:
    """Texto com espaços colapsados; números do Excel sem notação científica."""
    if cell is None:
        return None
    if isinstance(cell, Decimal):
        text = format(cell, "f")
    elif isinstance(cell, datetime):
        text = cell.strftime("%d/%m/%Y %H:%M") if (cell.hour or cell.minute) else cell.strftime("%d/%m/%Y")
    else:
        text = str(cell)
    text = " ".join(text.split())
    return text[:500] or None


def norm_text(text: str | None) -> str | None:
    return text.casefold() if text else None


class Normalizer:
    """Converte linhas de um conjunto segundo o mapeamento de uma fonte."""

    def __init__(self, columns: Sequence[str], config: SourceConfig):
        index = {name: i for i, name in enumerate(columns)}
        missing = [c for c in config.mapping.values() if c not in index]
        if missing:
            raise ValidationError(
                "Colunas do mapeamento não existem no conjunto de dados: " + ", ".join(missing[:5]),
                code="column_not_found",
                details={"columns": missing[:20]},
            )
        self.config = config
        self.col = {f: index[c] for f, c in config.mapping.items()}
        self.reversals = set(config.reversal_values)

    def check_month_first(self, rows: Sequence[Sequence[object]]) -> None:
        """Recusa a fonte se a coluna de data só faz sentido como mês/dia (ex.: 12/25/2025)."""
        pos = self.col["date"]
        example = find_month_first_example(r[pos] for r in rows if pos < len(r))
        if example is not None:
            col = self.config.mapping["date"]
            raise ValidationError(
                f"A coluna de data “{col}” parece usar o padrão mês/dia (ex.: {example}). "
                "O FinDesk só aceita dd/mm/aaaa ou aaaa-mm-dd para não ler datas trocadas: corrija a planilha de origem.",
                code="date_order_month_first",
                details={"column": col, "example": example},
            )

    def _get(self, row: Sequence[object], field: str) -> object:
        pos = self.col.get(field)
        return row[pos] if pos is not None and pos < len(row) else None

    def _money(self, row: Sequence[object], field: str) -> int | None:
        return parse_money(self._get(row, field), style=self.config.money_style)

    def normalize(self, row_index: int, row: Sequence[object]) -> Normalized | Rejected:
        # Data (obrigatória)
        try:
            dt = parse_date(self._get(row, "date"))
        except DateParseError as exc:
            return Rejected(row_index, "invalid_date", "date", str(exc.details.get("reason", "format")))
        if dt is None:
            return Rejected(row_index, "missing_date", "date", None)
        if not (MIN_YEAR <= dt.year <= MAX_YEAR):
            return Rejected(row_index, "date_out_of_range", "date", str(dt.year))

        # Valores (bruto obrigatório; líquido e taxa opcionais, mas nunca ignorados se inválidos)
        values: dict[str, int | None] = {}
        for field, reason in (("amount", "invalid_amount"), ("net", "invalid_net"), ("fee", "invalid_fee")):
            if field not in self.col:
                values[field] = None
                continue
            try:
                values[field] = self._money(row, field)
            except MoneyParseError as exc:
                return Rejected(row_index, reason, field, str(exc.details.get("reason", "format")))
        amount = values["amount"]
        if amount is None:
            return Rejected(row_index, "missing_amount", "amount", None)
        net, fee = values["net"], values["fee"]
        for v in (amount, net, fee):
            if v is not None and abs(v) > MAX_ABS_CENTS:
                return Rejected(row_index, "amount_too_large", "amount", None)

        effective = net if net is not None else amount - (fee or 0)
        identifier = clean_text(self._get(row, "identifier"))
        merchant = clean_text(self._get(row, "merchant"))
        status = clean_text(self._get(row, "status"))
        status_norm = norm_text(status)
        has_time = bool(dt.hour or dt.minute or dt.second)
        return Normalized(
            row_index=row_index,
            tx_date=dt.date().isoformat(),
            tx_time=dt.strftime("%H:%M:%S") if has_time else None,
            amount_cents=amount,
            net_cents=net,
            fee_cents=fee,
            effective_cents=effective,
            identifier=identifier,
            identifier_norm=norm_text(identifier),
            merchant=merchant,
            merchant_norm=norm_text(merchant),
            category=clean_text(self._get(row, "category")),
            status=status,
            status_norm=status_norm,
            description=clean_text(self._get(row, "description")),
            kind="reversal" if status_norm is not None and status_norm in self.reversals else "normal",
            fee_mismatch=net is not None and fee is not None and amount - fee != net,
        )


def rejection_label(reason: str, detail: str | None) -> str:
    base = REJECTION_LABELS.get(reason, reason)
    if detail and detail in DETAIL_LABELS:
        return f"{base} ({DETAIL_LABELS[detail]})"
    return base


def field_label(field: str | None) -> str:
    return FIELD_LABELS.get(field or "", field or "—")
