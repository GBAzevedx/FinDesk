"""Ambientes isolados: pessoal e demonstração.

Cada ambiente tem seu próprio arquivo SQLite. A restauração da demonstração
apaga **somente** ``demo.sqlite3`` (verificado por nome e por pasta).
"""

from __future__ import annotations

import json
import sys
import threading
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from findesk.backup.journal import recover_interrupted_restore
from findesk.core.errors import ConflictError, ValidationError
from findesk.storage.db import DB_FILES, Database, Workspace, utcnow

# Ganchos chamados quando o banco de um ambiente é aberto pela primeira vez neste processo
# ("ao abrir o app/ambiente"). Usado pelo backup automático (findesk/backup/scheduler.py),
# que só agenda trabalho em segundo plano: um gancho nunca deve bloquear nem lançar.
OpenHook = Callable[["WorkspaceManager", Workspace], None]
_OPEN_HOOKS: list[OpenHook] = []


def register_open_hook(hook: OpenHook) -> None:
    if hook not in _OPEN_HOOKS:
        _OPEN_HOOKS.append(hook)


class WorkspaceManager:
    def __init__(self, data_dir: Path):
        self.data_dir = data_dir.resolve()
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._dbs: dict[Workspace, Database] = {}
        self.active: Workspace = "personal"
        # Ambiente em restauração -> thread dona. Outras threads recebem ConflictError em db().
        self._maintenance: dict[Workspace, int] = {}
        self._closers: list[Callable[[], None]] = []
        # Uma restauração interrompida (queda no meio) é desfeita ANTES de abrir qualquer banco.
        self.recovered_restore = recover_interrupted_restore(self.data_dir)

    def db(self, workspace: Workspace | None = None) -> Database:
        ws = workspace or self.active
        opened = False
        with self._lock:
            owner = self._maintenance.get(ws)
            if owner is not None and owner != threading.get_ident():
                raise ConflictError(
                    "Este ambiente está sendo restaurado de um backup. Aguarde a conclusão e tente novamente.",
                    code="restore_in_progress",
                )
            if ws not in self._dbs:
                self._dbs[ws] = Database(self.data_dir / DB_FILES[ws])
                opened = True
            db = self._dbs[ws]
        if opened:
            for hook in list(_OPEN_HOOKS):
                try:
                    hook(self, ws)
                except Exception as exc:  # um gancho nunca derruba a abertura do banco
                    sys.stderr.write(f"[warn] open hook: {type(exc).__name__}\n")
        return db

    def is_open(self, workspace: Workspace) -> bool:
        with self._lock:
            return workspace in self._dbs

    def in_maintenance(self, workspace: Workspace) -> bool:
        with self._lock:
            return workspace in self._maintenance

    @contextmanager
    def exclusive(self, workspaces: Iterable[Workspace]) -> Iterator[None]:
        """Reserva ambientes para a restauração: só a thread atual consegue abrir seus bancos."""
        wanted = list(dict.fromkeys(workspaces))
        me = threading.get_ident()
        with self._lock:
            if any(w in self._maintenance for w in wanted):
                raise ConflictError("Já existe uma restauração em andamento.", code="restore_in_progress")
            for w in wanted:
                self._maintenance[w] = me
        try:
            yield
        finally:
            with self._lock:
                for w in wanted:
                    self._maintenance.pop(w, None)

    def close_workspace(self, workspace: Workspace) -> None:
        """Fecha a conexão de um ambiente (a próxima chamada de db() reabre)."""
        with self._lock:
            db = self._dbs.pop(workspace, None)
        if db is not None:
            db.close()

    def add_closer(self, fn: Callable[[], None]) -> None:
        with self._lock:
            self._closers.append(fn)

    def set_active(self, workspace: str) -> Workspace:
        if workspace not in DB_FILES:
            raise ValidationError("Ambiente inválido.", code="invalid_workspace")
        self.active = workspace
        self.db()
        return self.active

    def reset_demo(self) -> None:
        """Remove somente o banco de demonstração. Nunca toca no ambiente pessoal."""
        with self._lock:
            owner = self._maintenance.get("demo")
            if owner is not None and owner != threading.get_ident():
                raise ConflictError("A demonstração está sendo restaurada de um backup. Aguarde.", code="restore_in_progress")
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
            self._clear_demo_receipts()

    def _clear_demo_receipts(self) -> None:
        """Apaga as cópias de comprovantes da demonstração (``receipts/demo``).

        Só arquivos comuns diretamente dentro da pasta, com nome fixo de ambiente e recusa de links.
        ``receipts/personal`` nunca é tocada.
        """
        from findesk.security.paths import _is_link_or_reparse

        root = self.data_dir / "receipts"
        demo = root / "demo"
        if not demo.exists():
            return
        if _is_link_or_reparse(root) or _is_link_or_reparse(demo) or not demo.is_dir() or demo.parent != root:
            raise ValidationError("Verificação de segurança falhou ao restaurar a demonstração.", code="unsafe_reset")
        for f in demo.iterdir():
            if f.parent == demo and f.is_file() and not _is_link_or_reparse(f):
                f.unlink()

    def view(self) -> WorkspaceView:
        """Fixa o ambiente ativo no momento do despacho de uma requisição."""
        return WorkspaceView(self, self.active)

    def close(self) -> None:
        with self._lock:
            closers, self._closers = self._closers, []
        for fn in closers:  # serviços em segundo plano (backup automático) param antes dos bancos
            try:
                fn()
            except Exception as exc:
                sys.stderr.write(f"[warn] closer: {type(exc).__name__}\n")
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

    @property
    def manager(self) -> WorkspaceManager:
        """Gerenciador dos ambientes (usado pelo backup, que trabalha com os dois bancos)."""
        return self._manager
