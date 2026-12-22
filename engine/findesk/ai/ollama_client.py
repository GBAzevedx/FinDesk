"""Cliente mínimo da API local do Ollama (somente biblioteca padrão).

Privacidade: o endereço é fixo em loopback (127.0.0.1/::1/localhost). Qualquer
outro host é recusado antes de abrir conexão — nenhum dado sai do computador.
Endpoints usados: GET /api/version, /api/tags, /api/ps · POST /api/show, /api/chat.
"""

from __future__ import annotations

import contextlib
import http.client
import json
import queue
import socket
import threading
import time
from collections.abc import Generator
from typing import Any
from urllib.parse import urlsplit

from findesk.core.cancel import CancelToken
from findesk.core.errors import AIError, CancelledError

DEFAULT_ENDPOINT = "http://127.0.0.1:11434"
_LOOPBACK = {"127.0.0.1", "::1", "localhost"}
MAX_LINE_BYTES = 1024 * 1024
MAX_RESPONSE_BYTES = 8 * 1024 * 1024


def validate_endpoint(endpoint: str) -> tuple[str, int]:
    """Aceita apenas http em loopback. Devolve (host, porta)."""
    parts = urlsplit(endpoint.strip())
    host = (parts.hostname or "").lower()
    if parts.scheme != "http" or host not in _LOOPBACK:
        raise AIError(
            "O FinDesk AI só se conecta a um Ollama local (http://127.0.0.1). Endereços de rede ou internet não são permitidos.",
            code="ai_endpoint_not_local",
        )
    if parts.path not in ("", "/") or parts.query or parts.username or parts.password:
        raise AIError("Endereço do Ollama inválido.", code="ai_endpoint_not_local")
    return ("127.0.0.1" if host == "localhost" else host), parts.port or 11434


def _classify(status: int, text: str) -> AIError:
    low = text.lower()
    if status == 404 or ("model" in low and "not found" in low):
        return AIError(
            "O modelo selecionado não está instalado no Ollama. Instale-o ou escolha outro em Configurações.", code="ai_model_missing"
        )
    if "memory" in low or "out of memory" in low or "cudaMalloc".lower() in low or "requires more system memory" in low:
        return AIError(
            "Memória insuficiente para carregar o modelo. Feche outros programas, reduza o contexto ou use um modelo menor.",
            code="ai_out_of_memory",
        )
    if (
        "no such file" in low
        or "cannot find the path" in low
        or "o sistema não pode encontrar" in low
        or ("blob" in low and "not exist" in low)
    ):
        return AIError(
            "Os arquivos do modelo não foram encontrados. Se eles ficam em um disco externo, verifique se ele está conectado.",
            code="ai_storage_unavailable",
        )
    if "terminated" in low or "llama runner" in low or "llama-server" in low:
        return AIError(
            "O Ollama não conseguiu executar o modelo. Veja o diagnóstico em Configurações › Inteligência Artificial.",
            code="ai_runner_failed",
        )
    return AIError("O Ollama recusou a solicitação.", code="ai_error", details={"status": status})


class OllamaClient:
    def __init__(self, endpoint: str = DEFAULT_ENDPOINT, *, connect_timeout: float = 3.0):
        self.host, self.port = validate_endpoint(endpoint)
        self.connect_timeout = connect_timeout

    # ----------------------------------------------------------------- base
    def _conn(self, timeout: float) -> http.client.HTTPConnection:
        return http.client.HTTPConnection(self.host, self.port, timeout=timeout)

    def _request(self, method: str, path: str, body: dict[str, Any] | None = None, *, timeout: float = 15.0) -> Any:
        conn = self._conn(timeout)
        try:
            payload = json.dumps(body).encode("utf-8") if body is not None else None
            conn.request(method, path, body=payload, headers={"Content-Type": "application/json"} if payload else {})
            resp = conn.getresponse()
            data = resp.read(MAX_RESPONSE_BYTES + 1)
            if len(data) > MAX_RESPONSE_BYTES:
                raise AIError("Resposta do Ollama grande demais.", code="ai_bad_response")
            text = data.decode("utf-8", errors="replace")
            if resp.status >= 400:
                raise _classify(resp.status, _error_text(text))
            try:
                return json.loads(text) if text else {}
            except json.JSONDecodeError as exc:
                raise AIError("O Ollama respondeu em um formato inesperado.", code="ai_bad_response") from exc
        except (ConnectionRefusedError, ConnectionResetError, socket.gaierror, OSError) as exc:
            if isinstance(exc, (socket.timeout, TimeoutError)):
                raise AIError("O Ollama não respondeu a tempo.", code="ai_timeout") from exc
            raise AIError(
                "O Ollama não está em execução. Abra o aplicativo Ollama (ou execute “ollama serve”) e tente novamente.",
                code="ai_unavailable",
            ) from exc
        finally:
            conn.close()

    # ------------------------------------------------------------- endpoints
    def version(self) -> str:
        return str(self._request("GET", "/api/version", timeout=self.connect_timeout).get("version", ""))

    def tags(self) -> list[dict[str, Any]]:
        models = self._request("GET", "/api/tags").get("models", [])
        return [m for m in models if isinstance(m, dict) and isinstance(m.get("name"), str)]

    def ps(self) -> list[dict[str, Any]]:
        models = self._request("GET", "/api/ps").get("models", [])
        return [m for m in models if isinstance(m, dict)]

    def show(self, model: str) -> dict[str, Any]:
        out = self._request("POST", "/api/show", {"model": model}, timeout=30)
        return out if isinstance(out, dict) else {}

    def load(self, model: str, keep_alive: str | int, num_ctx: int) -> dict[str, Any]:
        """Pré-carrega o modelo (requisição vazia em /api/chat, conforme a documentação oficial)."""
        out = self._request(
            "POST", "/api/chat", {"model": model, "messages": [], "keep_alive": keep_alive, "options": {"num_ctx": num_ctx}}, timeout=600
        )
        return out if isinstance(out, dict) else {}

    def unload(self, model: str) -> None:
        self._request("POST", "/api/chat", {"model": model, "messages": [], "keep_alive": 0}, timeout=60)

    def chat_stream(
        self,
        body: dict[str, Any],
        token: CancelToken,
        *,
        first_token_timeout: float = 300.0,
        idle_timeout: float = 120.0,
        total_timeout: float = 900.0,
    ) -> Generator[dict[str, Any], None, None]:
        """Itera os blocos NDJSON de /api/chat (stream=true), com cancelamento e prazos.

        Uma thread lê o socket (bloqueante) e entrega as linhas numa fila; este laço
        verifica cancelamento e prazos a cada 0,25 s. Cancelar fecha o socket, o que
        desbloqueia a leitura e faz o Ollama interromper a geração.
        """
        conn = self._conn(self.connect_timeout)
        q: queue.Queue[tuple[str, Any]] = queue.Queue(maxsize=4096)

        def reader() -> None:
            try:
                if conn.sock is not None:
                    conn.sock.settimeout(None)
                resp = conn.getresponse()
                if resp.status >= 400:
                    q.put(("error", (resp.status, resp.read(65536).decode("utf-8", errors="replace"))))
                    return
                while True:
                    line = resp.readline(MAX_LINE_BYTES + 1)
                    if not line:
                        q.put(("eof", None))
                        return
                    q.put(("line", line))
            except BaseException as exc:
                q.put(("exc", exc))

        try:
            try:
                conn.request(
                    "POST",
                    "/api/chat",
                    body=json.dumps({**body, "stream": True}).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                )
            except OSError as exc:
                raise AIError(
                    "O Ollama não está em execução. Abra o aplicativo Ollama (ou execute “ollama serve”) e tente novamente.",
                    code="ai_unavailable",
                ) from exc
            thread = threading.Thread(target=reader, name="findesk-ollama-reader", daemon=True)
            thread.start()
            started = time.monotonic()
            last_data = started
            got_data = False
            while True:
                if token.cancelled:
                    raise CancelledError()
                now = time.monotonic()
                if now - started > total_timeout:
                    raise AIError("A resposta excedeu o tempo máximo e foi interrompida.", code="ai_timeout")
                if now - last_data > (idle_timeout if got_data else first_token_timeout):
                    raise AIError(
                        "O Ollama parou de responder." if got_data else "O Ollama demorou demais para carregar o modelo.", code="ai_timeout"
                    )
                try:
                    kind, value = q.get(timeout=0.25)
                except queue.Empty:
                    continue
                if kind == "error":
                    status, text = value
                    raise _classify(status, _error_text(text))
                if kind == "exc":
                    if token.cancelled:
                        raise CancelledError()
                    raise AIError(
                        "A conexão com o Ollama foi interrompida (o serviço pode ter sido reiniciado).", code="ai_incomplete"
                    ) from value
                if kind == "eof":
                    raise AIError("A resposta do Ollama terminou incompleta.", code="ai_incomplete")
                last_data = time.monotonic()
                line = value
                if len(line) > MAX_LINE_BYTES:
                    raise AIError("Bloco de resposta grande demais.", code="ai_bad_response")
                if not line.strip():
                    continue
                try:
                    data = json.loads(line)
                except json.JSONDecodeError as exc:
                    raise AIError("O Ollama respondeu em um formato inesperado.", code="ai_bad_response") from exc
                if not isinstance(data, dict):
                    raise AIError("O Ollama respondeu em um formato inesperado.", code="ai_bad_response")
                if "error" in data:
                    raise _classify(500, str(data["error"]))
                got_data = True
                yield data
                if data.get("done"):
                    return
        finally:
            _hard_close(conn)


def _hard_close(conn: http.client.HTTPConnection) -> None:
    sock = conn.sock
    if sock is not None:
        with contextlib.suppress(OSError):
            sock.shutdown(socket.SHUT_RDWR)
    conn.close()


def _error_text(text: str) -> str:
    try:
        data = json.loads(text)
        if isinstance(data, dict) and "error" in data:
            return str(data["error"])
    except json.JSONDecodeError:
        pass
    return text[:500]
