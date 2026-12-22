"""Métodos do protocolo do módulo `finance` (Despesas e Benefícios). Ver protocol/base.py.

Nenhum método movimenta dinheiro, acessa bancos ou abre conexões. Caminhos chegam apenas
como tokens convertidos pela camada desktop: ``file`` → ``path`` (comprovante de origem,
somente leitura) e ``out_file`` → ``out_path`` (relatório novo).
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import Field

from findesk.core.cancel import Progress
from findesk.finance import benefits, expenses
from findesk.finance.models import (
    BenefitImportConfig,
    BenefitStatus,
    DuplicateRule,
    ExpenseData,
    ExpenseFilter,
    ExpenseImportConfig,
    ExpenseStatus,
    RegistryKind,
    ReportFormat,
)
from findesk.finance.reports import export_benefit_report, export_expense_report
from findesk.protocol.base import _P, Empty, Method, path_field
from findesk.services.workspace import WorkspaceView

# ------------------------------------------------------------------------------ parâmetros


class IdParams(_P):
    id: int


class MonthParams(_P):
    month: str = Field(min_length=7, max_length=7)


class ExpenseListParams(_P):
    filter: ExpenseFilter = Field(default_factory=ExpenseFilter)
    sort: str = Field(default="date", max_length=20)
    descending: bool = True
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=200, ge=1, le=5000)


class ExpenseSaveParams(_P):
    id: int | None = None
    data: ExpenseData


class StatusSetParams(_P):
    ids: list[int] = Field(min_length=1, max_length=5000)
    status: ExpenseStatus


class NoteAddParams(_P):
    expense_id: int
    body: str = Field(min_length=1, max_length=2000)


class ReceiptAddParams(_P):
    expense_id: int
    path: str = path_field()


class RegistryKindParams(_P):
    kind: RegistryKind


class RegistrySaveParams(_P):
    kind: RegistryKind
    id: int | None = None
    name: str = Field(min_length=1, max_length=80)
    code: str = Field(default="", max_length=30)
    active: bool = True


class RegistryDeleteParams(_P):
    kind: RegistryKind
    id: int


class ExpenseImportParams(_P):
    config: ExpenseImportConfig


class ExpenseCommitParams(_P):
    config: ExpenseImportConfig
    include_duplicates: bool = False


class PeriodParams(_P):
    start: str | None = Field(default=None, max_length=10)
    end: str | None = Field(default=None, max_length=10)


class MonthlyParams(_P):
    month: str = Field(min_length=7, max_length=7)
    by: Literal["category", "department", "owner", "cost_center"] = "category"


class BudgetSaveParams(_P):
    id: int | None = None
    month: str = Field(min_length=7, max_length=7)
    category_id: int | None = None
    department_id: int | None = None
    amount_cents: int


class LimitSaveParams(_P):
    id: int | None = None
    period: Literal["monthly", "per_expense"]
    scope: Literal["category", "department", "owner"]
    ref_id: int
    amount_cents: int


class ExpenseReportParams(_P):
    by: Literal["category", "department"]
    start: str = Field(min_length=10, max_length=10)
    end: str = Field(min_length=10, max_length=10)
    statuses: list[ExpenseStatus] | None = Field(default=None, max_length=5)
    format: ReportFormat
    out_path: str = path_field()
    overwrite: bool = False


class CategorySaveParams(_P):
    id: int | None = None
    name: str = Field(min_length=1, max_length=80)
    active: bool = True
    sort_order: int = Field(default=0, ge=0, le=10_000)


class BeneficiaryListParams(_P):
    search: str | None = Field(default=None, max_length=200)
    department: str | None = Field(default=None, max_length=80)
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=200, ge=1, le=5000)
    reveal: bool = False


class BeneficiarySaveParams(_P):
    id: int
    name: str = Field(default="", max_length=160)
    department: str = Field(default="", max_length=80)
    active: bool = True


class BatchSaveParams(_P):
    id: int | None = None
    competence: str = Field(min_length=7, max_length=7)
    name: str = Field(min_length=1, max_length=120)


class BenefitImportParams(_P):
    config: BenefitImportConfig


class BenefitCommitParams(_P):
    config: BenefitImportConfig
    allow_reimport: bool = False


class CompareParams(_P):
    batch_id: int
    statuses: list[BenefitStatus] | None = Field(default=None, max_length=7)
    search: str | None = Field(default=None, max_length=200)
    department: str | None = Field(default=None, max_length=80)
    sort: str = Field(default="abs_difference_cents", max_length=30)
    descending: bool = True
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=200, ge=1, le=5000)
    reveal: bool = False


class BatchCompareParams(_P):
    base_batch_id: int
    batch_id: int
    basis: Literal["expected", "credited"] = "expected"
    statuses: list[Literal["new", "removed", "changed", "same"]] | None = Field(default=None, max_length=4)
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=200, ge=1, le=5000)
    reveal: bool = False


class BenefitReportParams(_P):
    batch_id: int
    format: ReportFormat
    out_path: str = path_field()
    reveal: bool = False
    overwrite: bool = False


# ------------------------------------------------------------------------------ handlers


def _rdir(ws: WorkspaceView) -> Any:
    return expenses.receipts_dir(ws.data_dir, ws.active)


def _registries(ws: WorkspaceView, p: Empty, _: Progress) -> dict[str, Any]:
    db = ws.db()
    return {k: expenses.list_registry(db, k) for k in expenses.REGISTRY_TABLES}


def _expense_list(ws: WorkspaceView, p: ExpenseListParams, _: Progress) -> Any:
    return expenses.list_expenses(ws.db(), p.filter, sort=p.sort, descending=p.descending, offset=p.offset, limit=p.limit)


def _expense_report(ws: WorkspaceView, p: ExpenseReportParams, prog: Progress) -> Any:
    prog.update("Reunindo despesas", 0, 0, force=True)
    data = expenses.report_data(ws.db(), p.by, p.start, p.end, p.statuses)
    prog.update("Gerando e validando o arquivo", 0, 0, force=True)
    return export_expense_report(ws.db(), data, p.format, p.out_path, overwrite=p.overwrite)


def _compare(ws: WorkspaceView, p: CompareParams, _: Progress) -> Any:
    return benefits.compare(
        ws.db(),
        p.batch_id,
        statuses=p.statuses,
        search=p.search,
        department=p.department,
        sort=p.sort,
        descending=p.descending,
        offset=p.offset,
        limit=p.limit,
        reveal=p.reveal,
    )


def _batch_compare(ws: WorkspaceView, p: BatchCompareParams, _: Progress) -> Any:
    return benefits.compare_batches(
        ws.db(), p.base_batch_id, p.batch_id, p.basis, reveal=p.reveal, offset=p.offset, limit=p.limit, statuses=p.statuses
    )


def _benefit_report(ws: WorkspaceView, p: BenefitReportParams, prog: Progress) -> Any:
    prog.update("Conferindo o lote", 0, 0, force=True)
    payload = benefits.export_payload(ws.db(), p.batch_id, p.reveal)
    prog.update("Gerando e validando o arquivo", 0, 0, force=True)
    return export_benefit_report(ws.db(), payload, p.format, p.out_path, overwrite=p.overwrite)


METHODS: dict[str, Method] = {
    # Despesas — lançamentos
    "expense.overview": Method(MonthParams, lambda ws, p, _: expenses.overview(ws.db(), p.month)),
    "expense.list": Method(ExpenseListParams, _expense_list),
    "expense.get": Method(IdParams, lambda ws, p, _: expenses.get_expense(ws.db(), p.id)),
    "expense.save": Method(ExpenseSaveParams, lambda ws, p, _: expenses.save_expense(ws.db(), p.id, p.data)),
    "expense.delete": Method(IdParams, lambda ws, p, _: expenses.delete_expense(ws.db(), _rdir(ws), p.id)),
    "expense.status.set": Method(StatusSetParams, lambda ws, p, _: expenses.set_status(ws.db(), p.ids, p.status)),
    "expense.note.add": Method(NoteAddParams, lambda ws, p, _: expenses.add_note(ws.db(), p.expense_id, p.body)),
    "expense.note.delete": Method(IdParams, lambda ws, p, _: expenses.delete_note(ws.db(), p.id)),
    # Despesas — comprovantes (cópia interna; original intocado)
    "expense.receipt.add": Method(ReceiptAddParams, lambda ws, p, _: expenses.add_receipt(ws.db(), _rdir(ws), p.expense_id, p.path)),
    "expense.receipt.remove": Method(IdParams, lambda ws, p, _: expenses.remove_receipt(ws.db(), _rdir(ws), p.id)),
    "expense.receipt.verify": Method(IdParams, lambda ws, p, _: expenses.verify_receipt(ws.db(), _rdir(ws), p.id)),
    # Despesas — cadastros
    "expense.registries": Method(Empty, _registries),
    "expense.registry.save": Method(
        RegistrySaveParams, lambda ws, p, _: expenses.save_registry(ws.db(), p.kind, p.id, p.name, p.code, p.active)
    ),
    "expense.registry.delete": Method(RegistryDeleteParams, lambda ws, p, _: expenses.delete_registry(ws.db(), p.kind, p.id)),
    # Despesas — importação de extratos (conjunto já importado em Planilhas)
    "expense.import.preview": Method(
        ExpenseImportParams, lambda ws, p, prog: expenses.preview_import(ws.db(), p.config, prog), long_running=True
    ),
    "expense.import.commit": Method(
        ExpenseCommitParams, lambda ws, p, prog: expenses.commit_import(ws.db(), p.config, p.include_duplicates, prog), long_running=True
    ),
    # Despesas — regras, alertas, orçamento e limites
    "expense.rule.get": Method(Empty, lambda ws, p, _: expenses.get_duplicate_rule(ws.db()).model_dump()),
    "expense.rule.set": Method(DuplicateRule, lambda ws, p, _: expenses.set_duplicate_rule(ws.db(), p)),
    "expense.duplicates": Method(PeriodParams, lambda ws, p, _: expenses.find_duplicates(ws.db(), p.start, p.end)),
    "expense.alerts": Method(MonthParams, lambda ws, p, _: expenses.alerts(ws.db(), p.month)),
    "expense.monthly": Method(MonthlyParams, lambda ws, p, _: expenses.monthly_comparison(ws.db(), p.month, p.by)),
    "expense.budget.list": Method(MonthParams, lambda ws, p, _: expenses.list_budgets(ws.db(), p.month)),
    "expense.budget.save": Method(
        BudgetSaveParams, lambda ws, p, _: expenses.save_budget(ws.db(), p.id, p.month, p.category_id, p.department_id, p.amount_cents)
    ),
    "expense.budget.delete": Method(IdParams, lambda ws, p, _: expenses.delete_budget(ws.db(), p.id)),
    "expense.limit.list": Method(Empty, lambda ws, p, _: expenses.list_limits(ws.db())),
    "expense.limit.save": Method(
        LimitSaveParams, lambda ws, p, _: expenses.save_limit(ws.db(), p.id, p.period, p.scope, p.ref_id, p.amount_cents)
    ),
    "expense.limit.delete": Method(IdParams, lambda ws, p, _: expenses.delete_limit(ws.db(), p.id)),
    "expense.report": Method(ExpenseReportParams, _expense_report, long_running=True),
    # Benefícios
    "benefit.category.list": Method(Empty, lambda ws, p, _: benefits.list_categories(ws.db())),
    "benefit.category.save": Method(
        CategorySaveParams, lambda ws, p, _: benefits.save_category(ws.db(), p.id, p.name, p.active, p.sort_order)
    ),
    "benefit.category.delete": Method(IdParams, lambda ws, p, _: benefits.delete_category(ws.db(), p.id)),
    "benefit.beneficiary.list": Method(
        BeneficiaryListParams,
        lambda ws, p, _: benefits.list_beneficiaries(
            ws.db(), search=p.search, department=p.department, offset=p.offset, limit=p.limit, reveal=p.reveal
        ),
    ),
    "benefit.beneficiary.save": Method(
        BeneficiarySaveParams, lambda ws, p, _: benefits.save_beneficiary(ws.db(), p.id, p.name, p.department, p.active)
    ),
    "benefit.beneficiary.delete": Method(IdParams, lambda ws, p, _: benefits.delete_beneficiary(ws.db(), p.id)),
    "benefit.batch.list": Method(Empty, lambda ws, p, _: benefits.list_batches(ws.db())),
    "benefit.batch.save": Method(BatchSaveParams, lambda ws, p, _: benefits.save_batch(ws.db(), p.id, p.competence, p.name)),
    "benefit.batch.delete": Method(IdParams, lambda ws, p, _: benefits.delete_batch(ws.db(), p.id)),
    "benefit.import.preview": Method(
        BenefitImportParams, lambda ws, p, prog: benefits.preview_import(ws.db(), p.config, prog), long_running=True
    ),
    "benefit.import.commit": Method(
        BenefitCommitParams, lambda ws, p, prog: benefits.commit_import(ws.db(), p.config, p.allow_reimport, prog), long_running=True
    ),
    "benefit.compare": Method(CompareParams, _compare),
    "benefit.batch.compare": Method(BatchCompareParams, _batch_compare),
    "benefit.report": Method(BenefitReportParams, _benefit_report, long_running=True),
}
