"""Preferências e estado da central de backups (``backup_settings.json`` na pasta de dados).

Por que um arquivo e não a tabela ``settings``: as preferências valem para os dois
ambientes (um backup inclui pessoal e demonstração) e **não podem** voltar no tempo
quando um banco é restaurado — restaurar um backup antigo não deve trocar o destino
nem a retenção escolhidos depois. Mesmo padrão de ``ai_settings.json``.

O arquivo guarda o caminho da pasta escolhida pelo usuário (para os backups
automáticos). Ele nunca vai para logs, para o manifesto nem para dentro dos backups.
"""

from __future__ import annotations

import json
import os
import tempfile
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

SETTINGS_FILE = "backup_settings.json"
INTERVALS = (0, 6, 12, 24, 72, 168)  # horas; 0 = somente ao abrir o FinDesk
MAX_VERIFIED = 300


class LastResult(BaseModel):
    model_config = ConfigDict(extra="ignore")

    at: str
    ok: bool
    kind: Literal["manual", "auto", "safety"]
    name: str | None = None
    location: Literal["default", "custom"] | None = None
    error_code: str | None = None
    error_message: str | None = None


class Verified(BaseModel):
    model_config = ConfigDict(extra="ignore")

    at: str
    ok: bool
    size: int
    mtime_ns: int
    newer_schema: bool = False


class BackupState(BaseModel):
    model_config = ConfigDict(extra="ignore")

    last: LastResult | None = None
    last_success_at: str | None = None
    last_auto_at: str | None = None  # última tentativa automática (com ou sem sucesso)
    last_restore_at: str | None = None
    verified: dict[str, Verified] = Field(default_factory=dict)  # chave "<location>/<nome>"


class BackupSettings(BaseModel):
    model_config = ConfigDict(extra="ignore")

    auto_enabled: bool = False
    on_open: bool = True
    interval_hours: int = 24
    retention: int = Field(default=10, ge=1, le=100)
    destination: Literal["default", "custom"] = "default"
    custom_dir: str | None = Field(default=None, max_length=4096)
    state: BackupState = Field(default_factory=BackupState)


class SettingsStore:
    def __init__(self, data_dir: Path):
        self.path = data_dir / SETTINGS_FILE
        self._lock = threading.RLock()

    def load(self) -> BackupSettings:
        with self._lock:
            try:
                raw = json.loads(self.path.read_text(encoding="utf-8"))
                s = BackupSettings.model_validate(raw) if isinstance(raw, dict) else BackupSettings()
            except FileNotFoundError:
                return BackupSettings()
            except (OSError, ValueError):
                # Arquivo corrompido: usa o padrão (backup automático desligado) sem apagar o original.
                return BackupSettings()
            if s.interval_hours not in INTERVALS:
                s.interval_hours = 24
            return s

    def save(self, settings: BackupSettings) -> BackupSettings:
        with self._lock:
            if len(settings.state.verified) > MAX_VERIFIED:
                keep = sorted(settings.state.verified.items(), key=lambda kv: kv[1].at)[-MAX_VERIFIED:]
                settings.state.verified = dict(keep)
            self.path.parent.mkdir(parents=True, exist_ok=True)
            fd, tmp = tempfile.mkstemp(prefix=".backup_settings.", suffix=".tmp", dir=self.path.parent)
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

    def mutate(self, fn: Callable[[BackupSettings], None]) -> BackupSettings:
        """Lê, aplica ``fn(settings)`` e grava sob o mesmo lock."""
        with self._lock:
            s = self.load()
            fn(s)
            return self.save(s)
