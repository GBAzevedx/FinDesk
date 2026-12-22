"""Exportação do resultado filtrado de transações (XLSX, CSV, PDF).

Arquivo sempre novo (ou substituição confirmada), gravado com ``atomic_write`` e validado
reabrindo o arquivo. Textos que começam com ``= + - @`` são neutralizados (injeção de
fórmulas); valores monetários saem como números (XLSX) ou texto com vírgula decimal (CSV).
"""

from __future__ import annotations

import csv
import json
from datetime import date, datetime
from pathlib import Path
from typing import Any

from findesk import __version__
from findesk.core.errors import ValidationError
from findesk.core.money import format_brl
from findesk.reporting.atomic import atomic_write
from findesk.security.paths import validate_output_path
from findesk.security.sanitize import neutralize_formula
from findesk.storage.db import Database, utcnow
from findesk.transactions import query as q
from findesk.transactions.models import ROLE_LABELS, TxFilters

MAX_EXPORT_ROWS = 1_000_000
PDF_MAX_ROWS = 2000
HEADERS = [
    "Data",
    "Hora",
    "Identificador",
    "Estabelecimento",
    "Categoria",
    "Status/tipo",
    "Tipo",
    "Valor bruto",
    "Taxa",
    "Valor líquido",
    "Valor efetivo",
    "Conciliação",
    "Fonte",
    "Papel da fonte",
    "Linha no conjunto",
]
CSV_HEADERS = [
    "data",
    "hora",
    "identificador",
    "estabelecimento",
    "categoria",
    "status",
    "tipo",
    "valor_bruto",
    "taxa",
    "valor_liquido",
    "valor_efetivo",
    "conciliacao",
    "fonte",
    "papel_fonte",
    "linha_conjunto",
]
LIMITATIONS = [
    "Os valores vêm das planilhas importadas e do mapeamento de colunas definido pelo usuário; não foram validados contra sistemas externos.",
    "Linhas rejeitadas na normalização (data ou valor inválido/ambíguo) não aparecem aqui; veja a fonte para a lista com os motivos.",
    "A situação de conciliação é a da execução concluída mais recente que usa cada conjunto, incluindo decisões manuais.",
    "Não há conversão de moedas nem tolerância monetária implícita.",
]


def _br_date(iso: str | None) -> str:
    return date.fromisoformat(iso).strftime("%d/%m/%Y") if iso else ""


def _cents_txt(v: int | None) -> str:
    if v is None:
        return ""
    sign = "-" if v < 0 else ""
    a = abs(v)
    return f"{sign}{a // 100},{a % 100:02d}"


def _filters_text(f: TxFilters, period: dict[str, str] | None, selection: int | None) -> list[tuple[str, str]]:
    items: list[tuple[str, str]] = [
        ("Período (data da transação)", f"{_br_date(period['start'])} a {_br_date(period['end'])}" if period else "Todo o histórico"),
    ]
    if f.min_cents is not None or f.max_cents is not None:
        lo = format_brl(f.min_cents) if f.min_cents is not None else "—"
        hi = format_brl(f.max_cents) if f.max_cents is not None else "—"
        items.append(("Faixa de valor bruto", f"{lo} a {hi}"))
    if f.categories:
        items.append(("Categorias", ", ".join(c or "(sem categoria)" for c in f.categories)))
    if f.statuses:
        items.append(("Status/tipo", ", ".join(s or "(sem status)" for s in f.statuses)))
    if f.recon_statuses:
        items.append(("Situação de conciliação", ", ".join(q.RECON_LABELS.get(s, s) for s in f.recon_statuses)))
    if f.source_ids:
        items.append(("Fontes (ids)", ", ".join(str(i) for i in f.source_ids)))
    if f.roles:
        items.append(("Papéis", ", ".join(ROLE_LABELS[r] for r in f.roles)))
    if f.search:
        items.append(("Pesquisa", f.search))
    if selection is not None:
        items.append(("Seleção", f"{selection} transação(ões) escolhidas manualmente"))
    return items


def _kind_label(kind: str) -> str:
    return "Estorno" if kind == "reversal" else "Normal"


# ------------------------------------------------------------------------ XLSX


def write_xlsx(rows: list[dict[str, Any]], summary: dict[str, Any], filters: list[tuple[str, str]], path: Path) -> None:
    import xlsxwriter

    wb = xlsxwriter.Workbook(str(path), {"strings_to_formulas": False, "strings_to_urls": False, "strings_to_numbers": False})
    wb.set_properties({"title": "Transações — FinDesk", "author": "FinDesk", "comments": "Gerado localmente pelo FinDesk"})
    h = wb.add_format({"bold": True, "font_color": "#FFFFFF", "bg_color": "#087F65", "border": 1, "border_color": "#E5E7EB"})
    title = wb.add_format({"bold": True, "font_size": 16})
    muted = wb.add_format({"font_color": "#5B6472"})
    money = wb.add_format({"num_format": '"R$" #,##0.00;[Red]-"R$" #,##0.00', "border": 1, "border_color": "#E5E7EB"})
    cell = wb.add_format({"border": 1, "border_color": "#E5E7EB"})
    integer = wb.add_format({"num_format": "#,##0", "border": 1, "border_color": "#E5E7EB"})

    def text(ws: Any, r: int, c: int, value: object, fmt: Any = cell) -> None:
        ws.write_string(r, c, neutralize_formula("" if value is None else str(value)), fmt)

    def num(ws: Any, r: int, c: int, cents: int | None) -> None:
        if cents is None:
            ws.write_blank(r, c, None, cell)
        else:
            ws.write_number(r, c, cents / 100, money)  # exibição: o valor exato está em centavos no motor

    ws = wb.add_worksheet("Transações")
    ws.write_row(0, 0, HEADERS, h)
    ws.freeze_panes(1, 0)
    for i, w in enumerate([11, 9, 20, 30, 18, 16, 9, 15, 12, 15, 15, 22, 26, 22, 10]):
        ws.set_column(i, i, w)
    for i, r in enumerate(rows, 1):
        text(ws, i, 0, _br_date(r["date"]))
        text(ws, i, 1, r["time"] or "")
        text(ws, i, 2, r["identifier"])  # texto: preserva zeros à esquerda
        text(ws, i, 3, r["merchant"])
        text(ws, i, 4, r["category"])
        text(ws, i, 5, r["status"])
        text(ws, i, 6, _kind_label(r["kind"]))
        num(ws, i, 7, r["amount_cents"])
        num(ws, i, 8, r["fee_cents"])
        num(ws, i, 9, r["net_cents"])
        num(ws, i, 10, r["effective_cents"])
        text(ws, i, 11, r["recon_status_label"])
        text(ws, i, 12, r["source_name"])
        text(ws, i, 13, ROLE_LABELS.get(r["role"], r["role"]))
        ws.write_number(i, 14, r["row_index"] + 1, integer)
    ws.autofilter(0, 0, max(len(rows), 1), len(HEADERS) - 1)

    ws = wb.add_worksheet("Resumo")
    ws.set_column(0, 0, 40)
    ws.set_column(1, 1, 22)
    ws.write_string(0, 0, "Transações — resultado filtrado", title)
    ws.write_string(1, 0, f"Gerado em {datetime.now().strftime('%d/%m/%Y %H:%M')} · FinDesk {__version__}", muted)
    r0 = 3
    ws.write_row(r0, 0, ["Filtro", "Valor"], h)
    for i, (k, v) in enumerate(filters, 1):
        text(ws, r0 + i, 0, k)
        text(ws, r0 + i, 1, v)
    r0 += len(filters) + 2
    cur = summary["current"]
    ws.write_row(r0, 0, ["Indicador (todo o filtro)", "Valor"], h)
    kpis: list[tuple[str, int | None, bool]] = [
        ("Volume processado", cur["volume_cents"], True),
        ("Ticket médio", cur["ticket_cents"], True),
        ("Quantidade de transações", cur["count"], False),
        ("Estornos (quantidade)", cur["reversals"], False),
        ("Valor pendente", cur["pending_cents"], True),
        ("Valor recebido", cur["received_cents"], True),
        ("Linhas exportadas", len(rows), False),
    ]
    for i, (k, val, is_money) in enumerate(kpis, 1):
        text(ws, r0 + i, 0, k)
        if val is None:
            text(ws, r0 + i, 1, "—")
        elif is_money:
            num(ws, r0 + i, 1, val)
        else:
            ws.write_number(r0 + i, 1, val, integer)
    bps = cur["divergence_bps"]
    text(ws, r0 + len(kpis) + 1, 0, "Percentual de divergências")
    text(ws, r0 + len(kpis) + 1, 1, "sem conciliação" if bps is None else f"{bps / 100:.2f}%".replace(".", ","))

    ws = wb.add_worksheet("Metodologia")
    ws.set_column(0, 0, 26)
    ws.set_column(1, 1, 110)
    ws.write_row(0, 0, ["Indicador", "Como é calculado"], h)
    for i, (k, v) in enumerate(summary["methodology"].items(), 1):
        text(ws, i, 0, k)
        text(ws, i, 1, v)
    base = len(summary["methodology"]) + 2
    ws.write_string(base, 0, "Limitações", wb.add_format({"bold": True}))
    for i, lim in enumerate(LIMITATIONS, 1):
        text(ws, base + i, 1, lim, muted)
    wb.close()


def validate_xlsx(path: Path, expected_rows: int) -> None:
    from openpyxl import load_workbook

    wb = load_workbook(path, read_only=True)
    try:
        if "Transações" not in wb.sheetnames or "Metodologia" not in wb.sheetnames:
            raise ValidationError("Falha na validação do XLSX gerado.", code="export_validation_failed")
        if wb["Transações"].max_row != expected_rows + 1:
            raise ValidationError("O XLSX gerado não contém todas as linhas esperadas.", code="export_validation_failed")
    finally:
        wb.close()


# ------------------------------------------------------------------------- CSV


def write_csv(rows: list[dict[str, Any]], path: Path) -> None:
    with path.open("w", encoding="utf-8-sig", newline="") as fh:
        w = csv.writer(fh, delimiter=";")
        w.writerow(CSV_HEADERS)
        for r in rows:
            w.writerow(
                [
                    _br_date(r["date"]),
                    r["time"] or "",
                    neutralize_formula(r["identifier"] or ""),
                    neutralize_formula(r["merchant"] or ""),
                    neutralize_formula(r["category"] or ""),
                    neutralize_formula(r["status"] or ""),
                    _kind_label(r["kind"]),
                    _cents_txt(r["amount_cents"]),
                    _cents_txt(r["fee_cents"]),
                    _cents_txt(r["net_cents"]),
                    _cents_txt(r["effective_cents"]),
                    r["recon_status_label"],
                    neutralize_formula(r["source_name"] or ""),
                    ROLE_LABELS.get(r["role"], r["role"]),
                    r["row_index"] + 1,
                ]
            )


def validate_csv(path: Path, expected_rows: int) -> None:
    with path.open("r", encoding="utf-8-sig", newline="") as fh:
        n = sum(1 for _ in csv.reader(fh, delimiter=";"))
    if n != expected_rows + 1:
        raise ValidationError("O CSV gerado não contém todas as linhas esperadas.", code="export_validation_failed")


# ------------------------------------------------------------------------- PDF


def write_pdf(rows: list[dict[str, Any]], summary: dict[str, Any], filters: list[tuple[str, str]], path: Path) -> None:
    from reportlab.lib import colors
    from reportlab.lib.enums import TA_RIGHT
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    styles = getSampleStyleSheet()
    base = ParagraphStyle("b", parent=styles["Normal"], fontName="Helvetica", fontSize=8.5, leading=11)
    small = ParagraphStyle("s", parent=base, fontSize=7.5, leading=9.5)
    muted = ParagraphStyle("m", parent=base, textColor=colors.HexColor("#5B6472"))
    h1 = ParagraphStyle("h1", parent=base, fontName="Helvetica-Bold", fontSize=18, leading=22, spaceAfter=4)
    h2 = ParagraphStyle("h2", parent=base, fontName="Helvetica-Bold", fontSize=12, leading=15, spaceBefore=10, spaceAfter=6)
    right = ParagraphStyle("r", parent=small, alignment=TA_RIGHT)
    border = colors.HexColor("#E5E7EB")
    generated = datetime.now().strftime("%d/%m/%Y %H:%M")

    def esc(t: object) -> str:
        return ("" if t is None else str(t)).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")

    def on_page(canvas: Any, doc: Any) -> None:
        canvas.saveState()
        canvas.setFont("Helvetica", 7.5)
        canvas.setFillColor(colors.HexColor("#5B6472"))
        w, _ = doc.pagesize
        canvas.drawString(doc.leftMargin, 8 * mm, f"FinDesk · Transações · {generated}")
        canvas.drawRightString(w - doc.rightMargin, 8 * mm, f"Página {doc.page}")
        canvas.restoreState()

    doc = SimpleDocTemplate(
        str(path), pagesize=landscape(A4), leftMargin=14 * mm, rightMargin=14 * mm, topMargin=14 * mm, bottomMargin=16 * mm,
        title="Transações — FinDesk", author="FinDesk",
    )
    cur = summary["current"]
    bps = cur["divergence_bps"]

    def fmt_int(n: int) -> str:
        return f"{n:,}".replace(",", ".")

    story: list[Any] = [
        Paragraph("Relatório de transações", h1),
        Paragraph(f"Gerado em {generated} · FinDesk {__version__} · {fmt_int(len(rows))} transação(ões) no resultado", muted),
        Spacer(1, 4 * mm),
        Paragraph("Filtros aplicados", h2),
    ]
    ft = Table([[Paragraph(f"<b>{esc(k)}</b>", small), Paragraph(esc(v), small)] for k, v in filters], colWidths=[60 * mm, 200 * mm])
    ft.setStyle(TableStyle([("LINEBELOW", (0, 0), (-1, -1), 0.4, border), ("VALIGN", (0, 0), (-1, -1), "TOP")]))
    story.append(ft)
    story.append(Paragraph("Indicadores", h2))
    kp = [
        ["Volume processado", format_brl(cur["volume_cents"])],
        ["Ticket médio", format_brl(cur["ticket_cents"]) if cur["ticket_cents"] is not None else "—"],
        ["Quantidade de transações", fmt_int(cur["count"])],
        ["Percentual de divergências", "sem conciliação" if bps is None else f"{bps / 100:.2f}%".replace(".", ",")],
        ["Estornos", fmt_int(cur["reversals"])],
        ["Valor pendente", format_brl(cur["pending_cents"])],
        ["Valor recebido", format_brl(cur["received_cents"])],
    ]
    kt = Table(kp, colWidths=[70 * mm, 50 * mm])
    kt.setStyle(TableStyle([("LINEBELOW", (0, 0), (-1, -1), 0.4, border), ("ALIGN", (1, 0), (1, -1), "RIGHT"), ("FONT", (0, 0), (-1, -1), "Helvetica", 8.5)]))
    story.append(kt)
    story.append(Paragraph("Metodologia", h2))
    for k, v in summary["methodology"].items():
        story.append(Paragraph(f"<b>{esc(k)}</b>: {esc(v)}", small))
    story.append(Paragraph("Limitações", h2))
    for lim in LIMITATIONS:
        story.append(Paragraph(f"• {esc(lim)}", small))

    detail = rows[:PDF_MAX_ROWS]
    story.append(Paragraph(f"Transações ({fmt_int(len(rows))})", h2))
    if len(rows) > PDF_MAX_ROWS:
        story.append(Paragraph(f"Exibindo as primeiras {fmt_int(PDF_MAX_ROWS)}. A lista completa está na exportação XLSX ou CSV.", muted))
    if not detail:
        story.append(Paragraph("Nenhuma transação no resultado.", base))
    else:
        data = [[Paragraph(f"<b>{x}</b>", small) for x in ["Data", "Identificador", "Estabelecimento", "Categoria", "Status", "Valor bruto", "Efetivo", "Conciliação", "Fonte"]]]
        for r in detail:
            data.append(
                [
                    Paragraph(_br_date(r["date"]), small),
                    Paragraph(esc(r["identifier"] or "—"), small),
                    Paragraph(esc(r["merchant"] or "—"), small),
                    Paragraph(esc(r["category"] or "—"), small),
                    Paragraph(esc(r["status"] or "—"), small),
                    Paragraph(format_brl(r["amount_cents"]), right),
                    Paragraph(format_brl(r["effective_cents"]), right),
                    Paragraph(esc(r["recon_status_label"]), small),
                    Paragraph(esc(r["source_name"]), small),
                ]
            )
        dt = Table(data, colWidths=[19 * mm, 30 * mm, 45 * mm, 28 * mm, 22 * mm, 25 * mm, 25 * mm, 32 * mm, 43 * mm], repeatRows=1)
        dt.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#F1F5F4")),
                    ("LINEBELOW", (0, 0), (-1, -1), 0.4, border),
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ]
            )
        )
        story.append(dt)
    doc.build(story, onFirstPage=on_page, onLaterPages=on_page)


def validate_pdf(path: Path) -> None:
    from pypdf import PdfReader

    reader = PdfReader(str(path))
    if len(reader.pages) < 1 or "Relatório de transações" not in (reader.pages[0].extract_text() or ""):
        raise ValidationError("Falha na validação do PDF gerado.", code="export_validation_failed")


# ---------------------------------------------------------------------- entrada


def export_transactions(
    db: Database,
    f: TxFilters,
    kind: str,
    output_path: str,
    *,
    sort: str = "date",
    descending: bool = True,
    ids: list[int] | None = None,
    overwrite: bool = False,
    today: date | None = None,
) -> dict[str, Any]:
    if kind not in ("xlsx", "pdf", "csv"):
        raise ValidationError("Formato de exportação inválido.", code="invalid_format")
    target = validate_output_path(output_path, allowed_extensions={f".{kind}"}, overwrite=overwrite)
    rows = q.iter_all(db, f, sort=sort, descending=descending, ids=ids, today=today, max_rows=MAX_EXPORT_ROWS)
    summary = q.summary(db, f, today=today)
    filters = _filters_text(f, summary["period"], len(ids) if ids is not None else None)
    if kind == "xlsx":
        digest, size = atomic_write(target, lambda p: write_xlsx(rows, summary, filters, p), lambda p: validate_xlsx(p, len(rows)))
    elif kind == "pdf":
        digest, size = atomic_write(target, lambda p: write_pdf(rows, summary, filters, p), validate_pdf)
    else:
        digest, size = atomic_write(target, lambda p: write_csv(rows, p), lambda p: validate_csv(p, len(rows)))
    now = utcnow()
    with db.transaction() as conn:
        conn.execute(
            "INSERT INTO exports(run_id, kind, file_name, sha256, byte_size, created_at) VALUES (NULL,?,?,?,?,?)",
            (kind, target.name, digest, size, now),
        )
        conn.execute(
            "INSERT INTO operations(kind, title, status, ref_id, detail_json, started_at, finished_at) VALUES (?,?,?,?,?,?,?)",
            (
                "export",
                f"Transações — exportação {kind.upper()} ({len(rows)} linhas)",
                "completed",
                None,
                json.dumps({"file_name": target.name, "bytes": size, "rows": len(rows), "module": "transactions"}, ensure_ascii=False),
                now,
                now,
            ),
        )
    return {"file_name": target.name, "kind": kind, "bytes": size, "sha256": digest, "rows": len(rows), "validated": True}
