"""Gravação atômica de arquivos de saída.

1. Verifica espaço livre.
2. Grava em arquivo temporário na mesma pasta.
3. Valida o arquivo gerado (reabrindo-o).
4. Substitui o destino com ``os.replace`` (atômico no mesmo volume).

Se algo falhar, o temporário é removido e nenhum arquivo existente é alterado.
"""

from __future__ import annotations

import hashlib
import os
import shutil
import uuid
from collections.abc import Callable
from pathlib import Path

from findesk.core.errors import FileAccessError

MIN_FREE_BYTES = 50 * 1024 * 1024


def atomic_write(target: Path, writer: Callable[[Path], None], validator: Callable[[Path], None]) -> tuple[str, int]:
    free = shutil.disk_usage(target.parent).free
    if free < MIN_FREE_BYTES:
        raise FileAccessError("Espaço em disco insuficiente na pasta de destino.", code="disk_full")
    tmp = target.with_name(f".{target.stem}.{uuid.uuid4().hex[:8]}.tmp{target.suffix}")
    try:
        try:
            writer(tmp)
        except PermissionError as exc:
            raise FileAccessError("Sem permissão para gravar na pasta selecionada.", code="permission_denied") from exc
        except OSError as exc:
            if getattr(exc, "errno", None) == 28:
                raise FileAccessError("Espaço em disco insuficiente.", code="disk_full") from exc
            raise
        validator(tmp)
        digest = hashlib.sha256(tmp.read_bytes()).hexdigest()
        size = tmp.stat().st_size
        try:
            os.replace(tmp, target)
        except PermissionError as exc:
            raise FileAccessError(
                "O arquivo de destino está aberto em outro programa (ex.: Excel). Feche-o ou escolha outro nome.",
                code="file_locked",
            ) from exc
        return digest, size
    finally:
        if tmp.exists():
            tmp.unlink(missing_ok=True)
