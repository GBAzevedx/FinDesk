"""Limpar e padronizar: espaços, textos, datas, valores monetários, renomear/excluir/reordenar colunas.

Todas as operações percorrem o conjunto em lotes e escrevem uma cópia nova.
"""

from __future__ import annotations

import re
from datetime import datetime
from decimal import Decimal

from findesk.core.dates import find_month_first_example
from findesk.core.errors import ValidationError
from findesk.core.money import MoneyParseError, MoneyStyle, cents_to_decimal, parse_money
from findesk.ingestion.profile import is_empty, strict_money_style
from findesk.ingestion.reader import Cell
from findesk.services.datasets import format_br_number
from findesk.sheets.context import Ctx, Source
from findesk.sheets.models import DatesParams, DropParams, MoneyParams, RenameParams, ReorderParams, TextParams, TrimParams
from findesk.sheets.values import TypedParseError, parse_date_ordered, strip_accents

_INNER_SPACES = re.compile(r"[ \t\u00a0]+")
_LINE_BREAKS = re.compile(r"[\r\n]+")
_LOWER_WORDS = {"a", "as", "o", "os", "e", "de", "da", "das", "do", "dos", "em", "na", "nas", "no", "nos", "por", "para", "com"}
_MONTH_FIRST_SCAN = 200_000


def _indexes(src: Source, columns: list[str]) -> list[int]:
    seen: set[str] = set()
    out = []
    for c in columns:
        if c in seen:
            raise ValidationError(f"A coluna “{c}” foi escolhida duas vezes.", code="duplicate_column")
        seen.add(c)
        out.append(src.index_of(c))
    return out


# ------------------------------------------------------------------------- espaços


def op_trim(ctx: Ctx, p: TrimParams) -> None:
    src = ctx.sources[0]
    idx = _indexes(src, p.columns) if p.columns else list(range(len(src.columns)))
    out = ctx.output("main", ctx.default_name("espaços limpos"), src.columns, src.column_types)
    ctx.begin("Limpando espaços", src.row_count)
    for batch in src.batches():
        for ri, row in batch:
            changed = False
            for i in idx:
                v = row[i]
                if not isinstance(v, str):
                    continue
                t = v
                if p.remove_line_breaks:
                    t = _LINE_BREAKS.sub(" ", t)
                t = t.replace("\u00a0", " ").strip()
                if p.collapse_internal:
                    t = _INNER_SPACES.sub(" ", t)
                if t != v:
                    ctx.change(ri, src.columns[i], v, t)
                    row[i] = t
                    changed = True
            ctx.stats.input_rows += 1
            ctx.stats.modified_rows += changed
            out.write(row)
        ctx.advance(len(batch))


# -------------------------------------------------------------------------- textos


def title_pt(text: str) -> str:
    """Primeira letra maiúscula em cada palavra, mantendo conectivos (de, da, e…) em minúsculas."""
    words = text.lower().split(" ")
    out = []
    for i, w in enumerate(words):
        if i > 0 and w in _LOWER_WORDS:
            out.append(w)
        else:
            out.append("-".join(part[:1].upper() + part[1:] for part in w.split("-")))
    return " ".join(out)


def op_text(ctx: Ctx, p: TextParams) -> None:
    src = ctx.sources[0]
    idx = _indexes(src, p.columns)
    out = ctx.output("main", ctx.default_name("textos padronizados"), src.columns, src.column_types)
    ctx.begin("Padronizando textos", src.row_count)
    for batch in src.batches():
        for ri, row in batch:
            changed = False
            for i in idx:
                v = row[i]
                if not isinstance(v, str):
                    continue
                t = _INNER_SPACES.sub(" ", v.strip()) if p.trim else v
                if p.remove_accents:
                    t = strip_accents(t)
                if p.case == "upper":
                    t = t.upper()
                elif p.case == "lower":
                    t = t.lower()
                elif p.case == "title":
                    t = title_pt(t)
                if t != v:
                    ctx.change(ri, src.columns[i], v, t)
                    row[i] = t
                    changed = True
            ctx.stats.input_rows += 1
            ctx.stats.modified_rows += changed
            out.write(row)
        ctx.advance(len(batch))


# --------------------------------------------------------------------------- datas


def _scan_month_first(ctx: Ctx, src: Source, idx: list[int]) -> dict[int, str]:
    """Colunas (índice → exemplo) que têm valores possíveis só como mês/dia."""
    found: dict[int, str] = {}
    scanned = 0
    for batch in src.batches():
        for i in idx:
            if i in found:
                continue
            ex = find_month_first_example(row[i] for _, row in batch)
            if ex is not None:
                found[i] = ex
        scanned += len(batch)
        ctx.prog.token.check()
        if scanned >= _MONTH_FIRST_SCAN or len(found) == len(idx):
            break
    return found


def op_dates(ctx: Ctx, p: DatesParams) -> None:
    src = ctx.sources[0]
    idx = _indexes(src, p.columns)
    types = dict(src.column_types)
    for i in idx:
        if p.output == "date":
            types[src.columns[i]] = "date"
        else:
            types.pop(src.columns[i], None)
    ctx.reject_columns = list(src.columns)
    out = ctx.output("main", ctx.default_name("datas padronizadas"), src.columns, types)

    ambiguous_cols: dict[int, str] = {}
    if p.order == "dmy":
        ambiguous_cols = _scan_month_first(ctx, src, idx)
        for i, ex in ambiguous_cols.items():
            ctx.warn(
                "date_order_month_first",
                f"A coluna “{src.columns[i]}” tem valores que só fazem sentido como mês/dia (ex.: “{ex}”). "
                "As datas dessa coluna com dia e mês até 12 são ambíguas e não foram convertidas. "
                "Se a coluna estiver no padrão americano, escolha a ordem mês/dia.",
                column=src.columns[i],
                example=ex,
            )
    time_dropped = 0
    kept_invalid = 0
    ctx.begin("Padronizando datas", src.row_count)
    for batch in src.batches():
        for ri, row in batch:
            ctx.stats.input_rows += 1
            new = list(row)
            reason: str | None = None
            for i in idx:
                v = row[i]
                if is_empty(v):
                    continue
                try:
                    if i in ambiguous_cols and isinstance(v, str):
                        dt0 = parse_date_ordered(v, "dmy")
                        if dt0 is not None and dt0.day <= 12 and dt0.month <= 12 and dt0.day != dt0.month:
                            raise TypedParseError("Data ambígua (dia/mês ou mês/dia).")
                    dt = parse_date_ordered(v, p.order)
                except TypedParseError as exc:
                    if p.on_invalid == "reject":
                        msg = "coluna no padrão mês/dia; data ambígua ou fora da ordem dia/mês" if i in ambiguous_cols else str(exc)
                        reason = f"{src.columns[i]}: {msg}"
                        break
                    kept_invalid += 1
                    continue
                assert dt is not None
                has_time = bool(dt.hour or dt.minute or dt.second)
                if has_time and not p.keep_time:
                    time_dropped += 1
                    dt = datetime(dt.year, dt.month, dt.day)
                after: Cell
                if p.output == "date":
                    after = dt
                else:
                    after = dt.strftime("%d/%m/%Y %H:%M:%S" if (has_time and p.keep_time) else "%d/%m/%Y")
                new[i] = after
            if reason is not None:
                ctx.reject(row, reason)
                continue
            changed = False
            for i in idx:
                if new[i] != row[i]:
                    ctx.change(ri, src.columns[i], row[i], new[i])
                    changed = True
            ctx.stats.modified_rows += changed
            out.write(new)
        ctx.advance(len(batch))
    if time_dropped:
        ctx.warn("time_dropped", f"{time_dropped} valor(es) tinham horário, que foi removido (opção “manter horário” desligada).", count=time_dropped)
    if kept_invalid:
        ctx.warn("invalid_kept", f"{kept_invalid} valor(es) não reconhecidos como data foram mantidos como estavam.", count=kept_invalid)
    ctx.summary["time_dropped"] = time_dropped
    ctx.summary["kept_invalid"] = kept_invalid


# ---------------------------------------------------------------------- dinheiro


def _resolve_style(ctx: Ctx, src: Source, i: int, style: str) -> MoneyStyle:
    if style in ("br", "us"):
        return style  # type: ignore[return-value]
    texts: list[str] = []
    for batch in src.batches():
        for _, row in batch:
            v = row[i]
            if isinstance(v, str) and v.strip():
                texts.append(v)
        if len(texts) >= 20_000:
            break
    detected = strict_money_style(texts)
    if detected == "ambiguous":
        raise ValidationError(
            f"Não foi possível identificar com segurança o padrão de separadores da coluna “{src.columns[i]}” "
            "(ex.: “1.234” pode ser mil duzentos e trinta e quatro ou 1,234). Escolha BR (1.234,56) ou US (1,234.56).",
            code="money_style_ambiguous",
            details={"column": src.columns[i]},
        )
    return "br" if detected == "unknown" else detected


def op_money(ctx: Ctx, p: MoneyParams) -> None:
    src = ctx.sources[0]
    idx = _indexes(src, p.columns)
    styles = {i: _resolve_style(ctx, src, i, p.style) for i in idx}
    ctx.summary["styles"] = {src.columns[i]: s for i, s in styles.items()}
    types = dict(src.column_types)
    for i in idx:
        if p.output == "number":
            types[src.columns[i]] = "money"
        elif p.output == "cents":
            types[src.columns[i]] = "cents"
        else:
            types.pop(src.columns[i], None)
    ctx.reject_columns = list(src.columns)
    out = ctx.output("main", ctx.default_name("valores padronizados"), src.columns, types)
    totals = dict.fromkeys(idx, 0)
    kept_invalid = 0
    ctx.begin("Padronizando valores", src.row_count)
    for batch in src.batches():
        for ri, row in batch:
            ctx.stats.input_rows += 1
            new = list(row)
            reason: str | None = None
            cents_row: dict[int, int] = {}
            for i in idx:
                v = row[i]
                if is_empty(v):
                    new[i] = None
                    continue
                try:
                    cents = parse_money(v, style=styles[i])
                except MoneyParseError as exc:
                    if p.on_invalid == "reject":
                        reason = f"{src.columns[i]}: {exc.message}"
                        break
                    kept_invalid += 1
                    continue
                assert cents is not None
                cents_row[i] = cents
                if p.output == "number":
                    new[i] = cents_to_decimal(cents)
                elif p.output == "cents":
                    new[i] = Decimal(cents)
                else:
                    new[i] = format_br_number(cents_to_decimal(cents), 2)
            if reason is not None:
                ctx.reject(row, reason)
                continue
            for i, c in cents_row.items():
                totals[i] += c
            changed = False
            for i in idx:
                if new[i] != row[i] or type(new[i]) is not type(row[i]):
                    ctx.change(ri, src.columns[i], row[i], new[i])
                    changed = True
            ctx.stats.modified_rows += changed
            out.write(new)
        ctx.advance(len(batch))
    if kept_invalid:
        ctx.warn("invalid_kept", f"{kept_invalid} valor(es) não reconhecidos como dinheiro foram mantidos como estavam.", count=kept_invalid)
    ctx.summary["totals_cents"] = {src.columns[i]: t for i, t in totals.items()}
    ctx.summary["kept_invalid"] = kept_invalid


# ---------------------------------------------------------------------- colunas


def _project(ctx: Ctx, label: str, stage: str, new_columns: list[str], picks: list[int], types: dict[str, str]) -> None:
    src = ctx.sources[0]
    out = ctx.output("main", ctx.default_name(label), new_columns, types)
    ctx.begin(stage, src.row_count)
    for batch in src.batches():
        for _, row in batch:
            ctx.stats.input_rows += 1
            out.write([row[i] for i in picks])
        ctx.advance(len(batch))


def op_rename(ctx: Ctx, p: RenameParams) -> None:
    src = ctx.sources[0]
    for old in p.mapping:
        src.index_of(old)
    new_columns = [p.mapping.get(c, c).strip() for c in src.columns]
    if any(c == "" for c in new_columns):
        raise ValidationError("O novo nome de coluna não pode ficar vazio.", code="invalid_column_name")
    dupes = {c for c in new_columns if new_columns.count(c) > 1}
    if dupes:
        raise ValidationError(f"O nome “{sorted(dupes)[0]}” ficaria repetido.", code="duplicate_column")
    types = {p.mapping.get(k, k).strip(): v for k, v in src.column_types.items()}
    ctx.summary["renamed"] = [{"from": k, "to": v.strip()} for k, v in p.mapping.items() if k != v.strip()]
    _project(ctx, "colunas renomeadas", "Renomeando colunas", new_columns, list(range(len(src.columns))), types)


def op_drop(ctx: Ctx, p: DropParams) -> None:
    src = ctx.sources[0]
    drop = set(_indexes(src, p.columns))
    picks = [i for i in range(len(src.columns)) if i not in drop]
    if not picks:
        raise ValidationError("Não é possível excluir todas as colunas.", code="no_columns_left")
    ctx.summary["dropped"] = [src.columns[i] for i in sorted(drop)]
    _project(ctx, "colunas excluídas", "Excluindo colunas", [src.columns[i] for i in picks], picks, src.column_types)


def op_reorder(ctx: Ctx, p: ReorderParams) -> None:
    src = ctx.sources[0]
    first = _indexes(src, p.order)
    rest = [i for i in range(len(src.columns)) if i not in set(first)]
    if rest:
        ctx.warn("columns_appended", f"{len(rest)} coluna(s) não listadas foram mantidas no final, na ordem original.", count=len(rest))
    picks = first + rest
    _project(ctx, "colunas reordenadas", "Reordenando colunas", [src.columns[i] for i in picks], picks, src.column_types)
