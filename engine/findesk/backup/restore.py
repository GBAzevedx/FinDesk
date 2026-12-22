"""Restauração segura com backup de segurança e rollback.

Etapas (ver docs/BACKUP_RECOVERY.md):

1. Extrai o backup numa pasta temporária (na pasta de dados) e valida manifesto,
   sha256, ``integrity_check`` e versão do esquema (banco mais novo é recusado; mais
   antigo é migrado normalmente ao abrir).
2. Reserva os ambientes afetados (``WorkspaceManager.exclusive``): outras requisições
   recebem "restauração em andamento". Recusa se houver operação longa em andamento.
3. Cria um backup de **segurança** do estado atual dos ambientes afetados (se falhar,
   nada é alterado).
4. Fecha as conexões, grava o diário, move os originais para ``rollback/`` e coloca os
   arquivos restaurados com ``os.replace``.
5. Reabre e confere (``integrity_check`` e versão do esquema). Qualquer falha devolve os
   originais (rollback) e reabre o estado anterior.

Restaurar só a demonstração nunca toca nos arquivos do ambiente pessoal, e vice-versa.
"""

from __future__ import annotations

import os
import shutil
from pathlib import Path
from typing import Any

from findesk.backup import archive
from findesk.backup.journal import (
    ROLLBACK_DIR,
    SETTINGS_FILE,
    db_files,
    journal_path,
    new_staging,
    rollback_from_journal,
    write_journal,
)
from findesk.backup.service import WS_LABEL, BackupService, Location, translate_os_error
from findesk.core.cancel import Progress
from findesk.core.errors import ConflictError, FileAccessError, FinDeskError, ValidationError
from findesk.security.paths import _is_link_or_reparse
from findesk.services.workspace import log_operation_end, log_operation_start
from findesk.storage.db import DB_FILES, SCHEMA_VERSION, Database, Workspace


def check_running(db: Database, workspace: Workspace) -> None:
    ops = db.query_one("SELECT COUNT(*) AS n FROM operations WHERE status = 'running'")
    runs = db.query_one("SELECT COUNT(*) AS n FROM recon_runs WHERE status = 'running'")
    if (ops and ops["n"]) or (runs and runs["n"]):
        raise ConflictError(
            f"Há uma operação em andamento no ambiente {WS_LABEL[workspace]}. Aguarde a conclusão (ou cancele-a) e tente de novo.",
            code="operation_in_progress",
        )


def check_restored(db: Database) -> None:
    """Conferência do banco reaberto. Separada para os testes simularem falhas."""
    rows = db.query("PRAGMA integrity_check")
    if len(rows) != 1 or rows[0][0] != "ok":
        raise ValidationError("O banco restaurado não passou na verificação de integridade.", code="restore_check_failed")
    if db.schema_version() != SCHEMA_VERSION:
        raise ValidationError("O banco restaurado não ficou na versão de esquema esperada.", code="restore_check_failed")


def _merge_receipts(extract: Path, data_dir: Path, manifest: dict[str, Any]) -> dict[str, int]:
    """Comprovantes: só acrescenta os ausentes. Nunca sobrescreve nem apaga arquivos atuais."""
    root = data_dir / "receipts"
    if root.exists() and (_is_link_or_reparse(root) or not root.is_dir()):
        return {"added": 0, "kept": 0}
    added = kept = 0
    for it in manifest["items"]:
        name: str = it["name"]
        if not name.startswith(archive.FILES_PREFIX):
            continue
        rel = Path(*name[len(archive.FILES_PREFIX) :].split("/"))
        target = root / rel
        src = extract / name
        if target.exists() or not src.is_file():
            kept += 1
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        if not target.parent.resolve().is_relative_to(root.resolve()):  # pasta redirecionada por link: ignora
            kept += 1
            continue
        os.replace(src, target)
        added += 1
    return {"added": added, "kept": kept}


def restore(
    svc: BackupService,
    location: Location,
    name: str,
    workspaces: list[Workspace],
    *,
    restore_files: bool = False,
    restore_settings: bool = False,
    prog: Progress | None = None,
) -> dict[str, Any]:
    prog = prog or Progress()
    wss: list[Workspace] = list(dict.fromkeys(workspaces))
    if not wss or any(w not in DB_FILES for w in wss):
        raise ValidationError("Escolha ao menos um ambiente para restaurar.", code="invalid_workspace")
    if not svc.op_lock.acquire(blocking=False):
        raise ConflictError("Outra operação de backup ou restauração está em andamento. Aguarde.", code="backup_busy")
    manager = svc.manager
    data_dir = svc.data_dir
    staging: Path | None = None
    try:
        path = svc.backup_path(location, name)
        svc._ensure_space(data_dir, path.stat().st_size * 3, "na pasta de dados do FinDesk")
        staging = new_staging(data_dir)
        extract = staging / "extract"
        extract.mkdir()
        prog.update("Verificando o backup", 0, 0, force=True)
        try:
            vr = archive.verify(path, extract, extract=True, check=prog.token.check, stage=prog.update, only_workspaces=wss)
        except OSError as exc:
            raise translate_os_error(exc, where="data") from exc
        if not vr.ok or vr.manifest is None:
            first = vr.problems[0].message if vr.problems else "backup inválido"
            raise ValidationError(
                f"O backup não passou na verificação ({first}). Nada foi alterado.",
                code="backup_invalid",
                details={"problems": [p.to_dict() for p in vr.problems[:10]]},
            )
        manifest = vr.manifest
        for w in wss:
            if w not in manifest["workspaces"]:
                raise ValidationError(f"Este backup não contém o ambiente {WS_LABEL[w]}.", code="workspace_not_in_backup")
            if int(vr.workspaces.get(w, {}).get("schema_version", 0)) > SCHEMA_VERSION:
                raise ValidationError(
                    "Este backup foi criado por uma versão mais nova do FinDesk. Atualize o aplicativo para restaurá-lo.",
                    code="backup_newer_schema",
                )
        settings_src = extract / archive.SETTINGS_ENTRY
        do_settings = restore_settings and settings_src.is_file()

        with manager.exclusive(wss):
            present = [w for w in wss if (data_dir / DB_FILES[w]).exists() or manager.is_open(w)]
            for w in present:
                check_running(manager.db(w), w)
            prog.update("Criando backup de segurança do estado atual", 0, 0, force=True)
            safety = svc.create_locked("safety", present, "default", prog) if present else None

            # A partir daqui não há cancelamento: a troca é curta e sempre termina (ou volta atrás).
            for w in wss:
                manager.close_workspace(w)
            journal: dict[str, Any] = {
                "version": 1,
                "staging": staging.name,
                "workspaces": {w: {"had_original": (data_dir / DB_FILES[w]).exists()} for w in wss},
            }
            if do_settings:
                journal["settings"] = {"had_original": (data_dir / SETTINGS_FILE).exists(), "placed": False}
            rollback = staging / ROLLBACK_DIR
            rollback.mkdir()
            write_journal(data_dir, journal)
            migrated: dict[str, int] = {}
            try:
                for w in wss:
                    for f in db_files(data_dir, w):
                        if f.exists():
                            os.replace(f, rollback / f.name)
                    os.replace(extract / archive.db_entry(w), data_dir / DB_FILES[w])
                if do_settings:
                    current = data_dir / SETTINGS_FILE
                    if current.exists():
                        os.replace(current, rollback / SETTINGS_FILE)
                    journal["settings"]["placed"] = True
                    write_journal(data_dir, journal)
                    os.replace(settings_src, current)
                for w in wss:
                    from_version = int(vr.workspaces[w]["schema_version"])
                    db = manager.db(w)  # reabre (e migra, se o backup for de esquema mais antigo)
                    check_restored(db)
                    if from_version != SCHEMA_VERSION:
                        migrated[w] = from_version
                journal["committed"] = True
                write_journal(data_dir, journal)
            except BaseException as exc:
                for w in wss:
                    manager.close_workspace(w)
                try:
                    rollback_from_journal(data_dir, journal)
                except OSError as rb_exc:
                    raise FileAccessError(
                        "A restauração falhou e não foi possível desfazê-la agora. O FinDesk tentará desfazê-la ao abrir novamente;"
                        " o backup de segurança também está disponível na lista.",
                        code="restore_rollback_failed",
                    ) from rb_exc
                journal_path(data_dir).unlink(missing_ok=True)
                for w in wss:
                    if (data_dir / DB_FILES[w]).exists():
                        try:
                            manager.db(w)
                        except Exception:  # noqa: S112 - o estado anterior já está no lugar; reabre na próxima requisição
                            continue
                detail = exc.message if isinstance(exc, FinDeskError) else "falha ao substituir ou conferir os arquivos"
                if isinstance(exc, OSError):
                    detail = translate_os_error(exc, where="data").message
                raise FileAccessError(
                    f"A restauração não foi concluída ({detail}). O estado anterior foi mantido.", code="restore_failed"
                ) from exc
            journal_path(data_dir).unlink(missing_ok=True)

        # Depois de confirmada: histórico (no próprio ambiente restaurado) e extras.
        for w in wss:
            db = manager.db(w)
            op = log_operation_start(db, "restore", "Backup restaurado", {"backup_created_at": manifest.get("created_at")})
            log_operation_end(db, op, "completed")
        receipts = _merge_receipts(extract, data_dir, manifest) if restore_files else None
        svc.record_restore()
        prog.update("Restauração concluída", 1, 1, force=True)
        return {
            "restored": wss,
            "safety_backup": safety["name"] if safety else None,
            "migrated_from": migrated,
            "settings_restored": do_settings,
            "receipts": receipts,
        }
    finally:
        # Os originais só ficam em staging/rollback se o rollback falhar (diário presente).
        if staging is not None and not journal_path(data_dir).exists():
            shutil.rmtree(staging, ignore_errors=True)
        svc.op_lock.release()
