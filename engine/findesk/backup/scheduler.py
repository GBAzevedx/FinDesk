"""Backup automático — somente enquanto o FinDesk está aberto.

* Desligado por padrão.
* Dispara ao abrir o app/ambiente (primeira abertura de um banco neste processo, via
  ``register_open_hook``) e, se configurado, a cada N horas por um temporizador
  **dentro do motor** (thread em segundo plano).
* Não registra tarefas agendadas do Windows, não inicia com o Windows e não roda com
  o app fechado. Se o app ficar fechado, o próximo backup acontece na abertura.
* Falha (ex.: disco externo desconectado) fica registrada no estado e aparece na
  interface; nada trava e nenhuma pasta é criada em outro lugar.
"""

from __future__ import annotations

import sys
import threading
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

from findesk.backup.settings import BackupSettings, SettingsStore
from findesk.core.cancel import CancelToken, Progress
from findesk.core.errors import FinDeskError
from findesk.services.workspace import WorkspaceManager, register_open_hook
from findesk.storage.db import Workspace, utcnow

if TYPE_CHECKING:
    from findesk.backup.service import BackupService

POLL_SECONDS = 60.0
OPEN_MIN_GAP = timedelta(hours=1)  # abrir e fechar o app várias vezes não gera um backup por abertura
RETRY_AFTER_FAILURE = timedelta(hours=1)


def _ts(iso: str | None) -> datetime | None:
    if not iso:
        return None
    try:
        dt = datetime.fromisoformat(iso)
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


def _gap(s: BackupSettings) -> timedelta | None:
    if s.interval_hours <= 0:
        return None
    gap = timedelta(hours=s.interval_hours)
    last = s.state.last
    if last is not None and last.kind == "auto" and not last.ok:
        gap = min(gap, RETRY_AFTER_FAILURE)
    return gap


def auto_due(s: BackupSettings, trigger: str, now: datetime) -> bool:
    """Regra pura: o backup automático deve rodar agora?"""
    if not s.auto_enabled:
        return False
    last = _ts(s.state.last_auto_at)
    if trigger == "open" and s.on_open and (last is None or now - last >= OPEN_MIN_GAP):
        return True
    gap = _gap(s)
    if gap is None:
        return False
    return last is None or now - last >= gap


def next_auto_at(s: BackupSettings) -> datetime | None:
    if not s.auto_enabled:
        return None
    gap = _gap(s)
    if gap is None:
        return None
    last = _ts(s.state.last_auto_at)
    return (last + gap) if last else datetime.now(UTC)


class AutoScheduler:
    def __init__(self, service: BackupService):
        self._svc = service
        self._lock = threading.Lock()
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._pending_open = False
        self._token: CancelToken | None = None

    def notify_open(self) -> None:
        with self._lock:
            self._pending_open = True
        self.refresh()

    def refresh(self) -> None:
        """Liga a thread se o automático estiver ativo e a acorda para reavaliar."""
        if self._stop.is_set() or not self._svc.store.load().auto_enabled:
            return
        with self._lock:
            if self._thread is None or not self._thread.is_alive():
                self._thread = threading.Thread(target=self._run, name="findesk-backup-auto", daemon=True)
                self._thread.start()
        self._wake.set()

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()
        token = self._token
        if token is not None:
            token.cancel()  # backup automático em andamento é interrompido (o temporário é apagado)
        t = self._thread
        if t is not None and t.is_alive() and t is not threading.current_thread():
            t.join(timeout=30)

    def _run(self) -> None:
        while not self._stop.is_set():
            self._wake.wait(timeout=POLL_SECONDS)
            self._wake.clear()
            if self._stop.is_set():
                return
            with self._lock:
                trigger = "open" if self._pending_open else "timer"
                self._pending_open = False
            try:
                self.run_if_due(trigger, datetime.now(UTC))
            except Exception as exc:  # o temporizador nunca derruba o motor
                sys.stderr.write(f"[warn] backup automático: {type(exc).__name__}\n")
            if not self._svc.store.load().auto_enabled:
                return

    def run_if_due(self, trigger: str, now: datetime) -> dict[str, object] | None:
        """Executa o backup automático se estiver na hora. Devolve o resultado ou ``None``."""
        svc = self._svc
        if not auto_due(svc.store.load(), trigger, now):
            return None
        if any(svc.manager.in_maintenance(w) for w in ("personal", "demo")):
            return None  # restauração em andamento: tenta de novo depois
        if not svc.op_lock.acquire(blocking=False):
            return None  # outro backup/restauração em andamento
        attempted = True
        try:
            token = CancelToken()
            self._token = token
            if self._stop.is_set():
                token.cancel()
            return svc.create_locked("auto", None, None, Progress(token=token))
        except FinDeskError as exc:
            if exc.code in ("restore_in_progress", "cancelled"):
                attempted = False
                return None
            return {"error": exc.code}
        finally:
            self._token = None
            if attempted:

                def mark(s: BackupSettings) -> None:
                    s.state.last_auto_at = utcnow()

                svc.store.mutate(mark)
            svc.op_lock.release()


def _on_open(manager: WorkspaceManager, _ws: Workspace) -> None:
    # Leitura barata do arquivo de preferências: com o automático desligado (padrão), nada acontece.
    if not SettingsStore(manager.data_dir).load().auto_enabled:
        return
    from findesk.backup.service import get_service

    get_service(manager).scheduler.notify_open()


register_open_hook(_on_open)
