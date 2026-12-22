"""Extração de texto (por página) e de tabelas (experimental) de PDFs com texto selecionável.

* O texto vem do pypdf; PDFs digitalizados não têm texto (use OCR em imagens).
* Tabelas: heurística sobre o texto em modo "layout" — linhas com colunas
  separadas por 2+ espaços e alinhadas. É **experimental**: o resultado é sempre
  mostrado para revisão antes de exportar, e os valores ficam como texto (nada é
  convertido para número ou data).
"""

from __future__ import annotations

import csv
import io
import re
from pathlib import Path
from typing import Any

from findesk.core.cancel import Progress
from findesk.core.errors import FileAccessError, LimitExceededError, ValidationError
from findesk.doctools.common import (
    MAX_TEXT_EXPORT_CHARS,
    MAX_TEXT_PREVIEW_CHARS,
    TXT_OUT,
    new_output_path,
    write_new_file,
)
from findesk.doctools.pdf import LoadedPdf, load_pdf, parse_page_list
from findesk.security.paths import safe_file_name
from findesk.security.sanitize import neutralize_formula

MAX_TABLES = 200
MAX_TABLE_ROWS = 5000
MAX_TABLE_COLS = 40
MAX_PREVIEW_CELLS = 60_000
_CELL = re.compile(r"\S+(?: \S+)*")


def _pages(pdf: LoadedPdf, pages: str | None) -> list[int]:
    return parse_page_list(pages, pdf.pages) if pages and pages.strip() else list(range(pdf.pages))


def _page_text(pdf: LoadedPdf, i: int, *, layout: bool = False) -> str:
    try:
        page = pdf.reader.pages[i]
        text = page.extract_text(extraction_mode="layout") if layout else page.extract_text()
    except Exception:
        return ""
    return (text or "").replace("\r\n", "\n").replace("\r", "\n")


# ------------------------------------------------------------------ texto


def extract_text(path: Path, pages: str | None, prog: Progress) -> dict[str, Any]:
    """Texto por página para revisão (limitado a ``MAX_TEXT_PREVIEW_CHARS``)."""
    pdf = load_pdf(path)
    indices = _pages(pdf, pages)
    out: list[dict[str, Any]] = []
    budget = MAX_TEXT_PREVIEW_CHARS
    total_chars = 0
    empty = 0
    truncated = False
    for n, i in enumerate(indices, start=1):
        prog.update("Extraindo texto", n, len(indices))
        text = _page_text(pdf, i).strip()
        total_chars += len(text)
        if not text:
            empty += 1
        shown = text[: max(0, budget)]
        if len(shown) < len(text):
            truncated = True
        budget -= len(shown)
        out.append({"n": i + 1, "text": shown, "chars": len(text)})
    result: dict[str, Any] = {
        "name": pdf.name,
        "pages": out,
        "total_chars": total_chars,
        "pages_without_text": empty,
        "truncated": truncated,
        "signed": pdf.signed,
    }
    if indices and empty == len(indices):
        result["note"] = "Nenhuma página tem texto selecionável. O PDF provavelmente é digitalizado; o OCR local funciona com imagens."
    return result


def export_text(path: Path, out_dir: Path, pages: str | None, page_markers: bool, name: str | None, prog: Progress) -> dict[str, Any]:
    pdf = load_pdf(path)
    indices = _pages(pdf, pages)
    parts: list[str] = []
    size = 0
    for n, i in enumerate(indices, start=1):
        prog.update("Extraindo texto", n, len(indices))
        text = _page_text(pdf, i).strip()
        size += len(text)
        if size > MAX_TEXT_EXPORT_CHARS:
            raise LimitExceededError("O documento tem texto demais para exportar de uma vez. Selecione menos páginas.", code="text_too_large")
        parts.append(f"===== Página {i + 1} =====\n{text}" if page_markers else text)
    content = ("\n\n" if page_markers else "\n\f\n").join(parts) + "\n"
    file_name = txt_name(name, f"{Path(pdf.name).stem} - texto")
    target = new_output_path(out_dir, file_name, TXT_OUT)
    encoded = content.replace("\n", "\r\n").encode("utf-8")

    def _write(tmp: Path) -> None:
        tmp.write_bytes(encoded)

    def _validate(tmp: Path) -> None:
        try:
            back = tmp.read_bytes().decode("utf-8")
        except UnicodeDecodeError as exc:
            raise FileAccessError("O texto gravado não pôde ser relido.", code="output_validation_failed") from exc
        if back.replace("\r\n", "\n") != content:
            raise FileAccessError("O texto gravado não confere.", code="output_validation_failed")

    info = write_new_file(target, _write, _validate)
    info["chars"] = len(content)
    return {"files": [info], "pages": len(indices), "warnings": []}


def txt_name(user: str | None, default: str) -> str:
    n = (user or "").strip() or default
    if not n.lower().endswith(".txt"):
        n = f"{n}.txt"
    return safe_file_name(n, default="texto.txt")


# ---------------------------------------------------------------- tabelas


def detect_tables(lines: list[str]) -> list[dict[str, Any]]:
    """Encontra blocos de linhas com 2+ colunas alinhadas. Função pura (testável sem PDF)."""
    tables: list[dict[str, Any]] = []
    block: list[list[tuple[int, str]]] = []

    def _flush() -> None:
        if len(block) >= 2:
            table = _build_table(block)
            if table is not None:
                tables.append(table)
        block.clear()

    for line in lines:
        cells = [(m.start(), m.group()) for m in _CELL.finditer(line.rstrip())]
        if len(cells) >= 2:
            block.append(cells)
        else:
            _flush()
    _flush()
    return tables


def _build_table(block: list[list[tuple[int, str]]]) -> dict[str, Any] | None:
    widest = max(block, key=len)
    anchors = [start for start, _ in widest][:MAX_TABLE_COLS]
    if len(anchors) < 2:
        return None
    rows: list[list[str]] = []
    irregular = 0
    for cells in block[:MAX_TABLE_ROWS]:
        row = [""] * len(anchors)
        for start, value in cells:
            # coluna = âncora mais próxima à esquerda (tolerância de 2 caracteres)
            col = 0
            for j, a in enumerate(anchors):
                if a <= start + 2:
                    col = j
            row[col] = f"{row[col]} {value}".strip()
        if len(cells) != len(anchors):
            irregular += 1
        rows.append(row)
    return {"columns": len(anchors), "rows": rows, "irregular_rows": irregular}


def extract_tables(path: Path, pages: str | None, prog: Progress) -> dict[str, Any]:
    pdf = load_pdf(path)
    indices = _pages(pdf, pages)
    tables: list[dict[str, Any]] = []
    cells = 0
    truncated = False
    for n, i in enumerate(indices, start=1):
        prog.update("Procurando tabelas", n, len(indices))
        for t in detect_tables(_page_text(pdf, i, layout=True).split("\n")):
            if len(tables) >= MAX_TABLES:
                truncated = True
                break
            t["page"] = i + 1
            t["index"] = len(tables)
            size = t["columns"] * len(t["rows"])
            if cells + size > MAX_PREVIEW_CELLS:
                truncated = True
                t["rows"] = t["rows"][: max(1, (MAX_PREVIEW_CELLS - cells) // t["columns"])]
                t["preview_truncated"] = True
            cells += t["columns"] * len(t["rows"])
            tables.append(t)
    return {"name": pdf.name, "experimental": True, "tables": tables, "pages_scanned": len(indices), "truncated": truncated}


def export_tables(
    path: Path, out_dir: Path, pages: str | None, indices: list[int] | None, fmt: str, name: str | None, prog: Progress
) -> dict[str, Any]:
    if fmt not in ("csv", "xlsx"):
        raise ValidationError("Formato inválido para tabelas.", code="invalid_format")
    pdf = load_pdf(path)
    page_idx = _pages(pdf, pages)
    found: list[dict[str, Any]] = []
    for n, i in enumerate(page_idx, start=1):
        prog.update("Procurando tabelas", n, len(page_idx))
        for t in detect_tables(_page_text(pdf, i, layout=True).split("\n")):
            t["page"] = i + 1
            found.append(t)
            if len(found) >= MAX_TABLES:
                break
    chosen = found if indices is None else [found[i] for i in indices if 0 <= i < len(found)]
    if not chosen:
        raise ValidationError("Nenhuma tabela selecionada foi encontrada.", code="no_tables")
    base = Path(name.strip()).stem if name and name.strip() else f"{Path(pdf.name).stem} - tabelas"
    files: list[dict[str, Any]] = []
    if fmt == "csv":
        for k, t in enumerate(chosen, start=1):
            suffix = f" {k}" if len(chosen) > 1 else ""
            files.append(_write_csv(out_dir, safe_file_name(f"{base}{suffix} (pág. {t['page']}).csv"), t["rows"]))
    else:
        files.append(_write_xlsx(out_dir, safe_file_name(f"{base}.xlsx"), chosen))
    return {"files": files, "tables": len(chosen), "warnings": ["Extração de tabelas é experimental: confira os dados antes de usar."]}


def _clean(rows: list[list[str]]) -> list[list[str]]:
    return [[neutralize_formula(c) for c in r] for r in rows]


def _write_csv(out_dir: Path, file_name: str, rows: list[list[str]]) -> dict[str, Any]:
    target = new_output_path(out_dir, file_name, {".csv"})
    safe = _clean(rows)

    def _write(tmp: Path) -> None:
        with tmp.open("w", encoding="utf-8-sig", newline="") as fh:
            csv.writer(fh, delimiter=";").writerows(safe)

    def _validate(tmp: Path) -> None:
        with tmp.open(encoding="utf-8-sig", newline="") as fh:
            back = list(csv.reader(fh, delimiter=";"))
        if back != safe:
            raise FileAccessError("O CSV gravado não confere.", code="output_validation_failed")

    info = write_new_file(target, _write, _validate)
    info["rows"] = len(rows)
    return info


def _write_xlsx(out_dir: Path, file_name: str, tables: list[dict[str, Any]]) -> dict[str, Any]:
    import openpyxl
    import xlsxwriter

    target = new_output_path(out_dir, file_name, {".xlsx"})
    sheets = [(f"Pág {t['page']} - {k}"[:31], _clean(t["rows"])) for k, t in enumerate(tables, start=1)]

    def _write(tmp: Path) -> None:
        wb = xlsxwriter.Workbook(str(tmp), {"strings_to_formulas": False, "strings_to_numbers": False, "strings_to_urls": False})
        try:
            for title, rows in sheets:
                ws = wb.add_worksheet(title)
                for r, row in enumerate(rows):
                    for c, value in enumerate(row):
                        ws.write_string(r, c, value)
        finally:
            wb.close()

    def _validate(tmp: Path) -> None:
        wb = openpyxl.load_workbook(io.BytesIO(tmp.read_bytes()), read_only=True)
        try:
            if len(wb.sheetnames) != len(sheets):
                raise FileAccessError("A planilha gravada não confere.", code="output_validation_failed")
        finally:
            wb.close()

    info = write_new_file(target, _write, _validate)
    info["sheets"] = len(sheets)
    return info
