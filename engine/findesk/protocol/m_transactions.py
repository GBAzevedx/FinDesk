"""Métodos do protocolo do módulo `transactions`. Ver protocol/base.py e docs/modules/TRANSACTIONS.md."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import Field

from findesk.core.cancel import Progress
from findesk.protocol.base import _P, Empty, Method, path_field
from findesk.services.workspace import WorkspaceView
from findesk.transactions import export as tx_export
from findesk.transactions import query as tx_query
from findesk.transactions import store as tx_store
from findesk.transactions.models import Role, SortKey, SourceConfig, TxFilters


class SuggestParams(_P):
    dataset_id: int
    role: Role = "expected"


class PreviewParams(_P):
    dataset_id: int
    config: SourceConfig


class AddParams(_P):
    dataset_id: int
    name: str | None = Field(default=None, max_length=120)
    role: Role
    config: SourceConfig


class UpdateParams(_P):
    source_id: int
    name: str | None = Field(default=None, max_length=120)
    role: Role | None = None
    config: SourceConfig | None = None


class SourceIdParams(_P):
    source_id: int


class RejectionsParams(_P):
    source_id: int
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=100, ge=1, le=1000)


class QueryParams(_P):
    filters: TxFilters = Field(default_factory=TxFilters)
    sort: SortKey = "date"
    descending: bool = True
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=200, ge=1, le=1000)


class FiltersParams(_P):
    filters: TxFilters = Field(default_factory=TxFilters)


class TxIdParams(_P):
    tx_id: int


class ExportParams(_P):
    filters: TxFilters = Field(default_factory=TxFilters)
    sort: SortKey = "date"
    descending: bool = True
    kind: Literal["xlsx", "pdf", "csv"]
    ids: list[int] | None = Field(default=None, max_length=10_000)
    out_path: str = path_field()  # vem de `out_file: token`, preenchido pelo Rust/ponte
    overwrite: bool = False


def _add(ws: WorkspaceView, p: AddParams, prog: Progress) -> Any:
    return tx_store.add_source(ws.db(), p.dataset_id, p.name, p.role, p.config, prog)


def _update(ws: WorkspaceView, p: UpdateParams, prog: Progress) -> Any:
    return tx_store.update_source(ws.db(), p.source_id, name=p.name, role=p.role, config=p.config, progress=prog)


def _query(ws: WorkspaceView, p: QueryParams, _: Progress) -> dict[str, Any]:
    return tx_query.query(ws.db(), p.filters, sort=p.sort, descending=p.descending, offset=p.offset, limit=p.limit)


def _export(ws: WorkspaceView, p: ExportParams, prog: Progress) -> dict[str, Any]:
    prog.update("Gerando arquivo", 0, 0, force=True)
    return tx_export.export_transactions(
        ws.db(), p.filters, p.kind, p.out_path, sort=p.sort, descending=p.descending, ids=p.ids, overwrite=p.overwrite
    )


METHODS: dict[str, Method] = {
    "transactions.sources": Method(Empty, lambda ws, p, _: tx_store.list_sources(ws.db())),
    "transactions.source.suggest": Method(SuggestParams, lambda ws, p, _: tx_store.suggest_source(ws.db(), p.dataset_id, p.role)),
    "transactions.source.preview": Method(PreviewParams, lambda ws, p, _: tx_store.preview_source(ws.db(), p.dataset_id, p.config)),
    "transactions.source.add": Method(AddParams, _add, long_running=True),
    "transactions.source.update": Method(UpdateParams, _update, long_running=True),
    "transactions.source.sync": Method(SourceIdParams, lambda ws, p, prog: tx_store.sync_source(ws.db(), p.source_id, prog), long_running=True),
    "transactions.source.remove": Method(SourceIdParams, lambda ws, p, _: tx_store.remove_source(ws.db(), p.source_id)),
    "transactions.source.rejections": Method(
        RejectionsParams, lambda ws, p, _: tx_store.list_rejections(ws.db(), p.source_id, p.offset, p.limit)
    ),
    "transactions.query": Method(QueryParams, _query),
    "transactions.facets": Method(FiltersParams, lambda ws, p, _: tx_query.facets(ws.db(), p.filters)),
    "transactions.summary": Method(FiltersParams, lambda ws, p, _: tx_query.summary(ws.db(), p.filters)),
    "transactions.get": Method(TxIdParams, lambda ws, p, _: tx_query.get_transaction(ws.db(), p.tx_id)),
    "transactions.export": Method(ExportParams, _export, long_running=True),
}
