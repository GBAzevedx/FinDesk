"""Relatórios reabertos e conferidos, cenários 01 (dois XLSX) e 04 (mesma conciliação duas vezes),
observações por grupo, explicação e protocolo dos métodos novos."""

from __future__ import annotations

import csv
import sqlite3
from datetime import datetime
from decimal import Decimal
from pathlib import Path

import pytest
from openpyxl import Workbook, load_workbook
from pypdf import PdfReader

from findesk.core.cancel import Progress
from findesk.core.errors import FileAccessError, NotFoundError, ValidationError
from findesk.ingestion.reader import ReadOptions
from findesk.reconciliation.models import FeeRule, ReconConfig, SideMapping
from findesk.reporting.recon_report import CSV_HEADER, export_report
from findesk.services import datasets, recon
from findesk.services.workspace import WorkspaceManager

PAY_HEAD = ["id_transacao", "data_pagamento", "valor_bruto", "taxa", "status", "estabelecimento"]
PAY = [
    ["A", datetime(2025, 12, 1), Decimal("100.00"), Decimal("2.00"), "Aprovado", "Loja Fictícia Alfa"],
    ["B", datetime(2025, 12, 1), Decimal("250.00"), None, "Aprovado", "@SUM(A1)"],
    ["C", datetime(2025, 12, 2), Decimal("80.00"), None, "Aprovado", "Loja Fictícia Gama"],
    ["D", datetime(2025, 12, 2), Decimal("150.00"), None, "Aprovado", "Loja Fictícia Delta"],
    ["E", datetime(2025, 12, 3), Decimal("60.00"), None, "Aprovado", "Loja Fictícia Épsilon"],
    ["E", datetime(2025, 12, 4), Decimal("20.00"), None, "Estorno", "Loja Fictícia Épsilon"],
    ["F", datetime(2025, 12, 3), Decimal("40.00"), None, "Estornado", "Loja Fictícia Zeta"],
    ["007", datetime(2025, 12, 5), Decimal("10.00"), None, "Aprovado", "Loja com zero à esquerda"],
]
SET_HEAD = ["referencia", "data_repasse", "valor_repasse"]
SET = [
    ["A", datetime(2025, 12, 3), Decimal("98.00")],
    ["B", datetime(2025, 12, 3), Decimal("240.00")],
    ["D", datetime(2025, 12, 4), Decimal("150.00")],
    ["D", datetime(2025, 12, 4), Decimal("150.00")],
    ["E", datetime(2025, 12, 5), Decimal("40.00")],
    ["007", datetime(2025, 12, 6), Decimal("10.00")],
    ["X", datetime(2025, 12, 6), Decimal("5.00")],
]


def _xlsx(path: Path, head: list[str], rows: list[list[object]]) -> Path:
    wb = Workbook()
    ws = wb.active
    ws.append(head)
    for r in rows:
        ws.append(r)
    for row in ws.iter_rows(min_row=2, min_col=1, max_col=1):
        row[0].number_format = "@"
    wb.save(path)
    return path


def _setup(ws: WorkspaceManager, tmp_path: Path) -> tuple[int, int]:
    db = ws.db()
    a = datasets.import_file(db, str(_xlsx(tmp_path / "pagamentos.xlsx", PAY_HEAD, PAY)), ReadOptions(), None, Progress())
    b = datasets.import_file(db, str(_xlsx(tmp_path / "repasses.xlsx", SET_HEAD, SET)), ReadOptions(), None, Progress())
    return a["id"], b["id"]


def _config(a: int, b: int, **kw: object) -> ReconConfig:
    return ReconConfig(
        name="Cenário 01 — dois XLSX",
        left=SideMapping(
            dataset_id=a,
            columns={
                "key": "id_transacao",
                "date": "data_pagamento",
                "amount": "valor_bruto",
                "fee": "taxa",
                "status": "status",
                "counterparty": "estabelecimento",
            },
        ),
        right=SideMapping(dataset_id=b, columns={"key": "referencia", "date": "data_repasse", "amount": "valor_repasse"}),
        fee=FeeRule(mode="column"),
        **kw,  # type: ignore[arg-type]
    )


def _cents(v: object) -> int:
    return int((Decimal(repr(v)) * 100).to_integral_value())


def test_scenario_01_two_xlsx_reconcile_export_reopen(ws: WorkspaceManager, tmp_path: Path) -> None:
    a, b = _setup(ws, tmp_path)
    db = ws.db()
    run = recon.run_reconciliation(db, _config(a, b), Progress())
    s = run["summary"]
    by = s["by_status"]
    assert s["left_records"] == 8 and s["right_records"] == 7
    assert by["reconciled"]["groups"] == 3  # A, E (estorno parcial), 007
    assert by["amount_mismatch"]["net_difference_cents"] == -1000
    assert by["pending"]["groups"] == 1 and by["duplicate"]["groups"] == 1 and by["reversed"]["groups"] == 1
    assert by["unexpected"]["positive_difference_cents"] == 500
    # positivas e negativas separadas; a líquida é a soma das duas
    assert s["positive_difference_cents"] == 15000 + 500  # D recebido em dobro + X inesperado
    assert s["negative_difference_cents"] == -1000 - 8000  # B a menos + C pendente
    assert (
        s["net_difference_cents"]
        == s["positive_difference_cents"] + s["negative_difference_cents"]
        == s["actual_cents"] - s["expected_cents"]
    )
    assert s["reversal_cents"] == 2000 + 4000 and s["fee_cents"] == 200
    assert s["period"] == {"left": ["2025-12-01", "2025-12-05"], "right": ["2025-12-03", "2025-12-06"]}
    assert s["tolerance"]["amount_tolerance_cents"] == 0 and s["breakdown_available"] is True

    # chave com zero à esquerda preservada
    keys = {g["key"] for g in recon.list_groups(db, run["id"])["groups"]}
    assert "007" in keys

    out = tmp_path / "relatorio.xlsx"
    meta = export_report(db, run["id"], "xlsx", str(out))
    assert meta["validated"] and meta["checks"]["sums_checked"]
    assert meta["checks"]["records"] == {"Registros (referência)": 8, "Registros (confirmação)": 7}
    wb = load_workbook(out, read_only=True)
    assert wb.sheetnames[:5] == ["Resumo", "Resultados", "Divergências", "Pendências", "Estornos"]
    res = list(wb["Resultados"].iter_rows(values_only=True))
    assert len(res) == s["groups"] + 1
    assert sum(_cents(r[8]) for r in res[1:]) == s["expected_cents"]
    assert sum(_cents(r[9]) for r in res[1:]) == s["actual_cents"]
    assert sum(_cents(r[10]) for r in res[1:]) == s["net_difference_cents"]
    by_key = {r[3]: r for r in res[1:]}
    assert by_key["B"][6] == "'@SUM(A1)"  # proteção contra fórmula
    assert isinstance(by_key["A"][4], datetime)
    assert by_key["E"][1] == "Conciliado" and _cents(by_key["E"][19]) == 2000  # estorno parcial
    est = list(wb["Estornos"].iter_rows(values_only=True))
    assert {r[3] for r in est[1:]} == {"E", "F"}
    meth = {r[0]: r[1] for r in wb["Metodologia"].iter_rows(values_only=True) if r[0]}
    assert "ROUND_HALF_UP" in meth["Arredondamento"] and meth["Tolerância de valor"] == "Nenhuma (exato)"
    regs = list(wb["Registros (referência)"].iter_rows(values_only=True))
    assert len(regs) == 9 and regs[0][:3] == ("Nº grupo", "Situação", "Linha") and regs[1][2] == 2
    wb.close()

    pdf = tmp_path / "relatorio.pdf"
    meta = export_report(db, run["id"], "pdf", str(pdf))
    assert meta["validated"] and meta["checks"]["pages"] >= 1 and meta["checks"]["render_checked"] is False
    reader = PdfReader(str(pdf))
    text = "\n".join(p.extract_text() or "" for p in reader.pages)
    n = len(reader.pages)
    assert f"Página {n} de {n}" in text
    for needle in (
        "Resumo executivo",
        "Indicadores por situação",
        "Grupos por situação",
        "Metodologia",
        "Limitações",
        "Período das transações",
        "01/12/2025 a 05/12/2025",
    ):
        assert needle in text, needle
    assert "Nenhuma tolerância monetária" in text
    assert recon.get_run(db, run["id"])["summary"]["groups"] == s["groups"]


def test_tolerance_appears_in_summary_and_reports(ws: WorkspaceManager, tmp_path: Path) -> None:
    a, b = _setup(ws, tmp_path)
    db = ws.db()
    run = recon.run_reconciliation(db, _config(a, b, amount_tolerance_cents=1000), Progress())
    tol = run["summary"]["tolerance"]
    assert tol == {
        "amount_tolerance_cents": 1000,
        "date_tolerance_days": 0,
        "late_settlement_days": 0,
        "applied_groups": 1,
        "applied_abs_cents": 1000,
    }
    b_group = next(g for g in recon.list_groups(db, run["id"])["groups"] if g["key"] == "B")
    assert b_group["status"] == "reconciled" and b_group["reason"] == "within_tolerance"
    pdf = tmp_path / "t.pdf"
    export_report(db, run["id"], "pdf", str(pdf))
    text = "".join(p.extract_text() or "" for p in PdfReader(str(pdf)).pages)
    assert "Tolerância monetária configurada de R$ 10,00" in text
    xl = tmp_path / "t.xlsx"
    export_report(db, run["id"], "xlsx", str(xl), include_records=False)
    wb = load_workbook(xl, read_only=True)
    assert "Registros (referência)" not in wb.sheetnames
    resumo = "\n".join(str(c) for r in wb["Resumo"].iter_rows(values_only=True) for c in r if c)
    assert "Tolerância monetária configurada: R$ 10,00" in resumo
    wb.close()


@pytest.mark.parametrize(("encoding", "delimiter"), [("utf-8-sig", ";"), ("utf-8", ","), ("cp1252", "\t")])
def test_csv_encoding_and_delimiter(ws: WorkspaceManager, tmp_path: Path, encoding: str, delimiter: str) -> None:
    a, b = _setup(ws, tmp_path)
    db = ws.db()
    run = recon.run_reconciliation(db, _config(a, b), Progress())
    out = tmp_path / f"r-{encoding}.csv"
    meta = export_report(db, run["id"], "csv", str(out), csv_encoding=encoding, csv_delimiter=delimiter)
    assert meta["validated"] and meta["encoding"] == encoding and meta["checks"]["rows"] == run["summary"]["groups"]
    raw = out.read_bytes()
    assert raw.startswith(b"\xef\xbb\xbf") == (encoding == "utf-8-sig")
    with out.open(encoding="utf-8-sig" if encoding.startswith("utf") else "cp1252", newline="") as fh:
        rows = list(csv.reader(fh, delimiter=delimiter))
    assert rows[0] == CSV_HEADER
    by_key = {r[3]: r for r in rows[1:]}
    dec = "." if delimiter == "," else ","
    assert by_key["B"][10] == f"-10{dec}00" and by_key["B"][6] == "'@SUM(A1)"
    assert "Épsilon" in by_key["E"][6]


def test_cp1252_refuses_unencodable_text(ws: WorkspaceManager, tmp_path: Path) -> None:
    db = ws.db()
    a = datasets.import_file(
        db,
        str(_xlsx(tmp_path / "p.xlsx", PAY_HEAD, [["Z", datetime(2025, 1, 1), Decimal("1"), None, "", "Loja ✓"]])),
        ReadOptions(),
        None,
        Progress(),
    )
    b = datasets.import_file(
        db, str(_xlsx(tmp_path / "r.xlsx", SET_HEAD, [["Z", datetime(2025, 1, 1), Decimal("1")]])), ReadOptions(), None, Progress()
    )
    run = recon.run_reconciliation(db, _config(a["id"], b["id"]), Progress())
    out = tmp_path / "x.csv"
    with pytest.raises(ValidationError) as exc:
        export_report(db, run["id"], "csv", str(out), csv_encoding="cp1252")
    assert exc.value.code == "csv_encoding_unsupported" and not out.exists()


def test_scenario_04_same_reconciliation_twice_no_duplication(ws: WorkspaceManager, tmp_path: Path) -> None:
    a, b = _setup(ws, tmp_path)
    db = ws.db()
    first = recon.run_reconciliation(db, _config(a, b), Progress())
    groups_before = recon.list_groups(db, first["id"], limit=1000)["groups"]
    second = recon.run_reconciliation(db, _config(a, b), Progress())
    assert second["reused"] is True and second["id"] == first["id"]
    assert db.query_one("SELECT COUNT(*) n FROM recon_runs")["n"] == 1
    assert db.query_one("SELECT COUNT(*) n FROM recon_groups")["n"] == len(groups_before)
    # outra configuração ⇒ outra execução; mesma configuração com outro nome ⇒ reaproveita
    renamed = _config(a, b)
    renamed.name = "Outro nome"
    assert recon.run_reconciliation(db, renamed, Progress())["id"] == first["id"]
    other = recon.run_reconciliation(db, _config(a, b, amount_tolerance_cents=1), Progress())
    assert other["id"] != first["id"] and other["reused"] is False
    # o resultado reprocessado é idêntico ao anterior
    assert recon.list_groups(db, first["id"], limit=1000)["groups"] == groups_before


def test_running_duplicate_is_refused(ws: WorkspaceManager, tmp_path: Path) -> None:
    from findesk.core.errors import ConflictError

    a, b = _setup(ws, tmp_path)
    db = ws.db()
    run = recon.run_reconciliation(db, _config(a, b), Progress())
    with db.transaction() as conn:
        conn.execute("UPDATE recon_runs SET status='running' WHERE id=?", (run["id"],))
    with pytest.raises(ConflictError):
        recon.run_reconciliation(db, _config(a, b), Progress())
    assert db.query_one("SELECT status FROM recon_runs WHERE id=?", (run["id"],))["status"] == "running"  # não foi marcada como falha


def test_detail_explanation_lines_and_notes(ws: WorkspaceManager, tmp_path: Path) -> None:
    a, b = _setup(ws, tmp_path)
    db = ws.db()
    run = recon.run_reconciliation(db, _config(a, b), Progress())
    groups = {g["key"]: g for g in recon.list_groups(db, run["id"])["groups"]}
    d = recon.get_group(db, run["id"], groups["B"]["group_no"])
    text = " ".join(d["explanation"])
    assert "Divergência de valor" in text and "R$ 10,00 a menos" in text and "zero (exato)" in text
    assert d["left_source"]["source_name"] == "pagamentos.xlsx" and d["left_rows"][0]["line"] == 3  # cabeçalho na linha 1
    assert d["left_mapping"]["key"] == "id_transacao" and d["rule_label"] == "Identificador + valor"
    e = recon.get_group(db, run["id"], groups["E"]["group_no"])
    assert "estorno R$ 20,00" in " ".join(e["explanation"]) and e["reversal_cents"] == 2000

    with pytest.raises(ValidationError):
        recon.add_note(db, run["id"], groups["B"]["group_no"], "   ")
    with pytest.raises(NotFoundError):
        recon.add_note(db, run["id"], 9999, "nota")
    recon.add_note(db, run["id"], groups["B"]["group_no"], "Cliente informou tarifa avulsa (fictício).")
    res = recon.add_note(db, run["id"], groups["B"]["group_no"], "Segunda observação.")
    assert [n["note"] for n in res["notes"]] == ["Cliente informou tarifa avulsa (fictício).", "Segunda observação."]
    assert recon.get_group(db, run["id"], groups["B"]["group_no"])["notes"][1]["note"] == "Segunda observação."
    for sql in ("UPDATE recon_notes SET note='x'", "DELETE FROM recon_notes"):
        with pytest.raises(sqlite3.DatabaseError, match="append-only"), db.transaction() as conn:
            conn.execute(sql)
    xl = tmp_path / "n.xlsx"
    export_report(db, run["id"], "xlsx", str(xl), include_records=False)
    wb = load_workbook(xl, read_only=True)
    assert len(list(wb["Observações"].iter_rows(values_only=True))) == 3
    wb.close()


def test_decision_keeps_period_and_new_summary_fields(ws: WorkspaceManager, tmp_path: Path) -> None:
    a, b = _setup(ws, tmp_path)
    db = ws.db()
    run = recon.run_reconciliation(db, _config(a, b), Progress())
    no = next(g["group_no"] for g in recon.list_groups(db, run["id"])["groups"] if g["key"] == "B")
    res = recon.decide(db, run["id"], [no], "reconciled", "Diferença confirmada com o extrato (fictício).")
    assert res["summary"]["period"] == run["summary"]["period"] and res["summary"]["manual_decisions"] == 1
    for k in ("expected_cents", "actual_cents", "reconciled_cents", "divergent_groups", "open_groups", "divergence_abs_cents", "by_status"):
        assert k in res["summary"]  # campos lidos pelo painel e pela IA continuam


def test_export_refuses_overwrite_and_unfinished_run(ws: WorkspaceManager, tmp_path: Path) -> None:
    a, b = _setup(ws, tmp_path)
    db = ws.db()
    run = recon.run_reconciliation(db, _config(a, b), Progress())
    out = tmp_path / "x.csv"
    export_report(db, run["id"], "csv", str(out))
    with pytest.raises(FileAccessError):
        export_report(db, run["id"], "csv", str(out))
    with db.transaction() as conn:
        conn.execute("UPDATE recon_runs SET status='failed' WHERE id=?", (run["id"],))
    with pytest.raises(ValidationError):
        export_report(db, run["id"], "csv", str(tmp_path / "y.csv"))


def test_new_methods_over_protocol(tmp_path: Path) -> None:
    from tests.test_protocol import Engine

    fx = Path(__file__).resolve().parents[2] / "fixtures" / "synthetic"
    e = Engine(tmp_path / "data")
    try:
        a = e.call("dataset.import", {"path": str(fx / "exemplo_pagamentos.csv")}, req_id="i1")["result"]["id"]
        b = e.call("dataset.import", {"path": str(fx / "exemplo_repasses.csv")}, req_id="i2")["result"]["id"]
        cfg = {
            "left": {"dataset_id": a, "columns": {"key": "id_transacao", "amount": "valor_bruto", "fee": "taxa"}},
            "right": {"dataset_id": b, "columns": {"key": "referencia", "amount": "valor_repasse"}},
            "fee": {"mode": "column"},
            "split": {"one_to_many": True, "max_group_size": 3},
        }
        run = e.call("recon.run", {"config": cfg}, req_id="r1")
        assert run["ok"], run
        rid = run["result"]["id"]
        for kind in ("xlsx", "pdf", "csv"):
            r = e.call(
                "recon.export",
                {"run_id": rid, "kind": kind, "out_path": str(tmp_path / f"rel.{kind}"), "csv_delimiter": ","},
                req_id=f"x-{kind}",
            )
            assert r["ok"] and r["result"]["validated"], r
        bad = e.call(
            "recon.export", {"run_id": rid, "kind": "csv", "out_path": str(tmp_path / "z.csv"), "csv_encoding": "latin-1"}, req_id="x2"
        )
        assert bad["error"]["code"] == "invalid_params"
        note = e.call("recon.note.add", {"run_id": rid, "group_no": 1, "note": "Observação fictícia."}, req_id="n1")
        assert note["ok"] and note["result"]["notes"][0]["note"] == "Observação fictícia."
        grp = e.call("recon.group", {"run_id": rid, "group_no": 1}, req_id="g1")["result"]
        assert grp["notes"] and grp["explanation"]
    finally:
        e.close()
