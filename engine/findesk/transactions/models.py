"""Modelos (validados) das fontes de transações e dos filtros de consulta."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from findesk.core.money import MoneyStyle

Role = Literal["expected", "settlement", "general"]
ROLE_LABELS: dict[str, str] = {
    "expected": "Pagamentos esperados",
    "settlement": "Repasses recebidos",
    "general": "Movimentações gerais",
}

# Campos mapeáveis de uma fonte. ``date`` e ``amount`` são obrigatórios.
TX_FIELDS = ("identifier", "date", "amount", "net", "fee", "merchant", "category", "status", "description")
REQUIRED_FIELDS = ("date", "amount")
FIELD_LABELS: dict[str, str] = {
    "identifier": "Identificador",
    "date": "Data",
    "amount": "Valor bruto",
    "net": "Valor líquido",
    "fee": "Taxa",
    "merchant": "Estabelecimento",
    "category": "Categoria",
    "status": "Status/tipo",
    "description": "Descrição",
}
DEFAULT_REVERSAL_VALUES = ["estorno", "estornado", "estornada"]

# Situações de conciliação (iguais às de reconciliation/models.Status) + "none" (sem conciliação).
RECON_STATUSES = (
    "reconciled",
    "pending",
    "amount_mismatch",
    "date_mismatch",
    "duplicate",
    "missing",
    "unexpected",
    "partial",
    "in_review",
    "rejected",
    "reversed",
)
RECON_FILTER_VALUES = (*RECON_STATUSES, "none")

Period = Literal["all", "this_month", "prev_month", "last_30", "last_90", "custom"]
SortKey = Literal["date", "amount", "net", "identifier", "merchant", "category", "status", "source", "recon_status", "row"]


class _M(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SourceConfig(_M):
    """Configuração que define a materialização (mudou ⇒ re-sincronizar)."""

    mapping: dict[str, str] = Field(default_factory=dict)
    money_style: MoneyStyle = "br"
    reversal_values: list[str] = Field(default_factory=lambda: list(DEFAULT_REVERSAL_VALUES), max_length=20)

    @field_validator("mapping")
    @classmethod
    def _check_mapping(cls, v: dict[str, str]) -> dict[str, str]:
        unknown = set(v) - set(TX_FIELDS)
        if unknown:
            raise ValueError(f"Campos desconhecidos no mapeamento: {sorted(unknown)}")
        clean = {k: c for k, c in v.items() if c}
        for k, c in clean.items():
            if len(c) > 255:
                raise ValueError(f"Nome de coluna muito longo no campo {k}.")
        return clean

    @field_validator("reversal_values")
    @classmethod
    def _check_reversals(cls, v: list[str]) -> list[str]:
        out: list[str] = []
        for item in v:
            t = " ".join(item.split()).casefold()
            if len(t) > 60:
                raise ValueError("Valor de estorno muito longo (máximo 60 caracteres).")
            if t and t not in out:
                out.append(t)
        return out

    @model_validator(mode="after")
    def _check_required(self) -> SourceConfig:
        missing = [FIELD_LABELS[f] for f in REQUIRED_FIELDS if f not in self.mapping]
        if missing:
            raise ValueError(f"Mapeie as colunas obrigatórias: {', '.join(missing)}.")
        money = [self.mapping[f] for f in ("amount", "net", "fee") if f in self.mapping]
        if len(money) != len(set(money)):
            raise ValueError("Valor bruto, valor líquido e taxa precisam vir de colunas diferentes.")
        return self


class TxFilters(_M):
    period: Period = "all"
    start: str | None = Field(default=None, max_length=10)
    end: str | None = Field(default=None, max_length=10)
    tz_offset_minutes: int | None = Field(default=None, ge=-840, le=840)
    min_cents: int | None = Field(default=None, ge=-(10**15), le=10**15)
    max_cents: int | None = Field(default=None, ge=-(10**15), le=10**15)
    categories: list[str] | None = Field(default=None, max_length=50)
    statuses: list[str] | None = Field(default=None, max_length=50)
    recon_statuses: list[str] | None = Field(default=None, max_length=len(RECON_FILTER_VALUES))
    source_ids: list[int] | None = Field(default=None, max_length=100)
    roles: list[Role] | None = Field(default=None, max_length=3)
    kinds: list[Literal["normal", "reversal"]] | None = Field(default=None, max_length=2)
    search: str | None = Field(default=None, max_length=200)

    @field_validator("categories", "statuses")
    @classmethod
    def _short_items(cls, v: list[str] | None) -> list[str] | None:
        if v is not None and any(len(x) > 255 for x in v):
            raise ValueError("Valor de filtro muito longo.")
        return v

    @field_validator("recon_statuses")
    @classmethod
    def _valid_recon(cls, v: list[str] | None) -> list[str] | None:
        if v is not None:
            bad = [x for x in v if x not in RECON_FILTER_VALUES]
            if bad:
                raise ValueError(f"Situação de conciliação inválida: {bad}")
        return v
