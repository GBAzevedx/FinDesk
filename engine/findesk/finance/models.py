"""Modelos validados (pydantic) de Despesas e Benefícios. Dinheiro sempre em centavos ``int``."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

ExpenseStatus = Literal["pending", "submitted", "approved", "rejected", "reimbursed"]
RegistryKind = Literal["category", "cost_center", "department", "owner"]
ReportFormat = Literal["xlsx", "pdf", "csv"]

EXPENSE_STATUS_LABELS: dict[str, str] = {
    "pending": "Pendente",
    "submitted": "Enviada",
    "approved": "Aprovada",
    "rejected": "Rejeitada",
    "reimbursed": "Reembolsada",
}
REGISTRY_LABELS: dict[str, str] = {
    "category": "Categoria",
    "cost_center": "Centro de custo",
    "department": "Departamento",
    "owner": "Responsável",
}

# Limite de segurança: inteiro que o JavaScript representa sem perda (2^53 - 1).
MAX_CENTS = 9_007_199_254_740_991


class _M(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ExpenseData(_M):
    expense_date: str = Field(min_length=10, max_length=10)
    description: str = Field(min_length=1, max_length=300)
    amount_cents: int = Field(ge=-MAX_CENTS, le=MAX_CENTS)
    category_id: int | None = None
    cost_center_id: int | None = None
    department_id: int | None = None
    owner_id: int | None = None
    supplier: str = Field(default="", max_length=160)
    payment_method: str = Field(default="", max_length=60)
    status: ExpenseStatus = "pending"
    notes: str = Field(default="", max_length=2000)


class ExpenseFilter(_M):
    start: str | None = Field(default=None, max_length=10)
    end: str | None = Field(default=None, max_length=10)
    statuses: list[ExpenseStatus] | None = Field(default=None, max_length=5)
    category_id: int | None = None
    cost_center_id: int | None = None
    department_id: int | None = None
    owner_id: int | None = None
    search: str | None = Field(default=None, max_length=200)
    only_missing_receipt: bool = False
    only_duplicates: bool = False


class DuplicateRule(_M):
    """Regra explícita de despesa duplicada provável.

    Valor idêntico (centavos) e mesmo fornecedor (normalizado) são SEMPRE exigidos;
    nunca se considera duplicidade apenas por valor igual.
    """

    date_window_days: int = Field(default=0, ge=0, le=30)
    match_owner: bool = False
    match_description: bool = False


class ExpenseMapping(_M):
    date: str = Field(max_length=255)
    description: str = Field(max_length=255)
    amount: str = Field(max_length=255)
    category: str | None = Field(default=None, max_length=255)
    cost_center: str | None = Field(default=None, max_length=255)
    department: str | None = Field(default=None, max_length=255)
    owner: str | None = Field(default=None, max_length=255)
    supplier: str | None = Field(default=None, max_length=255)
    payment_method: str | None = Field(default=None, max_length=255)
    notes: str | None = Field(default=None, max_length=255)


class ExpenseImportConfig(_M):
    dataset_id: int
    mapping: ExpenseMapping
    money_style: Literal["br", "us"]
    invert_sign: bool = False
    create_missing_registries: bool = False
    default_category_id: int | None = None
    default_cost_center_id: int | None = None
    default_department_id: int | None = None
    default_owner_id: int | None = None


# ----------------------------------------------------------------------------- Benefícios

IdentKindLit = Literal["cpf", "matricula"]
BenefitImportKind = Literal["beneficiaries", "expected", "credits"]
BenefitStatus = Literal[
    "ok",
    "divergent",
    "missing_credit",
    "unexpected_credit",
    "duplicate_payment",
    "duplicate_expected",
    "unregistered_credit",
]
BENEFIT_STATUS_LABELS: dict[str, str] = {
    "ok": "Conferido",
    "divergent": "Valor divergente",
    "missing_credit": "Previsto sem crédito",
    "unexpected_credit": "Crédito sem previsão",
    "duplicate_payment": "Pagamento duplicado",
    "duplicate_expected": "Previsão duplicada",
    "unregistered_credit": "Crédito sem beneficiário cadastrado",
}
BENEFIT_STATUS_ORDER: list[str] = [
    "ok",
    "divergent",
    "duplicate_payment",
    "duplicate_expected",
    "missing_credit",
    "unexpected_credit",
    "unregistered_credit",
]


class BenefitMapping(_M):
    ident: str = Field(max_length=255)
    name: str | None = Field(default=None, max_length=255)
    department: str | None = Field(default=None, max_length=255)
    amount: str | None = Field(default=None, max_length=255)
    category: str | None = Field(default=None, max_length=255)
    date: str | None = Field(default=None, max_length=255)
    reference: str | None = Field(default=None, max_length=255)


class BenefitImportConfig(_M):
    kind: BenefitImportKind
    dataset_id: int
    mapping: BenefitMapping
    ident_kind: IdentKindLit = "cpf"
    batch_id: int | None = None
    money_style: Literal["br", "us"] = "br"
    fixed_category_id: int | None = None
