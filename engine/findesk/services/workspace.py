"""Ambientes isolados: pessoal e demonstração.

Cada ambiente tem seu próprio arquivo SQLite. A restauração da demonstração
apaga **somente** ``demo.sqlite3`` (verificado por nome e por pasta).
"""

from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import Any

from findesk.core.errors import ValidationError
from findesk.storage.db import DB_FILES, Database, Workspace, utcnow


class WorkspaceManager:
    def __init__(self, data_dir: Path):
        self.data_dir = data_dir.resolve()
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._dbs: dict[Workspace, Database] = {}
        self.active: Workspace = "personal"

    def db(self, workspace: Workspace | None = None) -> Database:
        ws = workspace or self.active
        with self._lock:
            if ws not in self._dbs:
                self._dbs[ws] = Database(self.data_dir / DB_FILES[ws])
            return self._dbs[ws]

    def set_active(self, workspace: str) -> Workspace:
        if workspace not in DB_FILES:
            raise ValidationError("Ambiente inválido.", code="invalid_workspace")
        self.active = workspace
        self.db()
        return self.active

    def reset_demo(self) -> None:
        """Remove somente o banco de demonstração. Nunca toca no ambiente pessoal."""
        with self._lock:
            db = self._dbs.pop("demo", None)
            if db is not None:
                db.close()
            # Não usar resolve() no arquivo: com a virtualização de arquivos do Windows
            # (apps empacotados), o arquivo pode resolver para outra pasta física mesmo
            # estando na pasta de dados. A garantia vem do nome fixo + recusa de links.
            target = self.data_dir / DB_FILES["demo"]
            for suffix in ("", "-wal", "-shm"):
                p = target.with_name(target.name + suffix)
                if p.name not in {DB_FILES["demo"] + s for s in ("", "-wal", "-shm")} or p.parent != self.data_dir:
                    raise ValidationError("Verificação de segurança falhou ao restaurar a demonstração.", code="unsafe_reset")
                if p.is_symlink() or (p.exists() and not p.is_file()):
                    raise ValidationError("Verificação de segurança falhou ao restaurar a demonstração.", code="unsafe_reset")
                if p.exists():
                    p.unlink()

    def view(self) -> WorkspaceView:
        """Fixa o ambiente ativo no momento do despacho de uma requisição."""
        return WorkspaceView(self, self.active)

    def close(self) -> None:
        with self._lock:
            for db in self._dbs.values():
                db.close()
            self._dbs.clear()


def log_operation_start(db: Database, kind: str, title: str, detail: dict[str, Any] | None = None) -> int:
    with db.transaction() as conn:
        cur = conn.execute(
            "INSERT INTO operations(kind, title, status, detail_json, started_at) VALUES (?,?,?,?,?)",
            (kind, title, "running", json.dumps(detail or {}, ensure_ascii=False), utcnow()),
        )
        return int(cur.lastrowid or 0)


def log_operation_end(db: Database, op_id: int, status: str, *, ref_id: int | None = None, detail: dict[str, Any] | None = None) -> None:
    with db.transaction() as conn:
        if detail is None:
            conn.execute(
                "UPDATE operations SET status=?, ref_id=COALESCE(?, ref_id), finished_at=? WHERE id=?",
                (status, ref_id, utcnow(), op_id),
            )
        else:
            conn.execute(
                "UPDATE operations SET status=?, ref_id=COALESCE(?, ref_id), detail_json=?, finished_at=? WHERE id=?",
                (status, ref_id, json.dumps(detail, ensure_ascii=False), utcnow(), op_id),
            )


class WorkspaceView:
    """Ambiente vinculado a uma única requisição.

    Uma operação longa iniciada na demonstração continua gravando na
    demonstração mesmo que o usuário troque de ambiente no meio dela.
    """

    def __init__(self, manager: WorkspaceManager, active: Workspace):
        self._manager = manager
        self.active: Workspace = active

    def db(self, workspace: Workspace | None = None) -> Database:
        return self._manager.db(workspace or self.active)

    def set_active(self, workspace: str) -> Workspace:
        self.active = self._manager.set_active(workspace)
        return self.active

    def reset_demo(self) -> None:
        self._manager.reset_demo()

    @property
    def data_dir(self) -> Path:
        return self._manager.data_dir
