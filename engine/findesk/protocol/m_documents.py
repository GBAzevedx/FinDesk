"""Métodos do protocolo do módulo `documents` (central de ferramentas para arquivos e PDFs).

A interface envia tokens; o shell Rust/ponte converte em caminhos:
``file`` → ``path``, ``files`` → ``paths``, ``out_dir`` → ``out_dir_path``, ``folder`` → ``folder_path``.
Toda saída é um arquivo NOVO na pasta de saída (``unique_output_path``); originais nunca mudam.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any, Literal

from pydantic import Field, model_validator

from findesk.core.cancel import Progress
from findesk.core.errors import CancelledError
from findesk.doctools import common, files, images, ocr, pdf, text
from findesk.protocol.base import _P, Empty, Method, path_field, paths_field
from findesk.security.paths import (
    IMAGE_EXTENSIONS,
    MB,
    PDF_EXTENSIONS,
    SOURCE_EXTENSIONS,
    display_name,
    validate_input_file,
    validate_input_files,
)
from findesk.services.workspace import WorkspaceView, log_operation_end, log_operation_start


def _name() -> Any:
    return Field(default=None, max_length=150)


def _pages() -> Any:
    return Field(default=None, max_length=2000)


# ------------------------------------------------------------------ parâmetros


class InspectParams(_P):
    paths: list[str] = paths_field()


class MergeParams(_P):
    paths: list[str] = paths_field()
    out_dir_path: str = path_field()
    name: str | None = _name()
    confirm_signature: bool = False


class SplitParams(_P):
    path: str = path_field()
    out_dir_path: str = path_field()
    mode: Literal["ranges", "every", "single"]
    ranges: str | None = _pages()
    every: int | None = Field(default=None, ge=1, le=10_000)
    confirm_signature: bool = False


class ExtractParams(_P):
    path: str = path_field()
    out_dir_path: str = path_field()
    pages: str = Field(min_length=1, max_length=2000)
    name: str | None = _name()
    confirm_signature: bool = False


class ReorderParams(_P):
    path: str = path_field()
    out_dir_path: str = path_field()
    order: list[int] = Field(min_length=1, max_length=common.MAX_PDF_PAGES)
    name: str | None = _name()
    confirm_signature: bool = False


class RotateParams(_P):
    path: str = path_field()
    out_dir_path: str = path_field()
    angle: Literal[90, 180, 270]
    pages: str | None = _pages()
    name: str | None = _name()
    confirm_signature: bool = False


class CompressParams(_P):
    paths: list[str] = paths_field()
    out_dir_path: str = path_field()
    confirm_signature: bool = False


class ImagesToPdfParams(_P):
    paths: list[str] = paths_field()
    out_dir_path: str = path_field()
    page_size: Literal["a4", "letter", "fit"] = "a4"
    orientation: Literal["auto", "portrait", "landscape"] = "auto"
    margin_mm: int = Field(default=10, ge=0, le=50)
    name: str | None = _name()


class TextParams(_P):
    path: str = path_field()
    pages: str | None = _pages()


class TextExportParams(TextParams):
    out_dir_path: str = path_field()
    page_markers: bool = True
    name: str | None = _name()


class TablesExportParams(TextParams):
    out_dir_path: str = path_field()
    tables: list[int] | None = Field(default=None, max_length=text.MAX_TABLES)
    format: Literal["csv", "xlsx"] = "xlsx"
    name: str | None = _name()


class OcrParams(_P):
    path: str = path_field()
    lang: Literal["por", "eng", "por+eng"] = "por"


class OcrExportParams(_P):
    path: str = path_field()
    out_dir_path: str = path_field()
    text: str = Field(max_length=ocr.MAX_EXPORT_CHARS)
    name: str | None = _name()


class SourceParams(_P):
    """Arquivos escolhidos (``files``) **ou** uma pasta autorizada (``folder``, só no desktop)."""

    paths: list[str] | None = Field(default=None, min_length=1, max_length=200)
    folder_path: str | None = Field(default=None, max_length=4096)
    recursive: bool = True

    @model_validator(mode="after")
    def _one_source(self) -> SourceParams:
        if (self.paths is None) == (self.folder_path is None):
            raise ValueError("Escolha arquivos ou uma pasta (somente um dos dois).")
        return self


class RenameRuleModel(_P):
    prefix: str = Field(default="", max_length=60)
    suffix: str = Field(default="", max_length=60)
    find: str = Field(default="", max_length=100)
    replace: str = Field(default="", max_length=100)
    case_sensitive: bool = True
    numbering: bool = False
    start: int = Field(default=1, ge=0, le=1_000_000)
    digits: int = Field(default=3, ge=1, le=6)
    number_position: Literal["prefix", "suffix"] = "suffix"
    date: Literal["none", "modified", "today"] = "none"
    date_format: Literal["yyyy-mm-dd", "yyyymmdd", "dd-mm-yyyy"] = "yyyy-mm-dd"
    date_position: Literal["prefix", "suffix"] = "prefix"
    separator: Literal["_", "-", " ", ""] = "_"
    lowercase_extension: bool = True

    def to_rule(self) -> files.RenameRule:
        return files.RenameRule(**self.model_dump())


class RenamePreviewParams(SourceParams):
    rule: RenameRuleModel
    out_dir_path: str | None = Field(default=None, max_length=4096)


class RenameParams(SourceParams):
    rule: RenameRuleModel
    out_dir_path: str = path_field()


class _OrganizeBase(SourceParams):
    mode: Literal["category", "date"]
    date_source: Literal["modified", "name"] = "modified"
    granularity: Literal["year", "month"] = "month"


class OrganizePreviewParams(_OrganizeBase):
    out_dir_path: str | None = Field(default=None, max_length=4096)


class OrganizeParams(_OrganizeBase):
    out_dir_path: str = path_field()


# ------------------------------------------------------------------ handlers


def _logged(ws: WorkspaceView, title: str, fn: Callable[[], dict[str, Any]]) -> dict[str, Any]:
    """Registra a operação no Histórico (sem caminhos nem conteúdo)."""
    db = ws.db()
    op = log_operation_start(db, "documents", title)
    try:
        result = fn()
    except BaseException as exc:
        status = "cancelled" if isinstance(exc, CancelledError) else "failed"
        log_operation_end(db, op, status, detail={"error": getattr(exc, "code", "internal_error")})
        raise
    log_operation_end(db, op, "completed", detail={"files": len(result.get("files", []))})
    return result


def _capabilities(ws: WorkspaceView, p: Empty, _: Progress) -> dict[str, Any]:
    return {
        "ocr": ocr.status(),
        "pdf_preview_render": False,  # não há renderizador de páginas de PDF: sem miniatura de PDF
        "limits": {
            "max_files": 200,
            "max_pdf_mb": common.MAX_PDF_BYTES // MB,
            "max_image_mb": common.MAX_IMAGE_BYTES // MB,
            "max_pdf_pages": common.MAX_PDF_PAGES,
            "max_output_pages": common.MAX_OUTPUT_PAGES,
            "max_image_megapixels": common.MAX_IMAGE_PIXELS // 1_000_000,
            "max_folder_files": common.MAX_WALK_FILES,
            "max_folder_depth": common.MAX_WALK_DEPTH,
            "max_split_outputs": common.MAX_SPLIT_OUTPUTS,
        },
    }


def _inspect(ws: WorkspaceView, p: InspectParams, prog: Progress) -> dict[str, Any]:
    paths = validate_input_files(p.paths, allowed_extensions=SOURCE_EXTENSIONS, max_bytes=common.MAX_PDF_BYTES)
    items: list[dict[str, Any]] = []
    for i, path in enumerate(paths, start=1):
        prog.update("Lendo arquivos", i - 1, len(paths))
        ext = path.suffix.lower()
        if ext in PDF_EXTENSIONS:
            items.append(pdf.inspect_pdf(path))
        elif ext in IMAGE_EXTENSIONS:
            items.append(images.inspect_image(path))
        else:
            st = path.stat()
            items.append({"kind": "file", "name": display_name(path), "size": st.st_size, "ext": ext, "mtime": st.st_mtime})
    prog.update("Lendo arquivos", len(paths), len(paths))
    return {"items": items}


def _pdf_in(raw: str) -> Path:
    return validate_input_file(raw, allowed_extensions=PDF_EXTENSIONS, max_bytes=common.MAX_PDF_BYTES)


def _merge(ws: WorkspaceView, p: MergeParams, prog: Progress) -> dict[str, Any]:
    paths = pdf.validate_pdf_inputs(p.paths)
    out = common.output_dir(p.out_dir_path)
    return _logged(ws, f"Documentos: união de {len(paths)} PDFs", lambda: pdf.merge(paths, out, p.name, p.confirm_signature, prog))


def _split(ws: WorkspaceView, p: SplitParams, prog: Progress) -> dict[str, Any]:
    path, out = _pdf_in(p.path), common.output_dir(p.out_dir_path)
    return _logged(ws, "Documentos: separação de PDF", lambda: pdf.split(path, out, p.mode, p.ranges, p.every, p.confirm_signature, prog))


def _extract(ws: WorkspaceView, p: ExtractParams, prog: Progress) -> dict[str, Any]:
    path, out = _pdf_in(p.path), common.output_dir(p.out_dir_path)
    return _logged(ws, "Documentos: extração de páginas", lambda: pdf.extract(path, out, p.pages, p.name, p.confirm_signature, prog))


def _reorder(ws: WorkspaceView, p: ReorderParams, prog: Progress) -> dict[str, Any]:
    path, out = _pdf_in(p.path), common.output_dir(p.out_dir_path)
    return _logged(ws, "Documentos: reordenação de páginas", lambda: pdf.reorder(path, out, p.order, p.name, p.confirm_signature, prog))


def _rotate(ws: WorkspaceView, p: RotateParams, prog: Progress) -> dict[str, Any]:
    path, out = _pdf_in(p.path), common.output_dir(p.out_dir_path)
    return _logged(
        ws, "Documentos: rotação de páginas", lambda: pdf.rotate(path, out, p.angle, p.pages, p.name, p.confirm_signature, prog)
    )


def _compress(ws: WorkspaceView, p: CompressParams, prog: Progress) -> dict[str, Any]:
    paths = pdf.validate_pdf_inputs(p.paths)
    out = common.output_dir(p.out_dir_path)
    return _logged(ws, f"Documentos: compressão de {len(paths)} PDF(s)", lambda: pdf.compress(paths, out, p.confirm_signature, prog))


def _images_to_pdf(ws: WorkspaceView, p: ImagesToPdfParams, prog: Progress) -> dict[str, Any]:
    paths = images.validate_image_inputs(p.paths)
    out = common.output_dir(p.out_dir_path)
    return _logged(
        ws,
        f"Documentos: {len(paths)} imagem(ns) em PDF",
        lambda: images.images_to_pdf(paths, out, p.page_size, p.orientation, float(p.margin_mm), p.name, prog),
    )


def _text_extract(ws: WorkspaceView, p: TextParams, prog: Progress) -> dict[str, Any]:
    return text.extract_text(_pdf_in(p.path), p.pages, prog)


def _text_export(ws: WorkspaceView, p: TextExportParams, prog: Progress) -> dict[str, Any]:
    path, out = _pdf_in(p.path), common.output_dir(p.out_dir_path)
    return _logged(ws, "Documentos: texto extraído (TXT)", lambda: text.export_text(path, out, p.pages, p.page_markers, p.name, prog))


def _tables_extract(ws: WorkspaceView, p: TextParams, prog: Progress) -> dict[str, Any]:
    return text.extract_tables(_pdf_in(p.path), p.pages, prog)


def _tables_export(ws: WorkspaceView, p: TablesExportParams, prog: Progress) -> dict[str, Any]:
    path, out = _pdf_in(p.path), common.output_dir(p.out_dir_path)
    return _logged(
        ws, "Documentos: tabelas extraídas", lambda: text.export_tables(path, out, p.pages, p.tables, p.format, p.name, prog)
    )


def _img_in(raw: str) -> Path:
    return validate_input_file(raw, allowed_extensions=IMAGE_EXTENSIONS, max_bytes=common.MAX_IMAGE_BYTES)


def _ocr_extract(ws: WorkspaceView, p: OcrParams, prog: Progress) -> dict[str, Any]:
    return ocr.ocr_image(_img_in(p.path), p.lang, prog)


def _ocr_export(ws: WorkspaceView, p: OcrExportParams, prog: Progress) -> dict[str, Any]:
    path, out = _img_in(p.path), common.output_dir(p.out_dir_path)
    return _logged(ws, "Documentos: texto de OCR (TXT)", lambda: ocr.export_ocr(path, out, p.text, p.name))


def _sources(p: SourceParams, out_dir: Path | None, prog: Progress) -> files.Collected:
    return files.collect(p.paths, p.folder_path, recursive=p.recursive, exclude=out_dir, prog=prog)


def _maybe_dir(raw: str | None) -> Path | None:
    return common.output_dir(raw) if raw else None


def _rename_preview(ws: WorkspaceView, p: RenamePreviewParams, prog: Progress) -> dict[str, Any]:
    out = _maybe_dir(p.out_dir_path)
    src = _sources(p, out, prog)
    return {"plan": files.plan_rename(src.items, p.rule.to_rule(), out), "source": src.summary(), "warnings": src.warnings}


def _rename(ws: WorkspaceView, p: RenameParams, prog: Progress) -> dict[str, Any]:
    out = common.output_dir(p.out_dir_path)
    src = _sources(p, out, prog)
    result = _logged(ws, f"Documentos: renomear {len(src.items)} cópia(s)", lambda: files.rename_copies(src.items, p.rule.to_rule(), out, prog))
    result["warnings"] = [*src.warnings, *result["warnings"]]
    return result


def _organize_preview(ws: WorkspaceView, p: OrganizePreviewParams, prog: Progress) -> dict[str, Any]:
    out = _maybe_dir(p.out_dir_path)
    src = _sources(p, out, prog)
    plan = files.plan_organize(src.items, p.mode, p.date_source, p.granularity)
    return {"plan": plan, "source": src.summary(), "warnings": src.warnings}


def _organize(ws: WorkspaceView, p: OrganizeParams, prog: Progress) -> dict[str, Any]:
    out = common.output_dir(p.out_dir_path)
    src = _sources(p, out, prog)
    result = _logged(
        ws,
        f"Documentos: organizar {len(src.items)} arquivo(s)",
        lambda: files.organize_copies(src.items, p.mode, p.date_source, p.granularity, out, prog),
    )
    result["warnings"] = [*src.warnings, *result["warnings"]]
    return result


def _duplicates(ws: WorkspaceView, p: SourceParams, prog: Progress) -> dict[str, Any]:
    src = _sources(p, None, prog)
    result = files.find_duplicates(src.items, prog)
    result["source"] = src.summary()
    result["warnings"] = [*src.warnings, *result["warnings"]]
    return result


METHODS: dict[str, Method] = {
    "documents.capabilities": Method(Empty, _capabilities),
    "documents.inspect": Method(InspectParams, _inspect, long_running=True),
    "documents.pdf.merge": Method(MergeParams, _merge, long_running=True),
    "documents.pdf.split": Method(SplitParams, _split, long_running=True),
    "documents.pdf.extract": Method(ExtractParams, _extract, long_running=True),
    "documents.pdf.reorder": Method(ReorderParams, _reorder, long_running=True),
    "documents.pdf.rotate": Method(RotateParams, _rotate, long_running=True),
    "documents.pdf.compress": Method(CompressParams, _compress, long_running=True),
    "documents.images.to_pdf": Method(ImagesToPdfParams, _images_to_pdf, long_running=True),
    "documents.text.extract": Method(TextParams, _text_extract, long_running=True),
    "documents.text.export": Method(TextExportParams, _text_export, long_running=True),
    "documents.tables.extract": Method(TextParams, _tables_extract, long_running=True),
    "documents.tables.export": Method(TablesExportParams, _tables_export, long_running=True),
    "documents.ocr.extract": Method(OcrParams, _ocr_extract, long_running=True),
    "documents.ocr.export": Method(OcrExportParams, _ocr_export, long_running=True),
    "documents.files.rename_preview": Method(RenamePreviewParams, _rename_preview, long_running=True),
    "documents.files.rename": Method(RenameParams, _rename, long_running=True),
    "documents.files.organize_preview": Method(OrganizePreviewParams, _organize_preview, long_running=True),
    "documents.files.organize": Method(OrganizeParams, _organize, long_running=True),
    "documents.files.duplicates": Method(SourceParams, _duplicates, long_running=True),
}
