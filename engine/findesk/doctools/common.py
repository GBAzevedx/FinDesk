"""Limites e utilitários de saída compartilhados pelas ferramentas de documentos."""

from __future__ import annotations

import hashlib
import os
import shutil
from collections.abc import Callable
from pathlib import Path
from typing import Any

from findesk.core.errors import ConflictError, FileAccessError
from findesk.reporting.atomic import atomic_write
from findesk.security.paths import MB, _is_link_or_reparse, safe_file_name, unique_output_path, validate_directory

# ------------------------------------------------------------------ limites
MAX_PDF_BYTES = 200 * MB
MAX_IMAGE_BYTES = 60 * MB
MAX_PDF_PAGES = 2000  # por PDF de entrada
MAX_OUTPUT_PAGES = 5000  # por PDF gerado (ex.: união)
MAX_TOTAL_INPUT_BYTES = 1024 * MB  # soma das entradas de uma operação
MAX_IMAGE_PIXELS = 60_000_000  # ~60 megapixels por imagem/quadro
MAX_IMAGE_FRAMES = 50  # quadros de um TIFF de várias páginas
MAX_SPLIT_OUTPUTS = 500  # arquivos gerados por uma separação
MAX_TEXT_PREVIEW_CHARS = 300_000  # texto devolvido à interface para revisão
MAX_TEXT_EXPORT_CHARS = 20_000_000
MAX_WALK_FILES = 5000  # arquivos considerados ao percorrer uma pasta
MAX_WALK_DEPTH = 8
MAX_COPY_BYTES = 500 * MB  # por arquivo copiado (renomear/organizar)
MAX_COPY_TOTAL_BYTES = 8 * 1024 * MB
MAX_HASH_BYTES = 4 * 1024 * MB  # por arquivo na busca de duplicados
INSPECT_TEXT_PAGES = 50  # páginas com trecho de texto na pré-visualização
INSPECT_PAGE_ROWS = 300  # páginas listadas na pré-visualização
THUMB_PX = 240

PDF_OUT = {".pdf"}
TXT_OUT = {".txt"}


def output_dir(raw: str) -> Path:
    return validate_directory(raw)


def new_output_path(directory: Path, name: str, extensions: set[str]) -> Path:
    """Nome livre na pasta de saída (``nome (2).ext``…). Nunca aponta para um arquivo existente."""
    return unique_output_path(directory, name, allowed_extensions=extensions)


def write_new_file(target: Path, writer: Callable[[Path], None], validator: Callable[[Path], None]) -> dict[str, Any]:
    """Grava ``target`` de forma atômica e validada, sem nunca substituir um arquivo existente."""

    def _validate(tmp: Path) -> None:
        validator(tmp)
        # Defesa extra: se outro programa criou o mesmo nome no meio da gravação, não substitui.
        if target.exists() or target.is_symlink():
            raise ConflictError("Um arquivo com o mesmo nome apareceu na pasta de saída durante a gravação.", code="output_exists")

    digest, size = atomic_write(target, writer, _validate)
    return {"name": target.name, "size": size, "sha256": digest}


def file_sha256(path: Path, *, chunk: int = 1024 * 1024, on_chunk: Callable[[int], None] | None = None) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while True:
            block = fh.read(chunk)
            if not block:
                break
            h.update(block)
            if on_chunk is not None:
                on_chunk(len(block))
    return h.hexdigest()


def copy_new_file(src: Path, target: Path) -> dict[str, Any]:
    """Cópia byte a byte para um arquivo novo; valida pelo sha256 e preserva a data de modificação."""
    src_hash = file_sha256(src)
    st = src.stat()

    def _write(tmp: Path) -> None:
        shutil.copyfile(src, tmp)
        os.utime(tmp, ns=(st.st_atime_ns, st.st_mtime_ns))

    def _check(tmp: Path) -> None:
        if file_sha256(tmp) != src_hash:
            raise FileAccessError("A cópia gravada não confere com o original.", code="copy_mismatch")

    return write_new_file(target, _write, _check)


def ensure_subdir(base: Path, parts: list[str]) -> Path:
    """Cria (se preciso) uma subpasta de ``base`` com nomes já higienizados, recusando links."""
    current = base
    for part in parts:
        current = current / safe_file_name(part, default="Outros")
        if _is_link_or_reparse(current):
            raise FileAccessError("A pasta de destino contém um link simbólico; escolha outra pasta.", code="symlink_rejected")
        if current.exists() and not current.is_dir():
            raise FileAccessError(f"Já existe um arquivo chamado “{current.name}” na pasta de saída.", code="not_a_folder")
        current.mkdir(exist_ok=True)
    return current
