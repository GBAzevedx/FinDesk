"""Parâmetros validados de cada ferramenta (pydantic, campos extras proibidos)."""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

Col = Annotated[str, Field(min_length=1, max_length=255)]
Style = Literal["br", "us"]
TypeName = Literal["text", "number", "money", "date"]


class M(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SingleSource(M):
    dataset_id: int


# ------------------------------------------------------------------ limpar e padronizar


class TrimParams(SingleSource):
    columns: list[Col] = Field(default_factory=list, max_length=512)  # vazio = todas
    collapse_internal: bool = True
    remove_line_breaks: bool = False


class TextParams(SingleSource):
    columns: list[Col] = Field(min_length=1, max_length=512)
    case: Literal["none", "upper", "lower", "title"] = "none"
    remove_accents: bool = False
    trim: bool = True


class DatesParams(SingleSource):
    columns: list[Col] = Field(min_length=1, max_length=50)
    order: Literal["dmy", "mdy"] = "dmy"
    on_invalid: Literal["reject", "keep"] = "reject"
    output: Literal["date", "text"] = "date"
    keep_time: bool = False


class MoneyParams(SingleSource):
    columns: list[Col] = Field(min_length=1, max_length=50)
    style: Literal["auto", "br", "us"] = "auto"
    output: Literal["number", "cents", "br_text"] = "number"
    on_invalid: Literal["reject", "keep"] = "reject"


class RenameParams(SingleSource):
    mapping: dict[Col, Col] = Field(min_length=1, max_length=512)


class DropParams(SingleSource):
    columns: list[Col] = Field(min_length=1, max_length=512)


class ReorderParams(SingleSource):
    order: list[Col] = Field(min_length=1, max_length=512)


# ----------------------------------------------------------------------------- linhas


class Condition(M):
    column: Col
    op: Literal["eq", "ne", "contains", "not_contains", "starts_with", "ends_with", "gt", "gte", "lt", "lte", "empty", "not_empty"]
    value: str | None = Field(default=None, max_length=1000)
    type: TypeName = "text"
    money_style: Style = "br"
    case_sensitive: bool = False


class FilterParams(SingleSource):
    conditions: list[Condition] = Field(min_length=1, max_length=20)
    combinator: Literal["and", "or"] = "and"


class SortKey(M):
    column: Col
    type: TypeName = "text"
    desc: bool = False
    money_style: Style = "br"


class SortParams(SingleSource):
    keys: list[SortKey] = Field(min_length=1, max_length=5)


class DedupeParams(SingleSource):
    columns: list[Col] = Field(default_factory=list, max_length=512)  # vazio = linha inteira
    keep: Literal["first", "last"] = "first"
    case_sensitive: bool = False
    trim: bool = True
    ignore_empty_keys: bool = True


class FindDuplicatesParams(SingleSource):
    columns: list[Col] = Field(default_factory=list, max_length=512)
    only_duplicates: bool = True
    case_sensitive: bool = False
    trim: bool = True
    ignore_empty_keys: bool = True


class FindEmptyParams(SingleSource):
    columns: list[Col] = Field(default_factory=list, max_length=512)  # vazio = todas
    mode: Literal["any", "all"] = "any"


class SplitParams(SingleSource):
    column: Col
    max_parts: int = Field(default=200, ge=1, le=200)
    case_sensitive: bool = False


class MergeParams(M):
    dataset_ids: list[int] = Field(min_length=2, max_length=200)
    align: Literal["by_name", "by_position"] = "by_name"
    match_names: Literal["exact", "normalized"] = "normalized"
    add_source_column: bool = True
    source_column_name: str = Field(default="Arquivo de origem", min_length=1, max_length=120)


# ------------------------------------------------------------------------ analisar


class Aggregation(M):
    func: Literal["sum", "avg", "min", "max", "count", "count_non_empty", "pct"]
    column: Col | None = None  # obrigatório exceto em "count"
    type: Literal["money", "number"] = "money"
    money_style: Style = "br"


class GroupParams(SingleSource):
    group_by: list[Col] = Field(default_factory=list, max_length=5)
    aggregations: list[Aggregation] = Field(min_length=1, max_length=20)
    include_total: bool = True
    subtotals: bool = False
    case_sensitive: bool = False
    order: Literal["key", "first_seen"] = "key"


class SumColumn(M):
    column: Col
    type: Literal["money", "number"] = "money"
    money_style: Style = "br"


class ConditionalParams(SingleSource):
    conditions: list[Condition] = Field(min_length=1, max_length=20)
    combinator: Literal["and", "or"] = "and"
    sum_columns: list[SumColumn] = Field(default_factory=list, max_length=10)
    group_by: Col | None = None


# --------------------------------------------------------------- comparar e cruzar


class ColumnPair(M):
    left: Col
    right: Col


class CompareParams(M):
    left_id: int
    right_id: int
    key_left: list[Col] = Field(min_length=1, max_length=5)
    key_right: list[Col] = Field(default_factory=list, max_length=5)  # vazio = mesmos nomes
    compare_columns: list[ColumnPair] = Field(default_factory=list, max_length=100)  # vazio = colunas em comum
    case_sensitive: bool = False
    typed: bool = True
    money_style: Style = "br"
    include_equal: bool = True


class BringColumn(M):
    column: Col
    as_name: str | None = Field(default=None, max_length=255)


class LookupParams(M):
    left_id: int
    right_id: int
    key_left: list[Col] = Field(min_length=1, max_length=5)
    key_right: list[Col] = Field(default_factory=list, max_length=5)
    bring: list[BringColumn] = Field(min_length=1, max_length=50)
    on_duplicate: Literal["none", "first", "last"] = "none"
    missing_value: str = Field(default="", max_length=100)
    status_column: bool = True
    case_sensitive: bool = False
