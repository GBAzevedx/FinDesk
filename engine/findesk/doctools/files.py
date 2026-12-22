"""Organização de arquivos: renomear em massa (cópias), organizar por categoria ou data
(cópias em subpastas) e identificar duplicados (sha256).

Nada é apagado, movido ou renomeado na origem. Pastas são percorridas sem seguir
links simbólicos nem pontos de nova análise, com limite de arquivos e profundidade.
"""

from __future__ import annotations

import os
import re
import stat
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any

from findesk.core.cancel import Progress
from findesk.core.errors import LimitExceededError, ValidationError
from findesk.doctools.common import (
    MAX_COPY_BYTES,
    MAX_COPY_TOTAL_BYTES,
    MAX_HASH_BYTES,
    MAX_WALK_DEPTH,
    MAX_WALK_FILES,
    copy_new_file,
    ensure_subdir,
    file_sha256,
    new_output_path,
)
from findesk.security.paths import (
    SOURCE_EXTENSIONS,
    display_name,
    safe_file_name,
    validate_directory,
    validate_input_files,
)

_REPARSE = 0x400
_HIDDEN = 0x2
_SYSTEM = 0x4
_SKIP_NAMES = {"desktop.ini", "thumbs.db", ".ds_store"}
_SKIP_DIRS = {"$recycle.bin", "system volume information"}


@dataclass
class Source:
    path: Path
    rel: str  # caminho relativo exibido (nunca o caminho completo)
    size: int
    mtime: float

    @property
    def name(self) -> str:
        return self.path.name


@dataclass
class Collected:
    items: list[Source]
    skipped_links: int = 0
    skipped_hidden: int = 0
    skipped_errors: int = 0
    truncated: bool = False
    depth_limited: bool = False
    warnings: list[str] = field(default_factory=list)

    def summary(self) -> dict[str, Any]:
        return {
            "files": len(self.items),
            "skipped_links": self.skipped_links,
            "skipped_hidden": self.skipped_hidden,
            "skipped_errors": self.skipped_errors,
            "truncated": self.truncated,
            "depth_limited": self.depth_limited,
        }


# --------------------------------------------------------------- coleta


def collect(
    paths: list[str] | None,
    folder_path: str | None,
    *,
    recursive: bool = True,
    max_depth: int = MAX_WALK_DEPTH,
    max_files: int = MAX_WALK_FILES,
    exclude: Path | None = None,
    prog: Progress | None = None,
) -> Collected:
    if (paths is None) == (folder_path is None):
        raise ValidationError("Escolha arquivos ou uma pasta (somente um dos dois).", code="invalid_source")
    if paths is not None:
        files = validate_input_files(paths, allowed_extensions=SOURCE_EXTENSIONS)
        items = []
        for p in files:
            st = p.stat()
            items.append(Source(p, p.name, st.st_size, st.st_mtime))
        return Collected(items)
    assert folder_path is not None
    root = validate_directory(folder_path)
    return walk(root, recursive=recursive, max_depth=max_depth, max_files=max_files, exclude=exclude, prog=prog)


def _is_inside(path: Path, parent: Path) -> bool:
    a = os.path.normcase(os.path.abspath(path))
    b = os.path.normcase(os.path.abspath(parent))
    return a == b or a.startswith(b.rstrip("\\/") + os.sep)


def walk(
    root: Path,
    *,
    recursive: bool = True,
    max_depth: int = MAX_WALK_DEPTH,
    max_files: int = MAX_WALK_FILES,
    exclude: Path | None = None,
    prog: Progress | None = None,
) -> Collected:
    """Percorre ``root`` sem seguir links/pontos de nova análise. Ordem estável (por nome)."""
    out = Collected([])
    stack: list[tuple[Path, int]] = [(root, 0)]
    while stack:
        directory, depth = stack.pop()
        if prog is not None:
            prog.update("Lendo a pasta", len(out.items), 0)
        try:
            with os.scandir(directory) as it:
                entries = sorted(it, key=lambda e: e.name.lower())
        except OSError:
            out.skipped_errors += 1
            continue
        subdirs: list[Path] = []
        for entry in entries:
            try:
                st = entry.stat(follow_symlinks=False)
            except OSError:
                out.skipped_errors += 1
                continue
            attrs = getattr(st, "st_file_attributes", 0)
            if entry.is_symlink() or stat.S_ISLNK(st.st_mode) or attrs & _REPARSE:
                out.skipped_links += 1
                continue
            hidden = bool(attrs & (_HIDDEN | _SYSTEM)) or entry.name.startswith(".") or entry.name.startswith("~$")
            if stat.S_ISDIR(st.st_mode):
                if hidden or entry.name.lower() in _SKIP_DIRS:
                    out.skipped_hidden += 1
                    continue
                p = Path(entry.path)
                if exclude is not None and _is_inside(p, exclude):
                    continue
                if not recursive:
                    continue
                if depth + 1 > max_depth:
                    out.depth_limited = True
                    continue
                subdirs.append(p)
                continue
            if not stat.S_ISREG(st.st_mode):
                continue
            if hidden or entry.name.lower() in _SKIP_NAMES:
                out.skipped_hidden += 1
                continue
            if len(out.items) >= max_files:
                out.truncated = True
                stack.clear()
                break
            p = Path(entry.path)
            out.items.append(Source(p, p.relative_to(root).as_posix(), st.st_size, st.st_mtime))
        stack.extend((d, depth + 1) for d in reversed(subdirs))
    if out.truncated:
        out.warnings.append(f"A pasta tem mais de {max_files} arquivos; só os primeiros {max_files} foram considerados.")
    if out.depth_limited:
        out.warnings.append(f"Subpastas com mais de {max_depth} níveis foram ignoradas.")
    if out.skipped_links:
        out.warnings.append(f"{out.skipped_links} link(s) simbólico(s) ou atalho(s) de redirecionamento ignorado(s).")
    return out


def _check_copy_limits(items: list[Source]) -> None:
    big = [s.rel for s in items if s.size > MAX_COPY_BYTES]
    if big:
        raise LimitExceededError(f"“{display_name(big[0])}” passa de {MAX_COPY_BYTES // (1024 * 1024)} MB e não pode ser copiado.", code="file_too_large")
    if sum(s.size for s in items) > MAX_COPY_TOTAL_BYTES:
        raise LimitExceededError("Os arquivos somam mais de 8 GB. Organize em partes menores.", code="total_too_large")


# ------------------------------------------------------------ renomear


@dataclass
class RenameRule:
    prefix: str = ""
    suffix: str = ""
    find: str = ""
    replace: str = ""
    case_sensitive: bool = True
    numbering: bool = False
    start: int = 1
    digits: int = 3
    number_position: str = "suffix"  # prefix | suffix
    date: str = "none"  # none | modified | today
    date_format: str = "yyyy-mm-dd"  # yyyy-mm-dd | yyyymmdd | dd-mm-yyyy
    date_position: str = "prefix"
    separator: str = "_"
    lowercase_extension: bool = True


def _fmt_date(d: date, fmt: str) -> str:
    if fmt == "yyyymmdd":
        return d.strftime("%Y%m%d")
    if fmt == "dd-mm-yyyy":
        return d.strftime("%d-%m-%Y")
    return d.strftime("%Y-%m-%d")


def new_name(name: str, mtime: float, index: int, rule: RenameRule, today: date) -> str:
    """Nome novo para a cópia. Função pura. A extensão é preservada."""
    p = Path(name)
    stem, ext = p.stem, p.suffix
    if rule.find:
        if rule.case_sensitive:
            stem = stem.replace(rule.find, rule.replace)
        else:
            stem = re.sub(re.escape(rule.find), lambda _m: rule.replace, stem, flags=re.IGNORECASE)
    stem = f"{rule.prefix}{stem}{rule.suffix}"
    sep = rule.separator
    if rule.date != "none":
        d = today if rule.date == "today" else datetime.fromtimestamp(mtime).date()
        ds = _fmt_date(d, rule.date_format)
        stem = f"{ds}{sep}{stem}" if rule.date_position == "prefix" else f"{stem}{sep}{ds}"
    if rule.numbering:
        num = str(rule.start + index).zfill(rule.digits)
        stem = f"{num}{sep}{stem}" if rule.number_position == "prefix" else f"{stem}{sep}{num}"
    if rule.lowercase_extension:
        ext = ext.lower()
    stem = stem.strip()
    if not stem.strip(". "):
        return ""
    return safe_file_name(f"{stem}{ext}")


def plan_rename(items: list[Source], rule: RenameRule, out_dir: Path | None, today: date | None = None) -> list[dict[str, Any]]:
    """Prévia antigo → novo, com conflitos (no lote e na pasta de saída)."""
    today = today or date.today()
    plan: list[dict[str, Any]] = []
    seen: dict[str, int] = {}
    for i, s in enumerate(items):
        target = new_name(s.name, s.mtime, i, rule, today)
        row: dict[str, Any] = {"old": s.rel, "new": target, "status": "ok"}
        if not target:
            row.update(status="invalid", message="O nome novo ficaria vazio; o arquivo será ignorado.")
            plan.append(row)
            continue
        key = target.lower()
        if key in seen:
            row.update(status="conflict", message=f"Mesmo nome que o item {seen[key] + 1}; receberá um número, ex.: “(2)”.")
        elif out_dir is not None and (out_dir / target).exists():
            row.update(status="exists", message="Já existe na pasta de saída; receberá um número, ex.: “(2)”.")
        elif target == s.name:
            row.update(status="same", message="Nome igual ao original (só será copiado).")
        seen.setdefault(key, i)
        plan.append(row)
    return plan


def rename_copies(items: list[Source], rule: RenameRule, out_dir: Path, prog: Progress) -> dict[str, Any]:
    _check_copy_limits(items)
    plan = plan_rename(items, rule, out_dir)
    files: list[dict[str, Any]] = []
    skipped = 0
    for n, (s, row) in enumerate(zip(items, plan, strict=True), start=1):
        prog.update("Copiando com novos nomes", n - 1, len(items))
        if row["status"] == "invalid":
            skipped += 1
            continue
        target = new_output_path(out_dir, row["new"], {Path(row["new"]).suffix.lower()})
        info = copy_new_file(s.path, target)
        info["source"] = s.rel
        files.append(info)
    prog.update("Copiando com novos nomes", len(items), len(items))
    return {"files": files, "skipped": skipped, "warnings": []}


# ------------------------------------------------------------ organizar

CATEGORIES: dict[str, tuple[str, ...]] = {
    "PDFs": (".pdf",),
    "Imagens": (".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp", ".gif", ".webp", ".heic", ".svg"),
    "Planilhas": (".csv", ".tsv", ".xlsx", ".xls", ".xlsm", ".ods"),
    "Documentos de texto": (".txt", ".md", ".doc", ".docx", ".odt", ".rtf"),
    "Apresentações": (".ppt", ".pptx", ".odp"),
    "Compactados": (".zip", ".rar", ".7z", ".tar", ".gz"),
    "Áudio": (".mp3", ".wav", ".ogg", ".m4a", ".flac"),
    "Vídeos": (".mp4", ".mov", ".avi", ".mkv", ".webm"),
    "XML e notas fiscais": (".xml",),
}
_EXT_TO_CAT = {ext: cat for cat, exts in CATEGORIES.items() for ext in exts}

# Datas no nome: ISO (aaaa-mm-dd, aaaammdd) e padrão brasileiro (dd-mm-aaaa). Ano sempre com 4 dígitos.
_ISO_IN_NAME = re.compile(r"(?<!\d)(\d{4})[-_.]?(\d{2})[-_.]?(\d{2})(?!\d)")
_BR_IN_NAME = re.compile(r"(?<!\d)(\d{2})[-_.](\d{2})[-_.](\d{4})(?!\d)")


def category_of(name: str) -> str:
    return _EXT_TO_CAT.get(Path(name).suffix.lower(), "Outros")


def date_from_name(name: str) -> date | None:
    stem = Path(name).stem
    for m in _ISO_IN_NAME.finditer(stem):
        d = _valid(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        if d:
            return d
    for m in _BR_IN_NAME.finditer(stem):
        d = _valid(int(m.group(3)), int(m.group(2)), int(m.group(1)))
        if d:
            return d
    return None


def _valid(y: int, m: int, d: int) -> date | None:
    if not 1970 <= y <= 2100:
        return None
    try:
        return date(y, m, d)
    except ValueError:
        return None


MONTHS = ["01 - Janeiro", "02 - Fevereiro", "03 - Março", "04 - Abril", "05 - Maio", "06 - Junho",
          "07 - Julho", "08 - Agosto", "09 - Setembro", "10 - Outubro", "11 - Novembro", "12 - Dezembro"]  # fmt: skip


def plan_organize(items: list[Source], mode: str, date_source: str, granularity: str) -> list[dict[str, Any]]:
    if mode not in ("category", "date"):
        raise ValidationError("Modo de organização inválido.", code="invalid_mode")
    plan: list[dict[str, Any]] = []
    for s in items:
        if mode == "category":
            folder = [category_of(s.name)]
            origin = "extensão"
        else:
            d = date_from_name(s.name) if date_source == "name" else datetime.fromtimestamp(s.mtime).date()
            origin = "nome do arquivo" if date_source == "name" else "data de modificação"
            if d is None:
                folder = ["Sem data no nome"]
            elif granularity == "year":
                folder = [str(d.year)]
            else:
                folder = [str(d.year), MONTHS[d.month - 1]]
        plan.append({"source": s.rel, "name": s.name, "folder": "/".join(folder), "parts": folder, "origin": origin})
    return plan


def organize_copies(items: list[Source], mode: str, date_source: str, granularity: str, out_dir: Path, prog: Progress) -> dict[str, Any]:
    _check_copy_limits(items)
    plan = plan_organize(items, mode, date_source, granularity)
    files: list[dict[str, Any]] = []
    folders: dict[str, int] = {}
    for n, (s, row) in enumerate(zip(items, plan, strict=True), start=1):
        prog.update("Copiando para subpastas", n - 1, len(items))
        sub = ensure_subdir(out_dir, row["parts"])
        target = new_output_path(sub, s.name, {Path(s.name).suffix.lower()})
        info = copy_new_file(s.path, target)
        info["source"] = s.rel
        info["folder"] = row["folder"]
        info["path_in_output"] = f"{row['folder']}/{info['name']}"
        files.append(info)
        folders[row["folder"]] = folders.get(row["folder"], 0) + 1
    prog.update("Copiando para subpastas", len(items), len(items))
    return {"files": files, "folders": [{"folder": k, "files": v} for k, v in sorted(folders.items())], "warnings": []}


# ------------------------------------------------------------ duplicados


def find_duplicates(items: list[Source], prog: Progress) -> dict[str, Any]:
    """Agrupa arquivos com conteúdo idêntico (mesmo tamanho e mesmo sha256). Nada é apagado."""
    by_size: dict[int, list[Source]] = {}
    too_big = 0
    for s in items:
        if s.size > MAX_HASH_BYTES:
            too_big += 1
            continue
        by_size.setdefault(s.size, []).append(s)
    candidates = [s for group in by_size.values() if len(group) > 1 for s in group]
    total_bytes = sum(s.size for s in candidates)
    done = 0

    def _tick(n: int) -> None:
        nonlocal done
        done += n
        prog.update("Calculando sha256", done, total_bytes)

    by_hash: dict[str, list[Source]] = {}
    unreadable = 0
    for s in candidates:
        try:
            digest = file_sha256(s.path, on_chunk=_tick)
        except OSError:
            unreadable += 1
            continue
        by_hash.setdefault(digest, []).append(s)
    groups: list[dict[str, Any]] = [
        {"sha256": h, "size": g[0].size, "files": [{"name": x.name, "rel": x.rel, "mtime": x.mtime} for x in g]}
        for h, g in by_hash.items()
        if len(g) > 1
    ]
    groups.sort(key=lambda g: (-g["size"] * (len(g["files"]) - 1), g["sha256"]))
    warnings: list[str] = []
    if too_big:
        warnings.append(f"{too_big} arquivo(s) acima de 4 GB não foram comparados.")
    if unreadable:
        warnings.append(f"{unreadable} arquivo(s) não puderam ser lidos.")
    return {
        "groups": groups,
        "scanned": len(items),
        "hashed": len(candidates) - unreadable,
        "duplicate_files": sum(len(g["files"]) - 1 for g in groups),
        "wasted_bytes": sum(g["size"] * (len(g["files"]) - 1) for g in groups),
        "warnings": warnings,
    }
