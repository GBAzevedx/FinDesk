"""Validação de caminhos de arquivo recebidos pelo motor.

O motor só recebe caminhos já autorizados pelo usuário através de diálogos
nativos (camada Tauri). Ainda assim revalida tudo aqui (defesa em profundidade):

* caminho absoluto e normalizado
* arquivo regular existente (não diretório, não dispositivo)
* sem links simbólicos ou pontos de redirecionamento (reparse points)
* extensão permitida e tamanho máximo
"""

from __future__ import annotations

import os
import stat
from pathlib import Path

from findesk.core.errors import FileAccessError, LimitExceededError, UnsupportedFileError

MB = 1024 * 1024

INPUT_EXTENSIONS = {".csv", ".tsv", ".txt", ".xlsx"}
PDF_EXTENSIONS = {".pdf"}
IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp"}
# Tudo o que a camada desktop aceita como arquivo de origem (token "source").
SOURCE_EXTENSIONS = INPUT_EXTENSIONS | PDF_EXTENSIONS | IMAGE_EXTENSIONS
OUTPUT_EXTENSIONS = {".xlsx", ".csv", ".pdf"}
DEFAULT_MAX_INPUT_BYTES = 200 * MB

_FILE_ATTRIBUTE_REPARSE_POINT = 0x400


def _is_link_or_reparse(path: Path) -> bool:
    try:
        st = os.lstat(path)
    except OSError:
        return False
    if stat.S_ISLNK(st.st_mode):
        return True
    attrs = getattr(st, "st_file_attributes", 0)
    return bool(attrs & _FILE_ATTRIBUTE_REPARSE_POINT)


def display_name(path: str | Path) -> str:
    """Somente o nome do arquivo — nunca o caminho completo (privacidade em logs)."""
    return Path(path).name


def validate_input_file(
    raw_path: str,
    *,
    allowed_extensions: set[str] = INPUT_EXTENSIONS,
    max_bytes: int = DEFAULT_MAX_INPUT_BYTES,
) -> Path:
    if not isinstance(raw_path, str) or raw_path.strip() == "" or "\x00" in raw_path:
        raise FileAccessError("Caminho de arquivo inválido.", code="invalid_path")
    path = Path(raw_path)
    if not path.is_absolute():
        raise FileAccessError("O caminho do arquivo deve ser absoluto.", code="invalid_path")
    path = Path(os.path.normpath(path))
    if _is_link_or_reparse(path):
        raise FileAccessError(
            "Links simbólicos e atalhos de redirecionamento não são aceitos. Selecione o arquivo original.",
            code="symlink_rejected",
        )
    if not path.exists():
        raise FileAccessError(
            f"O arquivo “{display_name(path)}” não foi encontrado. Ele pode ter sido movido ou excluído.",
            code="file_not_found",
        )
    if not path.is_file():
        raise FileAccessError("O caminho selecionado não é um arquivo.", code="not_a_file")
    ext = path.suffix.lower()
    if ext not in allowed_extensions:
        raise UnsupportedFileError(
            f"Formato “{ext or 'sem extensão'}” não é suportado. Use: {', '.join(sorted(allowed_extensions))}.",
            code="unsupported_extension",
        )
    size = path.stat().st_size
    if size > max_bytes:
        raise LimitExceededError(
            f"O arquivo tem {size / MB:.1f} MB e excede o limite de {max_bytes / MB:.0f} MB.",
            code="file_too_large",
        )
    return path


def validate_output_path(raw_path: str, *, allowed_extensions: set[str] = OUTPUT_EXTENSIONS, overwrite: bool = False) -> Path:
    if not isinstance(raw_path, str) or raw_path.strip() == "" or "\x00" in raw_path:
        raise FileAccessError("Caminho de saída inválido.", code="invalid_path")
    path = Path(raw_path)
    if not path.is_absolute():
        raise FileAccessError("O caminho de saída deve ser absoluto.", code="invalid_path")
    path = Path(os.path.normpath(path))
    ext = path.suffix.lower()
    if ext not in allowed_extensions:
        raise UnsupportedFileError(f"Extensão de saída “{ext}” não permitida.", code="unsupported_extension")
    parent = path.parent
    if not parent.exists() or not parent.is_dir():
        raise FileAccessError("A pasta de destino não existe.", code="folder_not_found")
    if _is_link_or_reparse(path):
        raise FileAccessError("O destino é um link simbólico; escolha outro nome.", code="symlink_rejected")
    if path.exists() and not overwrite:
        raise FileAccessError(
            f"Já existe um arquivo “{display_name(path)}”. Confirme a substituição ou escolha outro nome.",
            code="output_exists",
        )
    return path


def validate_input_files(raw_paths: list[str], *, allowed_extensions: set[str], max_files: int = 200, max_bytes: int = DEFAULT_MAX_INPUT_BYTES) -> list[Path]:
    """Valida uma lista de arquivos de entrada (sem repetidos)."""
    if not raw_paths:
        raise FileAccessError("Selecione ao menos um arquivo.", code="no_files")
    if len(raw_paths) > max_files:
        raise LimitExceededError(f"Selecione no máximo {max_files} arquivos por vez.", code="too_many_files")
    out: list[Path] = []
    seen: set[str] = set()
    for raw in raw_paths:
        p = validate_input_file(raw, allowed_extensions=allowed_extensions, max_bytes=max_bytes)
        key = os.path.normcase(str(p))
        if key in seen:
            raise FileAccessError(f"O arquivo “{display_name(p)}” foi selecionado duas vezes.", code="duplicate_file")
        seen.add(key)
        out.append(p)
    return out


def validate_directory(raw_path: str) -> Path:
    """Pasta escolhida pelo usuário (saída ou pasta autorizada): absoluta, existente, sem links."""
    if not isinstance(raw_path, str) or raw_path.strip() == "" or "\x00" in raw_path:
        raise FileAccessError("Pasta inválida.", code="invalid_path")
    path = Path(raw_path)
    if not path.is_absolute():
        raise FileAccessError("O caminho da pasta deve ser absoluto.", code="invalid_path")
    path = Path(os.path.normpath(path))
    if _is_link_or_reparse(path):
        raise FileAccessError("Links simbólicos e pontos de nova análise não são aceitos como pasta.", code="symlink_rejected")
    if not path.exists():
        raise FileAccessError("A pasta não foi encontrada. Ela pode estar em um disco desconectado.", code="folder_not_found")
    if not path.is_dir():
        raise FileAccessError("O caminho selecionado não é uma pasta.", code="not_a_folder")
    return path


_RESERVED = set('<>:"/\\|?*')
_WIN_RESERVED_NAMES = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}


def safe_file_name(name: str, *, default: str = "arquivo") -> str:
    """Nome de arquivo seguro: sem separadores, caracteres reservados, controle ou nomes reservados do Windows."""
    cleaned = "".join("_" if (c in _RESERVED or ord(c) < 32) else c for c in name).strip().strip(".")
    cleaned = cleaned[:150] or default
    stem = cleaned.split(".")[0].upper()
    if stem in _WIN_RESERVED_NAMES:
        cleaned = f"_{cleaned}"
    return cleaned


def unique_output_path(directory: Path, name: str, *, allowed_extensions: set[str] = OUTPUT_EXTENSIONS) -> Path:
    """Caminho novo dentro de ``directory`` que nunca sobrescreve: ``nome (2).ext``, ``nome (3).ext``…"""
    base = safe_file_name(name)
    p = Path(base)
    ext = p.suffix.lower()
    if ext not in allowed_extensions:
        raise UnsupportedFileError(f"Extensão de saída “{ext or 'sem extensão'}” não permitida.", code="unsupported_extension")
    stem = p.stem
    candidate = directory / f"{stem}{p.suffix}"
    n = 2
    while candidate.exists() or _is_link_or_reparse(candidate):
        candidate = directory / f"{stem} ({n}){p.suffix}"
        n += 1
        if n > 10_000:
            raise FileAccessError("Não foi possível escolher um nome livre na pasta de destino.", code="output_exists")
    return candidate
