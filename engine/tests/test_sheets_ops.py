"""Testes unitários das ferramentas de planilha (dados sintéticos gerados aqui)."""

from __future__ import annotations

import json
from datetime import datetime
from decimal import Decimal
from typing import Any

import pytest

from findesk.core.cancel import CancelToken, Progress
from findesk.core.errors import CancelledError, ConflictError, FinDeskError, LimitExceededError, ValidationError
from findesk.ingestion.reader import Table
from findesk.services import datasets
from findesk.services.workspace import WorkspaceManager
from findesk.sheets import service, templates
from findesk.storage.db import Database

P = Progress()


def store(db: Database, columns: list[str], rows: list[list[Any]], name: str = "T") -> int:
    return datasets.store_table(db, Table(columns, rows, "csv"), name, f"{name}.csv", "csv", f"sha-{name}", P)


def rows_of(db: Database, dataset_id: int) -> list[list[str]]:
    page = datasets.page_rows(db, dataset_id, 0, 1000)
    return [r["cells"] for r in page["rows"]]


def raw_rows(db: Database, dataset_id: int) -> list[list[Any]]:
    return datasets.load_rows(db, dataset_id)[1]


def run(db: Database, op: str, params: dict[str, Any], **kw: Any) -> dict[str, Any]:
    r = service.run(db, op, params, P, **kw)
    assert r["validated"] is True
    return r


@pytest.fixture
def db(ws: WorkspaceManager) -> Database:
    return ws.db()


@pytest.fixture
def people(db: Database) -> int:
    return store(
        db,
        ["id", "nome", "data", "valor", "cidade"],
        [
            ["001", "  João   da Silva ", "01/02/2025", "1.234,56", "São Paulo"],
            ["002", "MARIA SOUZA", "15/03/2025", "10,00", "Rio"],
            ["001", "João da Silva", "01/02/25", "abc", "São Paulo"],
            ["003", "zé", None, "(5,00)", "rio"],
            ["004", "Ana", "2025-04-30", "0,10", None],
        ],
        "Pessoas",
    )


# ------------------------------------------------------------------ originais intactos


def test_operations_never_touch_the_source(db: Database, people: int) -> None:
    before = raw_rows(db, people)
    meta = datasets.get_dataset(db, people)
    for op, prm in [
        ("trim", {"dataset_id": people}),
        ("std_text", {"dataset_id": people, "columns": ["nome"], "case": "upper"}),
        ("std_money", {"dataset_id": people, "columns": ["valor"], "style": "br", "on_invalid": "keep"}),
        ("sort", {"dataset_id": people, "keys": [{"column": "nome"}]}),
        ("drop", {"dataset_id": people, "columns": ["cidade"]}),
    ]:
        r = run(db, op, prm)
        assert r["outputs"][0]["dataset_id"] != people
    assert raw_rows(db, people) == before
    assert datasets.get_dataset(db, people) == meta


def test_derived_dataset_metadata(db: Database, people: int) -> None:
    r = run(db, "trim", {"dataset_id": people}, output_name="Limpo")
    ds = datasets.get_dataset(db, r["outputs"][0]["dataset_id"])
    assert ds["origin"] == "derived" and ds["parent_ids"] == [people] and ds["operation"] == "trim"
    assert ds["name"] == "Limpo" and ds["source_kind"] == "csv" and ds["row_count"] == 5
    assert datasets.get_dataset(db, people)["origin"] == "import"


# ----------------------------------------------------------------------- limpeza


def test_trim(db: Database, people: int) -> None:
    pv = service.preview(db, "trim", {"dataset_id": people}, P)
    assert pv["stats"]["modified_rows"] == 1 and pv["changes"][0]["after"] == "João da Silva"
    r = run(db, "trim", {"dataset_id": people})
    assert rows_of(db, r["outputs"][0]["dataset_id"])[0][1] == "João da Silva"


def test_text_case_and_accents(db: Database, people: int) -> None:
    r = run(db, "std_text", {"dataset_id": people, "columns": ["nome", "cidade"], "case": "title", "remove_accents": True})
    out = rows_of(db, r["outputs"][0]["dataset_id"])
    assert [o[1] for o in out] == ["Joao da Silva", "Maria Souza", "Joao da Silva", "Ze", "Ana"]
    assert out[0][4] == "Sao Paulo" and out[4][4] == ""


def test_dates_standardized_and_two_digit_year_rejected(db: Database, people: int) -> None:
    pv = service.preview(db, "std_dates", {"dataset_id": people, "columns": ["data"]}, P)
    assert pv["stats"]["rejected_rows"] == 1 and "2 dígitos" in pv["rejected"]["rows"][0][-1]
    r = run(db, "std_dates", {"dataset_id": people, "columns": ["data"]})
    out = raw_rows(db, r["outputs"][0]["dataset_id"])
    assert [row[2] for row in out] == [datetime(2025, 2, 1), datetime(2025, 3, 15), None, datetime(2025, 4, 30)]
    assert datasets.get_dataset(db, r["outputs"][0]["dataset_id"])["column_types"] == {"data": "date"}
    # o rejeitado vira conjunto próprio com o motivo
    rej = r["rejected"]["dataset_id"]
    assert rej is not None and rows_of(db, rej)[0][2] == "01/02/25"


def test_dates_month_first_column_is_never_guessed(db: Database) -> None:
    ds = store(db, ["d"], [["12/25/2025"], ["03/04/2025"], ["05/05/2025"], ["2025-01-31"]])
    pv = service.preview(db, "std_dates", {"dataset_id": ds, "columns": ["d"], "output": "text"}, P)
    assert any(w["code"] == "date_order_month_first" for w in pv["warnings"])
    # 12/25 (só mês/dia) e 03/04 (ambígua) rejeitadas; 05/05 e ISO são inequívocas.
    assert pv["stats"]["rejected_rows"] == 2 and pv["outputs"][0]["sample"] == [["05/05/2025"], ["31/01/2025"]]
    # Ordem mês/dia escolhida explicitamente pelo usuário:
    pv2 = service.preview(db, "std_dates", {"dataset_id": ds, "columns": ["d"], "output": "text", "order": "mdy"}, P)
    assert pv2["stats"]["rejected_rows"] == 0
    assert [r[0] for r in pv2["outputs"][0]["sample"]] == ["25/12/2025", "04/03/2025", "05/05/2025", "31/01/2025"]


def test_dates_keep_invalid_and_time(db: Database) -> None:
    ds = store(db, ["d"], [["01/02/2025 10:30"], ["xx"]])
    r = run(db, "std_dates", {"dataset_id": ds, "columns": ["d"], "on_invalid": "keep", "output": "text"})
    assert rows_of(db, r["outputs"][0]["dataset_id"]) == [["01/02/2025"], ["xx"]]
    assert {w["code"] for w in r["warnings"]} == {"time_dropped", "invalid_kept"}
    r = run(db, "std_dates", {"dataset_id": ds, "columns": ["d"], "on_invalid": "keep", "output": "text", "keep_time": True})
    assert rows_of(db, r["outputs"][0]["dataset_id"])[0] == ["01/02/2025 10:30:00"]


def test_money_standardized_in_cents(db: Database, people: int) -> None:
    r = run(db, "std_money", {"dataset_id": people, "columns": ["valor"], "style": "br"})
    out = raw_rows(db, r["outputs"][0]["dataset_id"])
    assert [row[3] for row in out] == [Decimal("1234.56"), Decimal("10.00"), Decimal("-5.00"), Decimal("0.10")]
    assert r["summary"]["totals_cents"] == {"valor": 123966}
    assert r["stats"]["rejected_rows"] == 1
    assert rows_of(db, r["outputs"][0]["dataset_id"])[0][3] == "1.234,56"
    r2 = run(db, "std_money", {"dataset_id": people, "columns": ["valor"], "style": "br", "output": "cents"})
    assert [row[3] for row in raw_rows(db, r2["outputs"][0]["dataset_id"])] == [Decimal(123456), Decimal(1000), Decimal(-500), Decimal(10)]


def test_money_ambiguous_style_requires_choice(db: Database) -> None:
    ds = store(db, ["v"], [["1.234"], ["100"], ["2.500"]])
    with pytest.raises(ValidationError) as exc:
        service.preview(db, "std_money", {"dataset_id": ds, "columns": ["v"]}, P)
    assert exc.value.code == "money_style_ambiguous"
    pv = service.preview(db, "std_money", {"dataset_id": ds, "columns": ["v"], "style": "br", "output": "cents"}, P)
    assert [r[0] for r in pv["outputs"][0]["sample"]] == ["123400", "10000", "250000"]
    pv = service.preview(db, "std_money", {"dataset_id": ds, "columns": ["v"], "style": "us"}, P)
    assert pv["stats"]["rejected_rows"] == 2  # 1.234 com 3 casas não é valor monetário válido em US


def test_money_excel_noise_and_excess_precision(db: Database) -> None:
    ds = store(db, ["v"], [[Decimal("0.30000000000000004")], [Decimal("10.125")]])
    pv = service.preview(db, "std_money", {"dataset_id": ds, "columns": ["v"], "style": "br"}, P)
    assert pv["outputs"][0]["sample"] == [["0,30"]]
    assert pv["stats"]["rejected_rows"] == 1 and "casas decimais" in pv["rejected"]["rows"][0][-1]


def test_rename_drop_reorder(db: Database, people: int) -> None:
    r = run(db, "rename", {"dataset_id": people, "mapping": {"nome": "Nome completo"}})
    assert datasets.get_dataset(db, r["outputs"][0]["dataset_id"])["columns"][1] == "Nome completo"
    with pytest.raises(ValidationError):
        service.preview(db, "rename", {"dataset_id": people, "mapping": {"nome": "id"}}, P)
    with pytest.raises(ValidationError) as exc:
        service.preview(db, "rename", {"dataset_id": people, "mapping": {"inexistente": "x"}}, P)
    assert exc.value.code == "column_not_found"
    r = run(db, "drop", {"dataset_id": people, "columns": ["data", "valor"]})
    assert datasets.get_dataset(db, r["outputs"][0]["dataset_id"])["columns"] == ["id", "nome", "cidade"]
    with pytest.raises(ValidationError):
        service.preview(db, "drop", {"dataset_id": people, "columns": ["id", "nome", "data", "valor", "cidade"]}, P)
    r = run(db, "reorder", {"dataset_id": people, "order": ["cidade", "id"]})
    assert datasets.get_dataset(db, r["outputs"][0]["dataset_id"])["columns"] == ["cidade", "id", "nome", "data", "valor"]
    assert rows_of(db, r["outputs"][0]["dataset_id"])[0][:2] == ["São Paulo", "001"]


# ------------------------------------------------------------------------- linhas


def test_filter_and_or_and_invalid_values(db: Database, people: int) -> None:
    gt = {"column": "valor", "op": "gt", "value": "5,00", "type": "money"}
    pv = service.preview(db, "filter", {"dataset_id": people, "conditions": [gt]}, P)
    assert [r[0] for r in pv["outputs"][0]["sample"]] == ["001", "002"]
    assert pv["stats"]["rejected_rows"] == 1  # "abc" não é comparável como dinheiro: não some em silêncio
    city = {"column": "cidade", "op": "eq", "value": "RIO"}
    pv = service.preview(db, "filter", {"dataset_id": people, "conditions": [gt, city], "combinator": "or"}, P)
    assert [r[0] for r in pv["outputs"][0]["sample"]] == ["001", "002", "003"]
    pv = service.preview(db, "filter", {"dataset_id": people, "conditions": [{"column": "cidade", "op": "empty"}]}, P)
    assert [r[0] for r in pv["outputs"][0]["sample"]] == ["004"]
    pv = service.preview(db, "filter", {"dataset_id": people, "conditions": [{"column": "nome", "op": "contains", "value": "joao"}]}, P)
    assert pv["stats"]["output_rows"] == 2  # sem diferenciar acentos/maiúsculas
    dt = {"column": "data", "op": "gte", "value": "01/03/2025", "type": "date"}
    pv = service.preview(db, "filter", {"dataset_id": people, "conditions": [dt]}, P)
    assert [r[0] for r in pv["outputs"][0]["sample"]] == ["002", "004"]
    with pytest.raises(ValidationError) as exc:
        service.preview(db, "filter", {"dataset_id": people, "conditions": [{"column": "data", "op": "gt", "value": "31/02/2025", "type": "date"}]}, P)
    assert exc.value.code == "invalid_condition_value"


def test_sort_multi_column_typed(db: Database) -> None:
    ds = store(
        db,
        ["grupo", "valor", "data"],
        [["b", "10,00", "02/01/2025"], ["a", "2,00", "01/01/2025"], ["b", "1.000,00", "03/01/2025"], ["a", None, "05/01/2025"], ["a", "x", None]],
    )
    pv = service.preview(
        db, "sort", {"dataset_id": ds, "keys": [{"column": "grupo"}, {"column": "valor", "type": "money", "desc": True}]}, P
    )
    assert [r[:2] for r in pv["outputs"][0]["sample"]] == [["a", "2,00"], ["a", "x"], ["a", ""], ["b", "1.000,00"], ["b", "10,00"]]
    assert any(w["code"] == "sort_invalid_values" for w in pv["warnings"])
    pv = service.preview(db, "sort", {"dataset_id": ds, "keys": [{"column": "data", "type": "date", "desc": True}]}, P)
    assert [r[2] for r in pv["outputs"][0]["sample"]] == ["05/01/2025", "03/01/2025", "02/01/2025", "01/01/2025", ""]


def test_dedupe_first_last_and_identify(db: Database) -> None:
    ds = store(db, ["id", "v"], [["1", "a"], ["01", "b"], ["1 ", "c"], ["", "d"], ["", "e"], ["2", "f"], ["1", "g"]])
    r = run(db, "dedupe", {"dataset_id": ds, "columns": ["id"]})
    assert [x[1] for x in rows_of(db, r["outputs"][0]["dataset_id"])] == ["a", "b", "d", "e", "f"]
    assert r["stats"]["duplicate_rows"] == 2 and r["summary"]["duplicate_groups"] == 1  # "01" ≠ "1": zeros à esquerda
    r = run(db, "dedupe", {"dataset_id": ds, "columns": ["id"], "keep": "last"})
    assert [x[1] for x in rows_of(db, r["outputs"][0]["dataset_id"])] == ["b", "d", "e", "f", "g"]
    r = run(db, "find_duplicates", {"dataset_id": ds, "columns": ["id"]})
    assert rows_of(db, r["outputs"][0]["dataset_id"]) == [["1", "a", "1", "1", "3"], ["1 ", "c", "1", "2", "3"], ["1", "g", "1", "3", "3"]]
    assert r["summary"] == {"duplicate_groups": 1, "rows_in_groups": 3, "extra_copies": 2, "key_columns": ["id"]}
    r = run(db, "find_duplicates", {"dataset_id": ds, "columns": ["id"], "only_duplicates": False})
    assert r["stats"]["output_rows"] == 7


def test_find_empty(db: Database, people: int) -> None:
    r = run(db, "find_empty", {"dataset_id": people})
    out = rows_of(db, r["outputs"][0]["dataset_id"])
    assert [(o[0], o[-1]) for o in out] == [("003", "data"), ("004", "cidade")]
    per = {c["column"]: c["empty"] for c in r["summary"]["per_column"]}
    assert per == {"id": 0, "nome": 0, "data": 1, "valor": 0, "cidade": 1}
    r = run(db, "find_empty", {"dataset_id": people, "columns": ["data", "cidade"], "mode": "all"})
    assert r["stats"]["output_rows"] == 0


def test_split(db: Database, people: int) -> None:
    r = run(db, "split", {"dataset_id": people, "column": "cidade"})
    parts = {o["name"].split("= ")[1]: o["row_count"] for o in r["outputs"]}
    assert parts == {"São Paulo": 2, "Rio": 2, "(vazio)": 1}  # "Rio" e "rio" juntos (sem diferenciar maiúsculas)
    with pytest.raises(LimitExceededError):
        service.preview(db, "split", {"dataset_id": people, "column": "id", "max_parts": 2}, P)


def test_merge_by_name_and_position(db: Database) -> None:
    a = store(db, ["ID", "Valor"], [["1", "10,00"]], "A")
    b = store(db, ["id ", "valor", "Extra"], [["2", "20,00", "x"]], "B")
    r = run(db, "merge", {"dataset_ids": [a, b]})
    out_id = r["outputs"][0]["dataset_id"]
    assert datasets.get_dataset(db, out_id)["columns"] == ["ID", "Valor", "Extra", "Arquivo de origem"]
    assert rows_of(db, out_id) == [["1", "10,00", "", "A.csv"], ["2", "20,00", "x", "B.csv"]]
    r = run(db, "merge", {"dataset_ids": [a, b], "match_names": "exact", "add_source_column": False})
    assert datasets.get_dataset(db, r["outputs"][0]["dataset_id"])["columns"] == ["ID", "Valor", "id ", "valor", "Extra"]
    r = run(db, "merge", {"dataset_ids": [a, b], "align": "by_position"})
    assert rows_of(db, r["outputs"][0]["dataset_id"])[1] == ["2", "20,00", "x", "B.csv"]
    assert any(w["code"] == "position_names_differ" for w in r["warnings"])
    with pytest.raises(ValidationError):
        service.preview(db, "merge", {"dataset_ids": [a, a]}, P)


# ------------------------------------------------------------------------ análise


def test_group_sum_avg_pct_with_half_up(db: Database) -> None:
    ds = store(db, ["cat", "sub", "v"], [["A", "x", "0,01"], ["A", "x", "0,02"], ["A", "y", "1,00"], ["B", "x", "2,00"], ["B", "x", "bad"]])
    aggs = [
        {"func": "count"},
        {"func": "sum", "column": "v"},
        {"func": "avg", "column": "v"},
        {"func": "pct", "column": "v"},
        {"func": "min", "column": "v"},
    ]
    r = run(db, "group", {"dataset_id": ds, "group_by": ["cat"], "aggregations": aggs})
    out = raw_rows(db, r["outputs"][0]["dataset_id"])
    # A: soma 1,03; média 1,03/3 = 0,3433… → 0,34; % = 1,03/3,03 = 33,99%
    assert out[0] == ["A", Decimal(3), Decimal("1.03"), Decimal("0.34"), Decimal("33.99"), Decimal("0.01")]
    assert out[1] == ["B", Decimal(1), Decimal("2.00"), Decimal("2.00"), Decimal("66.01"), Decimal("2.00")]
    assert out[2] == ["Total geral", Decimal(4), Decimal("3.03"), Decimal("0.76"), Decimal("100.00"), Decimal("0.01")]
    assert r["stats"]["rejected_rows"] == 1  # "bad" não entra na soma em silêncio
    # média 0,005 → 0,01 (ROUND_HALF_UP)
    ds2 = store(db, ["v"], [["0,01"], ["0,00"]])
    r = run(db, "group", {"dataset_id": ds2, "aggregations": [{"func": "avg", "column": "v"}]})
    assert raw_rows(db, r["outputs"][0]["dataset_id"]) == [[Decimal("0.01")]]
    # subtotais
    r = run(db, "group", {"dataset_id": ds, "group_by": ["cat", "sub"], "aggregations": [{"func": "sum", "column": "v"}], "subtotals": True})
    labels = [row[:2] for row in rows_of(db, r["outputs"][0]["dataset_id"])]
    assert labels == [["A", "x"], ["A", "y"], ["A", "Subtotal"], ["B", "x"], ["B", "Subtotal"], ["Total geral", ""]]


def test_conditional_sumifs_countifs(db: Database, people: int) -> None:
    conds = [{"column": "cidade", "op": "eq", "value": "são paulo"}]
    pv = service.preview(db, "conditional", {"dataset_id": people, "conditions": conds, "sum_columns": [{"column": "valor"}]}, P)
    # Linha com "abc" em valor é rejeitada explicitamente; soma só do que é válido
    assert pv["summary"]["count"] == 1 and pv["summary"]["sums"][0]["cents"] == 123456 and pv["stats"]["rejected_rows"] == 1
    conds2 = [{"column": "valor", "op": "lt", "value": "100,00", "type": "money"}, {"column": "id", "op": "ne", "value": "004"}]
    pv = service.preview(db, "conditional", {"dataset_id": people, "conditions": conds2, "sum_columns": [{"column": "valor"}]}, P)
    assert pv["summary"]["count"] == 2 and pv["summary"]["sums"][0]["cents"] == 500  # 10,00 + (-5,00)
    pv = service.preview(
        db, "conditional", {"dataset_id": people, "conditions": [{"column": "id", "op": "not_empty"}], "group_by": "cidade", "sum_columns": []}, P
    )
    assert pv["outputs"][0]["sample"][-1][:2] == ["Total", "5"]


# --------------------------------------------------------------- comparar e cruzar


def test_compare_by_key(db: Database) -> None:
    a = store(db, ["id", "valor", "data"], [["1", "10,00", "01/01/2025"], ["2", "20,00", "02/01/2025"], ["3", "x", ""], ["5", "1", ""], ["5", "2", ""]], "A")
    b = store(
        db,
        ["id", "valor", "data"],
        [["1", Decimal("10"), datetime(2025, 1, 1)], ["2", "21,00", "02/01/2025"], ["4", "1,00", ""], ["5", "1", ""]],
        "B",
    )
    r = run(db, "compare", {"left_id": a, "right_id": b, "key_left": ["id"]})
    out = rows_of(db, r["outputs"][0]["dataset_id"])
    status = {o[0]: o[1] for o in out}
    assert status == {"1": "Igual", "2": "Diferente", "3": "Só em A", "5": "Chave repetida (A: 2, B: 1)", "4": "Só em B"}
    assert r["summary"]["counts"] == {"only_a": 1, "only_b": 1, "equal": 1, "different": 1, "duplicate_key": 2}
    assert next(o for o in out if o[0] == "2")[2] == "valor"
    r = run(db, "compare", {"left_id": a, "right_id": b, "key_left": ["id"], "typed": False})
    assert r["summary"]["counts"]["different"] == 2  # sem comparação tipada, 10,00 × 10 diferem
    with pytest.raises(ValidationError):
        service.preview(db, "compare", {"left_id": a, "right_id": a, "key_left": ["id"]}, P)


def test_lookup_missing_and_repeated_keys(db: Database) -> None:
    a = store(db, ["cod", "x"], [["001", "a"], ["002", "b"], ["003", "c"], ["", "d"]], "A")
    b = store(db, ["codigo", "nome", "cidade"], [["001", "Um", "SP"], ["002", "Dois", "RJ"], ["002", "Dois bis", "MG"], ["1", "sem zero", "BA"]], "B")
    base = {"left_id": a, "right_id": b, "key_left": ["cod"], "key_right": ["codigo"], "bring": [{"column": "nome"}, {"column": "cidade", "as_name": "UF"}]}
    r = run(db, "lookup", base)
    out = rows_of(db, r["outputs"][0]["dataset_id"])
    assert out == [
        ["001", "a", "Um", "SP", "Encontrado"],
        ["002", "b", "", "", "Chave repetida na origem (2)"],
        ["003", "c", "", "", "Não encontrado"],
        ["", "d", "", "", "Chave vazia"],
    ]
    assert r["summary"]["counts"] == {"found": 1, "missing": 1, "duplicate_key": 1, "empty_key": 1}
    assert any(w["code"] == "lookup_duplicate_keys" for w in r["warnings"])
    r = run(db, "lookup", {**base, "on_duplicate": "last", "missing_value": "#N/D"})
    out = rows_of(db, r["outputs"][0]["dataset_id"])
    assert out[1][2:4] == ["Dois bis", "MG"] and out[2][2] == "#N/D" and "última" in out[1][4]
    with pytest.raises(ValidationError):
        service.preview(db, "lookup", {**base, "bring": [{"column": "nome", "as_name": "x"}]}, P)


# ------------------------------------------------------------ limites e robustez


def test_empty_dataset_and_missing_columns(db: Database) -> None:
    empty = store(db, ["a", "b"], [], "Vazio")
    for op, prm in [
        ("trim", {"dataset_id": empty}),
        ("dedupe", {"dataset_id": empty}),
        ("sort", {"dataset_id": empty, "keys": [{"column": "a"}]}),
        ("group", {"dataset_id": empty, "group_by": ["a"], "aggregations": [{"func": "count"}]}),
        ("std_dates", {"dataset_id": empty, "columns": ["a"]}),
    ]:
        r = run(db, op, prm)
        assert r["stats"]["input_rows"] == 0
    with pytest.raises(ValidationError) as exc:
        service.preview(db, "sort", {"dataset_id": empty, "keys": [{"column": "zzz"}]}, P)
    assert exc.value.code == "column_not_found"
    with pytest.raises(FinDeskError) as exc2:
        service.preview(db, "trim", {"dataset_id": 9999}, P)
    assert exc2.value.code == "dataset_not_found"
    with pytest.raises(ValidationError) as exc3:
        service.preview(db, "trim", {"dataset_id": empty, "bogus": 1}, P)
    assert exc3.value.code == "invalid_params"
    with pytest.raises(ValidationError):
        service.preview(db, "nao_existe", {}, P)


def test_cancellation_rolls_back_everything(db: Database) -> None:
    ds = store(db, ["id", "v"], [[str(i), f"{i},00"] for i in range(30_000)], "Grande")
    before = len(datasets.list_datasets(db))
    token = CancelToken()
    calls = {"n": 0}

    def emit(stage: str, done: int, total: int) -> None:
        calls["n"] += 1
        if done >= 10_000:
            token.cancel()

    prog = Progress(emit, token, min_interval=0)
    with pytest.raises(CancelledError):
        service.run(db, "std_money", {"dataset_id": ds, "columns": ["v"], "style": "br"}, prog)
    assert len(datasets.list_datasets(db)) == before  # nada gravado
    assert db.query_one("SELECT COUNT(*) AS n FROM dataset_rows WHERE dataset_id > ?", (ds,))["n"] == 0  # type: ignore[index]
    op = db.query_one("SELECT status FROM operations WHERE kind = 'sheets' ORDER BY id DESC LIMIT 1")
    assert op is not None and op["status"] == "cancelled"


# ------------------------------------------------------------- modelos e exclusão


def test_templates_crud_and_validation(db: Database) -> None:
    from findesk.protocol.m_sheets import TemplateSaveParams, _template_save

    class FakeWs:
        def db(self) -> Database:
            return db

    t = _template_save(FakeWs(), TemplateSaveParams(name="Limpar nomes", operation="std_text", params={"dataset_id": 5, "columns": ["nome"], "case": "upper"}), P)  # type: ignore[arg-type]
    assert t["params"] == {"case": "upper", "columns": ["nome"]}  # conjunto não é guardado
    with pytest.raises(ConflictError):
        templates.save_template(db, "Limpar nomes", "std_text", {"columns": ["x"]})
    with pytest.raises(ValidationError):
        _template_save(FakeWs(), TemplateSaveParams(name="Ruim", operation="std_text", params={"columns": []}), P)  # type: ignore[arg-type]
    upd = templates.save_template(db, "Limpar nomes v2", "std_text", {"columns": ["y"]}, t["id"])
    assert upd["name"] == "Limpar nomes v2" and json.dumps(upd["params"]) == '{"columns": ["y"]}'
    assert [x["name"] for x in templates.list_templates(db)] == ["Limpar nomes v2"]
    templates.delete_template(db, t["id"])
    assert templates.list_templates(db) == []


def test_delete_only_derived(db: Database, people: int) -> None:
    r = run(db, "trim", {"dataset_id": people})
    with pytest.raises(ValidationError):
        service.delete_derived(db, people)
    service.delete_derived(db, r["outputs"][0]["dataset_id"])
    assert all(d["id"] != r["outputs"][0]["dataset_id"] for d in datasets.list_datasets(db))


def test_profile_dataset(db: Database, people: int) -> None:
    prof = service.profile_dataset(db, people, P)
    types = {c["name"]: c["type"] for c in prof["columns"]}
    assert types["id"] == "identifier" and types["data"] == "date_ambiguous" and types["cidade"] == "text"
    assert {c["name"]: c["empty"] for c in prof["columns"]}["cidade"] == 1
