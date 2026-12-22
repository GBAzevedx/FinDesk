"""Modelos de configuração e resultado da conciliação."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from findesk.core.money import MoneyStyle, RoundingMode


class Status(StrEnum):
    RECONCILED = "reconciled"
    PENDING = "pending"
    AMOUNT_MISMATCH = "amount_mismatch"
    DATE_MISMATCH = "date_mismatch"
    DUPLICATE = "duplicate"
    MISSING = "missing"
    UNEXPECTED = "unexpected"
    PARTIAL = "partial"
    IN_REVIEW = "in_review"
    REJECTED = "rejected"
    REVERSED = "reversed"


STATUS_LABELS: dict[str, str] = {
    Status.RECONCILED: "Conciliado",
    Status.PENDING: "Pendente",
    Status.AMOUNT_MISMATCH: "Divergência de valor",
    Status.DATE_MISMATCH: "Divergência de data",
    Status.DUPLICATE: "Registro duplicado",
    Status.MISSING: "Registro ausente",
    Status.UNEXPECTED: "Registro inesperado",
    Status.PARTIAL: "Conciliação parcial",
    Status.IN_REVIEW: "Em revisão",
    Status.REJECTED: "Rejeitado",
    Status.REVERSED: "Estornado",
}

REASON_LABELS: dict[str, str] = {
    "exact": "Valores e chave coincidem.",
    "within_tolerance": "Diferença dentro da tolerância configurada explicitamente.",
    "amount_differs": "O valor recebido difere do valor esperado.",
    "date_differs": "As datas diferem além da tolerância configurada.",
    "no_settlement": "Nenhum registro correspondente na fonte de confirmação.",
    "no_reference": "Registro presente apenas na fonte de confirmação.",
    "duplicate_left": "Chave repetida na fonte de referência.",
    "duplicate_right": "Registros idênticos repetidos na fonte de confirmação.",
    "split_candidate": "A soma de vários registros confere com o esperado (sugestão 1:N — exige revisão).",
    "multiple_candidates": "Vários registros diferentes para a mesma chave.",
    "ambiguous_candidates": "Mais de uma correspondência possível por valor e data.",
    "missing_key": "Registro sem chave de correspondência.",
    "invalid_amount": "Valor monetário inválido ou ausente.",
    "invalid_date": "Data inválida.",
    "missing_date": "Data ausente para estratégia que exige data.",
    "currency_mismatch": "Moedas diferentes — não há conversão automática.",
    "fee_formula_mismatch": "Bruto − taxa ≠ líquido informado.",
    "reversal": "Transação estornada na origem.",
    "reversal_with_settlement": "Transação estornada, mas há repasse registrado.",
    "manual": "Decisão manual registrada.",
}

Strategy = Literal["id_amount", "id_amount_date", "amount_date"]
FIELD_NAMES = ("key", "date", "amount", "fee", "net", "currency", "status", "description", "counterparty")


class SideMapping(BaseModel):
    model_config = ConfigDict(extra="forbid")

    dataset_id: int
    columns: dict[str, str] = Field(default_factory=dict)
    money_style: MoneyStyle = "br"

    @field_validator("columns")
    @classmethod
    def _check_fields(cls, v: dict[str, str]) -> dict[str, str]:
        unknown = set(v) - set(FIELD_NAMES)
        if unknown:
            raise ValueError(f"Campos desconhecidos no mapeamento: {sorted(unknown)}")
        return {k: c for k, c in v.items() if c}


class FeeRule(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mode: Literal["none", "column", "percent"] = "none"
    percent_bps: int = Field(default=0, ge=0, le=10000)
    fixed_cents: int = Field(default=0, ge=0)
    rounding: RoundingMode = "half_up"


class ReconConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(default="Conciliação", max_length=120)
    strategy: Strategy = "id_amount"
    left: SideMapping
    right: SideMapping
    fee: FeeRule = Field(default_factory=FeeRule)
    date_tolerance_days: int = Field(default=0, ge=0, le=60)
    amount_tolerance_cents: int = Field(default=0, ge=0, le=100_00)
    reversal_values: list[str] = Field(default_factory=lambda: ["estorno", "estornado", "estornada"])
    case_sensitive_keys: bool = False

    @model_validator(mode="after")
    def _check_required(self) -> ReconConfig:
        for side_name, side in (("referência", self.left), ("confirmação", self.right)):
            if "amount" not in side.columns and not (side is self.left and "net" in side.columns):
                raise ValueError(f"Mapeie a coluna de valor da fonte de {side_name}.")
            if self.strategy in ("id_amount", "id_amount_date") and "key" not in side.columns:
                raise ValueError(f"Mapeie a coluna de chave (identificador) da fonte de {side_name}.")
            if self.strategy in ("id_amount_date", "amount_date") and "date" not in side.columns:
                raise ValueError(f"A estratégia escolhida exige a coluna de data da fonte de {side_name}.")
        if self.fee.mode == "column" and "fee" not in self.left.columns:
            raise ValueError("A regra de taxa por coluna exige mapear a coluna de taxa na fonte de referência.")
        if self.left.dataset_id == self.right.dataset_id:
            raise ValueError("Selecione dois conjuntos de dados diferentes.")
        return self


@dataclass
class Record:
    side: Literal["L", "R"]
    idx: int
    key: str | None = None  # chave normalizada, usada só na comparação
    display_key: str | None = None  # chave como aparece no arquivo (espaços colapsados)
    date: datetime | None = None
    gross: int | None = None
    fee: int | None = None
    net: int | None = None
    amount: int | None = None  # esperado (L) ou recebido (R), em centavos
    currency: str | None = None
    status: str | None = None
    description: str | None = None
    counterparty: str | None = None
    errors: list[str] = field(default_factory=list)


@dataclass
class Group:
    status: Status
    reason: str
    left: list[Record] = field(default_factory=list)
    right: list[Record] = field(default_factory=list)
    confidence: Literal["alta", "media", "baixa"] | None = None

    @property
    def expected_cents(self) -> int:
        return sum(r.amount or 0 for r in self.left)

    @property
    def actual_cents(self) -> int:
        return sum(r.amount or 0 for r in self.right)

    @property
    def difference_cents(self) -> int:
        return self.actual_cents - self.expected_cents
