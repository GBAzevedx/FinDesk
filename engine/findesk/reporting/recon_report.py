"""Relatórios de conciliação em XLSX, PDF e CSV.

Cada exportação grava um arquivo **novo** de forma atômica (``atomic_write``) e, antes de
substituir o destino, reabre o arquivo gerado e confere contagens e somas com os dados da
execução (``_check_*``). Se a conferência falhar, nada é gravado.

Valores: o motor trabalha em centavos ``int``. No XLSX, as células monetárias são números do
Excel (ponto flutuante de dupla precisão, exato para centavos até ±R$ 90 trilhões); no CSV e no
PDF, os valores são formatados a partir dos centavos inteiros, sem passar por ``float``.
"""

from __future__ import annotations

import csv
import json
from collections.abc import Callable, Iterable
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Any

from findesk import __version__
from findesk.core.cancel import Progress
from findesk.core.errors import ValidationError
from findesk.core.money import format_brl
from findesk.reconciliation.models import ENGINE_REVISION, STATUS_LABELS
from findesk.reporting.atomic import atomic_write
from findesk.security.paths import validate_output_path
from findesk.security.sanitize import neutralize_formula
from findesk.services.datasets import cell_to_display, load_rows
from findesk.services.recon import DIVERGENCE_STATUSES, OPEN_STATUSES, get_run, list_decisions, list_groups, list_notes
from findesk.storage.db import Database, utcnow

STATUS_ORDER = [
    "reconciled",
    "amount_mismatch",
    "date_mismatch",
    "late_settlement",
    "duplicate",
    "pending",
    "missing",
    "unexpected",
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
FEE_LABELS = {"none": "Sem taxa", "column": "Taxa informada em coluna (por registro)", "percent": "Taxa percentual e/ou tarifa fixa"}
ROUNDING_LABELS = {"half_up": "ROUND_HALF_UP (meio para cima, comercial)", "half_even": "ROUND_HALF_EVEN (meio para o par, bancário)"}
CSV_ENCODINGS = {"utf-8-sig": "UTF-8 com BOM", "utf-8": "UTF-8", "cp1252": "Windows-1252"}
LIMITATIONS = [
    "Os resultados dependem do mapeamento de colunas e das regras configuradas pelo usuário.",
    "Ambiguidades (candidatos múltiplos, mais de uma combinação, limite de busca) não são confirmações: exigem revisão humana.",
    "Não há conversão de moedas nem tolerância monetária implícita; combinações 1:N/N:1 exigem soma exata.",
    "Estornos parciais abatem o valor esperado; a taxa da transação original não é recalculada.",
    "Os dados de origem não foram validados contra sistemas externos (banco, adquirente, ERP).",
    "Números de linha consideram o cabeçalho; se a importação ignorou linhas vazias, a linha indicada é aproximada.",
]
XLSX_SHEETS = [
    "Resumo",
    "Resultados",
    "Divergências",
    "Pendências",
    "Estornos",
    "Decisões",
    "Observações",
    "Metodologia",
]
REC_SHEETS = ("Registros (referência)", "Registros (confirmação)")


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


def _period_txt(p: list[str | None] | None) -> str:
    if not p or not p[0]:
        return "sem datas"
    return f"{_br_date(p[0])} a {_br_date(p[1])}"


def _int_br(n: int) -> str:
    return f"{n:,}".replace(",", ".")


def _cents_txt(c: int, dec: str = ",") -> str:
    """Centavos → texto sem separador de milhar, sem passar por float (ex.: ``-1234,56``)."""
    sign = "-" if c < 0 else ""
    reais, cents = divmod(abs(int(c)), 100)
    return f"{sign}{reais}{dec}{cents:02d}"


def _to_cents(value: object) -> int:
    """Número lido de volta de uma célula do Excel → centavos (meio para cima)."""
    if value is None or value == "":
        return 0
    return int(Decimal(repr(value) if isinstance(value, float) else str(value)).scaleb(2).quantize(Decimal(1), rounding=ROUND_HALF_UP))


def _parse_cents_txt(text: str, dec: str) -> int:
    t = text.strip()
    if not t:
        return 0
    neg = t.startswith("-")
    whole, _, frac = t.lstrip("-").partition(dec)
    value = int(whole) * 100 + int((frac + "00")[:2])
    return -value if neg else value


def _sections(groups: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    div = {s.value for s in DIVERGENCE_STATUSES}
    opn = {s.value for s in OPEN_STATUSES}
    return {
        "Resultados": groups,
        "Divergências": [g for g in groups if g["status"] in div],
        "Pendências": [g for g in groups if g["status"] in opn],
        "Estornos": [g for g in groups if g["status"] == "reversed" or (g.get("reversal_cents") or 0) != 0],
    }


def _sums(rows: Iterable[dict[str, Any]]) -> tuple[int, int, int]:
    e = a = d = 0
    for g in rows:
        e += g["expected_cents"]
        a += g["actual_cents"]
        d += g["difference_cents"]
    return e, a, d


def _methodology(run: dict[str, Any]) -> list[tuple[str, str]]:
    cfg = run["config"]
    fee = cfg["fee"]
    fee_txt = FEE_LABELS[fee["mode"]]
    if fee["mode"] == "percent":
        bps = int(fee["percent_bps"])
        fee_txt += f" ({bps // 100},{bps % 100:02d}% sobre bruto − desconto + {format_brl(fee['fixed_cents'])} por registro)"
    tol = int(cfg["amount_tolerance_cents"])
    split = cfg.get("split") or {}
    late = int(cfg.get("late_settlement_days") or 0)
    missing = int(cfg.get("missing_after_days") or 0)
    split_txt = "Desativados"
    if split.get("one_to_many") or split.get("many_to_one"):
        kinds = [
            k
            for k, on in (
                ("1:N (vários repasses de um pagamento)", split.get("one_to_many")),
                ("N:1 (vários pagamentos num repasse)", split.get("many_to_one")),
            )
            if on
        ]
        split_txt = (
            f"{' e '.join(kinds)}; soma exata; até {split.get('max_group_size')} registros; janela de ±{split.get('window_days')} dia(s);"
            f" orçamento de {_int_br(int(split.get('max_combinations', 0)))} combinações por busca. Mais de uma solução ⇒ revisão."
        )
    return [
        ("Estratégia", STRATEGY_LABELS.get(cfg["strategy"], cfg["strategy"])),
        ("Fonte de referência", str(run["left_name"])),
        ("Fonte de confirmação", str(run["right_name"])),
        ("Regra de taxa", fee_txt),
        ("Valor esperado", "Líquido informado; senão bruto − desconto − taxa (conforme a regra) − estornos com a mesma chave."),
        ("Diferença", "Recebido − esperado, por grupo. Somas de diferenças positivas e negativas são apresentadas separadamente."),
        ("Representação", "Centavos inteiros em todo o cálculo; nenhum valor monetário passa por ponto flutuante no motor."),
        ("Arredondamento", ROUNDING_LABELS.get(fee.get("rounding", "half_up"), str(fee.get("rounding"))) + " — só na taxa percentual."),
        ("Tolerância de valor", "Nenhuma (exato)" if tol == 0 else f"{format_brl(tol)} — configurada explicitamente"),
        ("Tolerância de data", f"{cfg['date_tolerance_days']} dia(s)"),
        ("Liquidação atrasada", f"Até {late} dia(s) após a data de referência" if late else "Desativada"),
        (
            "Registro ausente",
            f"Sem repasse {missing} dia(s) após a data, dentro do período coberto" if missing else "Desativado (fica pendente)",
        ),
        ("Repasses parciais/agrupados", split_txt),
        (
            "Valores negativos",
            "Tratados como estorno da mesma chave" if cfg.get("negative_is_reversal") else "Mantidos com o sinal original",
        ),
        ("Valores de estorno", ", ".join(cfg["reversal_values"]) or "—"),
        (
            "Chaves",
            "Diferenciam maiúsculas/minúsculas"
            if cfg.get("case_sensitive_keys")
            else "Sem diferença de maiúsculas/minúsculas; espaços colapsados",
        ),
        ("Duplicidade", "Exige a mesma chave; valores iguais com chaves diferentes nunca são duplicidade."),
        ("Versão do motor", f"{run['engine_version']} (algoritmo rev. {ENGINE_REVISION})"),
    ]


def _status_rows(s: dict[str, Any]) -> list[tuple[str, dict[str, Any]]]:
    return [(st, s["by_status"][st]) for st in STATUS_ORDER if st in s["by_status"]] + [
        (st, v) for st, v in s["by_status"].items() if st not in STATUS_ORDER
    ]


def _diff_parts(d: dict[str, Any]) -> tuple[int, int, int]:
    """(positivas, negativas, líquida) — com recálculo para resumos antigos sem esses campos."""
    net = d.get("net_difference_cents", d["actual_cents"] - d["expected_cents"])
    return d.get("positive_difference_cents", max(net, 0)), d.get("negative_difference_cents", min(net, 0)), net


# ------------------------------------------------------------------------ XLSX


def _record_map(db: Database, run_id: int) -> tuple[dict[int, tuple[int, str]], dict[int, tuple[int, str]]]:
    left: dict[int, tuple[int, str]] = {}
    right: dict[int, tuple[int, str]] = {}
    for r in db.query("SELECT group_no, status, left_rows_json, right_rows_json FROM recon_groups WHERE run_id = ?", (run_id,)):
        for i in json.loads(r["left_rows_json"]):
            left[i] = (r["group_no"], r["status"])
        for i in json.loads(r["right_rows_json"]):
            right[i] = (r["group_no"], r["status"])
    return left, right


def write_xlsx(
    run: dict[str, Any],
    groups: list[dict[str, Any]],
    decisions: list[dict[str, Any]],
    path: Path,
    *,
    notes: list[dict[str, Any]] | None = None,
    records: dict[str, tuple[list[str], list[list[Any]], dict[int, tuple[int, str]], int]] | None = None,
) -> None:
    import xlsxwriter

    notes = notes or []
    wb = xlsxwriter.Workbook(
        str(path), {"strings_to_formulas": False, "strings_to_urls": False, "strings_to_numbers": False, "constant_memory": True}
    )
    wb.set_properties({"title": f"Conciliação — {run['name']}", "author": "FinDesk", "comments": "Gerado localmente pelo FinDesk"})
    border = {"border": 1, "border_color": "#E5E7EB"}
    h = wb.add_format({"bold": True, "font_color": "#FFFFFF", "bg_color": "#087F65", "valign": "vcenter", "text_wrap": True, **border})
    title = wb.add_format({"bold": True, "font_size": 16, "font_color": "#131722"})
    subtitle = wb.add_format({"bold": True, "font_size": 12, "font_color": "#087F65"})
    muted = wb.add_format({"font_color": "#5B6472"})
    money_fmt = '"R$" #,##0.00;[Red]-"R$" #,##0.00'
    money = wb.add_format({"num_format": money_fmt, **border})
    money_b = wb.add_format({"num_format": money_fmt, "bold": True, "bg_color": "#F1F5F4", **border})
    cell = wb.add_format(border)
    wrap = wb.add_format({"text_wrap": True, "valign": "top", **border})
    bold_cell = wb.add_format({"bold": True, "bg_color": "#F1F5F4", **border})
    integer = wb.add_format({"num_format": "#,##0", **border})
    integer_b = wb.add_format({"num_format": "#,##0", "bold": True, "bg_color": "#F1F5F4", **border})
    datef = wb.add_format({"num_format": "dd/mm/yyyy", **border})
    warn_fill = wb.add_format({"bg_color": "#FEF3C7", "font_color": "#92400E"})
    err_fill = wb.add_format({"bg_color": "#FEE2E2", "font_color": "#991B1B"})
    ok_fill = wb.add_format({"bg_color": "#DCFCE7", "font_color": "#166534"})
    info_fill = wb.add_format({"bg_color": "#DBEAFE", "font_color": "#1E40AF"})

    def text(ws: Any, r: int, c: int, value: object, fmt: Any = cell) -> None:
        ws.write_string(r, c, neutralize_formula("" if value is None else str(value)), fmt)

    def cents(ws: Any, r: int, c: int, value: int | None, fmt: Any = money) -> None:
        if value is None:
            ws.write_string(r, c, "—", cell)
        else:
            ws.write_number(r, c, value / 100, fmt)

    def iso_date(ws: Any, r: int, c: int, iso: str | None) -> None:
        if iso:
            d = date.fromisoformat(iso[:10])
            ws.write_datetime(r, c, datetime(d.year, d.month, d.day), datef)
        else:
            ws.write_blank(r, c, None, cell)

    s = run["summary"]
    generated = datetime.now().strftime("%d/%m/%Y %H:%M")
    period = s.get("period") or {}

    # ---------------------------------------------------------------- Resumo
    ws = wb.add_worksheet("Resumo")
    ws.set_column(0, 0, 38)
    ws.set_column(1, 9, 17)
    r = 0
    ws.write_string(r, 0, "Relatório de conciliação", title)
    r += 1
    text(ws, r, 0, run["name"], muted)
    r += 1
    ws.write_string(r, 0, f"Gerado em {generated} · FinDesk {__version__} · execução nº {run['id']} ({run['created_at']} UTC)", muted)
    r += 1
    text(
        ws,
        r,
        0,
        f"Período das transações — referência: {_period_txt(period.get('left'))}; confirmação: {_period_txt(period.get('right'))}",
        muted,
    )
    r += 2
    ws.write_string(r, 0, "Resumo executivo", subtitle)
    r += 1
    divergent, opened = s["divergent_groups"], s["open_groups"]
    lines = [
        f"{_int_br(s['left_records'])} registros de referência e {_int_br(s['right_records'])} de confirmação em {_int_br(s['groups'])} grupos.",
        f"{_int_br(s['reconciled_groups'])} grupos conciliados ({format_brl(s['reconciled_cents'])}).",
        f"{_int_br(divergent)} grupos com divergência; {_int_br(opened)} pendentes ou em revisão.",
    ]
    tol = s.get("tolerance") or {}
    if tol.get("amount_tolerance_cents"):
        lines.append(
            f"Tolerância monetária configurada: {format_brl(tol['amount_tolerance_cents'])} — aplicada em {_int_br(tol.get('applied_groups', 0))}"
            f" grupo(s), somando {format_brl(tol.get('applied_abs_cents', 0))} de diferenças aceitas."
        )
    else:
        lines.append("Nenhuma tolerância monetária: conciliação exata, centavo a centavo.")
    for line in lines:
        text(ws, r, 0, line, wb.add_format({}))
        r += 1
    r += 1
    ws.write_string(r, 0, "Indicadores", subtitle)
    r += 1
    head = ["Indicador", "Valor"]
    ws.write_row(r, 0, head, h)
    r += 1
    pos, neg, net = s.get("positive_difference_cents"), s.get("negative_difference_cents"), s.get("net_difference_cents")
    indicators: list[tuple[str, int | None, bool]] = [
        ("Total esperado", s["expected_cents"], True),
        ("Total recebido", s["actual_cents"], True),
        ("Diferenças positivas (recebido a mais)", pos, True),
        ("Diferenças negativas (recebido a menos ou não recebido)", neg, True),
        ("Diferença líquida (recebido − esperado)", net if net is not None else s["actual_cents"] - s["expected_cents"], True),
        ("Diferença absoluta das divergências", s["divergence_abs_cents"], True),
    ]
    if s.get("breakdown_available"):
        indicators += [
            ("Valor bruto (referência)", s.get("gross_cents"), True),
            ("(−) Descontos", s.get("discount_cents"), True),
            ("(−) Taxas", s.get("fee_cents"), True),
            ("(−) Estornos", s.get("reversal_cents"), True),
        ]
    indicators += [
        ("Grupos", s["groups"], False),
        ("Grupos conciliados", s["reconciled_groups"], False),
        ("Grupos com divergência", divergent, False),
        ("Grupos pendentes ou em revisão", opened, False),
        ("Decisões manuais registradas", len(decisions), False),
    ]
    for label, value, is_money in indicators:
        text(ws, r, 0, label)
        if is_money:
            cents(ws, r, 1, value)
        else:
            ws.write_number(r, 1, value or 0, integer)
        r += 1
    r += 1
    ws.write_string(r, 0, "Por situação", subtitle)
    r += 1
    ws.write_row(
        r,
        0,
        [
            "Situação",
            "Grupos",
            "Reg. ref.",
            "Reg. conf.",
            "Esperado",
            "Recebido",
            "Dif. positivas",
            "Dif. negativas",
            "Dif. líquida",
            "Dif. absoluta",
        ],
        h,
    )
    r += 1
    first_status_row = r
    for st, d in _status_rows(s):
        p_, n_, l_ = _diff_parts(d)
        text(ws, r, 0, STATUS_LABELS.get(st, st))
        ws.write_number(r, 1, d["groups"], integer)
        ws.write_number(r, 2, d["left_records"], integer)
        ws.write_number(r, 3, d["right_records"], integer)
        for c, v in enumerate([d["expected_cents"], d["actual_cents"], p_, n_, l_, d["abs_difference_cents"]], 4):
            cents(ws, r, c, v)
        r += 1
    ws.conditional_format(
        first_status_row,
        0,
        max(r - 1, first_status_row),
        0,
        {"type": "text", "criteria": "begins with", "value": "Conciliado", "format": ok_fill},
    )
    ws.write_string(r, 0, "Total", bold_cell)
    ws.write_number(r, 1, s["groups"], integer_b)
    ws.write_number(r, 2, s["left_records"], integer_b)
    ws.write_number(r, 3, s["right_records"], integer_b)
    total_net = s["actual_cents"] - s["expected_cents"]
    for c, v in enumerate(
        [
            s["expected_cents"],
            s["actual_cents"],
            pos if pos is not None else max(total_net, 0),
            neg if neg is not None else min(total_net, 0),
            total_net,
            s.get("abs_difference_cents", 0),
        ],
        4,
    ):
        cents(ws, r, c, v, money_b)
    r += 2
    ws.write_string(
        r, 0, "As diferenças positivas e negativas são somadas separadamente: uma diferença positiva nunca compensa uma negativa.", muted
    )

    # -------------------------------------------------------- tabelas de grupos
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
        "Situação calculada",
        "Regra aplicada",
        "Bruto",
        "Desconto",
        "Taxa",
        "Estorno",
    ]
    widths = [7, 22, 48, 20, 11, 11, 28, 30, 15, 15, 15, 9, 9, 10, 22, 26, 15, 13, 13, 13]

    def table_sheet(name: str, rows: list[dict[str, Any]]) -> None:
        ws = wb.add_worksheet(name)
        ws.set_row(0, 30)
        ws.write_row(0, 0, headers, h)
        ws.freeze_panes(1, 0)
        for i, w in enumerate(widths):
            ws.set_column(i, i, w)
        for i, g in enumerate(rows, 1):
            ws.write_number(i, 0, g["group_no"], integer)
            text(ws, i, 1, g["status_label"])
            text(ws, i, 2, g["reason_label"])
            text(ws, i, 3, g["key"])  # texto: preserva zeros à esquerda
            iso_date(ws, i, 4, g["left_date"])
            iso_date(ws, i, 5, g["right_date"])
            text(ws, i, 6, g["counterparty"])
            text(ws, i, 7, g["description"])
            cents(ws, i, 8, g["expected_cents"])
            cents(ws, i, 9, g["actual_cents"])
            cents(ws, i, 10, g["difference_cents"])
            ws.write_number(i, 11, g["left_count"], integer)
            ws.write_number(i, 12, g["right_count"], integer)
            text(ws, i, 13, {"alta": "alta", "media": "média", "baixa": "baixa"}.get(g["confidence"] or "", ""))
            text(ws, i, 14, STATUS_LABELS.get(g["computed_status"], g["computed_status"]))
            text(ws, i, 15, g.get("rule_label") or "")
            for c, k in enumerate(("gross_cents", "discount_cents", "fee_cents", "reversal_cents"), 16):
                cents(ws, i, c, g.get(k))
        last = max(len(rows), 1)
        ws.autofilter(0, 0, last, len(headers) - 1)
        if rows:
            for value, fmt in (
                ("Conciliado", ok_fill),
                ("Divergência", err_fill),
                ("Registro duplicado", err_fill),
                ("Registro inesperado", err_fill),
                ("Registro ausente", err_fill),
                ("Liquidação atrasada", warn_fill),
                ("Pendente", warn_fill),
                ("Conciliação parcial", warn_fill),
                ("Em revisão", info_fill),
            ):
                ws.conditional_format(1, 1, last, 1, {"type": "text", "criteria": "begins with", "value": value, "format": fmt})
            ws.conditional_format(1, 10, last, 10, {"type": "cell", "criteria": "<", "value": 0, "format": err_fill})
            ws.conditional_format(1, 10, last, 10, {"type": "cell", "criteria": ">", "value": 0, "format": warn_fill})

    for name, rows in _sections(groups).items():
        table_sheet(name, rows)

    # -------------------------------------------------------- decisões e notas
    ws = wb.add_worksheet("Decisões")
    ws.write_row(0, 0, ["Nº", "De", "Para", "Justificativa", "Data (UTC)"], h)
    ws.freeze_panes(1, 0)
    ws.set_column(0, 0, 7)
    ws.set_column(1, 2, 22)
    ws.set_column(3, 3, 70)
    ws.set_column(4, 4, 24)
    for i, d in enumerate(decisions, 1):
        ws.write_number(i, 0, d["group_no"], integer)
        text(ws, i, 1, STATUS_LABELS.get(d["previous_status"], d["previous_status"]))
        text(ws, i, 2, STATUS_LABELS.get(d["new_status"], d["new_status"]))
        text(ws, i, 3, d["justification"], wrap)
        text(ws, i, 4, d["decided_at"])
    ws.autofilter(0, 0, max(len(decisions), 1), 4)

    ws = wb.add_worksheet("Observações")
    ws.write_row(0, 0, ["Nº", "Observação", "Data (UTC)"], h)
    ws.freeze_panes(1, 0)
    ws.set_column(0, 0, 7)
    ws.set_column(1, 1, 90)
    ws.set_column(2, 2, 24)
    for i, n in enumerate(notes, 1):
        ws.write_number(i, 0, n["group_no"], integer)
        text(ws, i, 1, n["note"], wrap)
        text(ws, i, 2, n["created_at"])
    ws.autofilter(0, 0, max(len(notes), 1), 2)

    # -------------------------------------------------------- registros de origem
    if records:
        for sheet_name, (columns, src_rows, mapping, header_row) in records.items():
            ws = wb.add_worksheet(sheet_name)
            head = ["Nº grupo", "Situação", "Linha", *columns]
            ws.set_row(0, 30)
            ws.write_row(0, 0, [neutralize_formula(c) for c in head], h)
            ws.freeze_panes(1, 3)
            ws.set_column(0, 0, 9)
            ws.set_column(1, 1, 22)
            ws.set_column(2, 2, 8)
            ws.set_column(3, 3 + max(len(columns) - 1, 0), 18)
            for i, row in enumerate(src_rows):
                no, st = mapping.get(i, (0, ""))
                ws.write_number(i + 1, 0, no, integer)
                text(ws, i + 1, 1, STATUS_LABELS.get(st, st))
                ws.write_number(i + 1, 2, i + header_row + 1, integer)
                for c, cell_value in enumerate(row):
                    text(ws, i + 1, 3 + c, cell_to_display(cell_value))
            ws.autofilter(0, 0, max(len(src_rows), 1), len(head) - 1)

    # -------------------------------------------------------------- metodologia
    ws = wb.add_worksheet("Metodologia")
    ws.set_column(0, 0, 30)
    ws.set_column(1, 1, 110)
    ws.write_row(0, 0, ["Parâmetro", "Valor"], h)
    meth = _methodology(run)
    for i, (k, v) in enumerate(meth, 1):
        text(ws, i, 0, k, bold_cell)
        text(ws, i, 1, v, wrap)
    base = len(meth) + 2
    ws.write_string(base, 0, "Limitações", subtitle)
    for i, lim in enumerate(LIMITATIONS, 1):
        text(ws, base + i, 1, lim, muted)
    wb.close()


def _check_xlsx(path: Path, expect: dict[str, Any]) -> dict[str, Any]:
    from openpyxl import load_workbook

    fail = ValidationError("O XLSX gerado não confere com os dados da conciliação.", code="export_validation_failed")
    wb = load_workbook(path, read_only=True)
    try:
        for sheet in expect["sheets"]:
            if sheet not in wb.sheetnames:
                raise fail
        for sheet, (n, sums) in expect["tables"].items():
            rows = wb[sheet].iter_rows(min_row=2, values_only=True)
            count, e, a, d = 0, 0, 0, 0
            for row in rows:
                if row[0] is None:
                    continue
                count += 1
                e += _to_cents(row[8])
                a += _to_cents(row[9])
                d += _to_cents(row[10])
            if count != n or (e, a, d) != sums:
                raise fail
        for sheet, n in expect["records"].items():
            if sum(1 for row in wb[sheet].iter_rows(min_row=2, max_col=1, values_only=True) if row[0] is not None) != n:
                raise fail
    finally:
        wb.close()
    return {"tables": {k: v[0] for k, v in expect["tables"].items()}, "records": expect["records"], "sums_checked": True}


# ------------------------------------------------------------------------- PDF


def write_pdf(
    run: dict[str, Any],
    groups: list[dict[str, Any]],
    path: Path,
    *,
    decisions: list[dict[str, Any]] | None = None,
    notes: list[dict[str, Any]] | None = None,
    max_detail_rows: int = 2000,
) -> None:
    from reportlab.graphics.charts.barcharts import HorizontalBarChart
    from reportlab.graphics.shapes import Drawing, String
    from reportlab.lib import colors
    from reportlab.lib.enums import TA_RIGHT
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.pdfgen import canvas as rl_canvas
    from reportlab.platypus import KeepTogether, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    decisions = decisions or []
    notes = notes or []
    styles = getSampleStyleSheet()
    base = ParagraphStyle(
        "b", parent=styles["Normal"], fontName="Helvetica", fontSize=8.5, leading=11, textColor=colors.HexColor("#131722")
    )
    small = ParagraphStyle("s", parent=base, fontSize=7.5, leading=9.5)
    muted = ParagraphStyle("m", parent=base, textColor=colors.HexColor("#5B6472"))
    h1 = ParagraphStyle("h1", parent=base, fontName="Helvetica-Bold", fontSize=18, leading=22, spaceAfter=4)
    h2 = ParagraphStyle(
        "h2",
        parent=base,
        fontName="Helvetica-Bold",
        fontSize=12,
        leading=15,
        spaceBefore=10,
        spaceAfter=6,
        textColor=colors.HexColor("#087F65"),
    )
    right = ParagraphStyle("r", parent=small, alignment=TA_RIGHT)
    kpi_label = ParagraphStyle("kl", parent=small, textColor=colors.HexColor("#5B6472"))
    kpi_value = ParagraphStyle("kv", parent=base, fontName="Helvetica-Bold", fontSize=13, leading=16)
    primary = colors.HexColor("#087F65")
    border = colors.HexColor("#E5E7EB")
    soft = colors.HexColor("#F1F5F4")

    def esc(t: object) -> str:
        return ("" if t is None else str(t)).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")

    generated = datetime.now().strftime("%d/%m/%Y %H:%M")
    header_txt = f"Conciliação nº {run['id']} — {str(run['name'])[:80]}"

    def numbered_canvas(*args: Any, **kwargs: Any) -> Any:
        class _Canvas(rl_canvas.Canvas):  # type: ignore[misc]
            """Rodapé "Página X de Y" (duas passagens) e cabeçalho nas páginas seguintes."""

            def __init__(self, *a: Any, **k: Any) -> None:
                super().__init__(*a, **k)
                self._pages: list[dict[str, Any]] = []

            def showPage(self) -> None:
                self._pages.append(dict(self.__dict__))
                self._startPage()

            def save(self) -> None:
                total = len(self._pages)
                for state in self._pages:
                    self.__dict__.update(state)
                    self._decorate(total)
                    super().showPage()
                super().save()

            def _decorate(self, total: int) -> None:
                w, hgt = self._pagesize
                self.saveState()
                self.setFont("Helvetica", 7.5)
                self.setFillColor(colors.HexColor("#5B6472"))
                self.setStrokeColor(border)
                self.line(14 * mm, 12 * mm, w - 14 * mm, 12 * mm)
                self.drawString(14 * mm, 8 * mm, f"FinDesk {__version__} · Relatório de conciliação · gerado em {generated} · dados locais")
                self.drawRightString(w - 14 * mm, 8 * mm, f"Página {self._pageNumber} de {total}")
                if self._pageNumber > 1:
                    self.drawString(14 * mm, hgt - 9 * mm, header_txt)
                    self.line(14 * mm, hgt - 10.5 * mm, w - 14 * mm, hgt - 10.5 * mm)
                self.restoreState()

        return _Canvas(*args, **kwargs)

    doc = SimpleDocTemplate(
        str(path),
        pagesize=landscape(A4),
        leftMargin=14 * mm,
        rightMargin=14 * mm,
        topMargin=15 * mm,
        bottomMargin=17 * mm,
        title=f"Conciliação — {run['name']}",
        author="FinDesk",
        subject="Relatório de conciliação",
    )
    s = run["summary"]
    period = s.get("period") or {}

    def table(data: list[list[Any]], widths: list[float], *, header: bool = True, total_row: bool = False, align_from: int = 1) -> Table:
        t = Table(data, colWidths=widths, repeatRows=1 if header else 0)
        style = [
            ("FONT", (0, 0), (-1, -1), "Helvetica", 8),
            ("LINEBELOW", (0, 0), (-1, -1), 0.4, border),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("TOPPADDING", (0, 0), (-1, -1), 3),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
            ("ALIGN", (align_from, 0), (-1, -1), "RIGHT"),
        ]
        if header:
            style += [
                ("FONT", (0, 0), (-1, 0), "Helvetica-Bold", 8),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("BACKGROUND", (0, 0), (-1, 0), primary),
            ]
        if total_row:
            style += [("FONT", (0, -1), (-1, -1), "Helvetica-Bold", 8), ("BACKGROUND", (0, -1), (-1, -1), soft)]
        t.setStyle(TableStyle(style))
        return t

    story: list[Any] = [
        Paragraph("Relatório de conciliação", h1),
        Paragraph(esc(run["name"]), muted),
        Paragraph(
            f"Período das transações — referência: {_period_txt(period.get('left'))}; confirmação: {_period_txt(period.get('right'))}."
            f" Relatório gerado em {generated}. Execução nº {run['id']} criada em {esc(run['created_at'])} (UTC).",
            muted,
        ),
        Spacer(1, 4 * mm),
    ]

    # KPIs
    kpis = [
        ("Conciliado", format_brl(s["reconciled_cents"]), f"{_int_br(s['reconciled_groups'])} de {_int_br(s['groups'])} grupos"),
        ("Divergências", _int_br(s["divergent_groups"]), f"dif. absoluta {format_brl(s['divergence_abs_cents'])}"),
        ("Pendentes e em revisão", _int_br(s["open_groups"]), "exigem acompanhamento"),
        (
            "Registros analisados",
            _int_br(s["left_records"] + s["right_records"]),
            f"{_int_br(s['left_records'])} ref. · {_int_br(s['right_records'])} conf.",
        ),
    ]
    cells = [[Paragraph(esc(k), kpi_label), Paragraph(esc(v), kpi_value), Paragraph(esc(sub), kpi_label)] for k, v, sub in kpis]
    kt = Table([[c for c in cells]], colWidths=[66 * mm] * 4)
    kt.setStyle(
        TableStyle(
            [
                ("BOX", (0, 0), (0, 0), 0.6, border),
                ("BOX", (1, 0), (1, 0), 0.6, border),
                ("BOX", (2, 0), (2, 0), 0.6, border),
                ("BOX", (3, 0), (3, 0), 0.6, border),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ]
        )
    )
    story.append(kt)

    story.append(Paragraph("Resumo executivo", h2))
    tol = s.get("tolerance") or {}
    tol_txt = (
        f"Tolerância monetária configurada de <b>{format_brl(tol['amount_tolerance_cents'])}</b>, aplicada em {_int_br(tol.get('applied_groups', 0))} grupo(s)"
        f" (soma de {format_brl(tol.get('applied_abs_cents', 0))} em diferenças aceitas)."
        if tol.get("amount_tolerance_cents")
        else "Nenhuma tolerância monetária: a conciliação é exata, centavo a centavo."
    )
    total_net = s["actual_cents"] - s["expected_cents"]
    pos = s.get("positive_difference_cents", max(total_net, 0))
    neg = s.get("negative_difference_cents", min(total_net, 0))
    story.append(
        Paragraph(
            f"Foram analisados <b>{_int_br(s['left_records'])}</b> registros da fonte de referência ({esc(run['left_name'])}) e"
            f" <b>{_int_br(s['right_records'])}</b> da fonte de confirmação ({esc(run['right_name'])}), organizados em <b>{_int_br(s['groups'])}</b> grupos."
            f" <b>{_int_br(s['reconciled_groups'])}</b> grupos foram conciliados ({format_brl(s['reconciled_cents'])});"
            f" <b>{_int_br(s['divergent_groups'])}</b> apresentam divergência e <b>{_int_br(s['open_groups'])}</b> estão pendentes ou em revisão."
            f" Total esperado {format_brl(s['expected_cents'])}; total recebido {format_brl(s['actual_cents'])}."
            f" Diferenças positivas {format_brl(pos)}, negativas {format_brl(neg)}, líquida {format_brl(total_net)}"
            f" (somadas separadamente: uma positiva não compensa uma negativa). {tol_txt}",
            base,
        )
    )

    # Indicadores por situação + gráfico
    story.append(Paragraph("Indicadores por situação", h2))
    ind = [["Situação", "Grupos", "Reg. ref.", "Reg. conf.", "Esperado", "Recebido", "Dif. positivas", "Dif. negativas", "Dif. líquida"]]
    srows = _status_rows(s)
    for st, d in srows:
        p_, n_, l_ = _diff_parts(d)
        ind.append(
            [
                STATUS_LABELS.get(st, st),
                _int_br(d["groups"]),
                _int_br(d["left_records"]),
                _int_br(d["right_records"]),
                format_brl(d["expected_cents"]),
                format_brl(d["actual_cents"]),
                format_brl(p_),
                format_brl(n_),
                format_brl(l_),
            ]
        )
    ind.append(
        [
            "Total",
            _int_br(s["groups"]),
            _int_br(s["left_records"]),
            _int_br(s["right_records"]),
            format_brl(s["expected_cents"]),
            format_brl(s["actual_cents"]),
            format_brl(pos),
            format_brl(neg),
            format_brl(total_net),
        ]
    )
    story.append(table(ind, [46 * mm, 18 * mm, 18 * mm, 18 * mm, 32 * mm, 32 * mm, 30 * mm, 30 * mm, 30 * mm], total_row=True))

    if srows:
        n = len(srows)
        chart_h = 14 * n + 30
        dr = Drawing(255 * mm, chart_h)
        bc = HorizontalBarChart()
        bc.x, bc.y = 52 * mm, 12
        bc.width, bc.height = 180 * mm, chart_h - 26
        labels = [STATUS_LABELS.get(st, st) for st, _ in srows][::-1]
        bc.data = [[d["groups"] for _, d in srows][::-1]]
        bc.categoryAxis.categoryNames = labels
        bc.categoryAxis.labels.fontName = "Helvetica"
        bc.categoryAxis.labels.fontSize = 7.5
        bc.categoryAxis.labels.boxAnchor = "e"
        bc.valueAxis.valueMin = 0
        bc.valueAxis.labels.fontName = "Helvetica"
        bc.valueAxis.labels.fontSize = 7
        bc.bars[0].fillColor = primary
        bc.bars[0].strokeColor = None
        bc.barLabelFormat = "%d"
        bc.barLabels.fontName = "Helvetica"
        bc.barLabels.fontSize = 7
        bc.barLabels.boxAnchor = "w"
        bc.barLabels.dx = 3
        dr.add(bc)
        dr.add(String(0, chart_h - 10, "Grupos por situação", fontName="Helvetica-Bold", fontSize=9, fillColor=colors.HexColor("#131722")))
        story += [Spacer(1, 4 * mm), dr]

    if s.get("breakdown_available"):
        comp = [
            ["Bruto (referência)", "(−) Descontos", "(−) Taxas", "(−) Estornos", "(=) Esperado", "Recebido", "Diferença líquida"],
            [
                format_brl(s.get("gross_cents", 0)),
                format_brl(s.get("discount_cents", 0)),
                format_brl(s.get("fee_cents", 0)),
                format_brl(s.get("reversal_cents", 0)),
                format_brl(s["expected_cents"]),
                format_brl(s["actual_cents"]),
                format_brl(total_net),
            ],
        ]
        story.append(KeepTogether([Paragraph("Composição dos valores", h2), table(comp, [36 * mm] * 7, align_from=0)]))

    story.append(Paragraph("Metodologia", h2))
    meth = [[Paragraph(f"<b>{esc(k)}</b>", small), Paragraph(esc(v), small)] for k, v in _methodology(run)]
    mt = Table(meth, colWidths=[50 * mm, 214 * mm])
    mt.setStyle(TableStyle([("LINEBELOW", (0, 0), (-1, -1), 0.4, border), ("VALIGN", (0, 0), (-1, -1), "TOP")]))
    story.append(mt)

    detail = [g for g in groups if g["status"] != "reconciled"]
    total_detail = len(detail)
    story.append(Paragraph(f"Divergências, pendências e revisões ({_int_br(total_detail)})", h2))
    truncated = total_detail > max_detail_rows
    if truncated:
        story.append(
            Paragraph(
                f"Exibindo os primeiros {_int_br(max_detail_rows)} de {_int_br(total_detail)} registros. A lista completa está na exportação XLSX.",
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
        dt = Table(rows, colWidths=[12 * mm, 30 * mm, 30 * mm, 19 * mm, 40 * mm, 25 * mm, 25 * mm, 25 * mm, 63 * mm], repeatRows=1)
        dt.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), soft),
                    ("LINEBELOW", (0, 0), (-1, -1), 0.4, border),
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ("TOPPADDING", (0, 0), (-1, -1), 3),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
                ]
            )
        )
        story.append(dt)

    story.append(Paragraph(f"Decisões manuais ({_int_br(len(decisions))})", h2))
    if not decisions:
        story.append(Paragraph("Nenhuma decisão manual registrada.", base))
    else:
        drows = [[Paragraph(f"<b>{h}</b>", small) for h in ["Nº", "De", "Para", "Justificativa", "Data (UTC)"]]]
        for d in decisions[:500]:
            drows.append(
                [
                    Paragraph(str(d["group_no"]), small),
                    Paragraph(esc(STATUS_LABELS.get(d["previous_status"], d["previous_status"])), small),
                    Paragraph(esc(STATUS_LABELS.get(d["new_status"], d["new_status"])), small),
                    Paragraph(esc(d["justification"]), small),
                    Paragraph(esc(d["decided_at"]), small),
                ]
            )
        dtab = Table(drows, colWidths=[12 * mm, 32 * mm, 32 * mm, 148 * mm, 40 * mm], repeatRows=1)
        dtab.setStyle(
            TableStyle(
                [("BACKGROUND", (0, 0), (-1, 0), soft), ("LINEBELOW", (0, 0), (-1, -1), 0.4, border), ("VALIGN", (0, 0), (-1, -1), "TOP")]
            )
        )
        story.append(dtab)
        if len(decisions) > 500:
            story.append(Paragraph("Lista de decisões truncada em 500; a lista completa está no XLSX.", muted))

    if notes:
        story.append(Paragraph(f"Observações ({_int_br(len(notes))})", h2))
        nrows = [[Paragraph(f"<b>{h}</b>", small) for h in ["Nº", "Observação", "Data (UTC)"]]]
        for nt in notes[:500]:
            nrows.append(
                [Paragraph(str(nt["group_no"]), small), Paragraph(esc(nt["note"]), small), Paragraph(esc(nt["created_at"]), small)]
            )
        ntab = Table(nrows, colWidths=[12 * mm, 212 * mm, 40 * mm], repeatRows=1)
        ntab.setStyle(
            TableStyle(
                [("BACKGROUND", (0, 0), (-1, 0), soft), ("LINEBELOW", (0, 0), (-1, -1), 0.4, border), ("VALIGN", (0, 0), (-1, -1), "TOP")]
            )
        )
        story.append(ntab)

    story.append(Paragraph("Limitações", h2))
    lims = list(LIMITATIONS)
    if truncated:
        lims.insert(
            0,
            f"Este PDF lista {_int_br(max_detail_rows)} de {_int_br(total_detail)} grupos não conciliados; use o XLSX para a lista completa.",
        )
    for lim in lims:
        story.append(Paragraph(f"• {esc(lim)}", small))
    doc.build(story, canvasmaker=numbered_canvas)


def _check_pdf(path: Path, expect: dict[str, Any]) -> dict[str, Any]:
    from pypdf import PdfReader

    fail = ValidationError("O PDF gerado não confere com os dados da conciliação.", code="export_validation_failed")
    reader = PdfReader(str(path))
    pages = len(reader.pages)
    if pages < 1:
        raise fail
    texts = [p.extract_text() or "" for p in reader.pages]
    if "Relatório de conciliação" not in texts[0]:
        raise fail
    for i, t in enumerate(texts, 1):
        if f"Página {i} de {pages}" not in t:
            raise fail
    full = "\n".join(texts)
    for needle in expect["needles"]:
        if needle not in full:
            raise fail
    if "Limitações" not in texts[-1] and "Limitações" not in full:
        raise fail
    return {"pages": pages, "texts_checked": len(expect["needles"]), "render_checked": False}


# ------------------------------------------------------------------------- CSV

CSV_HEADER = [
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
    "situacao_calculada",
    "regra",
    "bruto",
    "desconto",
    "taxa",
    "estorno",
    "qtd_referencia",
    "qtd_confirmacao",
    "confianca",
]


def write_csv(groups: list[dict[str, Any]], path: Path, *, encoding: str = "utf-8-sig", delimiter: str = ";") -> None:
    dec = "." if delimiter == "," else ","

    def opt(c: int | None) -> str:
        return "" if c is None else _cents_txt(c, dec)

    try:
        with path.open("w", encoding=encoding, newline="", errors="strict") as fh:
            w = csv.writer(fh, delimiter=delimiter, quoting=csv.QUOTE_MINIMAL)
            w.writerow(CSV_HEADER)
            for g in groups:
                w.writerow(
                    [
                        g["group_no"],
                        neutralize_formula(g["status_label"]),
                        neutralize_formula(g["reason_label"]),
                        neutralize_formula(g["key"] or ""),
                        _br_date(g["left_date"]),
                        _br_date(g["right_date"]),
                        neutralize_formula(g["counterparty"] or ""),
                        neutralize_formula(g["description"] or ""),
                        _cents_txt(g["expected_cents"], dec),
                        _cents_txt(g["actual_cents"], dec),
                        _cents_txt(g["difference_cents"], dec),
                        neutralize_formula(STATUS_LABELS.get(g["computed_status"], g["computed_status"])),
                        neutralize_formula(g.get("rule_label") or ""),
                        opt(g.get("gross_cents")),
                        opt(g.get("discount_cents")),
                        opt(g.get("fee_cents")),
                        opt(g.get("reversal_cents")),
                        g["left_count"],
                        g["right_count"],
                        g["confidence"] or "",
                    ]
                )
    except UnicodeEncodeError as exc:
        raise ValidationError(
            f"Há caracteres que não existem na codificação {CSV_ENCODINGS.get(encoding, encoding)}. Exporte em UTF-8.",
            code="csv_encoding_unsupported",
        ) from exc


def _check_csv(path: Path, expect: dict[str, Any], *, encoding: str, delimiter: str) -> dict[str, Any]:
    fail = ValidationError("O CSV gerado não confere com os dados da conciliação.", code="export_validation_failed")
    dec = "." if delimiter == "," else ","
    read_enc = "utf-8-sig" if encoding.startswith("utf-8") else encoding
    raw = path.read_bytes()
    if encoding == "utf-8-sig" and not raw.startswith(b"\xef\xbb\xbf"):
        raise fail
    with path.open("r", encoding=read_enc, newline="") as fh:
        reader = csv.reader(fh, delimiter=delimiter)
        header = next(reader, None)
        if header != CSV_HEADER:
            raise fail
        n, e, a, d = 0, 0, 0, 0
        for row in reader:
            if len(row) != len(CSV_HEADER):
                raise fail
            n += 1
            e += _parse_cents_txt(row[8], dec)
            a += _parse_cents_txt(row[9], dec)
            d += _parse_cents_txt(row[10], dec)
    if n != expect["rows"] or (e, a, d) != expect["sums"]:
        raise fail
    return {"rows": n, "sums_checked": True}


# ---------------------------------------------------------------------- entrada


def export_report(
    db: Database,
    run_id: int,
    kind: str,
    output_path: str,
    *,
    overwrite: bool = False,
    csv_encoding: str = "utf-8-sig",
    csv_delimiter: str = ";",
    include_records: bool = True,
    pdf_max_rows: int = 2000,
    progress: Progress | None = None,
) -> dict[str, Any]:
    """Gera o relatório, reabre o arquivo e confere contagens e somas antes de gravar o destino."""
    progress = progress or Progress()
    if kind not in ("xlsx", "pdf", "csv"):
        raise ValidationError("Formato de exportação inválido.", code="invalid_format")
    if csv_encoding not in CSV_ENCODINGS:
        raise ValidationError("Codificação de CSV inválida.", code="invalid_encoding")
    if csv_delimiter not in (";", ",", "\t"):
        raise ValidationError("Separador de CSV inválido.", code="invalid_delimiter")
    target = validate_output_path(output_path, allowed_extensions={f".{kind}"}, overwrite=overwrite)
    run = get_run(db, run_id)
    if run["status"] != "completed":
        raise ValidationError("Só é possível exportar conciliações concluídas.", code="run_not_completed")
    progress.update("Preparando relatório", 0, 0, force=True)
    groups = _all_groups(db, run_id)
    sections = _sections(groups)
    checks: dict[str, Any] = {}
    writer: Callable[[Path], None]
    validator: Callable[[Path], None]

    if kind == "xlsx":
        decisions = list_decisions(db, run_id)
        notes = list_notes(db, run_id)
        records: dict[str, tuple[list[str], list[list[Any]], dict[int, tuple[int, str]], int]] | None = None
        rec_counts: dict[str, int] = {}
        if include_records:
            lmap, rmap = _record_map(db, run_id)
            records = {}
            for sheet, ds_id, mapping in ((REC_SHEETS[0], run["left_dataset_id"], lmap), (REC_SHEETS[1], run["right_dataset_id"], rmap)):
                cols, rows, _sha = load_rows(db, ds_id)
                hdr = db.query_one("SELECT header_row FROM datasets WHERE id = ?", (ds_id,))
                records[sheet] = (cols, rows, mapping, int(hdr["header_row"]) if hdr else 1)
                rec_counts[sheet] = len(rows)
        expect = {
            "sheets": XLSX_SHEETS + (list(REC_SHEETS) if include_records else []),
            "tables": {name: (len(rows), _sums(rows)) for name, rows in sections.items()},
            "records": rec_counts,
        }

        def writer(p: Path) -> None:
            progress.update("Gerando Excel", 0, 0, force=True)
            write_xlsx(run, groups, decisions, p, notes=notes, records=records)

        def validator(p: Path) -> None:
            progress.update("Reabrindo e conferindo o Excel", 0, 0, force=True)
            checks.update(_check_xlsx(p, expect))

    elif kind == "pdf":
        decisions = list_decisions(db, run_id)
        notes = list_notes(db, run_id)
        s = run["summary"]
        needles = [
            "Resumo executivo",
            "Metodologia",
            format_brl(s["expected_cents"]),
            format_brl(s["actual_cents"]),
            format_brl(s["reconciled_cents"]),
            _int_br(s["groups"]),
        ]

        def writer(p: Path) -> None:
            progress.update("Gerando PDF", 0, 0, force=True)
            write_pdf(run, groups, p, decisions=decisions, notes=notes, max_detail_rows=pdf_max_rows)

        def validator(p: Path) -> None:
            progress.update("Reabrindo e conferindo o PDF", 0, 0, force=True)
            checks.update(_check_pdf(p, {"needles": needles}))

    else:
        expect_csv = {"rows": len(groups), "sums": _sums(groups)}

        def writer(p: Path) -> None:
            progress.update("Gerando CSV", 0, 0, force=True)
            write_csv(groups, p, encoding=csv_encoding, delimiter=csv_delimiter)

        def validator(p: Path) -> None:
            checks.update(_check_csv(p, expect_csv, encoding=csv_encoding, delimiter=csv_delimiter))

    digest, size = atomic_write(target, writer, validator)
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
    out: dict[str, Any] = {"file_name": target.name, "kind": kind, "bytes": size, "sha256": digest, "validated": True, "checks": checks}
    if kind == "csv":
        out["encoding"] = csv_encoding
        out["delimiter"] = csv_delimiter
    return out


def export_run(db: Database, run_id: int, kind: str, output_path: str, *, overwrite: bool = False) -> dict[str, Any]:
    """Compatibilidade com ``export.run``: mesmo relatório, opções padrão."""
    return export_report(db, run_id, kind, output_path, overwrite=overwrite)
