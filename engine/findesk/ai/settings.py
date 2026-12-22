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
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from findesk.ai.ollama_client import DEFAULT_ENDPOINT, validate_endpoint

SETTINGS_FILE = "ai_settings.json"
_lock = threading.Lock()

ProfileId = Literal["rapido", "equilibrado", "aprofundado", "personalizado"]

# Perfis de desempenho (especificação 1.0, seção 14). Cada perfil fixa os campos abaixo; mudar
# qualquer um deles à mão torna o perfil "personalizado". Medições: docs/AI_BENCHMARKS.md.
PROFILE_FIELDS = ("model", "num_ctx", "max_tokens", "think", "thinking_budget", "history_messages")
PROFILES: dict[str, dict[str, Any]] = {
    "rapido": {"model": "qwen3:1.7b", "num_ctx": 2048, "max_tokens": 512, "think": False, "thinking_budget": 0, "history_messages": 3},
    "equilibrado": {"model": "qwen3:4b", "num_ctx": 4096, "max_tokens": 1024, "think": False, "thinking_budget": 0, "history_messages": 5},
    "aprofundado": {"model": "qwen3:4b", "num_ctx": 6144, "max_tokens": 2048, "think": True, "thinking_budget": 800, "history_messages": 8},
}
DEFAULT_PROFILE: ProfileId = "equilibrado"
# Padrões da fase 9 (antes dos perfis): um arquivo salvo com exatamente estes valores nunca foi
# personalizado pelo usuário e passa ao perfil padrão; qualquer outro vira "personalizado".
_LEGACY_DEFAULTS = {"model": "qwen3:4b", "num_ctx": 6144, "max_tokens": 3072, "thinking_budget": 800, "history_messages": 10}


class AISettings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enabled: bool = False
    endpoint: str = DEFAULT_ENDPOINT
    profile: ProfileId = DEFAULT_PROFILE
    model: str = Field(default=PROFILES[DEFAULT_PROFILE]["model"], min_length=1, max_length=200)
    num_ctx: int = Field(default=PROFILES[DEFAULT_PROFILE]["num_ctx"], ge=1024, le=32768)
    temperature: float = Field(default=0.2, ge=0.0, le=1.5)
    # Teto de tokens gerados por resposta. Com o raciocínio ligado, ele consome parte deste orçamento.
    max_tokens: int = Field(default=PROFILES[DEFAULT_PROFILE]["max_tokens"], ge=128, le=8192)
    # Raciocínio antes de responder. Desligado, o modelo vai direto à resposta (mais rápido); em
    # modelos que sempre raciocinam (qwen3:4b Thinking 2507), o FinDesk encerra o raciocínio vazio.
    think: bool = PROFILES[DEFAULT_PROFILE]["think"]
    keep_alive_minutes: int = Field(default=5, ge=0, le=120)
    save_history: bool = True
    # O raciocínio do modelo (quando existe) fica oculto por padrão; a resposta final sempre aparece.
    show_thinking: bool = False
    # Orçamento de raciocínio (tokens) para modelos que raciocinam antes de responder.
    # Atingido o limite, o FinDesk encerra o raciocínio e pede a resposta final com base
    # nele (técnica de "thinking budget"). 0 = sem limite. Medido neste equipamento:
    # sem limite, o qwen3:4b esgotou 3.072 tokens sem responder; com 700, respondeu em 62 s.
    thinking_budget: int = Field(default=PROFILES[DEFAULT_PROFILE]["thinking_budget"], ge=0, le=8192)
    history_messages: int = Field(default=PROFILES[DEFAULT_PROFILE]["history_messages"], ge=2, le=40)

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
                if not isinstance(raw, dict):
                    return AISettings()
                if "profile" not in raw:
                    raw = _migrate_legacy(raw)
                return AISettings.model_validate(raw)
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
        profile = changes.get("profile")
        if profile in PROFILES:
            # Escolher um perfil aplica todos os seus valores (os demais campos enviados prevalecem
            # só se não forem do perfil).
            current.update(PROFILES[str(profile)])
        elif profile is None and any(k in changes for k in PROFILE_FIELDS):
            base = PROFILES.get(str(current.get("profile")))
            if base is None or any(current.get(k) != base[k] for k in PROFILE_FIELDS):
                current["profile"] = "personalizado"
        return self.save(AISettings.model_validate(current))

    def reset(self) -> AISettings:  # volta ao perfil padrão, preservando "ativado"
        enabled = self.load().enabled
        return self.save(AISettings(enabled=enabled))


def _migrate_legacy(raw: dict[str, Any]) -> dict[str, Any]:
    """Arquivo da fase 9 (sem perfis): padrões nunca alterados passam ao perfil padrão."""
    out = dict(raw)
    if all(out.get(k, v) == v for k, v in _LEGACY_DEFAULTS.items()):
        out.update(PROFILES[DEFAULT_PROFILE])
        out["profile"] = DEFAULT_PROFILE
    else:
        out["profile"] = "personalizado"
        out.setdefault("think", True)  # a fase 9 sempre raciocinava
    return out
