"""Comparar duas planilhas por chave e cruzar por identificador (PROCV/PROCX).

Chaves repetidas nunca são resolvidas em silêncio:

* **Comparar:** linhas cuja chave aparece mais de uma vez (em A ou em B) recebem a situação
  "Chave repetida" e não são comparadas coluna a coluna.
* **PROCV:** por padrão (``on_duplicate="none"``) a coluna trazida fica vazia e o resultado
  diz "Chave repetida na origem (N)". Usar a primeira ou a última ocorrência é escolha explícita.
"""

from __future__ import annotations

from findesk.core.dates import DateParseError, parse_date
from findesk.core.errors import ValidationError
from findesk.core.money import MoneyParseError, MoneyStyle, parse_money
from findesk.ingestion.reader import Cell
from findesk.sheets.context import Ctx, Source
from findesk.sheets.models import CompareParams, LookupParams
from findesk.sheets.values import is_empty, key_text

MAX_INDEX_ROWS = 2_000_000


def _keys(src: Source, cols: list[str]) -> list[int]:
    return [src.index_of(c) for c in cols]


def _key(row: list[Cell], idx: list[int], case_sensitive: bool) -> tuple[str, ...]:
    return tuple(key_text(row[i], case_sensitive=case_sensitive) for i in idx)


def _right_keys(p_key_left: list[str], p_key_right: list[str]) -> list[str]:
    if p_key_right and len(p_key_right) != len(p_key_left):
        raise ValidationError("Informe o mesmo número de colunas-chave nos dois conjuntos.", code="key_mismatch")
    return p_key_right or p_key_left


def values_equal(a: Cell, b: Cell, *, case_sensitive: bool, typed: bool, style: MoneyStyle) -> bool:
    if is_empty(a) and is_empty(b):
        return True
    if key_text(a, case_sensitive=case_sensitive) == key_text(b, case_sensitive=case_sensitive):
        return True
    if not typed or is_empty(a) or is_empty(b):
        return False
    try:  # mesma data em formatos diferentes (texto dd/mm/aaaa × data do Excel)
        da, db = parse_date(a), parse_date(b)
        if da is not None and db is not None:
            return da == db
    except DateParseError:
        pass
    try:  # mesmo valor monetário (texto "1.234,50" × número 1234.5)
        ma, mb = parse_money(a, style=style), parse_money(b, style=style)
        return ma is not None and ma == mb
    except MoneyParseError:
        return False


def op_compare(ctx: Ctx, p: CompareParams) -> None:
    a_src, b_src = ctx.sources
    ka = _keys(a_src, p.key_left)
    kb = _keys(b_src, _right_keys(p.key_left, p.key_right))
    if p.compare_columns:
        pairs = [(a_src.index_of(cp.left), b_src.index_of(cp.right), cp.left) for cp in p.compare_columns]
    else:
        key_names = {a_src.columns[i] for i in ka} | {b_src.columns[i] for i in kb}
        pairs = [(a_src.columns.index(c), b_src.columns.index(c), c) for c in a_src.columns if c in b_src.columns and c not in key_names]
        if not pairs:
            ctx.warn("no_common_columns", "Não há colunas em comum além da chave: só a presença das chaves foi comparada.")
    if b_src.row_count > MAX_INDEX_ROWS:
        raise ValidationError("O conjunto B é grande demais para a comparação.", code="too_many_rows")

    ctx.begin("Indexando B", a_src.row_count * 2 + b_src.row_count)
    b_index: dict[tuple[str, ...], list[list[Cell]]] = {}
    for batch in b_src.batches():
        for _, row in batch:
            b_index.setdefault(_key(row, kb, p.case_sensitive), []).append([row[j] for _, j, _ in pairs])
        ctx.advance(len(batch))
    ctx._stage = "Contando chaves de A"
    a_counts: dict[tuple[str, ...], int] = {}
    for batch in a_src.batches():
        for _, row in batch:
            k = _key(row, ka, p.case_sensitive)
            a_counts[k] = a_counts.get(k, 0) + 1
        ctx.advance(len(batch))

    key_cols = [a_src.columns[i] for i in ka]
    status_col, diff_col = "Situação", "Colunas com diferença"
    value_cols: list[str] = []
    for _, _, name in pairs:
        value_cols += [f"{name} (A)", f"{name} (B)"]
    columns = [*key_cols, status_col, diff_col, *value_cols]
    if len(set(columns)) != len(columns):
        raise ValidationError("Há colunas com nomes conflitantes no resultado da comparação.", code="duplicate_column")
    types: dict[str, str] = {}
    for ia, _, name in pairs:
        t = a_src.column_types.get(a_src.columns[ia])
        if t:
            types[f"{name} (A)"] = t
            types[f"{name} (B)"] = t
    out = ctx.output("main", ctx.output_name or f"Comparação · {a_src.name} × {b_src.name}"[:120], columns, types)
    counts = {"only_a": 0, "only_b": 0, "equal": 0, "different": 0, "duplicate_key": 0}
    diff_by_col = {name: 0 for _, _, name in pairs}

    ctx._stage = "Comparando"
    for batch in a_src.batches():
        for _, row in batch:
            ctx.stats.input_rows += 1
            k = _key(row, ka, p.case_sensitive)
            key_vals = [row[i] for i in ka]
            b_rows = b_index.get(k)
            a_vals = [row[i] for i, _, _ in pairs]
            if b_rows is None:
                counts["only_a"] += 1
                out.write([*key_vals, "Só em A", None, *_interleave(a_vals, [None] * len(pairs))])
                continue
            if a_counts.get(k, 0) > 1 or len(b_rows) > 1:
                counts["duplicate_key"] += 1
                ctx.stats.duplicate_rows += 1
                out.write(
                    [*key_vals, f"Chave repetida (A: {a_counts[k]}, B: {len(b_rows)})", None, *_interleave(a_vals, [None] * len(pairs))]
                )
                continue
            b_vals = b_rows[0]
            diffs = [
                name
                for (_, _, name), va, vb in zip(pairs, a_vals, b_vals, strict=True)
                if not values_equal(va, vb, case_sensitive=p.case_sensitive, typed=p.typed, style=p.money_style)
            ]
            if diffs:
                counts["different"] += 1
                ctx.stats.modified_rows += 1
                for d in diffs:
                    diff_by_col[d] += 1
                out.write([*key_vals, "Diferente", ", ".join(diffs), *_interleave(a_vals, b_vals)])
            else:
                counts["equal"] += 1
                if p.include_equal:
                    out.write([*key_vals, "Igual", None, *_interleave(a_vals, b_vals)])
        ctx.advance(len(batch))

    ctx._stage = "Procurando registros só em B"
    for batch in b_src.batches():
        for _, row in batch:
            k = _key(row, kb, p.case_sensitive)
            if k in a_counts:
                continue
            n = len(b_index.get(k, []))
            counts["only_b"] += 1
            b_vals = [row[j] for _, j, _ in pairs]
            out.write([*(row[j] for j in kb), "Só em B" + (f" (chave repetida: {n})" if n > 1 else ""), None, *_interleave([None] * len(pairs), b_vals)])
        ctx.advance(len(batch))
    ctx.summary["counts"] = counts
    ctx.summary["differences_by_column"] = diff_by_col
    ctx.summary["compared_columns"] = [name for _, _, name in pairs]


def _interleave(a: list[Cell], b: list[Cell]) -> list[Cell]:
    out: list[Cell] = []
    for x, y in zip(a, b, strict=True):
        out += [x, y]
    return out


# ------------------------------------------------------------------------ PROCV


def op_lookup(ctx: Ctx, p: LookupParams) -> None:
    a_src, b_src = ctx.sources
    ka = _keys(a_src, p.key_left)
    kb = _keys(b_src, _right_keys(p.key_left, p.key_right))
    bring = [(b_src.index_of(b.column), (b.as_name or "").strip() or b.column) for b in p.bring]
    taken = set(a_src.columns)
    final_names: list[str] = []
    for (_, n), b in zip(bring, p.bring, strict=True):
        name = n
        if name in taken:
            if b.as_name:
                raise ValidationError(f"Já existe a coluna “{name}” em “{a_src.name}”. Escolha outro nome.", code="duplicate_column")
            name = f"{n} ({b_src.name})"[:255]
            suffix = 2
            while name in taken:
                name = f"{n} ({b_src.name} {suffix})"[:255]
                suffix += 1
        taken.add(name)
        final_names.append(name)
    status_name = "Resultado da busca"
    if p.status_column:
        while status_name in taken:
            status_name += " (2)"
    if b_src.row_count > MAX_INDEX_ROWS:
        raise ValidationError("O conjunto de busca é grande demais.", code="too_many_rows")

    ctx.begin("Indexando conjunto de busca", b_src.row_count + a_src.row_count)
    index: dict[tuple[str, ...], tuple[int, list[Cell], list[Cell]]] = {}
    for batch in b_src.batches():
        for _, row in batch:
            k = _key(row, kb, p.case_sensitive)
            if all(x == "" for x in k):
                continue
            found = [row[j] for j, _ in bring]
            cur = index.get(k)
            index[k] = (1, found, found) if cur is None else (cur[0] + 1, cur[1], found)
        ctx.advance(len(batch))
    dup_keys = sum(1 for v in index.values() if v[0] > 1)
    if dup_keys:
        ctx.warn(
            "lookup_duplicate_keys",
            f"{dup_keys} chave(s) aparecem mais de uma vez em “{b_src.name}”. "
            + {
                "none": "Nessas linhas nada foi trazido; o resultado indica a repetição.",
                "first": "Foi usada a primeira ocorrência, como escolhido.",
                "last": "Foi usada a última ocorrência, como escolhido.",
            }[p.on_duplicate],
            count=dup_keys,
        )

    types = dict(a_src.column_types)
    for (j, _), name in zip(bring, final_names, strict=True):
        t = b_src.column_types.get(b_src.columns[j])
        if t:
            types[name] = t
    columns = [*a_src.columns, *final_names, *([status_name] if p.status_column else [])]
    out = ctx.output("main", ctx.default_name(f"PROCV em {b_src.name}"), columns, types)
    missing_fill: Cell = p.missing_value or None
    counts = {"found": 0, "missing": 0, "duplicate_key": 0, "empty_key": 0}
    ctx._stage = "Cruzando"
    for batch in a_src.batches():
        for _, row in batch:
            ctx.stats.input_rows += 1
            k = _key(row, ka, p.case_sensitive)
            status: str
            vals: list[Cell]
            if all(x == "" for x in k):
                counts["empty_key"] += 1
                vals, status = [missing_fill] * len(bring), "Chave vazia"
            else:
                hit = index.get(k)
                if hit is None:
                    counts["missing"] += 1
                    vals, status = [missing_fill] * len(bring), "Não encontrado"
                elif hit[0] > 1:
                    counts["duplicate_key"] += 1
                    ctx.stats.duplicate_rows += 1
                    if p.on_duplicate == "none":
                        vals, status = [None] * len(bring), f"Chave repetida na origem ({hit[0]})"
                    else:
                        vals = list(hit[1] if p.on_duplicate == "first" else hit[2])
                        status = f"Encontrado ({hit[0]} ocorrências; usada a {'primeira' if p.on_duplicate == 'first' else 'última'})"
                else:
                    counts["found"] += 1
                    vals, status = list(hit[1]), "Encontrado"
            out.write([*row, *vals, *([status] if p.status_column else [])])
        ctx.advance(len(batch))
    ctx.summary["counts"] = counts
    ctx.summary["brought"] = final_names
