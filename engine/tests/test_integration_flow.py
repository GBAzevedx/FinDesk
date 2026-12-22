"""Fluxo vertical completo no motor: importar → conciliar → revisar → exportar → reabrir → persistir."""

import json
import sqlite3
from pathlib import Path

import pytest
from openpyxl import load_workbook
from pypdf import PdfReader

from findesk.core.cancel import CancelToken, Progress
from findesk.core.errors import CancelledError, FileAccessError, ValidationError
from findesk.ingestion.reader import ReadOptions
from findesk.reconciliation.models import FeeRule, ReconConfig, SideMapping
from findesk.reporting.recon_report import export_run
from findesk.services import dashboard, datasets, recon
from findesk.services.workspace import WorkspaceManager


def _import_example(ws: WorkspaceManager, fixtures_dir: Path) -> tuple[int, int]:
    db = ws.db()
    pay = datasets.import_file(db, str(fixtures_dir / "exemplo_pagamentos.csv"), ReadOptions(), None, Progress())
    rep = datasets.import_file(db, str(fixtures_dir / "exemplo_repasses.csv"), ReadOptions(), None, Progress())
    return pay["id"], rep["id"]


def _config(pay_id: int, rep_id: int) -> ReconConfig:
    return ReconConfig(
        name="Exemplo obrigatório",
        left=SideMapping(
            dataset_id=pay_id,
            columns={
                "key": "id_transacao",
                "date": "data_pagamento",
                "amount": "valor_bruto",
                "fee": "taxa",
                "counterparty": "estabelecimento",
            },
        ),
        right=SideMapping(dataset_id=rep_id, columns={"key": "referencia", "date": "data_repasse", "amount": "valor_repasse"}),
        fee=FeeRule(mode="column"),
    )


def test_inspect_suggests_mapping(fixtures_dir: Path) -> None:
    info = datasets.inspect_file(str(fixtures_dir / "exemplo_pagamentos.csv"), ReadOptions(), Progress())
    assert info["total_rows"] == 4 and info["delimiter"] == ";"
    m = info["suggested_mapping"]["L"]
    assert m["key"] == "id_transacao" and m["amount"] == "valor_bruto" and m["fee"] == "taxa"
    assert m["date"] == "data_pagamento" and m["counterparty"] == "estabelecimento"
    rm = datasets.inspect_file(str(fixtures_dir / "exemplo_repasses.csv"), ReadOptions(), Progress())["suggested_mapping"]["R"]
    assert rm == {"key": "referencia", "date": "data_repasse", "amount": "valor_repasse"}
    valor = next(p for p in info["column_profiles"] if p["name"] == "valor_bruto")
    assert valor["money_style"] == "br"


def test_full_flow(ws: WorkspaceManager, fixtures_dir: Path, tmp_path: Path) -> None:
    pay_id, rep_id = _import_example(ws, fixtures_dir)
    db = ws.db()
    run = recon.run_reconciliation(db, _config(pay_id, rep_id), Progress())
    assert run["reused"] is False
    s = run["summary"]
    assert s["left_records"] == 4 and s["right_records"] == 4 and s["groups"] == 4
    assert s["by_status"]["reconciled"]["groups"] == 1
    assert s["by_status"]["amount_mismatch"]["abs_difference_cents"] == 1000
    assert s["by_status"]["pending"]["groups"] == 1
    assert s["by_status"]["duplicate"]["groups"] == 1
    assert s["reconciled_cents"] == 9800

    # filtros e pesquisa
    page = recon.list_groups(db, run["id"], statuses=["amount_mismatch"])
    assert page["total"] == 1 and page["groups"][0]["key"] == "B"
    assert recon.list_groups(db, run["id"], search="delta")["total"] == 1
    assert recon.list_groups(db, run["id"], sort="abs_difference", descending=True)["groups"][0]["key"] == "D"

    # detalhe lado a lado
    d = next(g for g in recon.list_groups(db, run["id"])["groups"] if g["key"] == "D")
    detail = recon.get_group(db, run["id"], d["group_no"])
    assert len(detail["right_rows"]) == 2 and detail["left_rows"][0]["cells"][0] == "D"

    # revisão manual com justificativa obrigatória e auditoria
    b = page["groups"][0]
    with pytest.raises(ValidationError):
        recon.decide(db, run["id"], [b["group_no"]], "reconciled", "ok")
    res = recon.decide(db, run["id"], [b["group_no"]], "reconciled", "Diferença de R$ 10,00 confirmada como tarifa avulsa (fictício).")
    assert res["changed"] == 1 and res["summary"]["by_status"]["reconciled"]["groups"] == 2
    assert recon.get_group(db, run["id"], b["group_no"])["decisions"][0]["previous_status"] == "amount_mismatch"
    with pytest.raises(sqlite3.DatabaseError):
        db.conn.execute("UPDATE recon_decisions SET justification='alterado'")  # trilha imutável

    # reprocessamento idempotente: não duplica e preserva a decisão
    again = recon.run_reconciliation(db, _config(pay_id, rep_id), Progress())
    assert again["reused"] is True and again["id"] == run["id"]
    assert len(recon.list_runs(db)) == 1
    assert again["summary"]["by_status"]["reconciled"]["groups"] == 2

    # mesmo arquivo importado de novo também reaproveita (fingerprint por conteúdo)
    pay2, rep2 = _import_example(ws, fixtures_dir)
    assert recon.run_reconciliation(db, _config(pay2, rep2), Progress())["id"] == run["id"]

    # exportações reabertas programaticamente
    out_xlsx = tmp_path / "relatório final.xlsx"
    meta = export_run(db, run["id"], "xlsx", str(out_xlsx))
    assert meta["validated"] and out_xlsx.exists()
    wb = load_workbook(out_xlsx, read_only=True)
    # Revisão 2 do relatório: novas abas (Pendências, Estornos, Observações, Registros); as originais continuam.
    assert {"Resumo", "Resultados", "Divergências", "Decisões", "Metodologia"} <= set(wb.sheetnames)
    rows = list(wb["Resultados"].iter_rows(values_only=True))
    assert len(rows) == 5
    by_key = {r[3]: r for r in rows[1:]}
    assert by_key["B"][1] == "Conciliado" and by_key["B"][10] == -10.0
    assert by_key["C"][1] == "Pendente" and by_key["D"][1] == "Registro duplicado"
    wb.close()

    out_pdf = tmp_path / "relatório.pdf"
    export_run(db, run["id"], "pdf", str(out_pdf))
    text = "".join(p.extract_text() or "" for p in PdfReader(str(out_pdf)).pages)
    assert "Relatório de conciliação" in text and "Página 1" in text
    assert "R$ 348,00" in text  # A (98,00) + B (250,00) aceito manualmente
    assert "R$ 300,00" in text  # D: dois repasses de 150,00

    out_csv = tmp_path / "divergencias.csv"
    export_run(db, run["id"], "csv", str(out_csv))
    assert out_csv.read_text(encoding="utf-8-sig").count("\n") == 5

    # sem sobrescrita silenciosa
    with pytest.raises(FileAccessError):
        export_run(db, run["id"], "xlsx", str(out_xlsx))
    export_run(db, run["id"], "xlsx", str(out_xlsx), overwrite=True)

    # painel e histórico com dados verdadeiros
    dash = dashboard.summary(db, "all")
    assert dash["current"]["runs"] == 1 and dash["current"]["reports"] == 4 and dash["has_any_data"]
    kinds = {i["kind"] for i in dashboard.history(db)["items"]}
    assert {"import", "reconciliation", "decision", "export"} <= kinds

    # persistência após "reiniciar" o motor
    ws.close()
    ws2 = WorkspaceManager(ws.data_dir)
    assert recon.get_run(ws2.db(), run["id"])["summary"]["by_status"]["reconciled"]["groups"] == 2
    ws2.close()


def test_originals_untouched(ws: WorkspaceManager, fixtures_dir: Path) -> None:
    before = {p.name: p.read_bytes() for p in fixtures_dir.glob("*.csv")}
    pay_id, rep_id = _import_example(ws, fixtures_dir)
    recon.run_reconciliation(ws.db(), _config(pay_id, rep_id), Progress())
    assert before == {p.name: p.read_bytes() for p in fixtures_dir.glob("*.csv")}


def test_cancelled_import_leaves_no_partial_dataset(ws: WorkspaceManager, tmp_path: Path) -> None:
    p = tmp_path / "grande.csv"
    p.write_text("id;valor\n" + "".join(f"{i};1,00\n" for i in range(20_000)), encoding="utf-8")
    token = CancelToken()
    calls = {"n": 0}

    def emit(stage: str, done: int, total: int) -> None:
        calls["n"] += 1
        if stage == "Gravando registros" and done > 0:
            token.cancel()

    with pytest.raises(CancelledError):
        datasets.import_file(ws.db(), str(p), ReadOptions(), None, Progress(emit, token, min_interval=0))
    assert datasets.list_datasets(ws.db()) == []
    assert ws.db().query_one("SELECT COUNT(*) n FROM dataset_rows")["n"] == 0
    assert dashboard.history(ws.db())["items"][0]["status"] == "cancelled"


def test_interrupted_run_recovered_on_restart(ws: WorkspaceManager, fixtures_dir: Path) -> None:
    pay_id, rep_id = _import_example(ws, fixtures_dir)
    db = ws.db()
    with db.transaction() as conn:
        conn.execute(
            "INSERT INTO recon_runs(name,left_dataset_id,right_dataset_id,config_json,fingerprint,status,engine_version,created_at)"
            " VALUES ('x',?,?,'{}','fp','running','0','2025-01-01')",
            (pay_id, rep_id),
        )
    ws.close()
    ws2 = WorkspaceManager(ws.data_dir)
    assert ws2.db().query_one("SELECT status FROM recon_runs WHERE fingerprint='fp'")["status"] == "interrupted"
    ws2.close()


def test_workspaces_are_isolated(ws: WorkspaceManager, fixtures_dir: Path) -> None:
    _import_example(ws, fixtures_dir)
    ws.set_active("demo")
    assert datasets.list_datasets(ws.db()) == []
    ws.reset_demo()
    ws.set_active("personal")
    assert len(datasets.list_datasets(ws.db())) == 2  # restaurar demo nunca apaga dados pessoais
    assert (ws.data_dir / "personal.sqlite3").exists()


def test_invalid_mapping_column(ws: WorkspaceManager, fixtures_dir: Path) -> None:
    pay_id, rep_id = _import_example(ws, fixtures_dir)
    cfg = _config(pay_id, rep_id)
    cfg.left.columns["key"] = "coluna_inexistente"
    with pytest.raises(ValidationError) as exc:
        recon.run_reconciliation(ws.db(), cfg, Progress())
    assert exc.value.code == "invalid_mapping"
    assert ws.db().query_one("SELECT status FROM recon_runs")["status"] == "failed"
    assert (
        json.loads(ws.db().query_one("SELECT detail_json FROM operations WHERE kind='reconciliation'")["detail_json"])["error"]
        == "invalid_mapping"
    )


def test_suggest_from_stored_dataset(ws: WorkspaceManager, fixtures_dir: Path) -> None:
    pay_id, rep_id = _import_example(ws, fixtures_dir)
    s = datasets.suggest(ws.db(), pay_id)
    assert s["mapping"]["L"]["key"] == "id_transacao" and s["money_styles"]["valor_bruto"] == "br"
    assert datasets.suggest(ws.db(), rep_id)["mapping"]["R"]["amount"] == "valor_repasse"


def test_dashboard_uses_local_day_boundaries(ws: WorkspaceManager, fixtures_dir: Path) -> None:
    """Regressão: execução às 21h em UTC-3 (00h UTC do dia seguinte) deve contar no dia local."""
    from datetime import date

    pay, rep = _import_example(ws, fixtures_dir)
    db = ws.db()
    run = recon.run_reconciliation(db, _config(pay, rep), Progress())
    with db.transaction() as conn:
        conn.execute("UPDATE recon_runs SET created_at = ? WHERE id = ?", ("2025-12-02T00:30:00+00:00", run["id"]))
    local = dashboard.summary(db, "today", today=date(2025, 12, 1), tz_offset_minutes=-180)
    assert local["current"]["runs"] == 1 and local["current"]["reconciled_cents"] == 9800
    assert local["series"][0]["date"] == "2025-12-01"
    utc = dashboard.summary(db, "today", today=date(2025, 12, 1), tz_offset_minutes=0)
    assert utc["current"]["runs"] == 0


def test_audit_trail_cannot_be_updated_or_deleted(ws: WorkspaceManager, fixtures_dir: Path) -> None:
    pay, rep = _import_example(ws, fixtures_dir)
    db = ws.db()
    run = recon.run_reconciliation(db, _config(pay, rep), Progress())
    recon.decide(db, run["id"], [2], "reconciled", "Diferença confirmada com o extrato.")
    for sql in (
        "UPDATE recon_decisions SET justification = 'x'",
        "DELETE FROM recon_decisions",
        f"DELETE FROM recon_runs WHERE id = {run['id']}",
    ):
        with pytest.raises(sqlite3.DatabaseError, match="append-only"), db.transaction() as conn:
            conn.execute(sql)
    assert db.query_one("SELECT COUNT(*) n FROM recon_decisions")["n"] == 1


def test_reset_demo_clears_only_demo_receipts(ws: WorkspaceManager) -> None:
    root = ws.data_dir / "receipts"
    (root / "demo").mkdir(parents=True)
    (root / "personal").mkdir(parents=True)
    (root / "demo" / "a.pdf").write_bytes(b"demo")
    (root / "personal" / "b.pdf").write_bytes(b"pessoal")
    ws.reset_demo()
    assert list((root / "demo").iterdir()) == []
    assert (root / "personal" / "b.pdf").read_bytes() == b"pessoal"
