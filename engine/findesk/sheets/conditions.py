"""Critérios de filtro (usados por Filtrar e por SOMASE/CONT.SE).

Lógica de três valores: uma condição pode ser verdadeira, falsa ou **indeterminada**
(valor da linha incompatível com o tipo pedido, ex.: "abc" comparado como dinheiro).
Uma linha indeterminada nunca é incluída nem descartada em silêncio: vai para os rejeitados.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from findesk.core.errors import ValidationError
from findesk.ingestion.reader import Cell
from findesk.sheets.context import Source
from findesk.sheets.models import Condition
from findesk.sheets.values import TypedParseError, cell_text, fold, is_empty, parse_typed

OP_LABELS = {
    "eq": "igual a",
    "ne": "diferente de",
    "contains": "contém",
    "not_contains": "não contém",
    "starts_with": "começa com",
    "ends_with": "termina com",
    "gt": "maior que",
    "gte": "maior ou igual a",
    "lt": "menor que",
    "lte": "menor ou igual a",
    "empty": "está vazio",
    "not_empty": "não está vazio",
}
_TEXT_OPS = {"contains", "not_contains", "starts_with", "ends_with"}


@dataclass
class Compiled:
    label: str
    test: Callable[[list[Cell]], bool | None]  # None = indeterminado
    column: str


def _norm(text: str, case_sensitive: bool) -> str:
    t = text.strip()
    return t if case_sensitive else fold(t)


def compile_condition(src: Source, c: Condition) -> Compiled:
    i = src.index_of(c.column)
    label = f"{c.column} {OP_LABELS[c.op]}" + ("" if c.op in ("empty", "not_empty") else f" “{c.value or ''}”")
    if c.op == "empty":
        return Compiled(label, lambda row: is_empty(row[i]), c.column)
    if c.op == "not_empty":
        return Compiled(label, lambda row: not is_empty(row[i]), c.column)
    if c.value is None:
        raise ValidationError(f"Informe o valor da condição “{label}”.", code="condition_value_required")
    raw = c.value

    if c.op in _TEXT_OPS or c.type == "text":
        needle = _norm(raw, c.case_sensitive)
        typed_text: Callable[[Cell], str] = lambda v: _norm(cell_text(v), c.case_sensitive)  # noqa: E731
        ops: dict[str, Callable[[str], bool]] = {
            "contains": lambda h: needle in h,
            "not_contains": lambda h: needle not in h,
            "starts_with": lambda h: h.startswith(needle),
            "ends_with": lambda h: h.endswith(needle),
            "eq": lambda h: h == needle,
            "ne": lambda h: h != needle,
            "gt": lambda h: h > needle,
            "gte": lambda h: h >= needle,
            "lt": lambda h: h < needle,
            "lte": lambda h: h <= needle,
        }
        fn = ops[c.op]
        return Compiled(label, lambda row: fn(typed_text(row[i])), c.column)

    # Comparação tipada (número, dinheiro, data): o valor do critério precisa ser válido.
    try:
        target = parse_typed(raw, c.type, style=c.money_style)
    except TypedParseError as exc:
        raise ValidationError(f"O valor “{raw}” da condição sobre “{c.column}” não é válido: {exc}", code="invalid_condition_value") from exc
    if target is None:
        raise ValidationError(f"Informe o valor da condição “{label}”.", code="condition_value_required")

    cmp: dict[str, Callable[[object], bool]] = {
        "eq": lambda v: v == target,
        "ne": lambda v: v != target,
        "gt": lambda v: v > target,  # type: ignore[operator]
        "gte": lambda v: v >= target,  # type: ignore[operator]
        "lt": lambda v: v < target,  # type: ignore[operator]
        "lte": lambda v: v <= target,  # type: ignore[operator]
    }
    f = cmp[c.op]

    def test(row: list[Cell]) -> bool | None:
        v = row[i]
        if is_empty(v):
            return c.op == "ne"  # vazio não é igual, maior nem menor que um valor
        try:
            parsed = parse_typed(v, c.type, style=c.money_style)
        except TypedParseError:
            return None
        return f(parsed)

    return Compiled(label, test, c.column)


def evaluate(conds: list[Compiled], row: list[Cell], combinator: str) -> tuple[bool | None, str | None]:
    """Resultado combinado e, se indeterminado, a coluna responsável."""
    unknown: str | None = None
    if combinator == "or":
        for c in conds:
            r = c.test(row)
            if r is True:
                return True, None
            if r is None and unknown is None:
                unknown = c.column
        return (None, unknown) if unknown else (False, None)
    for c in conds:
        r = c.test(row)
        if r is False:
            return False, None
        if r is None and unknown is None:
            unknown = c.column
    return (None, unknown) if unknown else (True, None)


def describe(conds: list[Compiled], combinator: str) -> str:
    return (" E " if combinator == "and" else " OU ").join(c.label for c in conds)


__all__ = ["OP_LABELS", "Compiled", "compile_condition", "describe", "evaluate"]
