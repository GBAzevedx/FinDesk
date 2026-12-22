"""Exportação e conversão: XLSX, CSV (Excel BR), PDF, pasta de saída, fórmulas neutralizadas."""

from __future__ import annotations

import csv
from datetime import datetime
from decimal import Decimal
from pathlib import Path

import pytest
from openpyxl import Workbook, load_workbook
from pypdf import PdfReader

from findesk.core.cancel import Progress
from findesk.core.errors import FileAccessError, LimitExceededError, ValidationError
from findesk.ingestion.reader import ReadOptions, Table
from findesk.services import datasets
from findesk.services.workspace import WorkspaceManager
from findesk.sheets import export as sx
from findesk.sheets import service
from findesk.storage.db import Database

P = Progress()


@pytest.fixture
def db(ws: WorkspaceManager) -> Database:
    return ws.db()


@pytest.fixture
def ds(db: Database) -> int:
    rows = [
        ["00042", "=HYPERLINK(\"http://x\")", "1.234,56", datetime(2025, 1, 31)],
        ["00043", "Açaí & Cia <ltda>", "-10,00", datetime(2025, 2, 1, 10, 5)],
        ["12345678901234567890", "+cmd", None, None],
    ]
    dsid = datasets.store_table(db, Table(["cod", "nome", "valor", "data"], rows, "csv"), "Clientes", "c.csv", "csv", "s", P)
    r = service.run(db, "std_money", {"dataset_id": dsid, "columns": ["valor"], "style": "br"}, P)
    return int(r["outputs"][0]["dataset_id"])


def test_xlsx_export_types_and_formula_guard(db: Database, ds: int, tmp_path: Path) -> None:
    target = tmp_path / "out.xlsx"
    info = sx.export_dataset(db, ds, "xlsx", str(target), P)
    assert info["validated"] and info["rows"] == 3 and len(info["sha256"]) == 64
    wb = load_workbook(target)
    ws = wb.worksheets[0]
    assert [c.value for c in ws[1]] == ["cod", "nome", "valor", "data"]
    assert ws["A2"].value == "00042" and ws["A4"].value == "12345678901234567890"
    assert ws["B2"].value.startswith("'=") and ws["B4"].value == "'+cmd"  # nunca vira fórmula
    assert ws["B2"].data_type == "s"
    assert ws["C2"].value == pytest.approx(1234.56) and ws["C2"].number_format == "#,##0.00"
    assert ws["D2"].value == datetime(2025, 1, 31) and ws["D2"].number_format == "dd/mm/yyyy"
    wb.close()
    with pytest.raises(FileAccessError) as exc:
        sx.export_dataset(db, ds, "xlsx", str(target), P)  # nunca sobrescreve
    assert exc.value.code == "output_exists"


def test_csv_excel_br_and_cp1252(db: Database, ds: int, tmp_path: Path) -> None:
    target = tmp_path / "out.csv"
    sx.export_dataset(db, ds, "csv", str(target), P)
    raw = target.read_bytes()
    assert raw.startswith(b"\xef\xbb\xbf")  # UTF-8 com BOM: Excel BR abre acentos corretamente
    rows = list(csv.reader(raw.decode("utf-8-sig").splitlines(), delimiter=";"))
    assert rows[1] == ["00042", "'=HYPERLINK(\"http://x\")", "1234,56", "31/01/2025"]
    assert rows[2][2:] == ["-10,00", "01/02/2025 10:05:00"]
    us = tmp_path / "us.csv"
    sx.export_dataset(db, ds, "csv", str(us), P, encoding="utf-8", delimiter=",", number_style="us")
    assert us.read_text(encoding="utf-8").splitlines()[1].endswith(",1234.56,31/01/2025")
    win = tmp_path / "win.csv"
    sx.export_dataset(db, ds, "csv", str(win), P, encoding="cp1252")
    assert "Açaí" in win.read_text(encoding="cp1252")
    emoji = datasets.store_table(db, Table(["x"], [["ok ☃"]], "csv"), "E", "e.csv", "csv", "e", P)
    with pytest.raises(ValidationError) as exc:
        sx.export_dataset(db, emoji, "csv", str(tmp_path / "e.csv"), P, encoding="cp1252")
    assert exc.value.code == "encoding_error" and not (tmp_path / "e.csv").exists()


def test_pdf_export_pages_and_header(db: Database, tmp_path: Path) -> None:
    rows = [[f"{i:05d}", f"Cliente {i}", f"{i},00"] for i in range(400)]
    dsid = datasets.store_table(db, Table(["cod", "nome", "valor"], rows, "csv"), "Relatorio PDF", "r.csv", "csv", "r", P)
    target = tmp_path / "r.pdf"
    info = sx.export_dataset(db, dsid, "pdf", str(target), P)
    reader = PdfReader(str(target))
    assert info["validated"] and len(reader.pages) > 2
    last = reader.pages[-1].extract_text() or ""
    first = reader.pages[0].extract_text() or ""
    assert "Relatorio PDF" in first and f"Página {len(reader.pages)} de {len(reader.pages)}" in last
    assert "cod" in (reader.pages[1].extract_text() or "")  # cabeçalho repetido
    many = datasets.store_table(db, Table([f"c{i}" for i in range(25)], [["x"] * 25], "csv"), "Largo", "l.csv", "csv", "l", P)
    with pytest.raises(LimitExceededError):
        sx.export_dataset(db, many, "pdf", str(tmp_path / "l.pdf"), P)
    assert not (tmp_path / "l.pdf").exists()


def test_split_exports_one_file_per_value(db: Database, tmp_path: Path) -> None:
    rows = [["SP", "1"], ["RJ", "2"], ["SP", "3"], ["CON", "4"]]
    dsid = datasets.store_table(db, Table(["uf", "n"], rows, "csv"), "Base", "b.csv", "csv", "b", P)
    r = service.run(db, "split", {"dataset_id": dsid, "column": "uf"}, P)
    ids = [o["dataset_id"] for o in r["outputs"]]
    (tmp_path / "Base · uf = SP.xlsx").write_bytes(b"existente")
    files = sx.export_to_dir(db, ids, "xlsx", str(tmp_path), P)
    names = sorted(f["file_name"] for f in files)
    assert "Base · uf = SP (2).xlsx" in names  # nome livre: não sobrescreve
    assert (tmp_path / "Base · uf = SP.xlsx").read_bytes() == b"existente"
    assert all(f["validated"] for f in files) and len(files) == 3


def test_convert_csv_to_xlsx_and_back(tmp_path: Path) -> None:
    src = tmp_path / "orig.csv"
    src.write_bytes("cód;valor\n007;1.234,56\n".encode("cp1252"))
    before = src.read_bytes()
    out = tmp_path / "saida"
    out.mkdir()
    res = sx.convert_files([str(src)], "xlsx", str(out), ReadOptions(), P)
    assert res["failed"] == [] and res["files"][0]["file_name"] == "orig.xlsx"
    wb = load_workbook(out / "orig.xlsx")
    assert [[c.value for c in r] for r in wb.worksheets[0].iter_rows()] == [["cód", "valor"], ["007", "1.234,56"]]
    wb.close()
    book = tmp_path / "book.xlsx"
    wb2 = Workbook()
    wb2.active.title = "A"
    wb2.active.append(["id", "v"])
    wb2.active.append(["001", 2.5])
    wb2.create_sheet("B").append(["só cabeçalho"])
    wb2.save(book)
    res = sx.convert_files([str(book)], "csv", str(out), ReadOptions(), P, all_sheets=True)
    assert [f["file_name"] for f in res["files"]] == ["book - A.csv", "book - B.csv"]
    assert (out / "book - A.csv").read_text(encoding="utf-8-sig").splitlines() == ["id;v", "001;2,5"]
    res = sx.convert_files([str(src)], "csv", str(out), ReadOptions(), P)
    assert res["failed"][0]["code"] == "same_format"
    assert src.read_bytes() == before


def test_derived_dataset_display_formats_money(db: Database, ds: int) -> None:
    page = datasets.page_rows(db, ds, 0, 10)
    assert page["column_types"] == {"valor": "money"}
    assert [r["cells"][2] for r in page["rows"]] == ["1.234,56", "-10,00", ""]
    assert datasets.load_rows(db, ds)[1][0][2] == Decimal("1234.56")
