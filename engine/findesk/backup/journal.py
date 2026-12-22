"""Diário (journal) da restauração e recuperação depois de uma queda.

A restauração troca arquivos do banco na pasta de dados. Se o motor for encerrado
no meio (queda de energia, processo finalizado), a próxima abertura precisa voltar
ao estado anterior **antes** de abrir qualquer banco. Por isso este módulo só usa a
biblioteca padrão e é chamado por ``WorkspaceManager.__init__``.

Sequência gravada pela restauração (``backup/restore.py``):

1. ``restore-journal.json`` é gravado (atomicamente) com os ambientes afetados e se
   cada um tinha arquivo original.
2. Os arquivos originais são movidos (``os.replace``) para ``<staging>/rollback``.
3. Os arquivos restaurados são colocados no lugar e o banco é reaberto e conferido.
4. Sucesso: o diário recebe ``committed: true``; depois a pasta temporária e o diário são apagados.

Na recuperação: diário sem ``committed`` → os originais voltam (rollback); com
``committed`` → só limpeza. Nomes de arquivo são fixos (``DB_FILES``) e links são recusados.
"""

from __future__ import annotations

import json
import os
import shutil
import uuid
from pathlib import Path
from typing import Any

from findesk.storage.db import DB_FILES

BACKUPS_DIR = "backups"
STAGING_PREFIX = ".staging-"
JOURNAL_FILE = "restore-journal.json"
ROLLBACK_DIR = "rollback"
SETTINGS_FILE = "ai_settings.json"
SUFFIXES = ("", "-wal", "-shm")


def backups_root(data_dir: Path) -> Path:
    return data_dir / BACKUPS_DIR


def journal_path(data_dir: Path) -> Path:
    return backups_root(data_dir) / JOURNAL_FILE


def new_staging(data_dir: Path) -> Path:
    root = backups_root(data_dir)
    root.mkdir(parents=True, exist_ok=True)
    path = root / f"{STAGING_PREFIX}{uuid.uuid4().hex[:12]}"
    path.mkdir()
    return path


def db_files(data_dir: Path, workspace: str) -> list[Path]:
    """Arquivo do banco do ambiente e seus auxiliares do WAL (nomes fixos)."""
    name = DB_FILES[workspace]  # type: ignore[index]
    return [data_dir / f"{name}{s}" for s in SUFFIXES]


def _safe_regular(p: Path) -> bool:
    return not p.is_symlink() and (not p.exists() or p.is_file())


def write_journal(data_dir: Path, payload: dict[str, Any]) -> None:
    target = journal_path(data_dir)
    tmp = target.with_name(f".{target.name}.{uuid.uuid4().hex[:8]}.tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, target)


def read_journal(data_dir: Path) -> dict[str, Any] | None:
    try:
        raw = json.loads(journal_path(data_dir).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, ValueError):
        return {"corrupt": True}
    return raw if isinstance(raw, dict) else {"corrupt": True}


def remove_files(paths: list[Path]) -> None:
    for p in paths:
        if not _safe_regular(p):
            raise OSError("arquivo inesperado na pasta de dados")
        p.unlink(missing_ok=True)


def move_back(rollback: Path, data_dir: Path, workspace: str) -> None:
    """Devolve os arquivos originais de ``rollback`` para a pasta de dados."""
    current = db_files(data_dir, workspace)
    remove_files(current)
    for dst in current:
        src = rollback / dst.name
        if src.exists() and _safe_regular(src):
            os.replace(src, dst)


def rollback_from_journal(data_dir: Path, journal: dict[str, Any]) -> list[str]:
    """Desfaz uma restauração não confirmada. Devolve os ambientes revertidos."""
    staging_name = str(journal.get("staging", ""))
    if not staging_name.startswith(STAGING_PREFIX) or "/" in staging_name or "\\" in staging_name:
        return []
    rollback = backups_root(data_dir) / staging_name / ROLLBACK_DIR
    reverted: list[str] = []
    workspaces = journal.get("workspaces", {})
    if isinstance(workspaces, dict):
        for ws, info in workspaces.items():
            if ws not in DB_FILES or not isinstance(info, dict):
                continue
            if info.get("had_original"):
                if (rollback / DB_FILES[ws]).exists():
                    move_back(rollback, data_dir, ws)
                    reverted.append(ws)
                # sem arquivo no rollback: a queda ocorreu antes de mover; o original continua no lugar
            else:
                remove_files(db_files(data_dir, ws))  # não existia antes da restauração
                reverted.append(ws)
    settings = journal.get("settings")
    if isinstance(settings, dict):
        target = data_dir / SETTINGS_FILE
        saved = rollback / SETTINGS_FILE
        if settings.get("had_original") and saved.exists():
            os.replace(saved, target)
        elif not settings.get("had_original") and settings.get("placed"):
            target.unlink(missing_ok=True)
    return reverted


def cleanup_staging(data_dir: Path, keep: Path | None = None) -> None:
    root = backups_root(data_dir)
    if not root.is_dir():
        return
    for p in root.iterdir():
        if p.name.startswith(STAGING_PREFIX) and p.is_dir() and not p.is_symlink() and p != keep:
            shutil.rmtree(p, ignore_errors=True)


def recover_interrupted_restore(data_dir: Path) -> list[str]:
    """Chamada na abertura, antes de qualquer banco. Devolve os ambientes revertidos."""
    journal = read_journal(data_dir)
    reverted: list[str] = []
    if journal is not None and not journal.get("corrupt"):
        if not journal.get("committed"):
            reverted = rollback_from_journal(data_dir, journal)
        journal_path(data_dir).unlink(missing_ok=True)
    elif journal is not None:
        # Diário ilegível: não arrisca mover nada. Os originais continuam na pasta temporária,
        # que NÃO é apagada (ver docs/BACKUP_RECOVERY.md, "Recuperação manual").
        return []
    cleanup_staging(data_dir)
    return reverted
