"""Central de backups: criar, listar, verificar, retenção, destino e estado.

Regras (ver docs/BACKUP_RECOVERY.md):

* Bancos são copiados pela API de backup online do SQLite (``Database.backup_to``) —
  nunca copiando o arquivo em uso. O instantâneo passa por ``integrity_check`` antes de
  entrar no zip.
* O zip é gravado em arquivo temporário no destino, reaberto e conferido (hash de cada
  item) e só então recebe o nome final com ``os.replace``.
* Pasta escolhida pelo usuário que sumiu (disco externo desconectado) gera erro claro;
  nenhuma pasta é criada em outro lugar.
* A retenção apaga somente arquivos com nome de backup do FinDesk **e** manifesto válido.
* Logs e manifesto nunca levam caminhos pessoais nem valores.
"""

from __future__ import annotations

import contextlib
import os
import shutil
import threading
import time
import uuid
import weakref
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from findesk import __version__
from findesk.backup import archive
from findesk.backup.journal import BACKUPS_DIR, SETTINGS_FILE, new_staging
from findesk.backup.settings import INTERVALS, BackupSettings, LastResult, SettingsStore, Verified
from findesk.core.cancel import Progress
from findesk.core.errors import ConflictError, FileAccessError, FinDeskError, ValidationError
from findesk.security.paths import _is_link_or_reparse, validate_directory
from findesk.services.workspace import WorkspaceManager, log_operation_end, log_operation_start
from findesk.storage.db import DB_FILES, SCHEMA_VERSION, Workspace, utcnow

Location = Literal["default", "custom"]
Kind = Literal["manual", "auto", "safety"]
SNAPSHOTS_DIR = "snapshots"
RECEIPTS_DIR = "receipts"
MIN_FREE_BYTES = 50 * 1024 * 1024
SAFETY_KEEP = 5
WS_LABEL: dict[str, str] = {"personal": "pessoal", "demo": "demonstração"}

_DISK_FULL_WINERRORS = {39, 112}
_LOCKED_WINERRORS = {32, 33}


def _noop_progress() -> Progress:
    return Progress()


def translate_os_error(exc: OSError, *, where: Literal["dest", "data"] = "dest") -> FinDeskError:
    """Converte erros do sistema de arquivos em mensagens claras (sem caminhos)."""
    winerror = getattr(exc, "winerror", None)
    if exc.errno == 28 or winerror in _DISK_FULL_WINERRORS:
        return FileAccessError("Espaço em disco insuficiente para concluir o backup.", code="disk_full")
    if isinstance(exc, PermissionError):
        if winerror in _LOCKED_WINERRORS:
            return FileAccessError("Um arquivo está bloqueado por outro programa. Feche-o e tente novamente.", code="file_locked")
        return FileAccessError("Sem permissão para gravar na pasta de backup.", code="permission_denied")
    if isinstance(exc, FileNotFoundError) and where == "dest":
        return FileAccessError(
            "A pasta de backup deixou de estar disponível durante a operação. Se ela fica em um disco externo, verifique a conexão.",
            code="backup_dir_unavailable",
        )
    return FileAccessError("Falha de leitura ou gravação durante o backup.", code="io_error")


def display_dir(path: Path) -> str:
    """Rótulo curto de uma pasta escolhida: unidade + nome (``E:\\…\\Backups``)."""
    anchor = path.anchor or ""
    if path.parent == Path(anchor) or str(path.parent) == anchor:
        return str(path)
    return f"{anchor}…{os.sep}{path.name}" if anchor else path.name


def _parse_ts(iso: str | None) -> datetime | None:
    if not iso:
        return None
    try:
        dt = datetime.fromisoformat(iso)
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


class BackupService:
    def __init__(self, manager: WorkspaceManager):
        self._manager_ref = weakref.ref(manager)
        self.data_dir = manager.data_dir
        self.store = SettingsStore(self.data_dir)
        # Uma operação de backup/restauração por vez (o automático desiste se estiver ocupado).
        self.op_lock = threading.Lock()
        from findesk.backup.scheduler import AutoScheduler

        self.scheduler = AutoScheduler(self)
        manager.add_closer(self.stop)

    # ------------------------------------------------------------------ básico
    @property
    def manager(self) -> WorkspaceManager:
        m = self._manager_ref()
        if m is None:
            raise RuntimeError("gerenciador de ambientes encerrado")
        return m

    def stop(self) -> None:
        self.scheduler.stop()

    def default_dir(self) -> Path:
        return self.data_dir / BACKUPS_DIR / SNAPSHOTS_DIR

    def resolve_dir(self, location: Location, settings: BackupSettings | None = None) -> Path:
        if location == "default":
            d = self.default_dir()
            d.mkdir(parents=True, exist_ok=True)
            return d
        s = settings or self.store.load()
        if not s.custom_dir:
            raise ValidationError("Nenhuma pasta de backup foi escolhida.", code="no_custom_dir")
        try:
            return validate_directory(s.custom_dir)
        except FileAccessError as exc:
            if exc.code in ("folder_not_found", "not_a_folder", "invalid_path"):
                raise FileAccessError(
                    "A pasta de backup escolhida não está disponível. Se ela fica em um disco externo, conecte-o e tente novamente.",
                    code="backup_dir_unavailable",
                ) from exc
            raise

    def backup_path(self, location: Location, name: str) -> Path:
        if not archive.is_backup_name(name):
            raise ValidationError("Nome de backup inválido.", code="invalid_backup_name")
        path = self.resolve_dir(location) / name
        if _is_link_or_reparse(path) or not path.is_file():
            raise FileAccessError("O arquivo de backup não foi encontrado. Ele pode ter sido movido ou apagado.", code="backup_not_found")
        return path

    def existing_workspaces(self) -> list[Workspace]:
        out: list[Workspace] = []
        for w in DB_FILES:
            if (self.data_dir / DB_FILES[w]).exists() or self.manager.is_open(w):
                out.append(w)
        return out

    @staticmethod
    def _ensure_space(directory: Path, needed: int, what: str) -> None:
        free = shutil.disk_usage(directory).free
        if free < needed + MIN_FREE_BYTES:
            mb = max(1, (needed + MIN_FREE_BYTES) // (1024 * 1024))
            raise FileAccessError(f"Espaço em disco insuficiente {what}: são necessários cerca de {mb} MB livres.", code="disk_full")

    def _receipts(self) -> list[tuple[str, Path]]:
        root = self.data_dir / RECEIPTS_DIR
        if not root.is_dir() or _is_link_or_reparse(root):
            return []
        out: list[tuple[str, Path]] = []
        for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
            base = Path(dirpath)
            dirnames[:] = sorted(d for d in dirnames if not _is_link_or_reparse(base / d))
            for fn in sorted(filenames):
                p = base / fn
                if _is_link_or_reparse(p) or not p.is_file():
                    continue
                name = archive.FILES_PREFIX + p.relative_to(root).as_posix()
                if archive.safe_member(name):
                    out.append((name, p))
        return out

    # ------------------------------------------------------------------ criar
    def create(self, kind: Kind = "manual", workspaces: list[Workspace] | None = None, prog: Progress | None = None) -> dict[str, Any]:
        if not self.op_lock.acquire(blocking=False):
            raise ConflictError("Outra operação de backup ou restauração está em andamento. Aguarde.", code="backup_busy")
        try:
            return self.create_locked(kind, workspaces, None, prog or _noop_progress())
        finally:
            self.op_lock.release()

    def create_locked(
        self, kind: Kind, workspaces: list[Workspace] | None, location: Location | None, prog: Progress, *, record: bool = True
    ) -> dict[str, Any]:
        """Cria um backup. Chamar com ``op_lock`` adquirido. Registra o resultado no estado."""
        settings = self.store.load()
        loc: Location = "default" if kind == "safety" else (location or settings.destination)
        try:
            result = self._create(kind, workspaces, loc, settings, prog)
        except FinDeskError as exc:
            if record and exc.code != "cancelled":
                self._record(LastResult(at=utcnow(), ok=False, kind=kind, location=loc, error_code=exc.code, error_message=exc.message))
            raise
        except Exception:
            if record:
                self._record(LastResult(at=utcnow(), ok=False, kind=kind, location=loc, error_code="internal_error", error_message="Falha inesperada no backup."))
            raise
        if record:
            self._record(LastResult(at=result["created_at"], ok=True, kind=kind, name=result["name"], location=loc), success=True)
        return result

    def _record(self, last: LastResult, *, success: bool = False) -> None:
        def fn(s: BackupSettings) -> None:
            if last.kind == "safety":
                return  # backups de segurança aparecem na lista, mas não mudam o "último backup"
            s.state.last = last
            if success:
                s.state.last_success_at = last.at

        self.store.mutate(fn)

    def _create(self, kind: Kind, workspaces: list[Workspace] | None, loc: Location, settings: BackupSettings, prog: Progress) -> dict[str, Any]:
        dest = self.resolve_dir(loc, settings)
        present = self.existing_workspaces()
        if workspaces is None:
            wss = present
        else:
            wss = list(dict.fromkeys(workspaces))
            missing = [w for w in wss if w not in present]
            if missing:
                raise ValidationError(f"O ambiente {WS_LABEL[missing[0]]} ainda não tem dados para copiar.", code="workspace_missing")
        if not wss:
            raise ValidationError("Ainda não há dados para copiar.", code="nothing_to_backup")

        receipts = self._receipts() if kind != "safety" else []
        ai_settings = self.data_dir / SETTINGS_FILE
        has_settings = kind != "safety" and ai_settings.is_file() and not _is_link_or_reparse(ai_settings)
        estimate = 0
        for w in wss:
            for suffix in ("", "-wal"):
                f = self.data_dir / f"{DB_FILES[w]}{suffix}"
                if f.exists():
                    estimate += f.stat().st_size
        estimate += sum(p.stat().st_size for _, p in receipts)
        self._ensure_space(dest, estimate, "na pasta de backup")
        self._ensure_space(self.data_dir, estimate, "na pasta de dados do FinDesk (área temporária)")

        staging = new_staging(self.data_dir)
        tmp: Path | None = None
        try:
            sources: list[tuple[str, Path]] = []
            ws_info: dict[str, Any] = {}
            for i, w in enumerate(wss):
                label = f"Copiando banco {WS_LABEL[w]}"
                prog.update(label, i, len(wss), force=True)
                snap = staging / DB_FILES[w]
                db = self.manager.db(w)

                def on_page(remaining: int, total: int, label: str = label) -> None:
                    prog.update(label, max(0, total - remaining), total)

                try:
                    db.backup_to(snap, progress=on_page)
                except OSError as exc:
                    raise translate_os_error(exc, where="data") from exc
                ok, version = archive.integrity_check(snap)
                if not ok:
                    raise ValidationError(
                        f"O banco {WS_LABEL[w]} atual não passou na verificação de integridade. O backup foi cancelado.", code="source_corrupted"
                    )
                ws_info[w] = {"schema_version": version, "size": snap.stat().st_size}
                sources.append((archive.db_entry(w), snap))
            if has_settings:
                copy = staging / SETTINGS_FILE
                try:
                    shutil.copyfile(ai_settings, copy)
                    sources.append((archive.SETTINGS_ENTRY, copy))
                except OSError:
                    has_settings = False  # configurações da IA são opcionais no backup
            sources.extend(receipts)

            created_at = utcnow()
            base = {
                "format": archive.FORMAT,
                "format_version": archive.FORMAT_VERSION,
                "app_version": __version__,
                "schema_version": SCHEMA_VERSION,
                "created_at": created_at,
                "created_ns": time.time_ns(),  # desempate na ordenação (vários backups no mesmo segundo)
                "kind": kind,
                "workspaces": ws_info,
                "contents": {"ai_settings": has_settings, "receipts": len(receipts)},
            }
            name = self._free_name(dest, kind)
            tmp = dest / f".{name}.{uuid.uuid4().hex[:8]}.tmp"
            prog.update("Gravando arquivo de backup", 0, 1, force=True)
            try:
                manifest, skipped = archive.write_zip(tmp, base, sources, check=prog.token.check)
                prog.update("Validando o arquivo gravado", 0, 1, force=True)
                archive.validate_written(tmp, manifest)
                final = dest / name
                os.replace(tmp, final)
            except OSError as exc:
                raise translate_os_error(exc) from exc
            st = final.stat()
            self._mark_verified(loc, name, ok=True, size=st.st_size, mtime_ns=st.st_mtime_ns, newer=False)
            deleted = self.apply_retention(dest, settings.retention if kind != "safety" else SAFETY_KEEP, kind, keep_name=name)
            warnings = [f"{len(skipped)} comprovante(s) bloqueado(s) por outro programa não entrou(aram) no backup."] if skipped else []
            if kind == "manual" and self.manager.active in wss:
                db = self.manager.db(self.manager.active)
                op = log_operation_start(db, "backup", "Backup criado", {"workspaces": wss})
                log_operation_end(db, op, "completed", detail={"workspaces": wss, "size": st.st_size, "kind": kind})
            prog.update("Backup concluído", 1, 1, force=True)
            return {
                "name": name,
                "location": loc,
                "kind": kind,
                "size": st.st_size,
                "created_at": created_at,
                "workspaces": wss,
                "deleted": deleted,
                "warnings": warnings,
            }
        finally:
            if tmp is not None and tmp.exists():
                tmp.unlink(missing_ok=True)
            shutil.rmtree(staging, ignore_errors=True)
            self._cleanup_tmp(dest)

    @staticmethod
    def _free_name(dest: Path, kind: Kind) -> str:
        stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
        name = f"findesk-backup-{stamp}-{kind}.zip"
        n = 2
        while (dest / name).exists():
            name = f"findesk-backup-{stamp}-{kind}-{n}.zip"
            n += 1
        return name

    @staticmethod
    def _cleanup_tmp(dest: Path) -> None:
        """Remove temporários de backups interrompidos (somente o padrão do FinDesk)."""
        with contextlib.suppress(OSError):
            for p in dest.iterdir():
                if p.name.startswith(".findesk-backup-") and p.name.endswith(".tmp") and p.is_file() and not _is_link_or_reparse(p):
                    p.unlink(missing_ok=True)

    # ------------------------------------------------------------------ listar
    def _scan(self, directory: Path, location: Location, settings: BackupSettings) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        try:
            entries = list(directory.iterdir())
        except OSError:
            return out
        for p in entries:
            if not archive.is_backup_name(p.name) or _is_link_or_reparse(p) or not p.is_file():
                continue
            try:
                st = p.stat()
            except OSError:
                continue
            m = archive.NAME_RE.match(p.name)
            item: dict[str, Any] = {
                "id": f"{location}/{p.name}",
                "location": location,
                "name": p.name,
                "size": st.st_size,
                "kind": m.group(2) if m else None,
                "created_at": None,
                "created_ns": 0,
                "valid": False,
                "workspaces": [],
                "app_version": None,
                "schema_version": None,
                "has_settings": False,
                "receipts": 0,
                "newer_schema": False,
                "verified": None,
                "error": None,
            }
            try:
                man = archive.peek_manifest(p)
            except FinDeskError as exc:
                item["error"] = {"code": exc.code, "message": exc.message}
                out.append(item)
                continue
            ws = man.get("workspaces", {})
            versions = [int(v.get("schema_version", 0)) for v in ws.values() if isinstance(v, dict)]
            contents = man.get("contents", {}) if isinstance(man.get("contents"), dict) else {}
            item.update(
                {
                    "valid": True,
                    "kind": man.get("kind") if man.get("kind") in archive.KINDS else item["kind"],
                    "created_at": man.get("created_at"),
                    "created_ns": man.get("created_ns") if isinstance(man.get("created_ns"), int) else 0,
                    "workspaces": [w for w in ("personal", "demo") if w in ws],
                    "app_version": man.get("app_version"),
                    "schema_version": max(versions) if versions else man.get("schema_version"),
                    "has_settings": bool(contents.get("ai_settings")),
                    "receipts": int(contents.get("receipts", 0) or 0),
                    "newer_schema": any(v > SCHEMA_VERSION for v in versions),
                }
            )
            v = settings.state.verified.get(item["id"])
            if v is not None and v.size == st.st_size and v.mtime_ns == st.st_mtime_ns:
                item["verified"] = {"ok": v.ok, "at": v.at}
            out.append(item)
        return out

    def list_backups(self) -> dict[str, Any]:
        s = self.store.load()
        items = self._scan(self.resolve_dir("default"), "default", s)
        custom_error: dict[str, str] | None = None
        if s.custom_dir:
            try:
                items += self._scan(self.resolve_dir("custom", s), "custom", s)
            except FinDeskError as exc:
                custom_error = {"code": exc.code, "message": exc.message}
        items.sort(key=lambda it: (it["created_at"] or "", it["created_ns"], it["name"]), reverse=True)
        return {"items": items, "custom_error": custom_error}

    # ------------------------------------------------------------------ retenção
    def apply_retention(self, directory: Path, keep: int, kind: Kind, *, keep_name: str | None = None) -> list[str]:
        """Mantém os ``keep`` mais recentes (manual+automático, ou segurança) da pasta.

        Só apaga arquivos com nome de backup do FinDesk e manifesto válido do FinDesk.
        Arquivos danificados, de outros programas ou com outro nome nunca são apagados.
        """
        group = {"safety"} if kind == "safety" else {"manual", "auto"}
        ours: list[tuple[str, int, str, Path]] = []
        for p in directory.iterdir():
            if not archive.is_backup_name(p.name) or _is_link_or_reparse(p) or not p.is_file():
                continue
            try:
                man = archive.peek_manifest(p)
            except FinDeskError:
                continue
            if man.get("kind") in group:
                ns = man.get("created_ns")
                ours.append((str(man.get("created_at") or ""), ns if isinstance(ns, int) else 0, p.name, p))
        ours.sort(reverse=True)
        deleted: list[str] = []
        for _, _, name, p in ours[keep:]:
            if name == keep_name:
                continue
            try:
                p.unlink()
                deleted.append(name)
            except OSError:
                continue  # bloqueado: tenta de novo no próximo backup
        return deleted

    # ------------------------------------------------------------------ verificar
    def _mark_verified(self, location: Location, name: str, *, ok: bool, size: int, mtime_ns: int, newer: bool) -> None:
        def fn(s: BackupSettings) -> None:
            s.state.verified[f"{location}/{name}"] = Verified(at=utcnow(), ok=ok, size=size, mtime_ns=mtime_ns, newer_schema=newer)

        self.store.mutate(fn)

    def verify(self, location: Location, name: str, prog: Progress | None = None) -> dict[str, Any]:
        prog = prog or _noop_progress()
        path = self.backup_path(location, name)
        st = path.stat()
        self._ensure_space(self.data_dir, st.st_size, "na pasta de dados do FinDesk (área temporária)")
        staging = new_staging(self.data_dir)
        try:
            result = archive.verify(path, staging, check=prog.token.check, stage=prog.update)
        except OSError as exc:
            raise translate_os_error(exc, where="data") from exc
        finally:
            shutil.rmtree(staging, ignore_errors=True)
        self._mark_verified(location, name, ok=result.ok, size=st.st_size, mtime_ns=st.st_mtime_ns, newer=result.newer_schema)
        return {"name": name, "location": location, **result.to_dict()}

    # ------------------------------------------------------------------ estado e preferências
    def _dir_info(self, location: Location, s: BackupSettings) -> dict[str, Any]:
        info: dict[str, Any] = {"location": location, "available": False, "free_bytes": None, "total_bytes": None, "used_bytes": 0, "count": 0}
        info["display"] = "Pasta de dados do FinDesk" if location == "default" else (display_dir(Path(s.custom_dir)) if s.custom_dir else None)
        try:
            d = self.resolve_dir(location, s)
            usage = shutil.disk_usage(d)
        except FinDeskError as exc:
            info["error"] = {"code": exc.code, "message": exc.message}
            return info
        except OSError:
            info["error"] = {"code": "backup_dir_unavailable", "message": "A pasta de backup não está acessível."}
            return info
        items = [it for it in self._scan(d, location, s) if it["valid"]]
        info.update({"available": True, "free_bytes": usage.free, "total_bytes": usage.total, "used_bytes": sum(i["size"] for i in items), "count": len(items)})
        return info

    def status(self) -> dict[str, Any]:
        s = self.store.load()
        workspaces: dict[str, Any] = {}
        for w in DB_FILES:
            f = self.data_dir / DB_FILES[w]
            workspaces[w] = {"exists": f.exists() or self.manager.is_open(w), "size": f.stat().st_size if f.exists() else 0}
        receipts = self.data_dir / RECEIPTS_DIR
        from findesk.backup.scheduler import next_auto_at

        nxt = next_auto_at(s)
        return {
            "app_version": __version__,
            "schema_version": SCHEMA_VERSION,
            "settings": {
                "auto_enabled": s.auto_enabled,
                "on_open": s.on_open,
                "interval_hours": s.interval_hours,
                "retention": s.retention,
                "destination": s.destination,
                "has_custom_dir": bool(s.custom_dir),
            },
            "intervals": list(INTERVALS),
            "destination": self._dir_info(s.destination, s),
            "default": self._dir_info("default", s) if s.destination != "default" else None,
            "last": s.state.last.model_dump() if s.state.last else None,
            "last_success_at": s.state.last_success_at,
            "last_auto_at": s.state.last_auto_at,
            "last_restore_at": s.state.last_restore_at,
            "next_auto_at": nxt.isoformat() if nxt else None,
            "workspaces": workspaces,
            "has_receipts": receipts.is_dir(),
            "has_ai_settings": (self.data_dir / SETTINGS_FILE).is_file(),
            "busy": self.op_lock.locked(),
            "depends_on_app_open": True,
        }

    def update_settings(self, changes: dict[str, Any], out_dir_path: str | None = None) -> dict[str, Any]:
        custom: str | None = None
        if out_dir_path is not None:
            d = validate_directory(out_dir_path)
            probe = d / f".findesk-backup-probe-{uuid.uuid4().hex[:8]}.tmp"
            try:
                probe.write_bytes(b"")
                probe.unlink()
            except OSError as exc:
                raise translate_os_error(exc) from exc
            custom = str(d)
        if "interval_hours" in changes and changes["interval_hours"] not in INTERVALS:
            raise ValidationError("Frequência inválida.", code="invalid_interval")

        def fn(s: BackupSettings) -> None:
            if custom is not None:
                s.custom_dir = custom
                s.destination = "custom"
            for k in ("auto_enabled", "on_open", "interval_hours", "retention", "destination"):
                if k in changes and changes[k] is not None:
                    setattr(s, k, changes[k])
            if s.destination == "custom" and not s.custom_dir:
                raise ValidationError("Escolha uma pasta antes de usá-la como destino.", code="no_custom_dir")
            if not 1 <= s.retention <= 100:
                raise ValidationError("A retenção deve ficar entre 1 e 100 backups.", code="invalid_retention")

        self.store.mutate(fn)
        self.scheduler.refresh()
        return self.status()

    def record_restore(self) -> None:
        def fn(s: BackupSettings) -> None:
            s.state.last_restore_at = utcnow()

        self.store.mutate(fn)


_services: weakref.WeakKeyDictionary[WorkspaceManager, BackupService] = weakref.WeakKeyDictionary()
_services_lock = threading.Lock()


def get_service(manager: WorkspaceManager) -> BackupService:
    with _services_lock:
        svc = _services.get(manager)
        if svc is None:
            svc = BackupService(manager)
            _services[manager] = svc
        return svc
