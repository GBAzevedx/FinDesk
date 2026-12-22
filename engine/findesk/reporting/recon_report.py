"""Relatórios de conciliação em XLSX, PDF e CSV."""

from __future__ import annotations

import csv
import json
from datetime import datetime
from pathlib import Path
from typing import Any

from findesk import __version__
from findesk.core.errors import ValidationError
from findesk.core.money import format_brl
from findesk.reconciliation.models import STATUS_LABELS
from findesk.reporting.atomic import atomic_write
from findesk.security.paths import validate_output_path
from findesk.security.sanitize import neutralize_formula
from findesk.services.recon import get_run, list_decisions, list_groups
from findesk.storage.db import Database, utcnow

STATUS_ORDER = [
    "reconciled",
    "amount_mismatch",
    "date_mismatch",
    "duplicate",
    "pending",
    "unexpected",
    "missing",
    "partial",
    "in_review",
    "reversed",
    "rejected",
]
STRATEGY_LABELS = {
    "id_amount": "Identificador + valor",
    "id_amount_date": "Identificador + valor + data",
    "amount_date": "Valor + janela de datas (sem identificador)",
}
FEE_LABELS = {"none": "Sem taxa", "column": "Taxa informada em coluna", "percent": "Taxa percentual configurada"}
LIMITATIONS = [
    "Resultados dependem do mapeamento de colunas e das regras configuradas pelo usuário.",
    "Sugestões (1:N e candidatos ambíguos) não são confirmações: exigem revisão humana.",
    "Não há conversão de moedas nem tolerância monetária implícita.",
    "Os dados de origem não foram validados contra sistemas externos.",
]


def _all_groups(db: Database, run_id: int) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    offset = 0
    while True:
        page = list_groups(db, run_id, offset=offset, limit=1000)
        out.extend(page["groups"])
        offset += 1000
        if offset >= page["total"]:
            return out


def _br_date(iso: str | None) -> str:
    if not iso:
        return ""
    return datetime.fromisoformat(iso).strftime("%d/%m/%Y")


def _methodology(run: dict[str, Any]) -> list[tuple[str, str]]:
    cfg = run["config"]
    fee = cfg["fee"]
    fee_txt = FEE_LABELS[fee["mode"]]
    if fee["mode"] == "percent":
        fee_txt += f" ({fee['percent_bps'] / 100:.2f}% + {format_brl(fee['fixed_cents'])}, arredondamento {fee['rounding']})"
    return [
        ("Estratégia", STRATEGY_LABELS.get(cfg["strategy"], cfg["strategy"])),
        ("Fonte de referência", run["left_name"]),
        ("Fonte de confirmação", run["right_name"]),
        ("Regra de taxa", fee_txt),
        ("Valor esperado", "Líquido informado; senão bruto − taxa conforme a regra acima."),
        ("Tolerância de valor", format_brl(cfg["amount_tolerance_cents"]) + (" (nenhuma)" if cfg["amount_tolerance_cents"] == 0 else "")),
        ("Tolerância de data", f"{cfg['date_tolerance_days']} dia(s)"),
        ("Valores de estorno", ", ".join(cfg["reversal_values"]) or "—"),
        ("Versão do motor", run["engine_version"]),
    ]


# ------------------------------------------------------------------------ XLSX


def write_xlsx(run: dict[str, Any], groups: list[dict[str, Any]], decisions: list[dict[str, Any]], path: Path) -> None:
    import xlsxwriter

    wb = xlsxwriter.Workbook(str(path), {"strings_to_formulas": False, "strings_to_urls": False, "strings_to_numbers": False})
    wb.set_properties({"title": f"Conciliação — {run['name']}", "author": "FinDesk", "comments": "Gerado localmente pelo FinDesk"})
    h = wb.add_format(
        {"bold": True, "font_color": "#FFFFFF", "bg_color": "#087F65", "border": 1, "border_color": "#E5E7EB", "valign": "vcenter"}
    )
    title = wb.add_format({"bold": True, "font_size": 16, "font_color": "#131722"})
    muted = wb.add_format({"font_color": "#5B6472"})
    money = wb.add_format({"num_format": '"R$" #,##0.00;[Red]-"R$" #,##0.00', "border": 1, "border_color": "#E5E7EB"})
    cell = wb.add_format({"border": 1, "border_color": "#E5E7EB"})
    integer = wb.add_format({"num_format": "#,##0", "border": 1, "border_color": "#E5E7EB"})
    bold = wb.add_format({"bold": True})
    warn_fill = wb.add_format({"bg_color": "#FEF3C7"})
    err_fill = wb.add_format({"bg_color": "#FEE2E2"})
    ok_fill = wb.add_format({"bg_color": "#DCFCE7"})

    def text(ws: Any, r: int, c: int, value: object, fmt: Any = cell) -> None:
        ws.write_string(r, c, neutralize_formula("" if value is None else str(value)), fmt)

    # Resumo
    s = run["summary"]
    ws = wb.add_worksheet("Resumo")
    ws.set_column(0, 0, 34)
    ws.set_column(1, 4, 20)
    ws.write_string(0, 0, "Relatório de conciliação", title)
    text(ws, 1, 0, run["name"], muted)
    ws.write_string(2, 0, f"Gerado em {datetime.now().strftime('%d/%m/%Y %H:%M')} · FinDesk {__version__}", muted)
    ws.write_row(4, 0, ["Situação", "Grupos", "Esperado", "Recebido", "Diferença absoluta"], h)
    r = 5
    for st in STATUS_ORDER:
        data = s["by_status"].get(st)
        if not data:
            continue
        ws.write_string(r, 0, STATUS_LABELS[st], cell)
        ws.write_number(r, 1, data["groups"], integer)
        ws.write_number(r, 2, data["expected_cents"] / 100, money)
        ws.write_number(r, 3, data["actual_cents"] / 100, money)
        ws.write_number(r, 4, data["abs_difference_cents"] / 100, money)
        r += 1
    ws.write_string(r, 0, "Total", h)
    ws.write_number(r, 1, s["groups"], integer)
    ws.write_number(r, 2, s["expected_cents"] / 100, money)
    ws.write_number(r, 3, s["actual_cents"] / 100, money)
    ws.write_string(r, 4, "", cell)
    r += 2
    ws.write_string(r, 0, "Registros na fonte de referência", bold)
    ws.write_number(r, 1, s["left_records"], integer)
    ws.write_string(r + 1, 0, "Registros na fonte de confirmação", bold)
    ws.write_number(r + 1, 1, s["right_records"], integer)

    # Resultados e Divergências
    headers = [
        "Nº",
        "Situação",
        "Motivo",
        "Chave",
        "Data ref.",
        "Data conf.",
        "Contraparte",
        "Descrição",
        "Esperado",
        "Recebido",
        "Diferença",
        "Qtd. ref.",
        "Qtd. conf.",
        "Confiança",
    ]

    def table_sheet(name: str, rows: list[dict[str, Any]]) -> None:
        ws = wb.add_worksheet(name)
        ws.write_row(0, 0, headers, h)
        ws.freeze_panes(1, 0)
        widths = [7, 20, 40, 18, 12, 12, 28, 30, 15, 15, 15, 9, 9, 10]
        for i, w in enumerate(widths):
            ws.set_column(i, i, w)
        for i, g in enumerate(rows, 1):
            ws.write_number(i, 0, g["group_no"], integer)
            text(ws, i, 1, g["status_label"])
            text(ws, i, 2, g["reason_label"])
            text(ws, i, 3, g["key"])  # texto: preserva zeros à esquerda
            text(ws, i, 4, _br_date(g["left_date"]))
            text(ws, i, 5, _br_date(g["right_date"]))
            text(ws, i, 6, g["counterparty"])
            text(ws, i, 7, g["description"])
            ws.write_number(i, 8, g["expected_cents"] / 100, money)
            ws.write_number(i, 9, g["actual_cents"] / 100, money)
            ws.write_number(i, 10, g["difference_cents"] / 100, money)
            ws.write_number(i, 11, g["left_count"], integer)
            ws.write_number(i, 12, g["right_count"], integer)
            text(ws, i, 13, g["confidence"] or "")
        last = max(len(rows), 1)
        ws.autofilter(0, 0, last, len(headers) - 1)
        if rows:
            ws.conditional_format(1, 1, last, 1, {"type": "text", "criteria": "begins with", "value": "Conciliado", "format": ok_fill})
            ws.conditional_format(1, 1, last, 1, {"type": "text", "criteria": "begins with", "value": "Divergência", "format": err_fill})
            ws.conditional_format(
                1, 1, last, 1, {"type": "text", "criteria": "begins with", "value": "Registro duplicado", "format": err_fill}
            )
            ws.conditional_format(1, 1, last, 1, {"type": "text", "criteria": "begins with", "value": "Pendente", "format": warn_fill})
            ws.conditional_format(1, 1, last, 1, {"type": "text", "criteria": "begins with", "value": "Em revisão", "format": warn_fill})

    table_sheet("Resultados", groups)
    table_sheet("Divergências", [g for g in groups if g["status"] != "reconciled"])

    ws = wb.add_worksheet("Decisões")
    ws.write_row(0, 0, ["Nº", "De", "Para", "Justificativa", "Data (UTC)"], h)
    ws.freeze_panes(1, 0)
    ws.set_column(0, 0, 7)
    ws.set_column(1, 2, 20)
    ws.set_column(3, 3, 60)
    ws.set_column(4, 4, 22)
    for i, d in enumerate(decisions, 1):
        ws.write_number(i, 0, d["group_no"], integer)
        text(ws, i, 1, STATUS_LABELS.get(d["previous_status"], d["previous_status"]))
        text(ws, i, 2, STATUS_LABELS.get(d["new_status"], d["new_status"]))
        text(ws, i, 3, d["justification"])
        text(ws, i, 4, d["decided_at"])

    ws = wb.add_worksheet("Metodologia")
    ws.set_column(0, 0, 26)
    ws.set_column(1, 1, 90)
    ws.write_row(0, 0, ["Parâmetro", "Valor"], h)
    for i, (k, v) in enumerate(_methodology(run), 1):
        text(ws, i, 0, k)
        text(ws, i, 1, v)
    base = len(_methodology(run)) + 2
    ws.write_string(base, 0, "Limitações", bold)
    for i, lim in enumerate(LIMITATIONS, 1):
        text(ws, base + i, 1, lim, muted)
    wb.close()


def validate_xlsx(path: Path, expected_rows: int) -> None:
    from openpyxl import load_workbook

    wb = load_workbook(path, read_only=True)
    try:
        if "Resultados" not in wb.sheetnames:
            raise ValidationError("Falha na validação do XLSX gerado.", code="export_validation_failed")
        n = wb["Resultados"].max_row
        if n != expected_rows + 1:
            raise ValidationError("O XLSX gerado não contém todas as linhas esperadas.", code="export_validation_failed")
    finally:
        wb.close()


# ------------------------------------------------------------------------- PDF


def write_pdf(run: dict[str, Any], groups: list[dict[str, Any]], path: Path, *, max_detail_rows: int = 2000) -> None:
    from reportlab.lib import colors
    from reportlab.lib.enums import TA_RIGHT
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    styles = getSampleStyleSheet()
    base = ParagraphStyle(
        "b", parent=styles["Normal"], fontName="Helvetica", fontSize=8.5, leading=11, textColor=colors.HexColor("#131722")
    )
    small = ParagraphStyle("s", parent=base, fontSize=7.5, leading=9.5)
    muted = ParagraphStyle("m", parent=base, textColor=colors.HexColor("#5B6472"))
    h1 = ParagraphStyle("h1", parent=base, fontName="Helvetica-Bold", fontSize=18, leading=22, spaceAfter=4)
    h2 = ParagraphStyle("h2", parent=base, fontName="Helvetica-Bold", fontSize=12, leading=15, spaceBefore=10, spaceAfter=6)
    right = ParagraphStyle("r", parent=small, alignment=TA_RIGHT)
    primary = colors.HexColor("#087F65")
    border = colors.HexColor("#E5E7EB")

    def esc(t: object) -> str:
        return ("" if t is None else str(t)).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")

    generated = datetime.now().strftime("%d/%m/%Y %H:%M")

    def on_page(canvas: Any, doc: Any) -> None:
        canvas.saveState()
        canvas.setFont("Helvetica", 7.5)
        canvas.setFillColor(colors.HexColor("#5B6472"))
        w, _ = doc.pagesize
        canvas.drawString(doc.leftMargin, 8 * mm, f"FinDesk · Relatório de conciliação · {generated}")
        canvas.drawRightString(w - doc.rightMargin, 8 * mm, f"Página {doc.page}")
        canvas.restoreState()

    doc = SimpleDocTemplate(
        str(path),
        pagesize=landscape(A4),
        leftMargin=14 * mm,
        rightMargin=14 * mm,
        topMargin=14 * mm,
        bottomMargin=16 * mm,
        title=f"Conciliação — {run['name']}",
        author="FinDesk",
    )
    s = run["summary"]
    story: list[Any] = [
        Paragraph("Relatório de conciliação", h1),
        Paragraph(esc(run["name"]), muted),
        Paragraph(f"Gerado em {generated} · Execução nº {run['id']} criada em {esc(run['created_at'])} (UTC)", muted),
        Spacer(1, 6 * mm),
        Paragraph("Resumo executivo", h2),
    ]
    divergent = s["divergent_groups"]
    story.append(
        Paragraph(
            f"Foram analisados <b>{s['left_records']:,}</b> registros da fonte de referência e <b>{s['right_records']:,}</b> da fonte de confirmação, "
            f"organizados em <b>{s['groups']:,}</b> grupos. <b>{s['reconciled_groups']:,}</b> grupos foram conciliados "
            f"({format_brl(s['reconciled_cents'])}); <b>{divergent:,}</b> apresentam divergência "
            f"(diferença absoluta de {format_brl(s['divergence_abs_cents'])}) e <b>{s['open_groups']:,}</b> estão pendentes ou em revisão.".replace(
                ",", "."
            ),
            base,
        )
    )

    kpi = [["Situação", "Grupos", "Esperado", "Recebido", "Dif. absoluta"]]
    for st in STATUS_ORDER:
        d = s["by_status"].get(st)
        if d:
            kpi.append(
                [
                    STATUS_LABELS[st],
                    f"{d['groups']:,}".replace(",", "."),
                    format_brl(d["expected_cents"]),
                    format_brl(d["actual_cents"]),
                    format_brl(d["abs_difference_cents"]),
                ]
            )
    kpi.append(["Total", f"{s['groups']:,}".replace(",", "."), format_brl(s["expected_cents"]), format_brl(s["actual_cents"]), ""])
    t = Table(kpi, colWidths=[60 * mm, 25 * mm, 40 * mm, 40 * mm, 40 * mm], repeatRows=1)
    t.setStyle(
        TableStyle(
            [
                ("FONT", (0, 0), (-1, -1), "Helvetica", 8.5),
                ("FONT", (0, 0), (-1, 0), "Helvetica-Bold", 8.5),
                ("FONT", (0, -1), (-1, -1), "Helvetica-Bold", 8.5),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("BACKGROUND", (0, 0), (-1, 0), primary),
                ("ALIGN", (1, 0), (-1, -1), "RIGHT"),
                ("LINEBELOW", (0, 0), (-1, -1), 0.4, border),
                ("TOPPADDING", (0, 0), (-1, -1), 4),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
            ]
        )
    )
    story += [Spacer(1, 4 * mm), t]

    story.append(Paragraph("Metodologia", h2))
    meth = [[Paragraph(f"<b>{esc(k)}</b>", small), Paragraph(esc(v), small)] for k, v in _methodology(run)]
    mt = Table(meth, colWidths=[50 * mm, 210 * mm])
    mt.setStyle(TableStyle([("LINEBELOW", (0, 0), (-1, -1), 0.4, border), ("VALIGN", (0, 0), (-1, -1), "TOP")]))
    story.append(mt)

    story.append(Paragraph("Limitações", h2))
    for lim in LIMITATIONS:
        story.append(Paragraph(f"• {esc(lim)}", small))

    detail = [g for g in groups if g["status"] != "reconciled"]
    story.append(Paragraph(f"Divergências, pendências e revisões ({len(detail):,})".replace(",", "."), h2))
    if len(detail) > max_detail_rows:
        story.append(
            Paragraph(
                f"Exibindo os primeiros {max_detail_rows:,} de {len(detail):,} registros. A lista completa está na exportação XLSX.".replace(
                    ",", "."
                ),
                muted,
            )
        )
        detail = detail[:max_detail_rows]
    if not detail:
        story.append(Paragraph("Nenhuma divergência: todos os grupos foram conciliados.", base))
    else:
        rows = [
            [
                Paragraph(f"<b>{h}</b>", small)
                for h in ["Nº", "Situação", "Chave", "Data", "Contraparte", "Esperado", "Recebido", "Diferença", "Motivo"]
            ]
        ]
        for g in detail:
            rows.append(
                [
                    Paragraph(str(g["group_no"]), small),
                    Paragraph(esc(g["status_label"]), small),
                    Paragraph(esc(g["key"] or "—"), small),
                    Paragraph(_br_date(g["left_date"] or g["right_date"]), small),
                    Paragraph(esc(g["counterparty"] or "—"), small),
                    Paragraph(format_brl(g["expected_cents"]), right),
                    Paragraph(format_brl(g["actual_cents"]), right),
                    Paragraph(format_brl(g["difference_cents"]), right),
                    Paragraph(esc(g["reason_label"]), small),
                ]
            )
        dt = Table(rows, colWidths=[12 * mm, 30 * mm, 30 * mm, 19 * mm, 42 * mm, 25 * mm, 25 * mm, 25 * mm, 61 * mm], repeatRows=1)
        dt.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#F1F5F4")),
                    ("LINEBELOW", (0, 0), (-1, -1), 0.4, border),
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ("TOPPADDING", (0, 0), (-1, -1), 3),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
                ]
            )
        )
        story.append(dt)
    doc.build(story, onFirstPage=on_page, onLaterPages=on_page)


def validate_pdf(path: Path) -> None:
    from pypdf import PdfReader

    reader = PdfReader(str(path))
    if len(reader.pages) < 1:
        raise ValidationError("O PDF gerado está vazio.", code="export_validation_failed")
    text = reader.pages[0].extract_text() or ""
    if "Relatório de conciliação" not in text:
        raise ValidationError("Falha na validação do PDF gerado.", code="export_validation_failed")


# ------------------------------------------------------------------------- CSV


def write_csv(groups: list[dict[str, Any]], path: Path) -> None:
    with path.open("w", encoding="utf-8-sig", newline="") as fh:
        w = csv.writer(fh, delimiter=";")
        w.writerow(
            [
                "numero",
                "situacao",
                "motivo",
                "chave",
                "data_referencia",
                "data_confirmacao",
                "contraparte",
                "descricao",
                "esperado",
                "recebido",
                "diferenca",
            ]
        )
        for g in groups:
            w.writerow(
                [
                    g["group_no"],
                    g["status_label"],
                    neutralize_formula(g["reason_label"]),
                    neutralize_formula(g["key"] or ""),
                    _br_date(g["left_date"]),
                    _br_date(g["right_date"]),
                    neutralize_formula(g["counterparty"] or ""),
                    neutralize_formula(g["description"] or ""),
                    f"{g['expected_cents'] / 100:.2f}".replace(".", ","),
                    f"{g['actual_cents'] / 100:.2f}".replace(".", ","),
                    f"{g['difference_cents'] / 100:.2f}".replace(".", ","),
                ]
            )


def validate_csv(path: Path, expected_rows: int) -> None:
    with path.open("r", encoding="utf-8-sig", newline="") as fh:
        n = sum(1 for _ in csv.reader(fh, delimiter=";"))
    if n != expected_rows + 1:
        raise ValidationError("O CSV gerado não contém todas as linhas esperadas.", code="export_validation_failed")


# ---------------------------------------------------------------------- entrada


def export_run(db: Database, run_id: int, kind: str, output_path: str, *, overwrite: bool = False) -> dict[str, Any]:
    if kind not in ("xlsx", "pdf", "csv"):
        raise ValidationError("Formato de exportação inválido.", code="invalid_format")
    target = validate_output_path(output_path, allowed_extensions={f".{kind}"}, overwrite=overwrite)
    run = get_run(db, run_id)
    groups = _all_groups(db, run_id)
    if kind == "xlsx":
        decisions = list_decisions(db, run_id)
        digest, size = atomic_write(target, lambda p: write_xlsx(run, groups, decisions, p), lambda p: validate_xlsx(p, len(groups)))
    elif kind == "pdf":
        digest, size = atomic_write(target, lambda p: write_pdf(run, groups, p), validate_pdf)
    else:
        digest, size = atomic_write(target, lambda p: write_csv(groups, p), lambda p: validate_csv(p, len(groups)))
    now = utcnow()
    with db.transaction() as conn:
        conn.execute(
            "INSERT INTO exports(run_id, kind, file_name, sha256, byte_size, created_at) VALUES (?,?,?,?,?,?)",
            (run_id, kind, target.name, digest, size, now),
        )
        conn.execute(
            "INSERT INTO operations(kind, title, status, ref_id, detail_json, started_at, finished_at) VALUES (?,?,?,?,?,?,?)",
            (
                "export",
                f"Relatório {kind.upper()} — {run['name']}",
                "completed",
                run_id,
                json.dumps({"file_name": target.name, "bytes": size}, ensure_ascii=False),
                now,
                now,
            ),
        )
    return {"file_name": target.name, "kind": kind, "bytes": size, "sha256": digest, "validated": True}
