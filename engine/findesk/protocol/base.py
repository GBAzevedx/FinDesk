"""Tipos comuns do protocolo, usados por ``methods.py`` e pelos módulos ``m_*.py``.

Cada módulo de funcionalidade declara seus métodos em ``protocol/m_<modulo>.py``
(``METHODS: dict[str, Method] = {...}``). ``methods.py`` junta todos e recusa nomes
repetidos. A allowlist do shell Rust espelha a mesma lista (``src-tauri/src/allow``).
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from findesk.core.cancel import Progress
from findesk.services.workspace import WorkspaceView


class _P(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Empty(_P):
    pass


# Campos de caminho que só a camada desktop (Rust/ponte) preenche, a partir de tokens:
#   file → path · files → paths · out_file → out_path · out_dir → out_dir_path · folder → folder_path
PathStr = str
MAX_FILES = 200


def path_field() -> Any:
    return Field(max_length=4096)


def paths_field() -> Any:
    return Field(min_length=1, max_length=MAX_FILES)


@dataclass(frozen=True)
class Method:
    params: type[BaseModel]
    handler: Callable[[WorkspaceView, Any, Progress], Any]
    long_running: bool = False
