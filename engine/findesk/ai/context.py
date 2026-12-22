"""Contexto determinístico para o FinDesk AI.

Todos os números (contagens, somas, médias, duplicidades, diferenças) são
calculados aqui, em centavos inteiros, pelo motor — o modelo só recebe o
resultado já pronto e é instruído a não recalcular. Planilhas grandes nunca
são enviadas inteiras: 100 mil linhas viram um resumo de poucos KB.
"""

from __future__ import annotations

import json
import re
import unicodedata
from collections import Counter
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from findesk.core.dates import format_br_date, parse_date
from findesk.core.errors import ValidationError
from findesk.core.money import MoneyParseError, detect_money_style, format_brl, parse_money
from findesk.reconciliation.models import STATUS_LABELS
from findesk.services import datasets, recon
from findesk.storage.db import Database, decode_row

MONEY_HINTS = (
    "valor",
    "preco",
    "total",
    "taxa",
    "tarifa",
    "montante",
    "amount",
    "repasse",
    "bruto",
    "liquido",
    "saldo",
    "custo",
    "receita",
)
KEY_HINTS = ("id", "codigo", "cod", "referencia", "ref", "transacao", "nsu", "documento", "pedido", "nota", "autorizacao", "txid")
MAX_EXAMPLES = 5


def slug(text: str) -> str:
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "_", text).strip("_")


def _has_hint(name: str, hints: tuple[str, ...]) -> bool:
    parts = set(slug(name).split("_"))
    return any(h in parts for h in hints) or any(slug(name).startswith(h) for h in hints if len(h) > 3)


def _empty(v: object) -> bool:
    return v is None or (isinstance(v, str) and v.strip() == "")


_THOUSANDS_ONLY = re.compile(r"^\s*(?:R\$)?\s*-?\d{1,3}(?:[.,]\d{3})+\s*$")
_CONFIRMS = {"br": re.compile(r",\d{1,2}\s*$"), "us": re.compile(r"\.\d{1,2}\s*$")}


def _style_without_confirmation(values: list[object], style: str) -> bool:
    """Ex.: só "1.234" e "2.500": sem nenhum valor com casas decimais que confirme o padrão, é ambíguo."""
    texts = [v for v in values if isinstance(v, str) and v.strip()]
    if not any(_THOUSANDS_ONLY.match(t) for t in texts):
        return False
    return not any(_CONFIRMS[style].search(t) for t in texts)


def _fmt_number(cents: int) -> str:
    """Número com duas casas no padrão brasileiro, sem símbolo de moeda."""
    return format_brl(cents).replace("R$", "").strip()


def _avg_cents(total: int, n: int) -> int:
    return int((Decimal(total) / Decimal(n)).quantize(Decimal(1), rounding=ROUND_HALF_UP)) if n else 0


def dataset_stats(db: Database, dataset_id: int) -> dict[str, Any]:
    """Estatísticas exatas do conjunto inteiro (não de uma amostra)."""
    ds = datasets.get_dataset(db, dataset_id)
    columns: list[str] = ds["columns"]
    rows = [
        decode_row(r["data_json"])
        for r in db.query("SELECT data_json FROM dataset_rows WHERE dataset_id = ? ORDER BY row_index", (dataset_id,))
    ]
    n = len(rows)
    width = len(columns)
    col_values = [[(r[i] if i < len(r) else None) for r in rows] for i in range(width)]

    out_cols: list[dict[str, Any]] = []
    for i, name in enumerate(columns):
        values = col_values[i]
        non_empty = [v for v in values if not _empty(v)]
        col: dict[str, Any] = {"name": name, "filled": len(non_empty), "empty": n - len(non_empty)}
        style = detect_money_style(values)
        numeric_like = sum(1 for v in non_empty if isinstance(v, Decimal)) or (style in ("br", "us"))
        if style in ("br", "us") and _style_without_confirmation(non_empty, style):
            style = "ambiguous"
        if style == "ambiguous":
            col["note"] = "separadores ambíguos (ex.: 1.234) — valores não somados"
        elif non_empty and numeric_like:
            parsed: list[int] = []
            invalid = 0
            for v in non_empty:
                try:
                    cents = parse_money(v, style="us" if style == "us" else "br")
                except MoneyParseError:
                    invalid += 1
                    continue
                if cents is not None:
                    parsed.append(cents)
            if parsed and len(parsed) >= 0.9 * len(non_empty):
                total = sum(parsed)
                is_money = _has_hint(name, MONEY_HINTS)
                fmt = format_brl if is_money else _fmt_number
                col.update(
                    kind="monetário" if is_money else "numérico",
                    count=len(parsed),
                    invalid=invalid,
                    sum=fmt(total),
                    average=fmt(_avg_cents(total, len(parsed))),
                    min=fmt(min(parsed)),
                    max=fmt(max(parsed)),
                    negatives=sum(1 for c in parsed if c < 0),
                    zeros=sum(1 for c in parsed if c == 0),
                    _sum_cents=total,
                )
        if "kind" not in col and non_empty:
            dates: list[datetime] = []
            for v in non_empty[:20000] if len(non_empty) > 20000 else non_empty:
                d = v if isinstance(v, datetime) else None
                if d is None and isinstance(v, str):
                    try:
                        d = parse_date(v)
                    except Exception:
                        d = None
                if d is not None:
                    dates.append(d)
            if dates and len(dates) >= 0.9 * min(len(non_empty), 20000):
                col.update(kind="data", min=format_br_date(min(dates)), max=format_br_date(max(dates)))
        if "kind" not in col:
            col["kind"] = "texto"
            distinct = Counter(str(v).strip() for v in non_empty)
            col["distinct"] = len(distinct)
            if 0 < len(distinct) <= 12 and n >= 10:
                col["values"] = {k: c for k, c in distinct.most_common(12)}
        if _has_hint(name, KEY_HINTS) and non_empty:
            counts = Counter(str(v).strip() for v in non_empty)
            dups = {k: c for k, c in counts.items() if c > 1}
            col["key_duplicates"] = {
                "values_repeated": len(dups),
                "extra_rows": sum(c - 1 for c in dups.values()),
                "examples": [{"value": k, "times": c} for k, c in sorted(dups.items(), key=lambda kv: (-kv[1], kv[0]))[:MAX_EXAMPLES]],
            }
        out_cols.append(col)

    seen: Counter[str] = Counter(json.dumps(r, default=str, ensure_ascii=False) for r in rows)
    full_dups = sum(c - 1 for c in seen.values() if c > 1)
    rows_with_missing = sum(1 for r in rows if any(_empty(r[i] if i < len(r) else None) for i in range(width)))
    return {
        "dataset": {"id": ds["id"], "name": ds["name"], "source_name": ds["source_name"], "rows": n, "columns": width},
        "columns": out_cols,
        "duplicate_rows": full_dups,
        "rows_with_missing_fields": rows_with_missing,
        "warnings": [w.get("message") for w in ds.get("warnings", [])][:5],
    }


def public_stats(stats: dict[str, Any]) -> dict[str, Any]:
    """Remove campos internos (centavos brutos) antes de exibir/enviar."""
    clean: dict[str, Any] = json.loads(json.dumps(stats, default=str))
    for c in clean["columns"]:
        c.pop("_sum_cents", None)
    return clean


def dataset_facts_text(stats: dict[str, Any]) -> str:
    d = stats["dataset"]
    lines = [
        f"Planilha “{d['name']}” (arquivo {d['source_name']}): {d['rows']:,} linhas e {d['columns']} colunas.".replace(",", "."),
        f"Linhas totalmente duplicadas (cópias extras): {stats['duplicate_rows']}.",
        f"Linhas com pelo menos um campo vazio: {stats['rows_with_missing_fields']}.",
        "Colunas:",
    ]
    for c in stats["columns"]:
        base = f"- {c['name']} ({c['kind']}): {c['filled']} preenchidas, {c['empty']} vazias"
        if c["kind"] in ("monetário", "numérico"):
            base += (
                f"; {c['count']} valores válidos, {c['invalid']} inválidos; soma {c['sum']}; média {c['average']};"
                f" mínimo {c['min']}; máximo {c['max']}; negativos {c['negatives']}; zerados {c['zeros']}"
            )
        elif c["kind"] == "data":
            base += f"; de {c['min']} a {c['max']}"
        elif "distinct" in c:
            base += f"; {c['distinct']} valores distintos"
            if "values" in c:
                base += " (" + ", ".join(f"{k}: {v}" for k, v in c["values"].items()) + ")"
        if "note" in c:
            base += f"; observação: {c['note']}"
        if "key_duplicates" in c:
            kd = c["key_duplicates"]
            base += f"; identificadores repetidos: {kd['values_repeated']} (linhas extras: {kd['extra_rows']})"
            if kd["examples"]:
                base += " — ex.: " + ", ".join(f"{e['value']} ×{e['times']}" for e in kd["examples"])
        lines.append(base)
    if stats["warnings"]:
        lines.append("Avisos da importação: " + " | ".join(str(w) for w in stats["warnings"] if w))
    return "\n".join(lines)


# --------------------------------------------------------------- conciliação
def run_facts(db: Database, run_id: int, group_no: int | None = None) -> tuple[str, str, list[int]]:
    """Retorna (fatos_calculados, dados_não_confiáveis, valores_em_centavos_citáveis)."""
    run = recon.get_run(db, run_id)
    s = run["summary"] or recon.compute_summary(db, run_id)
    cfg = run["config"]
    amounts: list[int] = []

    def money(c: int) -> str:
        amounts.append(abs(int(c)))
        return format_brl(int(c))

    by = s.get("by_status", {})
    lines = [
        f"Conciliação nº {run['id']} “{run['name']}” ({run['status']}): lado A = “{run['left_name']}”, lado B = “{run['right_name']}”.",
        f"Grupos: {s.get('groups', 0)}; registros A: {s.get('left_records', 0)}; registros B: {s.get('right_records', 0)}.",
        f"Total esperado: {money(s.get('expected_cents', 0))}; total encontrado: {money(s.get('actual_cents', 0))}.",
        f"Conciliados: {s.get('reconciled_groups', 0)} grupos ({money(s.get('reconciled_cents', 0))}).",
        f"Com divergência: {s.get('divergent_groups', 0)} grupos; soma das diferenças absolutas: {money(s.get('divergence_abs_cents', 0))}.",
        f"Em aberto (pendentes/em análise): {s.get('open_groups', 0)} grupos.",
        "Por situação:",
    ]
    for status, v in sorted(by.items()):
        label = STATUS_LABELS.get(status, status)
        lines.append(
            f"- {label}: {v['groups']} grupos; esperado {money(v['expected_cents'])}; encontrado {money(v['actual_cents'])};"
            f" diferença absoluta {money(v['abs_difference_cents'])}"
        )
    fee = cfg.get("fee", {})
    fee_txt = {
        "none": "sem taxa",
        "column": "taxa lida da coluna de taxa",
        "percent": f"taxa de {fee.get('percent_bps', 0) / 100:.2f}%",
    }.get(fee.get("mode", "none"), "—")
    lines.append(
        f"Regras usadas: estratégia {cfg.get('strategy')}; {fee_txt}; tolerância de valor {money(cfg.get('amount_tolerance_cents', 0))};"
        f" tolerância de data {cfg.get('date_tolerance_days', 0)} dia(s)."
    )
    untrusted_parts: list[str] = []
    top = recon.list_groups(
        db,
        run_id,
        statuses=[str(x.value) for x in (*recon.DIVERGENCE_STATUSES, *recon.OPEN_STATUSES)],
        sort="abs_difference",
        descending=True,
        limit=8,
    )
    if top["groups"]:
        lines.append(f"Maiores diferenças (até 8 de {top['total']} grupos com divergência ou em aberto):")
        for g in top["groups"]:
            lines.append(
                f"- Grupo {g['group_no']} · {g['status_label']} · motivo: {g['reason_label']} · esperado {money(g['expected_cents'] or 0)}"
                f" · encontrado {money(g['actual_cents'] or 0)} · diferença {money(g['difference_cents'] or 0)}"
                f" · registros A/B: {g['left_count']}/{g['right_count']}"
            )
            untrusted_parts.append(
                f"Grupo {g['group_no']}: chave “{g['key']}”; contraparte “{g['counterparty'] or ''}”; descrição “{g['description'] or ''}”"
            )
    if group_no is not None:
        g = recon.get_group(db, run_id, group_no)
        lines.append(
            f"GRUPO EM FOCO {g['group_no']}: {g['status_label']} · motivo: {g['reason_label']} · confiança do pareamento dos registros (não é gravidade): {g['confidence'] or 'não se aplica'}"
            f" · esperado {money(g['expected_cents'] or 0)} · encontrado {money(g['actual_cents'] or 0)}"
            f" · diferença {money(g['difference_cents'] or 0)} · data A {g['left_date'] or '—'} · data B {g['right_date'] or '—'}"
        )
        if g["decisions"]:
            lines.append(
                "Decisões registradas pelo usuário: " + "; ".join(f"{d['previous_status']}→{d['new_status']}" for d in g["decisions"])
            )
        for side, cols_key, rows_key in (("A", "left_columns", "left_rows"), ("B", "right_columns", "right_rows")):
            for r in g[rows_key][:10]:
                cells = "; ".join(f"{c}={v}" for c, v in zip(g[cols_key], r["cells"], strict=False) if v != "")
                untrusted_parts.append(f"Lado {side}, linha {r['index'] + 1}: {cells}")
    return "\n".join(lines), "\n".join(untrusted_parts), amounts


def ensure_dataset(db: Database, dataset_id: int) -> None:
    try:
        datasets.get_dataset(db, dataset_id)
    except Exception as exc:
        raise ValidationError("A planilha selecionada não existe neste ambiente.", code="dataset_not_found") from exc
