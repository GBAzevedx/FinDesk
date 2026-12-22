"""Métodos do protocolo do módulo `automations`. Ver protocol/base.py e automations/service.py."""

from __future__ import annotations

from typing import Any

from pydantic import Field

from findesk.automations import service as auto
from findesk.automations.templates import available_templates
from findesk.core.cancel import Progress
from findesk.protocol.base import _P, Empty, Method
from findesk.security.paths import validate_directory
from findesk.services.workspace import WorkspaceView


class FlowId(_P):
    flow_id: int = Field(ge=1)


class SaveParams(_P):
    flow_id: int | None = Field(default=None, ge=1)
    name: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=500)
    template_id: str | None = Field(default=None, max_length=60)
    trigger: dict[str, Any]
    steps: list[dict[str, Any]] = Field(min_length=1, max_length=12)
    enabled: bool = True
    include_existing: bool = False
    # Preenchidos só pela camada desktop/ponte a partir de tokens (folder / out_dir).
    folder_path: str | None = Field(default=None, max_length=4096)
    out_dir_path: str | None = Field(default=None, max_length=4096)


class EnableParams(FlowId):
    enabled: bool


class HistoryParams(_P):
    flow_id: int | None = Field(default=None, ge=1)
    limit: int = Field(default=50, ge=1, le=500)


def _save(ws: WorkspaceView, p: SaveParams, _prog: Progress) -> dict[str, Any]:
    folder = str(validate_directory(p.folder_path)) if p.folder_path else None
    out_dir = str(validate_directory(p.out_dir_path)) if p.out_dir_path else None
    return auto.save_flow(
        ws.db(),
        flow_id=p.flow_id,
        name=p.name,
        description=p.description,
        template_id=p.template_id,
        trigger=p.trigger,
        steps=p.steps,
        folder_path=folder,
        out_dir_path=out_dir,
        enabled=p.enabled,
        include_existing=p.include_existing,
    )


def _delete(ws: WorkspaceView, p: FlowId, _prog: Progress) -> dict[str, Any]:
    auto.delete_flow(ws.db(), p.flow_id)
    return {"deleted": p.flow_id}


def _catalog(_ws: WorkspaceView, _p: Empty, _prog: Progress) -> dict[str, Any]:
    return {"methods": [{"method": m, "label": label} for m, label in auto.AUTOMATABLE.items()], "templates": available_templates()}


METHODS: dict[str, Method] = {
    "automations.list": Method(Empty, lambda ws, _p, _g: auto.list_flows(ws.db())),
    "automations.get": Method(FlowId, lambda ws, p, _g: auto.get_flow(ws.db(), p.flow_id)),
    "automations.save": Method(SaveParams, _save),
    "automations.delete": Method(FlowId, _delete),
    "automations.set_enabled": Method(EnableParams, lambda ws, p, _g: auto.set_enabled(ws.db(), p.flow_id, p.enabled)),
    "automations.run": Method(FlowId, lambda ws, p, g: auto.run_manual(ws, p.flow_id, g), long_running=True),
    "automations.tick": Method(Empty, lambda ws, _p, g: auto.tick(ws, g), long_running=True),
    "automations.history": Method(HistoryParams, lambda ws, p, _g: auto.history(ws.db(), p.flow_id, p.limit)),
    "automations.catalog": Method(Empty, _catalog),
}
