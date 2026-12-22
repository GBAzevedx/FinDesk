"""Combinar e analisar linhas: unificar, separar, duplicidades, campos vazios, filtrar e ordenar."""

from __future__ import annotations

from typing import Any

from findesk.core.errors import LimitExceededError, ValidationError
from findesk.ingestion.reader import Cell
from findesk.sheets.conditions import compile_condition, describe, evaluate
from findesk.sheets.context import Ctx, Output, Source
from findesk.sheets.models import (
    DedupeParams,
    FilterParams,
    FindDuplicatesParams,
    FindEmptyParams,
    MergeParams,
    SortParams,
    SplitParams,
)
from findesk.sheets.values import TypedParseError, cell_text, fold, is_empty, key_text, parse_typed

MAX_SORT_ROWS = 2_000_000


def _key_indexes(src: Source, columns: list[str]) -> list[int]:
    if not columns:
        return list(range(len(src.columns)))
    out = []
    for c in columns:
        i = src.index_of(c)
        if i in out:
            raise ValidationError(f"A coluna “{c}” foi escolhida duas vezes.", code="duplicate_column")
        out.append(i)
    return out


def _row_key(row: list[Cell], idx: list[int], case_sensitive: bool, trim: bool) -> tuple[str, ...]:
    return tuple(key_text(row[i], case_sensitive=case_sensitive, trim=trim) for i in idx)


def _unique_name(name: str, existing: list[str]) -> str:
    out, n = name, 2
    while out in existing:
        out = f"{name} ({n})"
        n += 1
    return out


# ---------------------------------------------------------------------- unificar


def _norm_col(name: str, mode: str) -> str:
    return " ".join(fold(name).split()) if mode == "normalized" else name


def op_merge(ctx: Ctx, p: MergeParams) -> None:
    if len(set(p.dataset_ids)) != len(p.dataset_ids):
        raise ValidationError("O mesmo conjunto foi escolhido mais de uma vez.", code="duplicate_dataset")
    srcs = ctx.sources
    columns: list[str] = []
    norm_to_out: dict[str, int] = {}
    maps: list[list[int]] = []  # por origem: índice da coluna de saída de cada coluna de entrada
    report: list[dict[str, Any]] = []
    if p.align == "by_name":
        for s in srcs:
            m = []
            for c in s.columns:
                k = _norm_col(c, p.match_names)
                if k not in norm_to_out:
                    norm_to_out[k] = len(columns)
                    columns.append(c)
                m.append(norm_to_out[k])
            maps.append(m)
    else:
        width = max(len(s.columns) for s in srcs)
        columns = list(srcs[0].columns) + [f"Coluna {i + 1}" for i in range(len(srcs[0].columns), width)]
        maps = [list(range(len(s.columns))) for s in srcs]
        for s in srcs[1:]:
            if [_norm_col(c, "normalized") for c in s.columns] != [_norm_col(c, "normalized") for c in srcs[0].columns[: len(s.columns)]]:
                ctx.warn(
                    "position_names_differ",
                    f"“{s.name}” tem nomes de coluna diferentes de “{srcs[0].name}”; as colunas foram unidas pela posição.",
                    dataset_id=s.id,
                )
    for s, m in zip(srcs, maps, strict=True):
        present = set(m)
        missing = [columns[i] for i in range(len(columns)) if i not in present]
        report.append({"dataset_id": s.id, "name": s.name, "rows": s.row_count, "missing_columns": missing})
        if missing:
            ctx.warn(
                "missing_columns",
                f"“{s.name}” não tem {len(missing)} coluna(s) ({', '.join(missing[:5])}{'…' if len(missing) > 5 else ''}); ficaram vazias.",
                dataset_id=s.id,
            )
    width = len(columns)
    src_col = -1
    if p.add_source_column:
        name = _unique_name(p.source_column_name.strip(), columns)
        columns.append(name)
        src_col = width
    types: dict[str, str] = {}
    for s, m in zip(srcs, maps, strict=True):
        for j, c in enumerate(s.columns):
            t = s.column_types.get(c)
            if t:
                types.setdefault(columns[m[j]], t)
    out = ctx.output("main", ctx.output_name or "Planilhas unificadas", columns, types)
    ctx.begin("Unificando planilhas", sum(s.row_count for s in srcs))
    for s, m in zip(srcs, maps, strict=True):
        label = s.source_name + (f" · {s.sheet}" if s.sheet else "")
        for batch in s.batches():
            for _, row in batch:
                new: list[Cell] = [None] * len(columns)
                for j, v in enumerate(row):
                    new[m[j]] = v
                if src_col >= 0:
                    new[src_col] = label
                ctx.stats.input_rows += 1
                out.write(new)
            ctx.advance(len(batch))
    ctx.summary["sources"] = report
    ctx.summary["columns"] = len(columns)


# ---------------------------------------------------------------------- separar


def op_split(ctx: Ctx, p: SplitParams) -> None:
    src = ctx.sources[0]
    i = src.index_of(p.column)
    parts: dict[str, Output] = {}
    labels: list[dict[str, Any]] = []
    base = ctx.output_name or src.name
    ctx.begin("Separando por coluna", src.row_count)
    for batch in src.batches():
        for _, row in batch:
            ctx.stats.input_rows += 1
            label = cell_text(row[i]).strip() or "(vazio)"
            key = label if p.case_sensitive else fold(label)
            out = parts.get(key)
            if out is None:
                if len(parts) >= p.max_parts:
                    raise LimitExceededError(
                        f"A coluna “{p.column}” tem mais de {p.max_parts} valores diferentes. Escolha outra coluna ou aumente o limite.",
                        code="too_many_parts",
                    )
                out = ctx.output(f"part:{len(parts) + 1}", f"{base} · {p.column} = {label}"[:120], src.columns, src.column_types)
                parts[key] = out
                labels.append({"value": label, "key": out.key})
            out.write(row)
        ctx.advance(len(batch))
    ctx.summary["parts"] = [{**lbl, "rows": parts[lbl["value"] if p.case_sensitive else fold(lbl["value"])].rows} for lbl in labels]


# ------------------------------------------------------------------ duplicidades


def op_dedupe(ctx: Ctx, p: DedupeParams) -> None:
    src = ctx.sources[0]
    idx = _key_indexes(src, p.columns)
    out = ctx.output("main", ctx.default_name("sem duplicados"), src.columns, src.column_types)
    empty_keys = 0
    groups: set[tuple[str, ...]] = set()
    if p.keep == "first":
        seen: set[tuple[str, ...]] = set()
        ctx.begin("Removendo duplicados", src.row_count)
        for batch in src.batches():
            for _, row in batch:
                ctx.stats.input_rows += 1
                k = _row_key(row, idx, p.case_sensitive, p.trim)
                if p.ignore_empty_keys and all(x == "" for x in k):
                    empty_keys += 1
                    out.write(row)
                    continue
                if k in seen:
                    ctx.stats.duplicate_rows += 1
                    groups.add(k)
                    continue
                seen.add(k)
                out.write(row)
            ctx.advance(len(batch))
    else:
        last: dict[tuple[str, ...], int] = {}
        ctx.begin("Localizando duplicados", src.row_count * 2)
        for batch in src.batches():
            for ri, row in batch:
                k = _row_key(row, idx, p.case_sensitive, p.trim)
                if k in last:
                    groups.add(k)
                last[k] = ri
            ctx.advance(len(batch))
        ctx._stage = "Removendo duplicados"
        for batch in src.batches():
            for ri, row in batch:
                ctx.stats.input_rows += 1
                k = _row_key(row, idx, p.case_sensitive, p.trim)
                if p.ignore_empty_keys and all(x == "" for x in k):
                    empty_keys += 1
                    out.write(row)
                    continue
                if last[k] != ri:
                    ctx.stats.duplicate_rows += 1
                    continue
                out.write(row)
            ctx.advance(len(batch))
        if p.ignore_empty_keys:
            groups = {g for g in groups if not all(x == "" for x in g)}
    if empty_keys:
        ctx.warn("empty_keys", f"{empty_keys} linha(s) com a chave vazia foram mantidas (não contam como duplicadas).", count=empty_keys)
    ctx.summary["duplicate_groups"] = len(groups)
    ctx.summary["key_columns"] = [src.columns[i] for i in idx]


def op_find_duplicates(ctx: Ctx, p: FindDuplicatesParams) -> None:
    src = ctx.sources[0]
    idx = _key_indexes(src, p.columns)
    counts: dict[tuple[str, ...], int] = {}
    ctx.begin("Contando ocorrências", src.row_count * 2)
    for batch in src.batches():
        for _, row in batch:
            k = _row_key(row, idx, p.case_sensitive, p.trim)
            counts[k] = counts.get(k, 0) + 1
        ctx.advance(len(batch))
    if p.ignore_empty_keys:
        counts.pop(tuple("" for _ in idx), None)
    cols = [*src.columns]
    g_col = _unique_name("Grupo de duplicidade", cols)
    o_col = _unique_name("Ocorrência", [*cols, g_col])
    n_col = _unique_name("Ocorrências no grupo", [*cols, g_col, o_col])
    out = ctx.output("main", ctx.default_name("duplicidades"), [*cols, g_col, o_col, n_col], src.column_types)
    group_no: dict[tuple[str, ...], int] = {}
    seen: dict[tuple[str, ...], int] = {}
    ctx._stage = "Identificando duplicidades"
    for batch in src.batches():
        for _, row in batch:
            ctx.stats.input_rows += 1
            k = _row_key(row, idx, p.case_sensitive, p.trim)
            n = counts.get(k, 1)
            if n > 1:
                if k not in group_no:
                    group_no[k] = len(group_no) + 1
                seen[k] = seen.get(k, 0) + 1
                if seen[k] > 1:
                    ctx.stats.duplicate_rows += 1
                out.write([*row, f"{group_no[k]}", f"{seen[k]}", f"{n}"])
            elif not p.only_duplicates:
                out.write([*row, None, None, "1"])
        ctx.advance(len(batch))
    ctx.summary["duplicate_groups"] = len(group_no)
    ctx.summary["rows_in_groups"] = sum(n for n in counts.values() if n > 1)
    ctx.summary["extra_copies"] = ctx.stats.duplicate_rows
    ctx.summary["key_columns"] = [src.columns[i] for i in idx]


# --------------------------------------------------------------------- vazios


def op_find_empty(ctx: Ctx, p: FindEmptyParams) -> None:
    src = ctx.sources[0]
    idx = _key_indexes(src, p.columns)
    col = _unique_name("Campos vazios", src.columns)
    out = ctx.output("main", ctx.default_name("campos vazios"), [*src.columns, col], src.column_types)
    empties = dict.fromkeys(idx, 0)
    ctx.begin("Procurando campos vazios", src.row_count)
    for batch in src.batches():
        for _, row in batch:
            ctx.stats.input_rows += 1
            missing = [i for i in idx if is_empty(row[i])]
            for i in missing:
                empties[i] += 1
            hit = bool(missing) if p.mode == "any" else len(missing) == len(idx)
            if hit:
                out.write([*row, ", ".join(src.columns[i] for i in missing)])
        ctx.advance(len(batch))
    total = max(src.row_count, 1)
    ctx.summary["per_column"] = [
        {"column": src.columns[i], "empty": empties[i], "pct": round(empties[i] * 100 / total, 2) if src.row_count else 0.0} for i in idx
    ]
    ctx.summary["rows_with_empty"] = out.rows


# ---------------------------------------------------------------------- filtrar


def op_filter(ctx: Ctx, p: FilterParams) -> None:
    src = ctx.sources[0]
    conds = [compile_condition(src, c) for c in p.conditions]
    ctx.reject_columns = list(src.columns)
    out = ctx.output("main", ctx.default_name("filtrado"), src.columns, src.column_types)
    excluded = 0
    ctx.begin("Filtrando", src.row_count)
    for batch in src.batches():
        for _, row in batch:
            ctx.stats.input_rows += 1
            ok, col = evaluate(conds, row, p.combinator)
            if ok is True:
                out.write(row)
            elif ok is None:
                ctx.reject(row, f"{col}: valor incompatível com o tipo da comparação")
            else:
                excluded += 1
        ctx.advance(len(batch))
    ctx.summary["criteria"] = describe(conds, p.combinator)
    ctx.summary["excluded"] = excluded


# ---------------------------------------------------------------------- ordenar


def op_sort(ctx: Ctx, p: SortParams) -> None:
    src = ctx.sources[0]
    if src.row_count > MAX_SORT_ROWS:
        raise LimitExceededError(f"Ordenação limitada a {MAX_SORT_ROWS:,} linhas.".replace(",", "."), code="too_many_rows")
    keys = [(src.index_of(k.column), k) for k in p.keys]
    # Guarda só (índice, valores-chave) — as linhas são relidas em blocos na ordem final.
    items: list[tuple[int, list[tuple[int, Any]]]] = []
    invalid = [0] * len(keys)
    ctx.begin("Lendo chaves", src.row_count * 2)
    for batch in src.batches():
        for ri, row in batch:
            kv: list[tuple[int, Any]] = []
            for n, (i, k) in enumerate(keys):
                v = row[i]
                if is_empty(v):
                    kv.append((2, None))
                    continue
                try:
                    kv.append((0, parse_typed(v, k.type, style=k.money_style)))
                except TypedParseError:
                    invalid[n] += 1
                    kv.append((1, fold(cell_text(v))))
            items.append((ri, kv))
        ctx.advance(len(batch))
    # Ordenação estável em várias passadas (da última chave para a primeira); vazios sempre no fim.
    for n in range(len(keys) - 1, -1, -1):
        desc = keys[n][1].desc
        valid = [it for it in items if it[1][n][0] == 0]
        bad = [it for it in items if it[1][n][0] == 1]
        empty = [it for it in items if it[1][n][0] == 2]
        valid.sort(key=lambda it: it[1][n][1], reverse=desc)
        bad.sort(key=lambda it: it[1][n][1], reverse=desc)
        items = valid + bad + empty
        ctx.prog.token.check()
    for n, cnt in enumerate(invalid):
        if cnt:
            ctx.warn(
                "sort_invalid_values",
                f"{cnt} valor(es) da coluna “{keys[n][1].column}” não são do tipo escolhido e foram colocados após os válidos.",
                column=keys[n][1].column,
                count=cnt,
            )
    out = ctx.output("main", ctx.default_name("ordenado"), src.columns, src.column_types)
    order = [ri for ri, _ in items]
    moved = sum(1 for pos, ri in enumerate(order) if pos != ri)
    ctx._stage = "Gravando na nova ordem"
    limit = len(order) if ctx.mode == "run" else min(len(order), ctx.sample_rows)
    for start in range(0, limit, 2000):
        chunk = order[start : min(start + 2000, limit)]
        rows = src.fetch(chunk)
        for ri in chunk:
            ctx.stats.input_rows += 1
            out.write(rows[ri])
        ctx.advance(len(chunk))
    if ctx.mode == "preview":
        # Prévia: amostra relida; contagens completas sem reler todas as linhas.
        remaining = len(order) - limit
        ctx.stats.input_rows += remaining
        ctx.stats.output_rows += remaining
        out.rows += remaining
    ctx.stats.modified_rows = moved
    ctx.summary["moved_rows"] = moved
