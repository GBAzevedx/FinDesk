"""Servidor JSON-lines sobre stdin/stdout.

Envelope de requisição (uma linha JSON, UTF-8, até 1 MiB)::

    {"v": 1, "id": "op-123", "method": "recon.run", "params": {...}}

Mensagens de saída::

    {"v": 1, "type": "ready", "version": "0.1.0", "protocol": 1}
    {"v": 1, "type": "progress", "id": "op-123", "stage": "...", "done": 10, "total": 100}
    {"v": 1, "type": "result", "id": "op-123", "ok": true, "result": {...}}
    {"v": 1, "type": "result", "id": "op-123", "ok": false, "error": {"code": "...", "message": "...", "details": {}}}

Controle: ``$cancel`` (params.target = id) e ``$shutdown``.
"""

from __future__ import annotations

import json
import re
import sys
import threading
import traceback
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import IO, Any

from pydantic import ValidationError as PydanticValidationError

from findesk import PROTOCOL_VERSION, __version__
from findesk.core.cancel import CancelToken, Progress
from findesk.core.errors import CancelledError, FinDeskError
from findesk.protocol.methods import METHODS
from findesk.services.workspace import WorkspaceManager, WorkspaceView

MAX_MESSAGE_BYTES = 1024 * 1024
MAX_PENDING = 8
# 4 trabalhadores: uma geração de IA longa nunca bloqueia importações e consultas.
WORKERS = 4
_WORKSPACE_AGNOSTIC = frozenset(
    {
        "engine.info",
        "workspace.set",
        "ai.status",
        "ai.settings.update",
        "ai.settings.reset",
        "ai.model.load",
        "ai.model.unload",
        "ai.benchmark",
    }
)
_ID = re.compile(r"^[A-Za-z0-9_.:-]{1,64}$")


def _safe_trace(exc: BaseException) -> str:
    """Rastreamento sem a mensagem da exceção (que pode conter dados financeiros)."""
    frames = traceback.extract_tb(exc.__traceback__)
    where = " <- ".join(f"{Path(f.filename).name}:{f.lineno}:{f.name}" for f in reversed(frames[-6:]))
    return f"{type(exc).__name__} at {where}"


def _preload_native_modules() -> None:
    """Importa na thread principal as bibliotecas com extensões nativas.

    No Windows, importar módulos que carregam DLLs (numpy, via openpyxl) em uma
    thread de trabalho enquanto a thread principal está bloqueada lendo o
    stdin pode travar indefinidamente. Pré-carregar antes do ``ready`` evita o
    bloqueio e também a latência da primeira exportação.
    """
    import openpyxl  # noqa: F401
    import pypdf  # noqa: F401
    import reportlab.platypus  # noqa: F401
    import xlsxwriter  # noqa: F401


def _error_msg(req_id: str | None, code: str, message: str, details: dict[str, Any] | None = None) -> dict[str, Any]:
    return {"type": "result", "id": req_id, "ok": False, "error": {"code": code, "message": message, "details": details or {}}}


class Server:
    def __init__(self, data_dir: Path, stdin: IO[bytes], stdout: IO[bytes], stderr: IO[str] | None = None):
        self.workspace = WorkspaceManager(data_dir)
        self._in = stdin
        self._out = stdout
        self._err = stderr or sys.stderr
        self._write_lock = threading.Lock()
        self._tokens: dict[str, CancelToken] = {}
        self._tokens_lock = threading.Lock()
        self._pool = ThreadPoolExecutor(max_workers=WORKERS, thread_name_prefix="findesk")
        self._pending = threading.BoundedSemaphore(MAX_PENDING)

    # ------------------------------------------------------------------ saída
    def send(self, message: dict[str, Any]) -> None:
        message = {"v": PROTOCOL_VERSION, **message}
        data = json.dumps(message, ensure_ascii=False, separators=(",", ":"), default=str).encode("utf-8") + b"\n"
        with self._write_lock:
            self._out.write(data)
            self._out.flush()

    def log(self, level: str, text: str) -> None:
        try:
            self._err.write(f"[{level}] {text}\n")
            self._err.flush()
        except Exception:  # noqa: S110 - log nunca deve derrubar o motor
            pass

    def _error(self, req_id: str | None, code: str, message: str, details: dict[str, Any] | None = None) -> None:
        self.send(_error_msg(req_id, code, message, details))

    # ---------------------------------------------------------------- entrada
    def _read_line(self) -> bytes | None:
        line = self._in.readline(MAX_MESSAGE_BYTES + 1)
        if not line:
            return None
        if len(line) > MAX_MESSAGE_BYTES and not line.endswith(b"\n"):
            while True:  # descarta o restante da linha
                rest = self._in.readline(MAX_MESSAGE_BYTES)
                if not rest or rest.endswith(b"\n"):
                    break
            return b"__too_large__"
        return line

    def serve(self) -> None:
        _preload_native_modules()
        self.send({"type": "ready", "version": __version__, "protocol": PROTOCOL_VERSION})
        try:
            while True:
                line = self._read_line()
                if line is None:
                    break
                if line == b"__too_large__":
                    self._error(None, "message_too_large", "Mensagem excede o tamanho máximo permitido.")
                    continue
                if not line.strip():
                    continue
                if self._handle_line(line) == "shutdown":
                    break
        finally:
            with self._tokens_lock:
                for token in self._tokens.values():
                    token.cancel()
            self._pool.shutdown(wait=True, cancel_futures=True)
            self.workspace.close()

    def _handle_line(self, line: bytes) -> str | None:
        try:
            msg = json.loads(line.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            self._error(None, "invalid_json", "Mensagem inválida.")
            return None
        if not isinstance(msg, dict):
            self._error(None, "invalid_envelope", "Envelope inválido.")
            return None
        req_id = msg.get("id")
        if not isinstance(req_id, str) or not _ID.match(req_id):
            self._error(None, "invalid_envelope", "Identificador de operação ausente ou inválido.")
            return None
        if msg.get("v") != PROTOCOL_VERSION:
            self._error(req_id, "protocol_mismatch", f"Versão de protocolo incompatível (esperada {PROTOCOL_VERSION}).")
            return None
        method = msg.get("method")
        params = msg.get("params", {})
        if not isinstance(params, dict):
            self._error(req_id, "invalid_params", "Parâmetros devem ser um objeto.")
            return None
        if method == "$shutdown":
            self.send({"type": "result", "id": req_id, "ok": True, "result": {"shutdown": True}})
            return "shutdown"
        if method == "$cancel":
            target = params.get("target")
            with self._tokens_lock:
                token = self._tokens.get(target) if isinstance(target, str) else None
            if token:
                token.cancel()
            self.send({"type": "result", "id": req_id, "ok": True, "result": {"cancelled": bool(token)}})
            return None
        spec = METHODS.get(method) if isinstance(method, str) else None
        if spec is None:
            self._error(req_id, "unknown_method", "Operação não permitida.")
            return None
        # Proteção contra dessincronização interface × motor: a interface informa
        # o ambiente que está exibindo; se divergir do ativo, nada é lido ou gravado.
        expected = msg.get("ws")
        if expected is not None:
            if expected not in ("personal", "demo"):
                self._error(req_id, "invalid_envelope", "Ambiente inválido.")
                return None
            if method not in _WORKSPACE_AGNOSTIC and expected != self.workspace.active:
                self._error(
                    req_id,
                    "workspace_mismatch",
                    "O ambiente ativo mudou. A tela será atualizada; repita a operação.",
                    {"active": self.workspace.active},
                )
                return None
        try:
            parsed = spec.params.model_validate(params)
        except PydanticValidationError as exc:
            errors = [{"loc": ".".join(str(p) for p in e["loc"]), "msg": e["msg"]} for e in exc.errors()[:10]]
            first = errors[0]["msg"].removeprefix("Value error, ") if errors else "Parâmetros inválidos."
            self._error(req_id, "invalid_params", first, {"errors": errors})
            return None
        if not self._pending.acquire(blocking=False):
            self._error(req_id, "busy", "Muitas operações simultâneas. Aguarde a conclusão das tarefas em andamento.")
            return None
        token = CancelToken()
        with self._tokens_lock:
            if req_id in self._tokens:
                self._pending.release()
                self._error(req_id, "duplicate_id", "Já existe uma operação com este identificador.")
                return None
            self._tokens[req_id] = token
        self._pool.submit(self._execute, req_id, str(method), spec, parsed, token, self.workspace.view())
        return None

    def _execute(self, req_id: str, method: str, spec: Any, params: Any, token: CancelToken, view: WorkspaceView) -> None:
        def emit(stage: str, done: int, total: int) -> None:
            if spec.long_running:
                self.send({"type": "progress", "id": req_id, "stage": stage, "done": done, "total": total})

        def stream(payload: dict[str, object]) -> None:
            if spec.long_running:
                self.send({"type": "stream", "id": req_id, **payload})

        response: dict[str, Any]
        try:
            token.check()
            result = spec.handler(view, params, Progress(emit, token, stream=stream))
            response = {"type": "result", "id": req_id, "ok": True, "result": result}
        except CancelledError as exc:
            response = _error_msg(req_id, exc.code, exc.message)
        except FinDeskError as exc:
            response = _error_msg(req_id, exc.code, exc.message, exc.details)
        except PydanticValidationError as exc:
            response = _error_msg(req_id, "invalid_params", "Parâmetros inválidos.", {"count": exc.error_count()})
        except Exception as exc:
            self.log("error", f"{method}: {_safe_trace(exc)}")
            response = _error_msg(
                req_id, "internal_error", "Ocorreu um erro inesperado no motor de processamento. Os arquivos originais não foram alterados."
            )
        finally:
            # Libera o identificador ANTES de responder: o cliente pode reutilizá-lo logo após o resultado.
            with self._tokens_lock:
                self._tokens.pop(req_id, None)
            self._pending.release()
        self.send(response)
