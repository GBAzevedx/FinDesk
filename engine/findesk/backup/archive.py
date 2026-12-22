"""Formato do arquivo de backup do FinDesk (``.zip``) e sua verificação.

Conteúdo::

    manifest.json                   formato, versões, data UTC, ambientes, sha256/tamanho de cada item
    databases/personal.sqlite3      instantâneo consistente (API de backup online do SQLite)
    databases/demo.sqlite3          idem (somente se o ambiente existir)
    settings/ai_settings.json       se existir
    files/receipts/...              pasta de comprovantes, se existir

O manifesto não contém caminhos pessoais nem dados financeiros: só nomes internos do
arquivo, tamanhos, hashes, versões e contagens. ``items_digest`` é o sha256 da lista
de itens e detecta edição do manifesto (não é assinatura: quem altera o zip pode
recalcular; ver docs/BACKUP_RECOVERY.md).
"""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import zipfile
import zlib
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any

from findesk.core.errors import FileAccessError, ValidationError
from findesk.storage.db import DB_FILES, SCHEMA_VERSION

FORMAT = "findesk-backup"
FORMAT_VERSION = 1
MANIFEST = "manifest.json"
DB_PREFIX = "databases/"
SETTINGS_ENTRY = "settings/ai_settings.json"
FILES_PREFIX = "files/receipts/"
MAX_MANIFEST_BYTES = 4 * 1024 * 1024
MAX_ITEMS = 50_000
CHUNK = 1024 * 1024
KINDS = ("manual", "auto", "safety")
NAME_RE = re.compile(r"^findesk-backup-(\d{8}T\d{6}Z)-(manual|auto|safety)(?:-(\d{1,4}))?\.zip$")
_SEGMENT_RE = re.compile(r'^[^<>:"/\\|?*\x00-\x1f]{1,200}$')


def is_backup_name(name: str) -> bool:
    return bool(NAME_RE.match(name))


def db_entry(workspace: str) -> str:
    return DB_PREFIX + DB_FILES[workspace]  # type: ignore[index]


def sha256_file(path: Path, check: Callable[[], None] | None = None) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(CHUNK):
            h.update(chunk)
            if check:
                check()
    return h.hexdigest()


def items_digest(items: list[dict[str, Any]]) -> str:
    lines = sorted(f"{it['name']}\n{it['sha256']}\n{int(it['size'])}" for it in items)
    return hashlib.sha256("\n".join(lines).encode("utf-8")).hexdigest()


def safe_member(name: str) -> bool:
    """Nome interno aceito no zip: relativo, sem ``..``, sem unidade, segmentos válidos."""
    if not name or name.startswith(("/", "\\")) or "\\" in name or ":" in name:
        return False
    parts = PurePosixPath(name).parts
    if any(p in ("", ".", "..") or not _SEGMENT_RE.match(p) or p.endswith((" ", ".")) for p in parts):
        return False
    if name in (MANIFEST, SETTINGS_ENTRY):
        return True
    if name.startswith(DB_PREFIX):
        return name[len(DB_PREFIX) :] in DB_FILES.values()
    return name.startswith(FILES_PREFIX) and len(parts) >= 3


def integrity_check(db_path: Path) -> tuple[bool, int]:
    """``PRAGMA integrity_check`` e versão do esquema de um banco (cópia temporária, somente leitura)."""
    try:
        conn = sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro", uri=True)
    except sqlite3.Error:
        return False, -1
    try:
        rows = conn.execute("PRAGMA integrity_check").fetchall()
        version = int(conn.execute("PRAGMA user_version").fetchone()[0])
        ok = len(rows) == 1 and rows[0][0] == "ok"
        return ok, version
    except sqlite3.DatabaseError:
        return False, -1
    finally:
        conn.close()


@dataclass
class Problem:
    code: str
    message: str

    def to_dict(self) -> dict[str, str]:
        return {"code": self.code, "message": self.message}


@dataclass
class VerifyResult:
    ok: bool
    manifest: dict[str, Any] | None
    problems: list[Problem] = field(default_factory=list)
    newer_schema: bool = False
    workspaces: dict[str, dict[str, Any]] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "problems": [p.to_dict() for p in self.problems],
            "newer_schema": self.newer_schema,
            "workspaces": self.workspaces,
        }


def read_manifest(zf: zipfile.ZipFile) -> dict[str, Any]:
    try:
        info = zf.getinfo(MANIFEST)
    except KeyError as exc:
        raise ValidationError("O arquivo não é um backup do FinDesk (manifesto ausente).", code="backup_not_findesk") from exc
    if info.file_size > MAX_MANIFEST_BYTES:
        raise ValidationError("Manifesto do backup inválido.", code="backup_corrupted")
    try:
        data = json.loads(zf.read(MANIFEST).decode("utf-8"))
    except (ValueError, UnicodeDecodeError, zipfile.BadZipFile, OSError, zlib.error, EOFError) as exc:
        raise ValidationError("Manifesto do backup ilegível.", code="backup_corrupted") from exc
    if not isinstance(data, dict) or data.get("format") != FORMAT:
        raise ValidationError("O arquivo não é um backup do FinDesk.", code="backup_not_findesk")
    if not isinstance(data.get("format_version"), int) or data["format_version"] > FORMAT_VERSION:
        raise ValidationError("Backup criado por uma versão mais nova do FinDesk.", code="backup_newer_format")
    items = data.get("items")
    if not isinstance(items, list) or len(items) > MAX_ITEMS:
        raise ValidationError("Manifesto do backup inválido.", code="backup_corrupted")
    for it in items:
        if (
            not isinstance(it, dict)
            or not isinstance(it.get("name"), str)
            or not safe_member(it["name"])
            or not isinstance(it.get("sha256"), str)
            or not isinstance(it.get("size"), int)
            or it["size"] < 0
        ):
            raise ValidationError("Manifesto do backup inválido.", code="backup_corrupted")
    if not isinstance(data.get("workspaces"), dict):
        raise ValidationError("Manifesto do backup inválido.", code="backup_corrupted")
    return data


def open_zip(path: Path) -> zipfile.ZipFile:
    try:
        return zipfile.ZipFile(path, "r")
    except FileNotFoundError as exc:
        raise FileAccessError("O arquivo de backup não foi encontrado.", code="backup_not_found") from exc
    except PermissionError as exc:
        raise FileAccessError("O arquivo de backup está bloqueado ou sem permissão de leitura.", code="file_locked") from exc
    except (zipfile.BadZipFile, OSError) as exc:
        raise ValidationError("O arquivo de backup está danificado (zip inválido).", code="backup_corrupted") from exc


def peek_manifest(path: Path) -> dict[str, Any]:
    """Manifesto sem verificar o conteúdo (usado na listagem)."""
    with open_zip(path) as zf:
        return read_manifest(zf)


def _copy_member(zf: zipfile.ZipFile, name: str, dest: Path, check: Callable[[], None] | None) -> tuple[str, int]:
    h = hashlib.sha256()
    size = 0
    dest.parent.mkdir(parents=True, exist_ok=True)
    with zf.open(name, "r") as src, open(dest, "xb") as out:
        while chunk := src.read(CHUNK):
            h.update(chunk)
            size += len(chunk)
            out.write(chunk)
            if check:
                check()
    return h.hexdigest(), size


def _hash_member(zf: zipfile.ZipFile, name: str, check: Callable[[], None] | None) -> tuple[str, int]:
    h = hashlib.sha256()
    size = 0
    with zf.open(name, "r") as src:
        while chunk := src.read(CHUNK):
            h.update(chunk)
            size += len(chunk)
            if check:
                check()
    return h.hexdigest(), size


def verify(
    path: Path,
    work_dir: Path,
    *,
    extract: bool = False,
    check: Callable[[], None] | None = None,
    stage: Callable[[str, int, int], None] | None = None,
    only_workspaces: Iterable[str] | None = None,
) -> VerifyResult:
    """Verifica um backup: zip, manifesto, sha256/tamanho de cada item e ``integrity_check``.

    Os bancos são extraídos em ``work_dir`` (pasta temporária) para a checagem. Com
    ``extract=True`` os demais itens também são extraídos (restauração); caso contrário
    só são lidos para conferir o hash.
    """
    result = VerifyResult(ok=False, manifest=None)
    try:
        zf = open_zip(path)
    except (ValidationError, FileAccessError) as exc:
        result.problems.append(Problem(exc.code, exc.message))
        return result
    with zf:
        try:
            manifest = read_manifest(zf)
        except ValidationError as exc:
            result.problems.append(Problem(exc.code, exc.message))
            return result
        result.manifest = manifest
        items: list[dict[str, Any]] = manifest["items"]
        if manifest.get("items_digest") != items_digest(items):
            result.problems.append(Problem("manifest_mismatch", "O manifesto foi alterado depois da criação do backup."))
        listed = {it["name"] for it in items}
        present = {i.filename for i in zf.infolist() if not i.is_dir()}
        extra = present - listed - {MANIFEST}
        if extra:
            result.problems.append(Problem("unexpected_entries", f"O arquivo contém {len(extra)} item(ns) fora do manifesto."))
        wanted = set(only_workspaces) if only_workspaces is not None else None
        total = len(items)
        for i, it in enumerate(items):
            name: str = it["name"]
            if stage:
                stage("Conferindo itens do backup", i, total)
            if name not in present:
                result.problems.append(Problem("missing_entry", f"Item ausente no arquivo: {name}."))
                continue
            info = zf.getinfo(name)
            if info.file_size != it["size"]:
                result.problems.append(Problem("size_mismatch", f"Tamanho divergente: {name}."))
                continue
            is_db = name.startswith(DB_PREFIX)
            ws = next((w for w in DB_FILES if db_entry(w) == name), None)
            skip_db = is_db and wanted is not None and ws not in wanted
            try:
                if (is_db and not skip_db) or extract:
                    digest, size = _copy_member(zf, name, work_dir / name, check)
                else:
                    digest, size = _hash_member(zf, name, check)
            except (zipfile.BadZipFile, OSError, EOFError, zlib.error) as exc:
                if isinstance(exc, OSError) and getattr(exc, "errno", None) == 28:
                    raise FileAccessError("Espaço em disco insuficiente para verificar o backup.", code="disk_full") from exc
                result.problems.append(Problem("entry_corrupted", f"Item danificado: {name}."))
                continue
            if digest != it["sha256"] or size != it["size"]:
                result.problems.append(Problem("sha_mismatch", f"Conteúdo divergente (sha256): {name}."))
                continue
            if is_db and ws is not None and not skip_db:
                ok, version = integrity_check(work_dir / name)
                declared = manifest["workspaces"].get(ws, {})
                info_ws = {"schema_version": version, "integrity": ok}
                result.workspaces[ws] = info_ws
                if not ok:
                    result.problems.append(Problem("db_corrupted", f"O banco “{ws}” do backup está corrompido (integrity_check)."))
                elif isinstance(declared, dict) and declared.get("schema_version") != version:
                    result.problems.append(Problem("schema_mismatch", f"Versão do esquema do banco “{ws}” diverge do manifesto."))
                elif version > SCHEMA_VERSION:
                    result.newer_schema = True
        for ws in manifest["workspaces"]:
            if ws not in DB_FILES or db_entry(ws) not in listed:
                result.problems.append(Problem("manifest_invalid", "O manifesto lista um ambiente sem banco correspondente."))
    if stage:
        stage("Conferindo itens do backup", total, total)
    result.ok = not result.problems
    return result


def write_zip(
    target_tmp: Path,
    manifest_base: dict[str, Any],
    sources: list[tuple[str, Path]],
    check: Callable[[], None] | None = None,
) -> tuple[dict[str, Any], list[str]]:
    """Grava o zip (temporário) e devolve ``(manifesto, itens opcionais ignorados)``.

    O sha256 e o tamanho são calculados sobre os bytes efetivamente gravados (um
    arquivo alterado durante a cópia não gera manifesto divergente). Comprovantes
    (``files/``) que não puderem ser abertos (bloqueados) são ignorados e informados;
    qualquer falha em um banco ou nas configurações interrompe o backup.
    """
    items: list[dict[str, Any]] = []
    skipped: list[str] = []
    with zipfile.ZipFile(target_tmp, "x", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for name, src in sources:
            try:
                f = open(src, "rb")
            except (PermissionError, FileNotFoundError):
                if name.startswith(FILES_PREFIX):
                    skipped.append(name)
                    continue
                raise
            h = hashlib.sha256()
            size = 0
            with f, zf.open(name, "w", force_zip64=True) as out:
                while chunk := f.read(CHUNK):
                    h.update(chunk)
                    size += len(chunk)
                    out.write(chunk)
                    if check:
                        check()
            items.append({"name": name, "sha256": h.hexdigest(), "size": size})
        manifest = {**manifest_base, "items": items, "items_digest": items_digest(items)}
        zf.writestr(MANIFEST, json.dumps(manifest, ensure_ascii=False, indent=2))
    return manifest, skipped


def validate_written(target_tmp: Path, manifest: dict[str, Any]) -> None:
    """Reabre o zip gravado e confere manifesto e hashes (sem extrair)."""
    try:
        _validate_written(target_tmp, manifest)
    except (zipfile.BadZipFile, zlib.error, EOFError) as exc:
        raise ValidationError("O backup gravado não passou na validação (zip danificado).", code="backup_write_failed") from exc


def _validate_written(target_tmp: Path, manifest: dict[str, Any]) -> None:
    with open_zip(target_tmp) as zf:
        if zf.testzip() is not None:
            raise ValidationError("O backup gravado não passou na validação (zip danificado).", code="backup_write_failed")
        stored = read_manifest(zf)
        if stored.get("items_digest") != manifest.get("items_digest"):
            raise ValidationError("O backup gravado não passou na validação.", code="backup_write_failed")
        for it in stored["items"]:
            digest, size = _hash_member(zf, it["name"], None)
            if digest != it["sha256"] or size != it["size"]:
                raise ValidationError("O backup gravado não passou na validação.", code="backup_write_failed")
