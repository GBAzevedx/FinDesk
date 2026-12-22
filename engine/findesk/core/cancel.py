"""Cancelamento cooperativo e propagação de progresso."""

from __future__ import annotations

import threading
import time
from collections.abc import Callable

from findesk.core.errors import CancelledError

ProgressFn = Callable[[str, int, int], None]
StreamFn = Callable[[dict[str, object]], None]


def _noop_progress(stage: str, done: int, total: int) -> None:
    return None


class CancelToken:
    """Sinal de cancelamento verificado periodicamente pelas operações longas."""

    def __init__(self) -> None:
        self._event = threading.Event()

    def cancel(self) -> None:
        self._event.set()

    @property
    def cancelled(self) -> bool:
        return self._event.is_set()

    def check(self) -> None:
        if self._event.is_set():
            raise CancelledError()


class Progress:
    """Limita a frequência de eventos de progresso (no máximo ~10 por segundo)."""

    def __init__(
        self,
        emit: ProgressFn | None = None,
        token: CancelToken | None = None,
        min_interval: float = 0.1,
        stream: StreamFn | None = None,
    ):
        self._emit = emit or _noop_progress
        self._stream = stream
        self._token = token or CancelToken()
        self._min_interval = min_interval
        self._last = 0.0

    @property
    def token(self) -> CancelToken:
        return self._token

    def update(self, stage: str, done: int, total: int, *, force: bool = False) -> None:
        self._token.check()
        now = time.monotonic()
        if force or now - self._last >= self._min_interval or done == total:
            self._last = now
            self._emit(stage, done, total)

    def stream(self, payload: dict[str, object]) -> None:
        """Envia um trecho incremental (ex.: tokens gerados pelo assistente). Sem efeito fora do protocolo."""
        if self._stream is not None:
            self._stream(payload)
