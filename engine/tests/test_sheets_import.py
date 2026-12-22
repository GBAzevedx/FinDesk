"""Importação estendida: vários arquivos, várias abas, cabeçalhos personalizados e tipos detectados."""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path

import pytest
from openpyxl import Workbook

from findesk.core.cancel import Progress
from findesk.core.errors import ValidationError
from findesk.ingestion.profile import profile_values, strict_money_style
from findesk.ingestion.reader import ReadOptions, read_table
from findesk.services import datasets
from findesk.services.workspace import WorkspaceManager

P = Progress()


def xlsx(path: Path, sheets: dict[str, list[list[object]]]) -> Path:
    wb = Workbook()
    wb.remove(wb.active)
    for name, rows in sheets.items():
        ws = wb.create_sheet(name)
        for r in rows:
            ws.append(r)
    wb.save(path)
    return path


def test_custom_headers(tmp_path: Path) -> None:
    p = tmp_path / "a.csv"
    p.write_text("1;2;3\n4;5;6\n", encoding="utf-8")
    t, total = read_table(p, ReadOptions(header_row=0, custom_headers=["Código", "Qtd"]))
    assert t.columns == ["Código", "Qtd", "Coluna 3"] and total == 2
    assert any(w["code"] == "custom_headers" for w in t.warnings)
    for bad in (["a", "a"], ["", "b"], ["a", "b", "c", "d"]):
        with pytest.raises(ValidationError) as exc:
            read_table(p, ReadOptions(header_row=0, custom_headers=bad))
        assert exc.value.code == "invalid_custom_headers"


def test_inspect_reports_types_inconsistencies_and_sheets(tmp_path: Path) -> None:
    p = xlsx(
        tmp_path / "multi.xlsx",
        {
            "Jan": [["id", "valor", "data", "obs"], ["001", "1.234,56", "01/01/2025", None], ["002", "x", "02/01/2025", "ok"]]
            + [[f"{i:03d}", "10,00", "03/01/2025", None] for i in range(3, 40)],
            "Fev": [["id", "total"], ["1", 5]],
        },
    )
    [info] = datasets.inspect_files([str(p)], ReadOptions(), P)
    assert info["ok"] and info["sheet"] == "Jan" and info["sheets"] == ["Jan", "Fev"]
    assert [s["name"] for s in info["sheets_info"]] == ["Jan", "Fev"] and info["sheets_info"][1]["rows"] == 1
    prof = {c["name"]: c for c in info["column_profiles"]}
    assert prof["id"]["detected_type"] == "identifier"
    assert prof["valor"]["detected_type"] == "money_br" and prof["valor"]["invalid"] == 1 and prof["valor"]["examples_invalid"] == ["x"]
    assert prof["data"]["detected_type"] == "date"
    assert prof["obs"]["empty"] == 38


def test_inspect_many_isolates_errors(tmp_path: Path) -> None:
    good = tmp_path / "ok.csv"
    good.write_text("a;b\n1;2\n", encoding="utf-8")
    bad = tmp_path / "ruim.xlsx"
    bad.write_bytes(b"isto nao e um zip")
    out = datasets.inspect_files([str(good), str(bad)], ReadOptions(), P)
    assert out[0]["ok"] and not out[1]["ok"] and out[1]["error"]["code"] == "corrupted_file"


def test_import_all_sheets_as_separate_datasets(ws: WorkspaceManager, tmp_path: Path) -> None:
    p = xlsx(tmp_path / "abas.xlsx", {"Jan": [["id"], ["1"], ["2"]], "Fev": [["id"], ["3"]], "Vazia": [["id"]]})
    csvp = tmp_path / "x.csv"
    csvp.write_text("id;nome\n007;Zoé\n", encoding="cp1252")
    res = datasets.import_files(
        ws.db(),
        [
            {"path": str(p), "options": ReadOptions(), "sheets": "all", "name": "Abas"},
            {"path": str(csvp), "options": ReadOptions(), "sheets": None, "name": None},
        ],
        P,
    )
    names = [(d["name"], d["sheet"], d["row_count"]) for d in res["imported"]]
    assert names == [("Abas · Jan", "Jan", 2), ("Abas · Fev", "Fev", 1), ("Abas · Vazia", "Vazia", 0), ("x", None, 1)]
    assert res["imported"][3]["encoding"] == "cp1252"
    assert datasets.page_rows(ws.db(), res["imported"][3]["id"], 0, 10)["rows"][0]["cells"] == ["007", "Zoé"]
    res = datasets.import_files(ws.db(), [{"path": str(p), "options": ReadOptions(), "sheets": ["Fev", "Nao existe"], "name": None}], P)
    assert [d["sheet"] for d in res["imported"]] == ["Fev"]
    assert res["failed"][0]["code"] == "sheet_not_found"


def test_profile_rules() -> None:
    assert profile_values(["1.234", "2.500", "100"])["type"] == "money_ambiguous"
    assert profile_values(["1.234,00", "2.500"])["type"] == "money_br"
    assert profile_values(["1,234.00", "3.5"])["type"] == "money_us"
    assert profile_values(["00123", "00456"])["type"] == "identifier"
    assert profile_values(["12345678901"])["type"] == "identifier"
    assert profile_values(["01/02/25"])["type"] == "date_ambiguous"
    assert profile_values([Decimal("1.5"), Decimal("2")])["type"] == "number"
    assert profile_values(["10", "-3"])["type"] == "integer"
    assert profile_values([None, " "])["type"] == "empty"
    assert strict_money_style(["1.234"]) == "ambiguous" and strict_money_style(["1.234,5"]) == "br"
