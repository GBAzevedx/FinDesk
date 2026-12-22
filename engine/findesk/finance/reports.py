"""Relatórios de Despesas (por categoria/departamento) e de inconsistências de Benefícios.

XLSX: resumo executivo, dados com filtros e cabeçalho congelado, formatação financeira e
metodologia. PDF: resumo, tabelas, paginação "Página X de Y" e data de geração. CSV: UTF-8
com BOM, separador ``;`` e proteção contra fórmulas. Tudo gravado com ``atomic_write`` e
validado reabrindo o arquivo (contagem de linhas e soma em centavos).
"""

from __future__ import annotations

import csv
import json
from collections.abc import Callable, Sequence
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from findesk import __version__
from findesk.core.errors import ValidationError
from findesk.core.money import format_brl
from findesk.finance.common import br_date, br_month, format_bps
from findesk.finance.models import BENEFIT_STATUS_LABELS, BENEFIT_STATUS_ORDER, EXPENSE_STATUS_LABELS
from findesk.reporting.atomic import atomic_write
from findesk.security.paths import validate_output_path
from findesk.security.sanitize import neutralize_formula
from findesk.storage.db import Database, utcnow

PRIMARY = "#087F65"
BORDER = "#E5E7EB"
MUTED = "#5B6472"
MONEY_FMT = '"R$" #,##0.00;[Red]-"R$" #,##0.00'
PDF_MAX_DETAIL = 2000

GROUP_LABEL = {"category": "categoria", "department": "departamento"}
EXPENSE_LIMITATIONS = [
    "Valores somam despesas não rejeitadas, salvo quando um filtro de situação é informado.",
    "Duplicidade provável segue a regra configurada (valor idêntico + mesmo fornecedor + janela de datas); exige revisão humana.",
    "Valores negativos representam estornos/créditos e reduzem o total líquido.",
    "Os dados não foram validados contra sistemas externos (cartão, banco ou ERP).",
]
BENEFIT_LIMITATIONS = [
    "A conferência compara identificador + categoria dentro do lote; não há tolerância monetária.",
    "Diferença = creditado − previsto. Soma das diferenças positivas e negativas exibidas separadamente.",
    "Identificadores de CPF são exibidos mascarados, salvo opção explícita de exibir completos.",
    "Os dados não foram validados contra a operadora de benefícios.",
]


def _brl_num(cents: int) -> str:
    return f"{Decimal(cents) / 100:.2f}".replace(".", ",")


def _text(value: object) -> str:
    return neutralize_formula("" if value is None else str(value))


# ============================================================================ XLSX base


class _Book:
    def __init__(self, path: Path, title: str):
        import xlsxwriter

        self.wb = xlsxwriter.Workbook(str(path), {"strings_to_formulas": False, "strings_to_urls": False, "strings_to_numbers": False})
        self.wb.set_properties({"title": title, "author": "FinDesk", "comments": "Gerado localmente pelo FinDesk"})
        add = self.wb.add_format
        self.h = add({"bold": True, "font_color": "#FFFFFF", "bg_color": PRIMARY, "border": 1, "border_color": BORDER, "valign": "vcenter"})
        self.title = add({"bold": True, "font_size": 16, "font_color": "#131722"})
        self.muted = add({"font_color": MUTED})
        self.bold = add({"bold": True})
        self.cell = add({"border": 1, "border_color": BORDER})
        self.money = add({"num_format": MONEY_FMT, "border": 1, "border_color": BORDER})
        self.money_bold = add({"num_format": MONEY_FMT, "border": 1, "border_color": BORDER, "bold": True})
        self.int = add({"num_format": "#,##0", "border": 1, "border_color": BORDER})
        self.pct = add({"num_format": "0.00%", "border": 1, "border_color": BORDER})

    def text(self, ws: Any, r: int, c: int, value: object, fmt: Any = None) -> None:
        ws.write_string(r, c, _text(value), fmt or self.cell)

    def money_cell(self, ws: Any, r: int, c: int, cents: int | None, fmt: Any = None) -> None:
        if cents is None:
            ws.write_string(r, c, "—", self.cell)
        else:
            ws.write_number(r, c, cents / 100, fmt or self.money)

    def pct_cell(self, ws: Any, r: int, c: int, bps: int | None) -> None:
        if bps is None:
            ws.write_string(r, c, "sem base", self.cell)
        else:
            ws.write_number(r, c, bps / 10000, self.pct)

    def table(self, name: str, headers: list[str], widths: list[int], rows: Sequence[Sequence[tuple[str, Any]]]) -> Any:
        """Planilha de dados: cabeçalho congelado, filtros automáticos. Cada célula é (tipo, valor)."""
        ws = self.wb.add_worksheet(name)
        ws.write_row(0, 0, headers, self.h)
        ws.freeze_panes(1, 0)
        for i, w in enumerate(widths):
            ws.set_column(i, i, w)
        for r, row in enumerate(rows, 1):
            for c, (kind, value) in enumerate(row):
                if kind == "money":
                    self.money_cell(ws, r, c, value)
                elif kind == "int":
                    ws.write_number(r, c, value, self.int)
                elif kind == "pct":
                    self.pct_cell(ws, r, c, value)
                else:
                    self.text(ws, r, c, value)
        ws.autofilter(0, 0, max(len(rows), 1), len(headers) - 1)
        return ws

    def methodology(self, items: list[tuple[str, str]], limitations: list[str]) -> None:
        ws = self.wb.add_worksheet("Metodologia")
        ws.set_column(0, 0, 30)
        ws.set_column(1, 1, 100)
        ws.write_row(0, 0, ["Indicador / parâmetro", "Definição"], self.h)
        for i, (k, v) in enumerate(items, 1):
            self.text(ws, i, 0, k)
            self.text(ws, i, 1, v)
        base = len(items) + 2
        ws.write_string(base, 0, "Limitações", self.bold)
        for i, lim in enumerate(limitations, 1):
            self.text(ws, base + i, 1, lim, self.muted)

    def close(self) -> None:
        self.wb.close()


def _xlsx_column_cents(path: Path, sheet: str, col: int) -> tuple[int, int]:
    """(linhas de dados, soma em centavos) de uma coluna monetária, reabrindo o arquivo."""
    from openpyxl import load_workbook

    wb = load_workbook(path, read_only=True)
    try:
        if sheet not in wb.sheetnames:
            raise ValidationError("Falha na validação do XLSX gerado.", code="export_validation_failed")
        ws = wb[sheet]
        n, total = 0, 0
        for i, row in enumerate(ws.iter_rows(values_only=True)):
            if i == 0:
                continue
            n += 1
            value = row[col]
            if isinstance(value, int | float):
                total += int((Decimal(repr(value)) * 100).quantize(Decimal(1)))
        return n, total
    finally:
        wb.close()


# ============================================================================ PDF base


def _pdf_doc(path: Path, title: str, footer: str, story_fn: Callable[[dict[str, Any]], list[Any]]) -> None:
    from reportlab.lib import colors
    from reportlab.lib.enums import TA_RIGHT
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.pdfgen import canvas as rl_canvas
    from reportlab.platypus import SimpleDocTemplate

    styles = getSampleStyleSheet()
    base = ParagraphStyle(
        "b", parent=styles["Normal"], fontName="Helvetica", fontSize=8.5, leading=11, textColor=colors.HexColor("#131722")
    )
    st = {
        "base": base,
        "small": ParagraphStyle("s", parent=base, fontSize=7.5, leading=9.5),
        "muted": ParagraphStyle("m", parent=base, textColor=colors.HexColor(MUTED)),
        "h1": ParagraphStyle("h1", parent=base, fontName="Helvetica-Bold", fontSize=18, leading=22, spaceAfter=4),
        "h2": ParagraphStyle("h2", parent=base, fontName="Helvetica-Bold", fontSize=12, leading=15, spaceBefore=10, spaceAfter=6),
        "right": ParagraphStyle("r", parent=base, fontSize=7.5, leading=9.5, alignment=TA_RIGHT),
        "primary": colors.HexColor(PRIMARY),
        "border": colors.HexColor(BORDER),
        "head_bg": colors.HexColor("#F1F5F4"),
        "mm": mm,
        "colors": colors,
    }

    class NumberedCanvas(rl_canvas.Canvas):  # type: ignore[misc]
        """Guarda as páginas para escrever "Página X de Y" no rodapé de cada uma."""

        def __init__(self, *args: Any, **kwargs: Any) -> None:
            super().__init__(*args, **kwargs)
            self._pages: list[dict[str, Any]] = []

        def showPage(self) -> None:  # nome exigido pela API do reportlab
            self._pages.append(dict(self.__dict__))
            self._startPage()

        def save(self) -> None:
            total = len(self._pages)
            for state in self._pages:
                self.__dict__.update(state)
                self.saveState()
                self.setFont("Helvetica", 7.5)
                self.setFillColor(colors.HexColor(MUTED))
                w, _ = self._pagesize
                self.drawString(14 * mm, 8 * mm, footer)
                self.drawRightString(w - 14 * mm, 8 * mm, f"Página {self._pageNumber} de {total}")
                self.restoreState()
                super().showPage()
            super().save()

    doc = SimpleDocTemplate(
        str(path),
        pagesize=landscape(A4),
        leftMargin=14 * mm,
        rightMargin=14 * mm,
        topMargin=14 * mm,
        bottomMargin=16 * mm,
        title=title,
        author="FinDesk",
    )
    doc.build(story_fn(st), canvasmaker=NumberedCanvas)


def _esc(t: object) -> str:
    return ("" if t is None else str(t)).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _pdf_table(
    st: dict[str, Any],
    header: list[str],
    rows: list[list[Any]],
    widths: list[float],
    *,
    money_cols: Sequence[int] = (),
    bold_last: bool = False,
) -> Any:
    from reportlab.platypus import Paragraph, Table, TableStyle

    data = [[Paragraph(f"<b>{_esc(h)}</b>", st["small"]) for h in header]]
    for row in rows:
        data.append([Paragraph(_esc(v), st["right"] if i in money_cols else st["small"]) for i, v in enumerate(row)])
    t = Table(data, colWidths=[w * st["mm"] for w in widths], repeatRows=1)
    style = [
        ("BACKGROUND", (0, 0), (-1, 0), st["head_bg"]),
        ("LINEBELOW", (0, 0), (-1, -1), 0.4, st["border"]),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("TOPPADDING", (0, 0), (-1, -1), 3),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
    ]
    if bold_last:
        style.append(("FONT", (0, -1), (-1, -1), "Helvetica-Bold"))
    t.setStyle(TableStyle(style))
    return t


def _validate_pdf(path: Path, title: str) -> None:
    from pypdf import PdfReader

    reader = PdfReader(str(path))
    if len(reader.pages) < 1:
        raise ValidationError("O PDF gerado está vazio.", code="export_validation_failed")
    text = reader.pages[0].extract_text() or ""
    if title not in text or "Página 1 de" not in text:
        raise ValidationError("Falha na validação do PDF gerado.", code="export_validation_failed")


def _validate_csv(path: Path, expected_rows: int, money_col: int, expected_cents: int) -> None:
    with path.open("r", encoding="utf-8-sig", newline="") as fh:
        rows = list(csv.reader(fh, delimiter=";"))
    if len(rows) != expected_rows + 1:
        raise ValidationError("O CSV gerado não contém todas as linhas esperadas.", code="export_validation_failed")
    total = sum(int(Decimal(r[money_col].replace(",", ".")) * 100) for r in rows[1:] if r[money_col])
    if total != expected_cents:
        raise ValidationError("A soma do CSV gerado não confere.", code="export_validation_failed")


def _record(db: Database, title: str, file_name: str, size: int) -> None:
    now = utcnow()
    with db.transaction() as conn:
        conn.execute(
            "INSERT INTO operations(kind, title, status, detail_json, started_at, finished_at) VALUES ('export', ?, 'completed', ?, ?, ?)",
            (title, json.dumps({"file_name": file_name, "bytes": size}, ensure_ascii=False), now, now),
        )


# ============================================================================ Despesas


def _expense_methodology(data: dict[str, Any]) -> list[tuple[str, str]]:
    label = GROUP_LABEL[data["by"]]
    statuses = ", ".join(EXPENSE_STATUS_LABELS[s] for s in data["statuses"]) if data["statuses"] else "todas, exceto Rejeitada"
    return [
        ("Período", f"{br_date(data['start'])} a {br_date(data['end'])} (data da despesa)"),
        ("Situações consideradas", statuses),
        ("Agrupamento", f"Por {label}; lançamentos sem {label} aparecem como grupo próprio."),
        ("Total líquido", "Soma dos valores em centavos (positivos = despesas; negativos = estornos/créditos)."),
        ("Participação", "Total do grupo ÷ total geral, em %, arredondamento ROUND_HALF_UP a 0,01%."),
        ("Sem comprovante", "Lançamentos sem nenhum arquivo anexado."),
        ("Duplicidade provável", "Valor idêntico + mesmo fornecedor (sem acentos/caixa/pontuação) + datas dentro da janela configurada."),
        ("Arredondamento", "Nenhum valor é arredondado: todos os cálculos são feitos em centavos inteiros."),
        ("Versão", f"FinDesk {__version__}"),
    ]


def _expense_row_cells(r: dict[str, Any]) -> list[tuple[str, Any]]:
    return [
        ("int", r["id"]),
        ("text", br_date(r["expense_date"])),
        ("text", r["description"]),
        ("text", r["category_name"] or ""),
        ("text", r["department_name"] or ""),
        ("text", r["cost_center_name"] or ""),
        ("text", r["owner_name"] or ""),
        ("text", r["supplier"]),
        ("text", r["payment_method"]),
        ("text", r["status_label"]),
        ("money", r["amount_cents"]),
        ("int", r["receipt_count"]),
        ("text", f"Grupo {r['duplicate_group']}" if r["duplicate_group"] else ""),
    ]


EXPENSE_HEADERS = [
    "Nº",
    "Data",
    "Descrição",
    "Categoria",
    "Departamento",
    "Centro de custo",
    "Responsável",
    "Fornecedor",
    "Forma de pagamento",
    "Situação",
    "Valor",
    "Comprovantes",
    "Duplicidade provável",
]
EXPENSE_AMOUNT_COL = 10


def write_expense_xlsx(data: dict[str, Any], path: Path) -> None:
    label = GROUP_LABEL[data["by"]]
    s = data["summary"]
    b = _Book(path, f"Despesas por {label}")
    ws = b.wb.add_worksheet("Resumo")
    ws.set_column(0, 0, 34)
    ws.set_column(1, 5, 18)
    ws.write_string(0, 0, f"Relatório de despesas por {label}", b.title)
    ws.write_string(1, 0, f"Período: {br_date(data['start'])} a {br_date(data['end'])}", b.muted)
    ws.write_string(2, 0, f"Gerado em {datetime.now().strftime('%d/%m/%Y %H:%M')} · FinDesk {__version__}", b.muted)
    kpis: list[tuple[str, str, Any]] = [
        ("Lançamentos", "int", s["count"]),
        ("Total líquido", "money", s["total_cents"]),
        ("Soma das despesas (positivos)", "money", s["positive_cents"]),
        ("Soma dos estornos (negativos)", "money", s["negative_cents"]),
        ("Lançamentos sem comprovante", "int", s["without_receipt"]),
        ("Lançamentos com duplicidade provável", "int", s["duplicate_expenses"]),
        (f"Grupos ({label})", "int", s["groups"]),
    ]
    ws.write_row(4, 0, ["Indicador", "Valor"], b.h)
    for i, (k, kind, v) in enumerate(kpis, 5):
        b.text(ws, i, 0, k)
        if kind == "money":
            b.money_cell(ws, i, 1, v)
        else:
            ws.write_number(i, 1, v, b.int)
    r0 = 5 + len(kpis) + 1
    ws.write_string(r0, 0, f"Maiores {label}s", b.bold)
    ws.write_row(r0 + 1, 0, [label.capitalize(), "Lançamentos", "Total", "Participação"], b.h)
    for i, g in enumerate(data["groups"][:10], r0 + 2):
        b.text(ws, i, 0, g["name"])
        ws.write_number(i, 1, g["count"], b.int)
        b.money_cell(ws, i, 2, g["total_cents"])
        b.pct_cell(ws, i, 3, g["share_bps"])
    b.table(
        f"Por {label}",
        [label.capitalize(), "Lançamentos", "Total líquido", "Positivos", "Negativos", "Participação", "Sem comprovante"],
        [34, 13, 18, 18, 18, 13, 16],
        [
            [
                ("text", g["name"]),
                ("int", g["count"]),
                ("money", g["total_cents"]),
                ("money", g["positive_cents"]),
                ("money", g["negative_cents"]),
                ("pct", g["share_bps"]),
                ("int", g["without_receipt"]),
            ]
            for g in data["groups"]
        ],
    )
    b.table("Despesas", EXPENSE_HEADERS, [7, 11, 40, 20, 20, 18, 20, 26, 18, 13, 16, 13, 18], [_expense_row_cells(r) for r in data["rows"]])
    b.methodology(_expense_methodology(data), EXPENSE_LIMITATIONS)
    b.close()


def write_expense_pdf(data: dict[str, Any], path: Path) -> None:
    from reportlab.platypus import Paragraph, Spacer

    label = GROUP_LABEL[data["by"]]
    title = f"Relatório de despesas por {label}"
    generated = datetime.now().strftime("%d/%m/%Y %H:%M")
    s = data["summary"]

    def story(st: dict[str, Any]) -> list[Any]:
        out: list[Any] = [
            Paragraph(_esc(title), st["h1"]),
            Paragraph(f"Período: {br_date(data['start'])} a {br_date(data['end'])} · Gerado em {generated}", st["muted"]),
            Spacer(1, 5 * st["mm"]),
            Paragraph("Resumo executivo", st["h2"]),
            Paragraph(
                _esc(
                    f"{s['count']} lançamento(s) somam {format_brl(s['total_cents'])} líquidos "
                    f"({format_brl(s['positive_cents'])} em despesas e {format_brl(s['negative_cents'])} em estornos). "
                    f"{s['without_receipt']} sem comprovante; {s['duplicate_expenses']} com duplicidade provável."
                ),
                st["base"],
            ),
            Paragraph(f"Por {label}", st["h2"]),
        ]
        rows = [
            [g["name"], str(g["count"]), format_brl(g["total_cents"]), format_bps(g["share_bps"]), str(g["without_receipt"])]
            for g in data["groups"]
        ]
        rows.append(
            [
                "Total",
                str(s["count"]),
                format_brl(s["total_cents"]),
                "100,00%" if s["total_cents"] else "sem base",
                str(s["without_receipt"]),
            ]
        )
        out.append(
            _pdf_table(
                st,
                [label.capitalize(), "Lançamentos", "Total líquido", "Participação", "Sem comprovante"],
                rows,
                [90, 30, 45, 30, 35],
                money_cols=(1, 2, 3, 4),
                bold_last=True,
            )
        )
        detail = data["rows"]
        out.append(Paragraph(f"Lançamentos ({len(detail)})", st["h2"]))
        if len(detail) > PDF_MAX_DETAIL:
            out.append(Paragraph(f"Exibindo os primeiros {PDF_MAX_DETAIL} lançamentos. A lista completa está no XLSX/CSV.", st["muted"]))
            detail = detail[:PDF_MAX_DETAIL]
        if not detail:
            out.append(Paragraph("Nenhum lançamento no período.", st["base"]))
        else:
            out.append(
                _pdf_table(
                    st,
                    ["Nº", "Data", "Descrição", label.capitalize(), "Fornecedor", "Situação", "Valor", "Compr."],
                    [
                        [
                            str(r["id"]),
                            br_date(r["expense_date"]),
                            r["description"],
                            (r["category_name"] if data["by"] == "category" else r["department_name"]) or "—",
                            r["supplier"] or "—",
                            r["status_label"],
                            format_brl(r["amount_cents"]),
                            str(r["receipt_count"]),
                        ]
                        for r in detail
                    ],
                    [12, 18, 75, 40, 45, 22, 25, 12],
                    money_cols=(6, 7),
                )
            )
        out.append(Paragraph("Metodologia", st["h2"]))
        out.append(_pdf_table(st, ["Item", "Definição"], [[k, v] for k, v in _expense_methodology(data)], [50, 210]))
        out.append(Paragraph("Limitações", st["h2"]))
        out += [Paragraph(f"• {_esc(x)}", st["small"]) for x in EXPENSE_LIMITATIONS]
        return out

    _pdf_doc(path, title, f"FinDesk · {title} · gerado em {generated}", story)


def write_expense_csv(data: dict[str, Any], path: Path) -> None:
    with path.open("w", encoding="utf-8-sig", newline="") as fh:
        w = csv.writer(fh, delimiter=";")
        w.writerow(
            [
                "numero",
                "data",
                "descricao",
                "categoria",
                "departamento",
                "centro_custo",
                "responsavel",
                "fornecedor",
                "forma_pagamento",
                "situacao",
                "valor",
                "comprovantes",
                "grupo_duplicidade",
            ]
        )
        for r in data["rows"]:
            w.writerow(
                [
                    r["id"],
                    br_date(r["expense_date"]),
                    _text(r["description"]),
                    _text(r["category_name"] or ""),
                    _text(r["department_name"] or ""),
                    _text(r["cost_center_name"] or ""),
                    _text(r["owner_name"] or ""),
                    _text(r["supplier"]),
                    _text(r["payment_method"]),
                    r["status_label"],
                    _brl_num(r["amount_cents"]),
                    r["receipt_count"],
                    r["duplicate_group"] or "",
                ]
            )


def export_expense_report(db: Database, data: dict[str, Any], fmt: str, out_path: str, *, overwrite: bool = False) -> dict[str, Any]:
    if fmt not in ("xlsx", "pdf", "csv"):
        raise ValidationError("Formato de exportação inválido.", code="invalid_format")
    target = validate_output_path(out_path, allowed_extensions={f".{fmt}"}, overwrite=overwrite)
    n = len(data["rows"])
    rows_total = sum(r["amount_cents"] for r in data["rows"])
    title = f"Relatório de despesas por {GROUP_LABEL[data['by']]}"

    def check_xlsx(p: Path) -> None:
        count, cents = _xlsx_column_cents(p, "Despesas", EXPENSE_AMOUNT_COL)
        if count != n or cents != rows_total:
            raise ValidationError("O XLSX gerado não confere com os dados.", code="export_validation_failed")

    if fmt == "xlsx":
        digest, size = atomic_write(target, lambda p: write_expense_xlsx(data, p), check_xlsx)
    elif fmt == "pdf":
        digest, size = atomic_write(target, lambda p: write_expense_pdf(data, p), lambda p: _validate_pdf(p, title))
    else:
        digest, size = atomic_write(
            target, lambda p: write_expense_csv(data, p), lambda p: _validate_csv(p, n, EXPENSE_AMOUNT_COL, rows_total)
        )
    _record(db, f"{title} ({fmt.upper()})", target.name, size)
    return {"file_name": target.name, "kind": fmt, "bytes": size, "sha256": digest, "validated": True, "rows": n}


# ============================================================================ Benefícios

BENEFIT_HEADERS = [
    "Identificador",
    "Nome",
    "Departamento",
    "Categoria",
    "Situação",
    "Previsto",
    "Creditado",
    "Diferença (creditado − previsto)",
    "Diferença absoluta",
    "Linhas previstas",
    "Créditos",
    "Cadastrado",
]
BENEFIT_DIFF_COL = 7


def _benefit_methodology(summary: dict[str, Any], reveal: bool) -> list[tuple[str, str]]:
    b = summary["batch"]
    return [
        ("Lote", f"{b['name']} — competência {br_month(b['competence'])}"),
        ("Chave de conferência", "Identificador (CPF/matrícula, como texto) + categoria do benefício."),
        ("Conferido", "Uma previsão e um crédito com valores idênticos (sem tolerância)."),
        ("Valor divergente", "Uma previsão e um crédito com valores diferentes; diferença = creditado − previsto."),
        ("Pagamento duplicado", "Mais de um crédito para a mesma chave."),
        ("Previsão duplicada", "Mais de uma linha prevista para a mesma chave."),
        ("Previsto sem crédito", "Beneficiário previsto que não recebeu crédito na categoria."),
        ("Crédito sem previsão", "Crédito para beneficiário cadastrado sem valor previsto na categoria."),
        ("Crédito sem cadastro", "Crédito para identificador que não está na relação de beneficiários."),
        ("Totais de diferença", "Soma das diferenças positivas, soma das negativas e líquida, apresentadas separadamente."),
        ("Identificadores", "CPF completo exibido (opção explícita)." if reveal else "CPF mascarado (***.456.789-**)."),
        ("Versão", f"FinDesk {__version__}"),
    ]


def _benefit_cells(v: dict[str, Any]) -> list[tuple[str, Any]]:
    return [
        ("text", v["ident"]),
        ("text", v["name"]),
        ("text", v["department"]),
        ("text", v["category"]),
        ("text", v["status_label"]),
        ("money", v["expected_cents"]),
        ("money", v["credited_cents"]),
        ("money", v["difference_cents"]),
        ("money", v["abs_difference_cents"]),
        ("int", v["expected_lines"]),
        ("int", v["credit_lines"]),
        ("text", "Sim" if v["registered"] else "Não"),
    ]


def _group_rows(groups: list[dict[str, Any]]) -> list[list[tuple[str, Any]]]:
    return [
        [
            ("text", g["name"]),
            ("int", g["keys"]),
            ("int", g["inconsistent"]),
            ("money", g["expected_cents"]),
            ("money", g["credited_cents"]),
            ("money", g["difference_positive_cents"]),
            ("money", g["difference_negative_cents"]),
            ("money", g["difference_net_cents"]),
        ]
        for g in groups
    ]


GROUP_HEADERS = ["Grupo", "Chaves", "Inconsistências", "Previsto", "Creditado", "Dif. positivas", "Dif. negativas", "Dif. líquida"]


def write_benefit_xlsx(payload: dict[str, Any], path: Path) -> None:
    s = payload["summary"]
    batch = s["batch"]
    b = _Book(path, f"Conferência de benefícios — {batch['name']}")
    ws = b.wb.add_worksheet("Resumo")
    ws.set_column(0, 0, 38)
    ws.set_column(1, 5, 18)
    ws.write_string(0, 0, "Conferência de benefícios", b.title)
    b.text(ws, 1, 0, f"{batch['name']} — competência {br_month(batch['competence'])}", b.muted)
    ws.write_string(2, 0, f"Gerado em {datetime.now().strftime('%d/%m/%Y %H:%M')} · FinDesk {__version__}", b.muted)
    ws.write_row(4, 0, ["Situação", "Chaves", "Previsto", "Creditado", "Diferença"], b.h)
    r = 5
    for st in BENEFIT_STATUS_ORDER:
        d = s["by_status"][st]
        b.text(ws, r, 0, BENEFIT_STATUS_LABELS[st])
        ws.write_number(r, 1, d["count"], b.int)
        b.money_cell(ws, r, 2, d["expected_cents"])
        b.money_cell(ws, r, 3, d["credited_cents"])
        b.money_cell(ws, r, 4, d["difference_cents"])
        r += 1
    b.text(ws, r, 0, "Total", b.h)
    ws.write_number(r, 1, s["keys"], b.int)
    b.money_cell(ws, r, 2, s["expected_cents"], b.money_bold)
    b.money_cell(ws, r, 3, s["credited_cents"], b.money_bold)
    b.money_cell(ws, r, 4, s["difference_net_cents"], b.money_bold)
    r += 2
    for label, value in (
        ("Soma das diferenças positivas", s["difference_positive_cents"]),
        ("Soma das diferenças negativas", s["difference_negative_cents"]),
        ("Diferença líquida", s["difference_net_cents"]),
        ("Diferença absoluta", s["difference_abs_cents"]),
    ):
        b.text(ws, r, 0, label)
        b.money_cell(ws, r, 1, value)
        r += 1
    b.text(ws, r, 0, "Beneficiários ativos sem previsão no lote")
    ws.write_number(r, 1, s["registered_without_expected"], b.int)
    b.table(
        "Inconsistências", BENEFIT_HEADERS, [18, 30, 22, 20, 30, 15, 15, 18, 16, 10, 10, 11], [_benefit_cells(v) for v in payload["rows"]]
    )
    b.table("Por departamento", GROUP_HEADERS, [30, 10, 14, 16, 16, 16, 16, 16], _group_rows(s["by_department"]))
    b.table("Por categoria", GROUP_HEADERS, [30, 10, 14, 16, 16, 16, 16, 16], _group_rows(s["by_category"]))
    b.methodology(_benefit_methodology(s, payload["reveal"]), BENEFIT_LIMITATIONS)
    b.close()


def write_benefit_pdf(payload: dict[str, Any], path: Path) -> None:
    from reportlab.platypus import Paragraph, Spacer

    s = payload["summary"]
    batch = s["batch"]
    title = "Conferência de benefícios"
    generated = datetime.now().strftime("%d/%m/%Y %H:%M")

    def story(st: dict[str, Any]) -> list[Any]:
        out: list[Any] = [
            Paragraph(title, st["h1"]),
            Paragraph(_esc(f"{batch['name']} — competência {br_month(batch['competence'])} · Gerado em {generated}"), st["muted"]),
            Spacer(1, 5 * st["mm"]),
            Paragraph("Resumo executivo", st["h2"]),
            Paragraph(
                _esc(
                    f"{s['keys']} chave(s) conferida(s) (beneficiário + categoria): {s['inconsistent']} com inconsistência. "
                    f"Previsto {format_brl(s['expected_cents'])}; creditado {format_brl(s['credited_cents'])}. "
                    f"Diferenças positivas {format_brl(s['difference_positive_cents'])}, negativas {format_brl(s['difference_negative_cents'])}, "
                    f"líquida {format_brl(s['difference_net_cents'])}."
                ),
                st["base"],
            ),
        ]
        rows = [
            [
                BENEFIT_STATUS_LABELS[k],
                str(s["by_status"][k]["count"]),
                format_brl(s["by_status"][k]["expected_cents"]),
                format_brl(s["by_status"][k]["credited_cents"]),
                format_brl(s["by_status"][k]["difference_cents"]),
            ]
            for k in BENEFIT_STATUS_ORDER
        ]
        rows.append(
            [
                "Total",
                str(s["keys"]),
                format_brl(s["expected_cents"]),
                format_brl(s["credited_cents"]),
                format_brl(s["difference_net_cents"]),
            ]
        )
        out.append(Spacer(1, 3 * st["mm"]))
        out.append(
            _pdf_table(
                st,
                ["Situação", "Chaves", "Previsto", "Creditado", "Diferença"],
                rows,
                [80, 25, 45, 45, 45],
                money_cols=(1, 2, 3, 4),
                bold_last=True,
            )
        )
        out.append(Paragraph("Por departamento", st["h2"]))
        grp = [
            [
                g["name"],
                str(g["inconsistent"]),
                format_brl(g["expected_cents"]),
                format_brl(g["credited_cents"]),
                format_brl(g["difference_positive_cents"]),
                format_brl(g["difference_negative_cents"]),
                format_brl(g["difference_net_cents"]),
            ]
            for g in s["by_department"]
        ]
        out.append(
            _pdf_table(
                st,
                ["Departamento", "Inconsist.", "Previsto", "Creditado", "Dif. +", "Dif. −", "Dif. líquida"],
                grp,
                [60, 22, 35, 35, 35, 35, 35],
                money_cols=(1, 2, 3, 4, 5, 6),
            )
        )
        out.append(Paragraph("Por categoria", st["h2"]))
        grp = [
            [
                g["name"],
                str(g["inconsistent"]),
                format_brl(g["expected_cents"]),
                format_brl(g["credited_cents"]),
                format_brl(g["difference_positive_cents"]),
                format_brl(g["difference_negative_cents"]),
                format_brl(g["difference_net_cents"]),
            ]
            for g in s["by_category"]
        ]
        out.append(
            _pdf_table(
                st,
                ["Categoria", "Inconsist.", "Previsto", "Creditado", "Dif. +", "Dif. −", "Dif. líquida"],
                grp,
                [60, 22, 35, 35, 35, 35, 35],
                money_cols=(1, 2, 3, 4, 5, 6),
            )
        )
        detail = payload["rows"]
        out.append(Paragraph(f"Inconsistências ({len(detail)})", st["h2"]))
        if len(detail) > PDF_MAX_DETAIL:
            out.append(Paragraph(f"Exibindo as primeiras {PDF_MAX_DETAIL}. A lista completa está no XLSX/CSV.", st["muted"]))
            detail = detail[:PDF_MAX_DETAIL]
        if not detail:
            out.append(Paragraph("Nenhuma inconsistência: todos os créditos conferem com o previsto.", st["base"]))
        else:
            out.append(
                _pdf_table(
                    st,
                    ["Identificador", "Nome", "Depto.", "Categoria", "Situação", "Previsto", "Creditado", "Diferença"],
                    [
                        [
                            v["ident"],
                            v["name"] or "—",
                            v["department"],
                            v["category"],
                            v["status_label"],
                            format_brl(v["expected_cents"]),
                            format_brl(v["credited_cents"]),
                            format_brl(v["difference_cents"]),
                        ]
                        for v in detail
                    ],
                    [28, 50, 30, 30, 45, 25, 25, 25],
                    money_cols=(5, 6, 7),
                )
            )
        out.append(Paragraph("Metodologia", st["h2"]))
        out.append(_pdf_table(st, ["Item", "Definição"], [[k, v] for k, v in _benefit_methodology(s, payload["reveal"])], [50, 210]))
        out.append(Paragraph("Limitações", st["h2"]))
        out += [Paragraph(f"• {_esc(x)}", st["small"]) for x in BENEFIT_LIMITATIONS]
        return out

    _pdf_doc(path, title, f"FinDesk · {title} · gerado em {generated}", story)


def write_benefit_csv(payload: dict[str, Any], path: Path) -> None:
    with path.open("w", encoding="utf-8-sig", newline="") as fh:
        w = csv.writer(fh, delimiter=";")
        w.writerow(
            [
                "identificador",
                "nome",
                "departamento",
                "categoria",
                "situacao",
                "previsto",
                "creditado",
                "diferenca",
                "diferenca_absoluta",
                "linhas_previstas",
                "creditos",
                "cadastrado",
            ]
        )
        for v in payload["rows"]:
            w.writerow(
                [
                    _text(v["ident"]),
                    _text(v["name"]),
                    _text(v["department"]),
                    _text(v["category"]),
                    v["status_label"],
                    _brl_num(v["expected_cents"]),
                    _brl_num(v["credited_cents"]),
                    _brl_num(v["difference_cents"]),
                    _brl_num(v["abs_difference_cents"]),
                    v["expected_lines"],
                    v["credit_lines"],
                    "sim" if v["registered"] else "nao",
                ]
            )


def export_benefit_report(db: Database, payload: dict[str, Any], fmt: str, out_path: str, *, overwrite: bool = False) -> dict[str, Any]:
    if fmt not in ("xlsx", "pdf", "csv"):
        raise ValidationError("Formato de exportação inválido.", code="invalid_format")
    target = validate_output_path(out_path, allowed_extensions={f".{fmt}"}, overwrite=overwrite)
    n = len(payload["rows"])
    diff_total = sum(v["difference_cents"] for v in payload["rows"])

    def check_xlsx(p: Path) -> None:
        count, cents = _xlsx_column_cents(p, "Inconsistências", BENEFIT_DIFF_COL)
        if count != n or cents != diff_total:
            raise ValidationError("O XLSX gerado não confere com os dados.", code="export_validation_failed")

    if fmt == "xlsx":
        digest, size = atomic_write(target, lambda p: write_benefit_xlsx(payload, p), check_xlsx)
    elif fmt == "pdf":
        digest, size = atomic_write(
            target, lambda p: write_benefit_pdf(payload, p), lambda p: _validate_pdf(p, "Conferência de benefícios")
        )
    else:
        csv_col = 7  # coluna "diferenca" do CSV
        digest, size = atomic_write(target, lambda p: write_benefit_csv(payload, p), lambda p: _validate_csv(p, n, csv_col, diff_total))
    _record(db, f"Conferência de benefícios ({fmt.upper()})", target.name, size)
    return {"file_name": target.name, "kind": fmt, "bytes": size, "sha256": digest, "validated": True, "rows": n}
