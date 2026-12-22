"""Modelos de configuração e resultado da conciliação.

Dinheiro sempre em centavos ``int``. Ver docs/FINANCIAL_RULES.md e docs/modules/RECONCILIATION.md.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from findesk.core.money import MoneyStyle, RoundingMode

# Revisão do algoritmo deste pacote. Entra na impressão digital das execuções junto com
# ``findesk.RECON_ALGORITHM_VERSION``: resultados de uma revisão anterior não são reaproveitados.
ENGINE_REVISION = 2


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
    LATE_SETTLEMENT = "late_settlement"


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
    Status.LATE_SETTLEMENT: "Liquidação atrasada",
}

REASON_LABELS: dict[str, str] = {
    "exact": "Valores e chave coincidem.",
    "within_tolerance": "Diferença dentro da tolerância configurada explicitamente.",
    "amount_differs": "O valor recebido difere do valor esperado.",
    "date_differs": "As datas diferem além da tolerância configurada.",
    "late_settlement": "Valor confere, mas o repasse veio depois da janela de datas (dentro do limite de atraso configurado).",
    "no_settlement": "Nenhum registro correspondente na fonte de confirmação.",
    "missing_past_deadline": "Nenhum repasse até o prazo configurado, embora a fonte de confirmação cubra datas posteriores.",
    "no_reference": "Registro presente apenas na fonte de confirmação.",
    "duplicate_left": "Registros idênticos repetidos na fonte de referência (mesma chave).",
    "duplicate_key_left": "Mesma chave em registros diferentes na fonte de referência.",
    "duplicate_right": "Registros idênticos repetidos na fonte de confirmação (mesma chave).",
    "split_candidate": "A soma de vários registros confere com o esperado (sugestão 1:N — exige revisão).",
    "split_limit": "A soma de vários repasses confere, mas excede os limites configurados (quantidade ou janela de datas).",
    "split_settlement": "Vários repasses somam exatamente o valor esperado (1:N, combinação única).",
    "split_incomplete": "Repasses parciais recebidos: a soma ainda é menor que o esperado.",
    "split_or_duplicate": "Repasses idênticos somam o esperado: pode ser parcelamento ou duplicidade — exige revisão.",
    "batch_settlement": "Um repasse corresponde exatamente à soma de vários pagamentos (N:1, combinação única).",
    "batch_candidate": "A soma de vários pagamentos confere com o repasse, mas excede os limites configurados.",
    "many_to_many": "Vários pagamentos e vários repasses com a mesma chave — exige revisão.",
    "ambiguous_combination": "Mais de uma combinação de valores possível — nada foi escolhido automaticamente.",
    "combination_limit": "O limite de combinações foi atingido antes de garantir uma única solução — exige revisão.",
    "multiple_candidates": "Vários registros diferentes para a mesma chave.",
    "ambiguous_candidates": "Mais de uma correspondência possível por valor e data.",
    "ambiguous_late_candidates": "Mais de um repasse atrasado possível por valor — exige revisão.",
    "missing_key": "Registro sem chave de correspondência.",
    "invalid_amount": "Valor monetário inválido ou ausente.",
    "invalid_date": "Data inválida.",
    "missing_date": "Data ausente para estratégia que exige data.",
    "currency_mismatch": "Moedas diferentes — não há conversão automática.",
    "fee_formula_mismatch": "Bruto − desconto − taxa ≠ líquido informado.",
    "reversal": "Transação estornada na origem.",
    "reversal_total": "Pagamento estornado integralmente por registro(s) de estorno com a mesma chave.",
    "reversal_partial": "Estorno parcial descontado do esperado; o restante confere com o repasse.",
    "reversal_settled": "Pagamento estornado integralmente; repasse e estorno se anulam na confirmação.",
    "reversal_exceeds": "Os estornos superam o valor do pagamento — exige revisão.",
    "reversal_with_settlement": "Transação estornada, mas há repasse registrado.",
    "manual": "Decisão manual registrada.",
}

RULE_LABELS: dict[str, str] = {
    "id_amount": "Identificador + valor",
    "id_amount_date": "Identificador + valor + data",
    "amount_date": "Valor + janela de datas",
    "amount_date_late": "Valor + atraso de liquidação",
    "split_1n": "Repasses parciais (1:N)",
    "merge_n1": "Repasse agrupado (N:1)",
    "validation": "Validação de dados",
    "reversal": "Estorno",
}

Strategy = Literal["id_amount", "id_amount_date", "amount_date"]
FIELD_NAMES = ("key", "date", "amount", "fee", "net", "currency", "status", "description", "counterparty", "discount")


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


class SplitRule(BaseModel):
    """Repasses parciais (1:N) e agrupados (N:1). Desligado por padrão.

    A busca é limitada: só registros da mesma moeda e do mesmo sinal, dentro de ``window_days``,
    grupos de até ``max_group_size`` registros e no máximo ``max_combinations`` nós por busca.
    Mais de uma solução, conflito entre soluções ou limite atingido ⇒ revisão manual.
    """

    model_config = ConfigDict(extra="forbid")

    one_to_many: bool = False
    many_to_one: bool = False
    max_group_size: int = Field(default=4, ge=2, le=10)
    window_days: int = Field(default=7, ge=0, le=60)
    max_combinations: int = Field(default=20_000, ge=100, le=500_000)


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
    # Extensões (revisão 2). Todas desligadas por padrão.
    split: SplitRule = Field(default_factory=SplitRule)
    negative_is_reversal: bool = False
    late_settlement_days: int = Field(default=0, ge=0, le=120)
    missing_after_days: int = Field(default=0, ge=0, le=365)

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
        if self.late_settlement_days:
            if self.strategy == "id_amount":
                raise ValueError("Liquidação atrasada exige uma estratégia com data.")
            if self.late_settlement_days <= self.date_tolerance_days:
                raise ValueError("O limite de atraso deve ser maior que a tolerância de data.")
        if self.missing_after_days and ("date" not in self.left.columns or "date" not in self.right.columns):
            raise ValueError("O prazo para registro ausente exige a coluna de data nas duas fontes.")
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
    discount: int | None = None
    amount: int | None = None  # esperado líquido (L) ou recebido (R), em centavos
    currency: str | None = None
    status: str | None = None
    description: str | None = None
    counterparty: str | None = None
    rev_status: bool = False  # situação ∈ valores de estorno
    rev_negative: bool = False  # valor negativo tratado como estorno (opção explícita)
    errors: list[str] = field(default_factory=list)

    def content(self) -> tuple[object, ...]:
        """Conteúdo comparável (sem o índice): base do determinismo por permutação."""
        return (
            self.amount if self.amount is not None else 0,
            self.date.isoformat() if self.date else "",
            self.key or "",
            self.currency or "",
            self.description or "",
            self.counterparty or "",
            self.status or "",
            self.gross if self.gross is not None else 0,
        )


@dataclass(frozen=True)
class Breakdown:
    """Composição do valor esperado da fonte de referência de um grupo (centavos).

    Identidade: ``expected = gross − discount − fee − reversal``.
    """

    gross: int
    discount: int
    fee: int
    reversal: int

    @property
    def expected(self) -> int:
        return self.gross - self.discount - self.fee - self.reversal


def _record_parts(r: Record) -> tuple[int, int, int]:
    """(bruto, desconto, taxa) de um registro, de forma que bruto − desconto − taxa = esperado."""
    if r.amount is None:
        return 0, 0, 0
    gross = r.gross if r.gross is not None else r.amount
    discount = r.discount or 0
    return gross, discount, gross - discount - r.amount


@dataclass
class Group:
    status: Status
    reason: str
    left: list[Record] = field(default_factory=list)
    right: list[Record] = field(default_factory=list)
    confidence: Literal["alta", "media", "baixa"] | None = None
    rule: str = ""
    # Só nas estratégias por chave: registros de estorno com a mesma chave abatem o pagamento original.
    net_reversals: bool = False

    def roles(self) -> tuple[list[Record], list[Record], list[Record]]:
        """Separa a referência em (originais, lançamentos de estorno, marcações de estorno).

        * lançamento de estorno: registro de estorno que abate um original com a mesma chave;
        * marcação de estorno: registro com situação de estorno sem original (o próprio pagamento
          foi estornado) — não há nada a receber dele.
        """
        flagged = [r for r in self.left if r.rev_status or r.rev_negative]
        originals = [r for r in self.left if not (r.rev_status or r.rev_negative)]
        if not self.net_reversals:
            markers = [r for r in flagged if r.rev_status]
            return originals + [r for r in flagged if not r.rev_status], [], markers
        if not originals:
            originals = [r for r in flagged if not r.rev_status]
            flagged = [r for r in flagged if r.rev_status]
        if originals:
            return originals, flagged, []
        return [], [], flagged

    @property
    def breakdown(self) -> Breakdown:
        originals, entries, markers = self.roles()
        gross = discount = fee = reversal = 0
        for r in originals + markers:
            g, d, f = _record_parts(r)
            gross, discount, fee = gross + g, discount + d, fee + f
        for r in markers:
            reversal += r.amount or 0
        for r in entries:
            value = r.gross if r.gross is not None else r.amount
            reversal += abs(value or 0)
        return Breakdown(gross, discount, fee, reversal)

    @property
    def expected_cents(self) -> int:
        return self.breakdown.expected

    @property
    def actual_cents(self) -> int:
        return sum(r.amount or 0 for r in self.right)

    @property
    def difference_cents(self) -> int:
        return self.actual_cents - self.expected_cents
