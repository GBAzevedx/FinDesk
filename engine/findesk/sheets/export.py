"""Exportação de conjuntos (XLSX, CSV, PDF) e conversão de arquivos (CSV ↔ Excel).

Garantias:

* arquivo **novo**: ``validate_output_path`` (sem sobrescrever) ou ``unique_output_path`` (pasta);
* gravação atômica (``reporting.atomic.atomic_write``) e validação **reabrindo** o arquivo;
* proteção contra injeção de fórmulas (``security.sanitize``) em todo texto;
* identificadores (texto) continuam texto: zeros à esquerda preservados;
* números do Excel com mais de 15 dígitos significativos são gravados como texto (o Excel
  perderia precisão).
"""

from __future__ import annotations

import csv
from collections.abc import Callable, Iterator
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from typing import Any, Literal

from findesk import __version__
from findesk.core.cancel import Progress
from findesk.core.errors import LimitExceededError, ValidationError
from findesk.ingestion.reader import Cell, ReadOptions, read_table
from findesk.reporting.atomic import atomic_write
from findesk.security.paths import display_name, unique_output_path, validate_directory, validate_input_files, validate_output_path
from findesk.security.sanitize import neutralize_formula
from findesk.services.datasets import cell_to_display, format_br_number
from findesk.sheets.context import Source
from findesk.storage.db import Database, utcnow

CsvEncoding = Literal["utf-8-sig", "utf-8", "cp1252"]
CsvDelimiter = Literal[";", ",", "\t", "|"]
XLSX_MAX_ROWS = 1_048_575
PDF_MAX_ROWS = 20_000
PDF_MAX_COLUMNS = 20
_EXCEL_SAFE_DIGITS = 15


RowsFn = Callable[[], Iterator[list[Cell]]]


def _dataset_rows(src: Source, prog: Progress | None, stage: str) -> RowsFn:
    def gen() -> Iterator[list[Cell]]:
        done = 0
        for batch in src.batches():
            for _, row in batch:
                yield row
            done += len(batch)
            if prog is not None:
                prog.update(stage, done, src.row_count)

    return gen


def _sheet_name(name: str) -> str:
    bad = set("[]:*?/\\")
    cleaned = "".join("_" if c in bad else c for c in name).strip("'") or "Dados"
    return cleaned[:31]


# --------------------------------------------------------------------------- XLSX


def write_xlsx(path: Path, title: str, columns: list[str], types: dict[str, str], rows: RowsFn) -> int:
    import xlsxwriter

    wb = xlsxwriter.Workbook(
        str(path),
        {"constant_memory": True, "strings_to_formulas": False, "strings_to_urls": False, "strings_to_numbers": False},
    )
    wb.set_properties({"title": title[:200], "author": "FinDesk", "comments": f"Gerado localmente pelo FinDesk {__version__}"})
    head = wb.add_format({"bold": True, "font_color": "#FFFFFF", "bg_color": "#087F65", "border": 1, "border_color": "#E5E7EB"})
    money = wb.add_format({"num_format": "#,##0.00"})
    pct = wb.add_format({"num_format": "0.00"})
    date = wb.add_format({"num_format": "dd/mm/yyyy"})
    dtime = wb.add_format({"num_format": "dd/mm/yyyy hh:mm:ss"})
    blank = wb.add_format({})
    ws = wb.add_worksheet(_sheet_name(title))
    widths = [min(60, max(10, len(c) + 2)) for c in columns]
    for i, w in enumerate(widths):
        ws.set_column(i, i, w)
    for i, c in enumerate(columns):
        ws.write_string(0, i, neutralize_formula(c), head)
    ws.freeze_panes(1, 0)
    kinds = [types.get(c) for c in columns]
    r = 0
    for row in rows():
        r += 1
        if r > XLSX_MAX_ROWS:
            raise LimitExceededError("O Excel aceita no máximo 1.048.575 linhas por planilha. Use CSV.", code="xlsx_too_many_rows")
        if all(v is None or v == "" for v in row):
            ws.write_blank(r, 0, None, blank)  # linha vazia continua existindo (validação conta as linhas)
            continue
        for i, v in enumerate(row[: len(columns)]):
            if v is None:
                continue
            if isinstance(v, str):
                if v != "":
                    ws.write_string(r, i, neutralize_formula(v))
            elif isinstance(v, Decimal):
                digits = len(v.as_tuple().digits)
                if not v.is_finite() or digits > _EXCEL_SAFE_DIGITS:
                    ws.write_string(r, i, format(v, "f"))
                elif kinds[i] == "money":
                    ws.write_number(r, i, float(v), money)
                elif kinds[i] == "percent":
                    ws.write_number(r, i, float(v), pct)
                else:
                    ws.write_number(r, i, float(v))
            elif isinstance(v, datetime):
                ws.write_datetime(r, i, v, dtime if (v.hour or v.minute or v.second) else date)
            else:
                ws.write_string(r, i, neutralize_formula(str(v)))
    if r:
        ws.autofilter(0, 0, r, max(len(columns) - 1, 0))
    wb.close()
    return r


def validate_xlsx(path: Path, columns: list[str], expected_rows: int) -> None:
    from openpyxl import load_workbook

    wb = load_workbook(path, read_only=True)
    try:
        ws = wb.worksheets[0]
        header = next(ws.iter_rows(min_row=1, max_row=1, values_only=True), ())
        if [("" if h is None else str(h)) for h in header][: len(columns)] != [neutralize_formula(c) for c in columns]:
            raise ValidationError("O cabeçalho do XLSX gerado não confere.", code="export_validation_failed")
        n = sum(1 for _ in ws.iter_rows(min_row=2, values_only=True))
        if n != expected_rows:
            raise ValidationError("O XLSX gerado não contém todas as linhas esperadas.", code="export_validation_failed")
    finally:
        wb.close()


# ---------------------------------------------------------------------------- CSV


def csv_value(v: Cell, kind: str | None, number_style: Literal["br", "us"]) -> str:
    if v is None:
        return ""
    if isinstance(v, Decimal):
        if kind in ("money", "percent") and v == v.quantize(Decimal("0.01")):
            text = format(v.quantize(Decimal("0.01")), "f")
        else:
            text = format(v, "f")
        return text.replace(".", ",") if number_style == "br" else text
    if isinstance(v, datetime):
        return v.strftime("%d/%m/%Y %H:%M:%S") if (v.hour or v.minute or v.second) else v.strftime("%d/%m/%Y")
    return neutralize_formula(str(v))


def write_csv(
    path: Path,
    columns: list[str],
    types: dict[str, str],
    rows: RowsFn,
    *,
    encoding: CsvEncoding = "utf-8-sig",
    delimiter: CsvDelimiter = ";",
    number_style: Literal["br", "us"] = "br",
) -> int:
    kinds = [types.get(c) for c in columns]
    n = 0
    try:
        with path.open("w", encoding=encoding, errors="strict", newline="") as fh:
            w = csv.writer(fh, delimiter=delimiter, quoting=csv.QUOTE_MINIMAL)
            w.writerow([neutralize_formula(c) for c in columns])
            for row in rows():
                w.writerow([csv_value(v, kinds[i], number_style) for i, v in enumerate(row[: len(columns)])])
                n += 1
    except UnicodeEncodeError as exc:
        raise ValidationError(
            "Há caracteres que não existem na codificação Windows-1252. Exporte em UTF-8.", code="encoding_error"
        ) from exc
    return n


def validate_csv(path: Path, columns: list[str], expected_rows: int, encoding: str, delimiter: str) -> None:
    with path.open("r", encoding=encoding, newline="") as fh:
        reader = csv.reader(fh, delimiter=delimiter)
        header = next(reader, [])
        n = sum(1 for _ in reader)
    if header != [neutralize_formula(c) for c in columns] or n != expected_rows:
        raise ValidationError("O CSV gerado não confere com os dados esperados.", code="export_validation_failed")


# ---------------------------------------------------------------------------- PDF


def write_pdf(path: Path, title: str, subtitle: str, columns: list[str], types: dict[str, str], rows: RowsFn) -> int:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.pdfgen.canvas import Canvas
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    if len(columns) > PDF_MAX_COLUMNS:
        raise LimitExceededError(
            f"O PDF aceita até {PDF_MAX_COLUMNS} colunas. Exclua colunas da cópia antes de exportar ou use XLSX.", code="pdf_too_many_columns"
        )
    generated = datetime.now().strftime("%d/%m/%Y %H:%M")
    kinds = [types.get(c) for c in columns]
    body: list[list[str]] = []
    for row in rows():
        if len(body) >= PDF_MAX_ROWS:
            raise LimitExceededError(
                f"O PDF aceita até {PDF_MAX_ROWS:,} linhas. Filtre os dados ou exporte em XLSX.".replace(",", "."), code="pdf_too_many_rows"
            )
        body.append([_pdf_text(v, kinds[i]) for i, v in enumerate(row[: len(columns)])])

    page_w, _ = landscape(A4)
    usable = page_w - 24 * mm
    font = 8 if len(columns) <= 8 else 7 if len(columns) <= 12 else 6
    sample = body[:300]
    weights = [max(4, min(40, max([len(c)] + [len(r[i]) for r in sample]))) for i, c in enumerate(columns)]
    total_w = sum(weights)
    col_w = [usable * w / total_w for w in weights]
    char_w = font * 0.5
    max_chars = [max(4, int(w / char_w)) for w in col_w]

    def clip(text: str, n: int) -> str:
        return text if len(text) <= n else text[: max(1, n - 1)] + "…"

    data = [[clip(c, max_chars[i]) for i, c in enumerate(columns)]]
    data += [[clip(t, max_chars[i]) for i, t in enumerate(r)] for r in body]

    class NumberedCanvas(Canvas):  # type: ignore[misc]  # "Página X de Y" exige saber o total: guarda os estados das páginas.
        def __init__(self, *a: Any, **k: Any) -> None:
            super().__init__(*a, **k)
            self._saved: list[dict[str, Any]] = []

        def showPage(self) -> None:
            self._saved.append(dict(self.__dict__))
            self._startPage()

        def save(self) -> None:
            total = len(self._saved)
            for state in self._saved:
                self.__dict__.update(state)
                self.setFont("Helvetica", 7.5)
                self.setFillColor(colors.HexColor("#5B6472"))
                self.drawString(12 * mm, 8 * mm, f"FinDesk · {title[:80]} · gerado em {generated}")
                self.drawRightString(page_w - 12 * mm, 8 * mm, f"Página {self._pageNumber} de {total}")
                super().showPage()
            super().save()

    styles = getSampleStyleSheet()
    h1 = ParagraphStyle("h1", parent=styles["Normal"], fontName="Helvetica-Bold", fontSize=15, leading=19)
    muted = ParagraphStyle("m", parent=styles["Normal"], fontName="Helvetica", fontSize=8.5, textColor=colors.HexColor("#5B6472"))

    def esc(t: str) -> str:
        return t.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")

    doc = SimpleDocTemplate(
        str(path), pagesize=landscape(A4), leftMargin=12 * mm, rightMargin=12 * mm, topMargin=12 * mm, bottomMargin=15 * mm, title=title, author="FinDesk"
    )
    table = Table(data, colWidths=col_w, repeatRows=1)
    style = [
        ("FONT", (0, 0), (-1, -1), "Helvetica", font),
        ("FONT", (0, 0), (-1, 0), "Helvetica-Bold", font),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#087F65")),
        ("LINEBELOW", (0, 0), (-1, -1), 0.3, colors.HexColor("#E5E7EB")),
        ("TOPPADDING", (0, 0), (-1, -1), 2),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
        ("LEFTPADDING", (0, 0), (-1, -1), 3),
        ("RIGHTPADDING", (0, 0), (-1, -1), 3),
    ]
    for i, k in enumerate(kinds):
        if k in ("money", "percent", "cents"):
            style.append(("ALIGN", (i, 0), (i, -1), "RIGHT"))
    table.setStyle(TableStyle(style))
    story = [
        Paragraph(esc(title), h1),
        Paragraph(esc(subtitle), muted),
        Paragraph(f"Gerado em {generated} · {len(body):,} linha(s) · FinDesk {__version__}".replace(",", "."), muted),
        Spacer(1, 4 * mm),
        table,
    ]
    if not body:
        story.append(Paragraph("Nenhuma linha para exibir.", muted))
    doc.build(story, canvasmaker=NumberedCanvas)
    return len(body)


def _pdf_text(v: Cell, kind: str | None) -> str:
    if isinstance(v, Decimal) and kind in ("money", "percent") and v == v.quantize(Decimal("0.01")):
        return format_br_number(v, 2)
    return cell_to_display(v, kind)


def validate_pdf(path: Path, title: str) -> None:
    from pypdf import PdfReader

    reader = PdfReader(str(path))
    if len(reader.pages) < 1:
        raise ValidationError("O PDF gerado está vazio.", code="export_validation_failed")
    text = (reader.pages[0].extract_text() or "").replace("\n", " ")
    if title[:20].strip() and title[:20].split(maxsplit=1)[0] not in text:
        raise ValidationError("Falha na validação do PDF gerado.", code="export_validation_failed")


# ------------------------------------------------------------------------ entradas


def export_table(
    target: Path,
    kind: str,
    title: str,
    subtitle: str,
    columns: list[str],
    types: dict[str, str],
    rows: RowsFn,
    *,
    expected_rows: int,
    encoding: CsvEncoding = "utf-8-sig",
    delimiter: CsvDelimiter = ";",
    number_style: Literal["br", "us"] = "br",
) -> dict[str, Any]:
    if kind == "xlsx":
        digest, size = atomic_write(target, lambda p: _check(write_xlsx(p, title, columns, types, rows), expected_rows), lambda p: validate_xlsx(p, columns, expected_rows))
    elif kind == "csv":
        digest, size = atomic_write(
            target,
            lambda p: _check(write_csv(p, columns, types, rows, encoding=encoding, delimiter=delimiter, number_style=number_style), expected_rows),
            lambda p: validate_csv(p, columns, expected_rows, encoding, delimiter),
        )
    elif kind == "pdf":
        digest, size = atomic_write(target, lambda p: _check(write_pdf(p, title, subtitle, columns, types, rows), expected_rows), lambda p: validate_pdf(p, title))
    else:
        raise ValidationError("Formato de exportação inválido.", code="invalid_format")
    return {"file_name": target.name, "kind": kind, "bytes": size, "sha256": digest, "rows": expected_rows, "validated": True}


def _check(written: int, expected: int) -> None:
    if written != expected:
        raise ValidationError("A quantidade de linhas exportadas não confere com o conjunto.", code="export_validation_failed")


def _record_export(db: Database, kind: str, info: dict[str, Any], title: str) -> None:
    now = utcnow()
    with db.transaction() as conn:
        conn.execute(
            "INSERT INTO exports(run_id, kind, file_name, sha256, byte_size, created_at) VALUES (?,?,?,?,?,?)",
            (None, kind, info["file_name"], info["sha256"], info["bytes"], now),
        )
        conn.execute(
            "INSERT INTO operations(kind, title, status, ref_id, detail_json, started_at, finished_at) VALUES (?,?,?,?,?,?,?)",
            ("export", f"Planilha {kind.upper()} — {title}"[:200], "completed", None, '{"module": "sheets"}', now, now),
        )


def export_dataset(
    db: Database,
    dataset_id: int,
    kind: str,
    out_path: str,
    prog: Progress,
    *,
    encoding: CsvEncoding = "utf-8-sig",
    delimiter: CsvDelimiter = ";",
    number_style: Literal["br", "us"] = "br",
) -> dict[str, Any]:
    target = validate_output_path(out_path, allowed_extensions={f".{kind}"})
    src = Source.load(db, dataset_id)
    info = export_table(
        target,
        kind,
        src.name,
        f"Origem: {src.source_name}",
        src.columns,
        src.column_types,
        _dataset_rows(src, prog, "Exportando"),
        expected_rows=src.row_count,
        encoding=encoding,
        delimiter=delimiter,
        number_style=number_style,
    )
    _record_export(db, kind, info, src.name)
    return info


def export_to_dir(
    db: Database,
    dataset_ids: list[int],
    kind: str,
    out_dir_path: str,
    prog: Progress,
    *,
    encoding: CsvEncoding = "utf-8-sig",
    delimiter: CsvDelimiter = ";",
    number_style: Literal["br", "us"] = "br",
) -> list[dict[str, Any]]:
    """Um arquivo novo por conjunto, na pasta escolhida (nunca sobrescreve: ``nome (2).xlsx``)."""
    folder = validate_directory(out_dir_path)
    files = []
    for n, ds_id in enumerate(dataset_ids):
        prog.update("Gravando arquivos", n, len(dataset_ids), force=True)
        src = Source.load(db, ds_id)
        target = unique_output_path(folder, f"{src.name}.{kind}")
        info = export_table(
            target,
            kind,
            src.name,
            f"Origem: {src.source_name}",
            src.columns,
            src.column_types,
            _dataset_rows(src, None, "Exportando"),
            expected_rows=src.row_count,
            encoding=encoding,
            delimiter=delimiter,
            number_style=number_style,
        )
        _record_export(db, kind, info, src.name)
        files.append({**info, "dataset_id": ds_id})
    return files


def convert_files(
    paths: list[str],
    target_kind: Literal["xlsx", "csv"],
    out_dir_path: str,
    options: ReadOptions,
    prog: Progress,
    *,
    encoding: CsvEncoding = "utf-8-sig",
    delimiter: CsvDelimiter = ";",
    all_sheets: bool = False,
) -> dict[str, Any]:
    """CSV/TSV → XLSX e XLSX → CSV, arquivo por arquivo, sem alterar os originais.

    Os valores são copiados como foram lidos (texto continua texto; zeros à esquerda e
    separadores monetários preservados). Números e datas nativos do Excel viram, no CSV,
    ``1234,5`` (padrão BR) e ``dd/mm/aaaa``.
    """
    from findesk.ingestion.reader import list_sheets

    files = validate_input_files(paths, allowed_extensions={".csv", ".tsv", ".txt", ".xlsx"})
    folder = validate_directory(out_dir_path)
    created: list[dict[str, Any]] = []
    failed: list[dict[str, Any]] = []
    for n, path in enumerate(files):
        prog.update(f"Convertendo {display_name(path)}", n, len(files), force=True)
        src_kind = "xlsx" if path.suffix.lower() == ".xlsx" else "csv"
        if src_kind == target_kind:
            failed.append({"file_name": display_name(path), "code": "same_format", "message": "O arquivo já está no formato escolhido."})
            continue
        sheets: list[str | None] = [None]
        if src_kind == "xlsx" and all_sheets:
            sheets = list(list_sheets(path))
        for sheet in sheets:
            opts = ReadOptions(**{**options.__dict__, "sheet": sheet if sheet is not None else options.sheet})
            try:
                table, total = read_table(path, opts, prog)
            except ValidationError as exc:
                failed.append({"file_name": display_name(path), "sheet": sheet, **exc.to_dict()})
                continue
            stem = path.stem + (f" - {sheet}" if sheet and len(sheets) > 1 else "")
            target = unique_output_path(folder, f"{stem}.{target_kind}")
            rows = table.rows

            def gen(rows: list[list[Cell]] = rows) -> Iterator[list[Cell]]:
                yield from rows

            info = export_table(
                target,
                target_kind,
                stem,
                f"Convertido de {display_name(path)}",
                table.columns,
                {},
                gen,
                expected_rows=len(rows),
                encoding=encoding,
                delimiter=delimiter,
            )
            created.append({**info, "source": display_name(path), "sheet": table.sheet, "source_rows": total})
    return {"files": created, "failed": failed}
