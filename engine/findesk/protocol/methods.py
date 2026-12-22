"""Métodos expostos pelo motor. Lista fechada (allowlist) com parâmetros validados.

Nenhum método executa comandos, avalia expressões ou acessa caminhos que não
tenham sido entregues explicitamente pela camada desktop.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import Field

from findesk import PROTOCOL_VERSION, __version__
from findesk.ai import context as ai_context
from findesk.ai import documents as ai_documents
from findesk.ai import store as ai_store
from findesk.ai.service import get_service, run_readonly_action
from findesk.core.cancel import Progress
from findesk.core.errors import ConflictError, ValidationError
from findesk.demo.generator import VOLUMES, generate
from findesk.ingestion.reader import ReadOptions
from findesk.protocol import m_automations, m_backup, m_documents, m_finance, m_recon, m_sheets, m_transactions
from findesk.protocol.base import _P, Empty, Method
from findesk.reconciliation.models import FeeRule, ReconConfig, SideMapping
from findesk.reporting.recon_report import export_run
from findesk.services import dashboard, datasets, recon
from findesk.services.workspace import WorkspaceView, log_operation_end, log_operation_start


class WorkspaceParams(_P):
    workspace: Literal["personal", "demo"]


class ReadOptionsModel(_P):
    encoding: Literal["auto", "utf-8", "utf-8-sig", "cp1252", "utf-16"] = "auto"
    delimiter: Literal["auto", ",", ";", "\t", "|"] = "auto"
    sheet: str | None = Field(default=None, max_length=255)
    header_row: int = Field(default=1, ge=0, le=1000)

    def to_options(self) -> ReadOptions:
        return ReadOptions(encoding=self.encoding, delimiter=self.delimiter, sheet=self.sheet, header_row=self.header_row)


class InspectParams(_P):
    path: str = Field(max_length=4096)
    options: ReadOptionsModel = Field(default_factory=ReadOptionsModel)


class ImportParams(InspectParams):
    name: str | None = Field(default=None, max_length=120)


class DatasetRowsParams(_P):
    dataset_id: int
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=100, ge=1, le=1000)


class DatasetIdParams(_P):
    dataset_id: int


class ReconRunParams(_P):
    config: ReconConfig


class RunIdParams(_P):
    run_id: int


class GroupsParams(_P):
    run_id: int
    statuses: list[str] | None = Field(default=None, max_length=20)
    search: str | None = Field(default=None, max_length=200)
    sort: str = "group_no"
    descending: bool = False
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=200, ge=1, le=1000)


class GroupParams(_P):
    run_id: int
    group_no: int


class DecideParams(_P):
    run_id: int
    group_nos: list[int] = Field(min_length=1, max_length=5000)
    new_status: Literal["reconciled", "rejected", "in_review", "revert"]
    justification: str = Field(max_length=1000)


class ExportParams(_P):
    run_id: int
    kind: Literal["xlsx", "pdf", "csv"]
    path: str = Field(max_length=4096)
    overwrite: bool = False


class DashboardParams(_P):
    period: Literal["today", "7d", "30d", "month", "prev_month", "custom", "all"] = "30d"
    start: str | None = Field(default=None, max_length=10)
    end: str | None = Field(default=None, max_length=10)
    tz_offset_minutes: int | None = Field(default=None, ge=-840, le=840)


class HistoryParams(_P):
    kind: str | None = Field(default=None, max_length=40)
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=50, ge=1, le=500)


class DemoLoadParams(_P):
    volume: int = 1_000
    seed: int = Field(default=2025, ge=0, le=2**31 - 1)
    replace: bool = False


class AIContextModel(_P):
    dataset_id: int | None = None
    run_id: int | None = None
    group_no: int | None = None
    document_ids: list[int] = Field(default_factory=list, max_length=5)


class AIHistoryItem(_P):
    role: Literal["user", "assistant"]
    content: str = Field(max_length=20_000)


class AIChatParams(_P):
    conversation_id: int | None = None
    message: str = Field(default="", max_length=12_000)
    context: AIContextModel | None = None
    regenerate: bool = False
    save: bool | None = None
    history: list[AIHistoryItem] | None = Field(default=None, max_length=40)


class AISettingsParams(_P):
    enabled: bool | None = None
    model: str | None = Field(default=None, max_length=200)
    num_ctx: int | None = None
    temperature: float | None = None
    max_tokens: int | None = None
    keep_alive_minutes: int | None = None
    save_history: bool | None = None
    show_thinking: bool | None = None
    thinking_budget: int | None = None
    history_messages: int | None = None


class ConversationIdParams(_P):
    conversation_id: int


class ConversationListParams(_P):
    search: str | None = Field(default=None, max_length=200)


class ConversationRenameParams(_P):
    conversation_id: int
    title: str = Field(min_length=1, max_length=80)


class DocumentAddParams(_P):
    path: str = Field(max_length=4096)


class DocumentIdParams(_P):
    document_id: int


class AIPlanParams(_P):
    request: str = Field(min_length=1, max_length=2000)


class AIActionParams(_P):
    op: Literal["dataset_summary", "find_duplicates"]
    dataset_id: int


def _info(ws: WorkspaceView, p: Empty, _: Progress) -> dict[str, Any]:
    return {"version": __version__, "protocol": PROTOCOL_VERSION, "workspace": ws.active}


def _set_workspace(ws: WorkspaceView, p: WorkspaceParams, _: Progress) -> dict[str, Any]:
    return {"workspace": ws.set_active(p.workspace)}


def _inspect(ws: WorkspaceView, p: InspectParams, prog: Progress) -> Any:
    return datasets.inspect_file(p.path, p.options.to_options(), prog)


def _import(ws: WorkspaceView, p: ImportParams, prog: Progress) -> Any:
    return datasets.import_file(ws.db(), p.path, p.options.to_options(), p.name, prog)


def _demo_load(ws: WorkspaceView, p: DemoLoadParams, prog: Progress) -> Any:
    if ws.active != "demo":
        raise ValidationError("Dados de demonstração só podem ser carregados no ambiente de demonstração.", code="wrong_workspace")
    if p.volume not in VOLUMES:
        raise ValidationError(f"Volume inválido. Use um de: {', '.join(map(str, VOLUMES))}.", code="invalid_volume")
    if datasets.list_datasets(ws.db()):
        if not p.replace:
            raise ConflictError("A demonstração já está carregada. Use “Restaurar demonstração” para recriá-la.", code="demo_loaded")
        ws.reset_demo()
    db = ws.db()
    op = log_operation_start(db, "demo", f"Demonstração carregada ({p.volume:,} pagamentos)".replace(",", "."))
    prog.update("Gerando dados fictícios", 0, 0, force=True)
    data = generate(p.volume, p.seed)
    pay_id = datasets.store_table(
        db, data.payments, "Pagamentos (demonstração)", "demo_pagamentos.csv", "demo", f"demo-pay-{p.volume}-{p.seed}", prog
    )
    set_id = datasets.store_table(
        db, data.settlements, "Repasses (demonstração)", "demo_repasses.csv", "demo", f"demo-set-{p.volume}-{p.seed}", prog
    )
    cfg = ReconConfig(
        name="Pagamentos × Repasses (demonstração)",
        strategy="id_amount",
        left=SideMapping(
            dataset_id=pay_id,
            columns={
                "key": "id_transacao",
                "date": "data_pagamento",
                "amount": "valor_bruto",
                "fee": "taxa",
                "status": "status",
                "counterparty": "estabelecimento",
                "description": "forma_pagamento",
            },
        ),
        right=SideMapping(dataset_id=set_id, columns={"key": "referencia", "date": "data_repasse", "amount": "valor_repasse"}),
        fee=FeeRule(mode="column"),
    )
    run = recon.run_reconciliation(db, cfg, prog)
    log_operation_end(db, op, "completed", ref_id=run["id"], detail={"volume": p.volume, "seed": p.seed, "scenarios": data.scenario_counts})
    return {"run_id": run["id"], "datasets": [pay_id, set_id], "scenarios": data.scenario_counts}


def _demo_reset(ws: WorkspaceView, p: Empty, _: Progress) -> Any:
    if ws.active != "demo":
        raise ValidationError("A restauração só pode ser feita no ambiente de demonstração.", code="wrong_workspace")
    ws.reset_demo()
    ws.db()
    return {"reset": True}


def _ai(ws: WorkspaceView) -> Any:
    return get_service(ws.data_dir)


def _ai_settings(ws: WorkspaceView, p: AISettingsParams, _: Progress) -> Any:
    return _ai(ws).update_settings({k: v for k, v in p.model_dump().items() if v is not None})


METHODS: dict[str, Method] = {
    "engine.info": Method(Empty, _info),
    "workspace.set": Method(WorkspaceParams, _set_workspace),
    "dataset.inspect": Method(InspectParams, _inspect, long_running=True),
    "dataset.import": Method(ImportParams, _import, long_running=True),
    "dataset.list": Method(Empty, lambda ws, p, _: datasets.list_datasets(ws.db())),
    "dataset.rows": Method(DatasetRowsParams, lambda ws, p, _: datasets.page_rows(ws.db(), p.dataset_id, p.offset, p.limit)),
    "dataset.suggest": Method(DatasetIdParams, lambda ws, p, _: datasets.suggest(ws.db(), p.dataset_id)),
    "recon.run": Method(ReconRunParams, lambda ws, p, prog: recon.run_reconciliation(ws.db(), p.config, prog), long_running=True),
    "recon.list": Method(Empty, lambda ws, p, _: recon.list_runs(ws.db())),
    "recon.get": Method(RunIdParams, lambda ws, p, _: recon.get_run(ws.db(), p.run_id)),
    "recon.groups": Method(
        GroupsParams,
        lambda ws, p, _: recon.list_groups(
            ws.db(), p.run_id, statuses=p.statuses, search=p.search, sort=p.sort, descending=p.descending, offset=p.offset, limit=p.limit
        ),
    ),
    "recon.group": Method(GroupParams, lambda ws, p, _: recon.get_group(ws.db(), p.run_id, p.group_no)),
    "recon.decide": Method(DecideParams, lambda ws, p, _: recon.decide(ws.db(), p.run_id, p.group_nos, p.new_status, p.justification)),
    "export.run": Method(
        ExportParams, lambda ws, p, _: export_run(ws.db(), p.run_id, p.kind, p.path, overwrite=p.overwrite), long_running=True
    ),
    "export.list": Method(Empty, lambda ws, p, _: dashboard.list_exports(ws.db())),
    "dashboard.summary": Method(
        DashboardParams, lambda ws, p, _: dashboard.summary(ws.db(), p.period, p.start, p.end, tz_offset_minutes=p.tz_offset_minutes)
    ),
    "history.list": Method(HistoryParams, lambda ws, p, _: dashboard.history(ws.db(), kind=p.kind, offset=p.offset, limit=p.limit)),
    "demo.load": Method(DemoLoadParams, _demo_load, long_running=True),
    "demo.reset": Method(Empty, _demo_reset),
    # FinDesk AI (Ollama local). Nenhum destes métodos executa comandos ou acessa a rede externa.
    "ai.status": Method(Empty, lambda ws, p, _: _ai(ws).status()),
    "ai.settings.update": Method(AISettingsParams, _ai_settings),
    "ai.settings.reset": Method(Empty, lambda ws, p, _: _ai(ws).reset_settings()),
    "ai.model.load": Method(Empty, lambda ws, p, prog: _ai(ws).load_model(prog), long_running=True),
    "ai.model.unload": Method(Empty, lambda ws, p, _: _ai(ws).unload_model()),
    "ai.benchmark": Method(Empty, lambda ws, p, prog: _ai(ws).benchmark(prog), long_running=True),
    "ai.chat": Method(AIChatParams, lambda ws, p, prog: _ai(ws).chat(ws.db(), p, prog), long_running=True),
    "ai.plan": Method(AIPlanParams, lambda ws, p, prog: _ai(ws).plan(ws.db(), p.request, prog), long_running=True),
    "ai.action.run": Method(AIActionParams, lambda ws, p, _: run_readonly_action(ws.db(), p.model_dump())),
    "ai.dataset.insights": Method(
        DatasetIdParams, lambda ws, p, _: ai_context.public_stats(ai_context.dataset_stats(ws.db(), p.dataset_id))
    ),
    "ai.conversation.list": Method(ConversationListParams, lambda ws, p, _: ai_store.list_all(ws.db(), p.search)),
    "ai.conversation.get": Method(ConversationIdParams, lambda ws, p, _: ai_store.get(ws.db(), p.conversation_id)),
    "ai.conversation.rename": Method(ConversationRenameParams, lambda ws, p, _: ai_store.rename(ws.db(), p.conversation_id, p.title)),
    "ai.conversation.delete": Method(ConversationIdParams, lambda ws, p, _: ai_store.delete(ws.db(), p.conversation_id)),
    "ai.history.clear": Method(Empty, lambda ws, p, _: ai_store.clear(ws.db())),
    "ai.document.add": Method(DocumentAddParams, lambda ws, p, prog: ai_documents.add_document(ws.db(), p.path, prog), long_running=True),
    "ai.document.list": Method(Empty, lambda ws, p, _: ai_documents.list_documents(ws.db())),
    "ai.document.remove": Method(DocumentIdParams, lambda ws, p, _: ai_documents.remove_document(ws.db(), p.document_id)),
}


# Métodos dos módulos (cada um em protocol/m_<modulo>.py). Nome repetido é erro de programação.
for _mod in (m_sheets, m_documents, m_finance, m_transactions, m_backup, m_automations, m_recon):
    for _name, _method in _mod.METHODS.items():
        if _name in METHODS:
            raise RuntimeError(f"método duplicado no protocolo: {_name}")
        METHODS[_name] = _method
