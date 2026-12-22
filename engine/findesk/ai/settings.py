"""Configurações do FinDesk AI (arquivo ``ai_settings.json`` na pasta de dados).

Valem para os dois ambientes. Conversas, por outro lado, ficam no banco de cada
ambiente (pessoal e demonstração continuam separados).
"""

from __future__ import annotations

import json
import os
import tempfile
import threading
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

from findesk.ai.ollama_client import DEFAULT_ENDPOINT, validate_endpoint

SETTINGS_FILE = "ai_settings.json"
_lock = threading.Lock()


class AISettings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enabled: bool = False
    endpoint: str = DEFAULT_ENDPOINT
    model: str = Field(default="qwen3:4b", min_length=1, max_length=200)
    # Padrões escolhidos por medição neste equipamento (docs/AI_BENCHMARKS.md): o qwen3:4b
    # raciocina de 1.300 a 2.100 tokens antes de responder; 768 tokens cortariam toda resposta.
    num_ctx: int = Field(default=6144, ge=1024, le=32768)
    temperature: float = Field(default=0.2, ge=0.0, le=1.5)
    # Teto de tokens gerados por resposta. Em modelos que raciocinam antes de responder
    # (qwen3:4b atual), o raciocínio consome parte deste orçamento.
    max_tokens: int = Field(default=3072, ge=128, le=8192)
    keep_alive_minutes: int = Field(default=5, ge=0, le=120)
    save_history: bool = True
    # O raciocínio do modelo (quando existe) fica oculto por padrão; a resposta final sempre aparece.
    show_thinking: bool = False
    # Orçamento de raciocínio (tokens) para modelos que raciocinam antes de responder.
    # Atingido o limite, o FinDesk encerra o raciocínio e pede a resposta final com base
    # nele (técnica de "thinking budget"). 0 = sem limite. Medido neste equipamento:
    # sem limite, o qwen3:4b esgotou 3.072 tokens sem responder; com 700, respondeu em 62 s.
    thinking_budget: int = Field(default=800, ge=0, le=8192)
    history_messages: int = Field(default=10, ge=2, le=40)

    @field_validator("endpoint")
    @classmethod
    def _local_only(cls, v: str) -> str:
        validate_endpoint(v)
        return v.strip().rstrip("/")

    @field_validator("model")
    @classmethod
    def _no_cloud(cls, v: str) -> str:
        v = v.strip()
        if v.endswith("-cloud") or ":cloud" in v or v.endswith("cloud"):
            raise ValueError("Modelos em nuvem não são permitidos no FinDesk AI.")
        return v

    @property
    def keep_alive(self) -> str:
        return f"{self.keep_alive_minutes}m"


class SettingsStore:
    def __init__(self, data_dir: Path):
        self.path = data_dir / SETTINGS_FILE

    def load(self) -> AISettings:
        with _lock:
            try:
                raw = json.loads(self.path.read_text(encoding="utf-8"))
                return AISettings.model_validate(raw) if isinstance(raw, dict) else AISettings()
            except FileNotFoundError:
                return AISettings()
            except (OSError, ValueError):
                # Arquivo corrompido ou inválido: usa o padrão sem apagar o original.
                return AISettings()

    def save(self, settings: AISettings) -> AISettings:
        with _lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            fd, tmp = tempfile.mkstemp(prefix=".ai_settings.", suffix=".tmp", dir=self.path.parent)
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as f:
                    json.dump(settings.model_dump(), f, ensure_ascii=False, indent=2)
                    f.flush()
                    os.fsync(f.fileno())
                os.replace(tmp, self.path)
            finally:
                if os.path.exists(tmp):
                    os.unlink(tmp)
        return settings

    def update(self, changes: dict[str, Any]) -> AISettings:
        current = self.load().model_dump()
        current.update(changes)
        return self.save(AISettings.model_validate(current))

    def reset(self) -> AISettings:
        enabled = self.load().enabled
        return self.save(AISettings(enabled=enabled))
