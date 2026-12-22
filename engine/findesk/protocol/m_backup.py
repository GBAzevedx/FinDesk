"""Métodos do protocolo do módulo `backup`. Ver protocol/base.py e docs/BACKUP_RECOVERY.md.

A interface nunca envia caminhos: o destino escolhido chega como ``out_dir`` (token),
convertido em ``out_dir_path`` pelo Rust/ponte. Backups são identificados por
``location`` (``default`` = pasta de dados do app, ``custom`` = pasta escolhida) e pelo
nome do arquivo, revalidado pelo motor.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import Field

import findesk.backup.scheduler  # noqa: F401 - registra o gancho de "ao abrir o app/ambiente"
from findesk.backup import restore as backup_restore
from findesk.backup.service import get_service
from findesk.core.cancel import Progress
from findesk.core.errors import ValidationError
from findesk.protocol.base import _P, Empty, Method
from findesk.services.workspace import WorkspaceView

WsName = Literal["personal", "demo"]


class CreateParams(_P):
    workspaces: list[WsName] | None = Field(default=None, min_length=1, max_length=2)


class RefParams(_P):
    location: Literal["default", "custom"]
    name: str = Field(min_length=1, max_length=120)


class RestoreParams(RefParams):
    workspaces: list[WsName] = Field(min_length=1, max_length=2)
    restore_files: bool = False
    restore_settings: bool = False
    confirm: bool = False


class SettingsParams(_P):
    auto_enabled: bool | None = None
    on_open: bool | None = None
    interval_hours: int | None = Field(default=None, ge=0, le=168)
    retention: int | None = Field(default=None, ge=1, le=100)
    destination: Literal["default", "custom"] | None = None
    out_dir_path: str | None = Field(default=None, max_length=4096)  # vem de `out_dir: token`


def _create(ws: WorkspaceView, p: CreateParams, prog: Progress) -> dict[str, Any]:
    return get_service(ws.manager).create("manual", list(p.workspaces) if p.workspaces else None, prog)


def _verify(ws: WorkspaceView, p: RefParams, prog: Progress) -> dict[str, Any]:
    return get_service(ws.manager).verify(p.location, p.name, prog)


def _restore(ws: WorkspaceView, p: RestoreParams, prog: Progress) -> dict[str, Any]:
    if not p.confirm:
        raise ValidationError("Confirme a restauração: os dados atuais do ambiente serão substituídos.", code="confirmation_required")
    return backup_restore.restore(
        get_service(ws.manager),
        p.location,
        p.name,
        list(p.workspaces),
        restore_files=p.restore_files,
        restore_settings=p.restore_settings,
        prog=prog,
    )


def _settings(ws: WorkspaceView, p: SettingsParams, _: Progress) -> dict[str, Any]:
    changes = p.model_dump(exclude={"out_dir_path"}, exclude_none=True)
    return get_service(ws.manager).update_settings(changes, p.out_dir_path)


METHODS: dict[str, Method] = {
    "backup.status": Method(Empty, lambda ws, p, _: get_service(ws.manager).status()),
    "backup.list": Method(Empty, lambda ws, p, _: get_service(ws.manager).list_backups()),
    "backup.create": Method(CreateParams, _create, long_running=True),
    "backup.verify": Method(RefParams, _verify, long_running=True),
    "backup.restore": Method(RestoreParams, _restore, long_running=True),
    "backup.settings.update": Method(SettingsParams, _settings),
}
