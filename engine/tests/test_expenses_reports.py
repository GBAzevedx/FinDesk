"""Relatórios de despesas (XLSX/PDF/CSV) reabertos e conferidos, e fluxo pelo servidor do protocolo."""

from __future__ import annotations

import csv
import hashlib
from decimal import Decimal
from pathlib import Path

import pytest
from openpyxl import load_workbook
from pypdf import PdfReader

from findesk.core.errors import FileAccessError
from findesk.finance import expenses as ex
from findesk.finance.models import ExpenseData
from findesk.finance.reports import export_expense_report
from findesk.services.workspace import WorkspaceManager
from tests.test_protocol import Engine


def _seed(ws: WorkspaceManager) -> dict[str, int]:
    db = ws.db()
    cats = {n: ex.save_registry(db, "category", None, n)["id"] for n in ("Viagens", "Alimentação")}
    depts = {n: ex.save_registry(db, "department", None, n)["id"] for n in ("Comercial", "TI")}
    rows = [
        ("2025-03-01", "Passagem", 150_000, "Viagens", "Comercial", "Cia Aérea"),
        ("2025-03-02", "Hotel", 80_000, "Viagens", "TI", "Hotel Sol"),
        ("2025-03-05", "=HYPERLINK(\"http://x\")", 3_550, "Alimentação", "TI", "@Restaurante"),
        ("2025-03-06", "Estorno hotel", -20_000, "Viagens", "TI", "Hotel Sol"),
        ("2025-03-07", "Sem categoria", 1_000, None, None, "Banca"),
        ("2025-03-08", "Rejeitada", 9_999, "Viagens", "TI", "X", ),
    ]
    for n, (d, desc, v, cat, dept, sup) in enumerate(rows):
        ex.save_expense(
            db,
            None,
            ExpenseData(
                expense_date=d,
                description=desc,
                amount_cents=v,
                category_id=cats.get(cat or ""),
                department_id=depts.get(dept or ""),
                supplier=sup,
                status="rejected" if desc == "Rejeitada" else "pending",
            ),
        )
        assert n >= 0
    return cats


def test_expense_reports_reopened_and_checked(ws: WorkspaceManager, tmp_path: Path) -> None:
    _seed(ws)
    db = ws.db()
    data = ex.report_data(db, "category", "2025-03-01", "2025-03-31", None)
    assert data["summary"]["count"] == 5  # rejeitada fora
    assert data["summary"]["total_cents"] == 150_000 + 80_000 + 3_550 - 20_000 + 1_000
    groups = {g["name"]: g for g in data["groups"]}
    assert groups["Viagens"]["total_cents"] == 210_000 and groups["Viagens"]["negative_cents"] == -20_000
    assert groups["Sem categoria"]["count"] == 1
    assert sum(g["share_bps"] or 0 for g in data["groups"]) in (9_999, 10_000, 10_001)

    out = tmp_path / "out"
    out.mkdir()
    x = export_expense_report(db, data, "xlsx", str(out / "cat.xlsx"))
    assert x["validated"] and x["rows"] == 5
    wb = load_workbook(out / "cat.xlsx")
    assert wb.sheetnames == ["Resumo", "Por categoria", "Despesas", "Metodologia"]
    sheet = wb["Despesas"]
    assert sheet.freeze_panes == "A2" and sheet.auto_filter.ref == "A1:M6"
    assert "R$" in sheet.cell(row=2, column=11).number_format
    values = [sheet.cell(row=r, column=11).value for r in range(2, 7)]
    assert sum(int(Decimal(repr(v)) * 100) for v in values) == data["summary"]["total_cents"]
    descs = [sheet.cell(row=r, column=3).value for r in range(2, 7)]
    assert "'=HYPERLINK(\"http://x\")" in descs  # fórmula neutralizada, nunca avaliada
    assert all(not (isinstance(c.value, str) and c.data_type == "f") for row in sheet.iter_rows() for c in row)
    assert wb["Resumo"]["A1"].value == "Relatório de despesas por categoria"
    wb.close()

    c = export_expense_report(db, data, "csv", str(out / "cat.csv"))
    raw = (out / "cat.csv").read_bytes()
    assert raw.startswith(b"\xef\xbb\xbf") and c["rows"] == 5
    rows = list(csv.reader(raw.decode("utf-8-sig").splitlines(), delimiter=";"))
    assert rows[0][10] == "valor" and len(rows) == 6
    assert sum(int(Decimal(r[10].replace(",", ".")) * 100) for r in rows[1:]) == data["summary"]["total_cents"]
    assert any(r[2].startswith("'=") for r in rows[1:]) and any(r[7] == "'@Restaurante" for r in rows[1:])
    assert any(r[10] == "-200,00" for r in rows[1:])  # número negativo preservado

    p = export_expense_report(db, ex.report_data(db, "department", "2025-03-01", "2025-03-31", ["pending"]), "pdf", str(out / "dep.pdf"))
    reader = PdfReader(str(out / "dep.pdf"))
    text = reader.pages[0].extract_text() or ""
    assert p["validated"] and "Relatório de despesas por departamento" in text and f"Página 1 de {len(reader.pages)}" in text
    assert "Gerado em" in text

    with pytest.raises(FileAccessError):
        export_expense_report(db, data, "csv", str(out / "cat.csv"))  # não sobrescreve
    before = hashlib.sha256((out / "cat.csv").read_bytes()).hexdigest()
    export_expense_report(db, data, "csv", str(out / "cat.csv"), overwrite=True)
    assert hashlib.sha256((out / "cat.csv").read_bytes()).hexdigest() == before  # determinístico
    assert len(db.query("SELECT 1 FROM operations WHERE kind = 'export'")) == 4


# ------------------------------------------------------------------------------ protocolo


@pytest.fixture
def engine(tmp_path: Path):  # type: ignore[no-untyped-def]
    e = Engine(tmp_path / "data")
    yield e
    e.close()


def test_finance_over_protocol(engine: Engine, tmp_path: Path) -> None:
    cat = engine.call("expense.registry.save", {"kind": "category", "name": "Viagens"}, req_id="c1")
    assert cat["ok"], cat
    cid = cat["result"]["id"]
    saved = engine.call(
        "expense.save",
        {"data": {"expense_date": "2025-03-10", "description": "Hotel", "amount_cents": 45_000, "category_id": cid, "supplier": "Hotel Sol"}},
        req_id="s1",
    )
    assert saved["ok"] and saved["result"]["amount_cents"] == 45_000
    eid = saved["result"]["id"]
    lst = engine.call("expense.list", {"filter": {"start": "2025-03-01"}}, req_id="l1")
    assert lst["result"]["total"] == 1 and lst["result"]["totals"]["net_cents"] == 45_000
    regs = engine.call("expense.registries", req_id="r1")["result"]
    assert regs["category"][0]["expenses"] == 1
    assert engine.call("expense.registry.delete", {"kind": "category", "id": cid}, req_id="d1")["error"]["code"] == "registry_in_use"
    assert engine.call("expense.save", {"data": {"expense_date": "2025-03-10", "description": "x", "amount_cents": 1.5}}, req_id="b1")["error"]["code"] == "invalid_params"
    assert engine.call("expense.list", {"filter": {}, "hack": 1}, req_id="b2")["error"]["code"] == "invalid_params"

    pdf = tmp_path / "nota.pdf"
    pdf.write_bytes(b"%PDF-1.4 sintetico")
    rec = engine.call("expense.receipt.add", {"expense_id": eid, "path": str(pdf)}, req_id="a1")
    assert rec["ok"] and rec["result"]["sha256"] == hashlib.sha256(pdf.read_bytes()).hexdigest()
    assert (tmp_path / "data" / "receipts" / "personal").is_dir()

    month = engine.call("expense.monthly", {"month": "2025-03", "by": "category"}, req_id="m1")["result"]
    assert month["has_previous"] is False and month["rows"][0]["change_bps"] is None
    rep = engine.call(
        "expense.report", {"by": "category", "start": "2025-03-01", "end": "2025-03-31", "format": "xlsx", "out_path": str(tmp_path / "r.xlsx")}, req_id="x1"
    )
    assert rep["ok"] and rep["result"]["validated"] and (tmp_path / "r.xlsx").exists()

    batch = engine.call("benefit.batch.save", {"competence": "2025-03", "name": "Março"}, req_id="b3")["result"]
    cmp_ = engine.call("benefit.compare", {"batch_id": batch["id"]}, req_id="c2")["result"]
    assert cmp_["total"] == 0 and cmp_["summary"]["difference_net_cents"] == 0
    cats = engine.call("benefit.category.list", req_id="c3")["result"]
    assert len(cats) == 7
    assert engine.call("benefit.compare", {"batch_id": 999}, req_id="c4")["error"]["code"] == "batch_not_found"
    deleted = engine.call("expense.delete", {"id": eid}, req_id="d2")["result"]
    assert deleted == {"deleted": True, "receipts_removed": 1, "receipts_not_removed": 0}
    assert pdf.exists()

    # Demonstração isolada: nada do ambiente pessoal aparece lá.
    assert engine.call("workspace.set", {"workspace": "demo"}, req_id="w1")["ok"]
    assert engine.call("expense.list", {}, req_id="l2")["result"]["total"] == 0
    assert engine.call("benefit.batch.list", req_id="l3")["result"] == []
