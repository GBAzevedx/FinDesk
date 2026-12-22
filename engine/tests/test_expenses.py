"""Despesas corporativas: cadastros com integridade, lançamentos, duplicidade, orçamento/limites,
comprovantes (cópia sem alterar o original), comparação mensal e importação com prévia.

Somente dados sintéticos gerados no próprio teste.
"""

from __future__ import annotations

import hashlib
import sqlite3
from pathlib import Path

import pytest

from findesk.core.cancel import Progress
from findesk.core.errors import ConflictError, FileAccessError, NotFoundError, UnsupportedFileError, ValidationError
from findesk.finance import expenses as ex
from findesk.finance.models import DuplicateRule, ExpenseData, ExpenseFilter, ExpenseImportConfig, ExpenseMapping
from findesk.ingestion.reader import ReadOptions
from findesk.services import datasets
from findesk.services.workspace import WorkspaceManager


def _exp(db, **kw):  # type: ignore[no-untyped-def]
    data = {"expense_date": "2025-03-10", "description": "Almoço com cliente", "amount_cents": 10_000, "supplier": "Restaurante Sabor"}
    data.update(kw)
    return ex.save_expense(db, None, ExpenseData(**data))


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _dataset(ws: WorkspaceManager, tmp_path: Path, name: str, text: str) -> int:
    f = tmp_path / f"{name}.csv"
    f.write_text(text, encoding="utf-8")
    return int(datasets.import_file(ws.db(), str(f), ReadOptions(), name, Progress())["id"])


# ------------------------------------------------------------------------------ cadastros


def test_registry_crud_and_integrity(ws: WorkspaceManager) -> None:
    db = ws.db()
    cat = ex.save_registry(db, "category", None, "Viagens", "VIA")
    assert cat["name"] == "Viagens" and cat["usage"] == 0
    with pytest.raises(ConflictError) as e:
        ex.save_registry(db, "category", None, "  viagens ")  # nome único sem diferença de caixa
    assert e.value.code == "registry_exists"
    dept = ex.save_registry(db, "department", None, "Comercial")
    owner = ex.save_registry(db, "owner", None, "Ana Lima")
    cc = ex.save_registry(db, "cost_center", None, "CC 100")
    e1 = _exp(db, category_id=cat["id"], department_id=dept["id"], owner_id=owner["id"], cost_center_id=cc["id"])
    assert e1["category_name"] == "Viagens" and e1["owner_name"] == "Ana Lima" and e1["cost_center_name"] == "CC 100"

    for kind, item in (("category", cat), ("department", dept), ("owner", owner), ("cost_center", cc)):
        with pytest.raises(ConflictError) as e:
            ex.delete_registry(db, kind, item["id"])
        assert e.value.code == "registry_in_use"
    # Defesa em profundidade: o próprio SQLite recusa (ON DELETE RESTRICT).
    with pytest.raises(sqlite3.IntegrityError), db.transaction() as conn:
        conn.execute("DELETE FROM fin_exp_categories WHERE id = ?", (cat["id"],))

    renamed = ex.save_registry(db, "category", cat["id"], "Viagens nacionais", "VIA", active=False)
    assert renamed["active"] is False and renamed["expenses"] == 1
    assert ex.get_expense(db, e1["id"])["category_name"] == "Viagens nacionais"

    ex.delete_expense(db, ws.data_dir / "receipts" / "personal", e1["id"])
    assert ex.delete_registry(db, "category", cat["id"]) == {"deleted": True}
    with pytest.raises(NotFoundError):
        ex.delete_registry(db, "category", cat["id"])
    with pytest.raises(ValidationError):
        ex.list_registry(db, "fin_expenses; DROP TABLE x")


def test_expense_crud_filters_and_validation(ws: WorkspaceManager) -> None:
    db = ws.db()
    cat = ex.save_registry(db, "category", None, "Alimentação")
    a = _exp(db, category_id=cat["id"], payment_method="Cartão corporativo")
    b = _exp(db, expense_date="2025-03-12", description="Táxi aeroporto", amount_cents=8_850, supplier="Táxi Rápido")
    c = _exp(db, expense_date="2025-04-01", description="Estorno táxi", amount_cents=-8_850, supplier="Táxi Rápido", status="approved")
    assert a["status"] == "pending" and a["source"] == "manual" and a["receipt_count"] == 0

    upd = ex.save_expense(db, b["id"], ExpenseData(**{**{k: b[k] for k in ("expense_date", "description", "supplier")}, "amount_cents": 9_000, "status": "submitted"}))
    assert upd["amount_cents"] == 9_000 and upd["status_label"] == "Enviada"

    march = ex.list_expenses(db, ExpenseFilter(start="2025-03-01", end="2025-03-31"))
    assert march["total"] == 2 and march["totals"]["net_cents"] == 19_000
    allx = ex.list_expenses(db, ExpenseFilter(), sort="amount", descending=False)
    assert [r["id"] for r in allx["rows"]] == [c["id"], b["id"], a["id"]]
    # sinais preservados: soma das positivas, das negativas e líquida
    assert allx["totals"] == {"count": 3, "net_cents": 10_150, "positive_cents": 19_000, "negative_cents": -8_850, "without_receipt": 3}
    assert ex.list_expenses(db, ExpenseFilter(search="aeroporto"))["total"] == 1
    assert ex.list_expenses(db, ExpenseFilter(search="100%_"))["total"] == 0  # curingas escapados
    assert ex.list_expenses(db, ExpenseFilter(statuses=["approved"]))["total"] == 1
    assert ex.list_expenses(db, ExpenseFilter(category_id=cat["id"]))["total"] == 1

    assert ex.set_status(db, [a["id"], b["id"]], "approved") == {"updated": 2}
    note = ex.add_note(db, a["id"], "Conferido com a fatura")
    assert ex.get_expense(db, a["id"])["notes_log"][0]["body"] == "Conferido com a fatura"
    ex.delete_note(db, note["id"])

    with pytest.raises(ValidationError):
        _exp(db, amount_cents=0)
    with pytest.raises(ValidationError):
        _exp(db, expense_date="2025-02-31")
    with pytest.raises(ValidationError):
        _exp(db, description="   ")
    with pytest.raises(ValidationError) as e:
        _exp(db, category_id=999)
    assert e.value.code == "registry_not_found"
    with pytest.raises(ValidationError):
        ex.list_expenses(db, ExpenseFilter(), sort="amount; DROP TABLE fin_expenses")
    with pytest.raises(NotFoundError):
        ex.get_expense(db, 9999)


# ------------------------------------------------------------------------------ duplicidade


def test_duplicates_rule_is_explicit_and_never_value_only(ws: WorkspaceManager) -> None:
    db = ws.db()
    a = _exp(db, supplier="Posto Ipiranga Ltda.", amount_cents=25_000)
    b = _exp(db, supplier="POSTO  IPIRANGA LTDA", amount_cents=25_000)  # mesmo fornecedor normalizado
    _exp(db, supplier="Posto Shell", amount_cents=25_000)  # mesmo valor e data, fornecedor diferente: NÃO duplicado
    _exp(db, supplier="", amount_cents=25_000)  # sem fornecedor: não avaliado
    d = _exp(db, supplier="Posto Ipiranga Ltda.", amount_cents=25_000, expense_date="2025-03-11")  # um dia depois
    _exp(db, supplier="Posto Ipiranga Ltda.", amount_cents=25_001)  # valor diferente

    res = ex.find_duplicates(db)
    assert res["group_count"] == 1 and res["not_evaluated_no_supplier"] == 1
    assert sorted(e["id"] for e in res["groups"][0]["expenses"]) == sorted([a["id"], b["id"]])
    assert res["groups"][0]["excess_cents"] == 25_000

    ex.set_duplicate_rule(db, DuplicateRule(date_window_days=1))
    res = ex.find_duplicates(db)
    assert sorted(e["id"] for e in res["groups"][0]["expenses"]) == sorted([a["id"], b["id"], d["id"]])
    assert ex.get_expense(db, d["id"])["duplicate_of"] == sorted([a["id"], b["id"]])
    assert ex.list_expenses(db, ExpenseFilter(only_duplicates=True))["total"] == 3

    ex.set_duplicate_rule(db, DuplicateRule(date_window_days=1, match_description=True))
    _exp(db, supplier="Posto Ipiranga Ltda.", amount_cents=25_000, description="Combustível")
    assert ex.find_duplicates(db)["expense_count"] == 3  # descrição diferente fica de fora
    assert ex.get_duplicate_rule(db).match_description is True


def test_duplicate_groups_pure_chain_window() -> None:
    rule = DuplicateRule(date_window_days=2)
    items = [
        ex.DupItem("1", "2025-01-01", 100, "Fornecedor A"),
        ex.DupItem("2", "2025-01-03", 100, "fornecedor a"),
        ex.DupItem("3", "2025-01-05", 100, "Fornecedor-A"),
        ex.DupItem("4", "2025-01-09", 100, "Fornecedor A"),
        ex.DupItem("5", "2025-01-01", 100, "Fornecedor B"),
    ]
    groups, skipped = ex.duplicate_groups(items, rule)
    assert skipped == 0 and [[i.key for i in g] for g in groups] == [["1", "2", "3"]]


# ------------------------------------------------------------------------------ orçamento e limites


def test_budget_overrun_and_limits(ws: WorkspaceManager) -> None:
    db = ws.db()
    cat = ex.save_registry(db, "category", None, "Hospedagem")
    dept = ex.save_registry(db, "department", None, "Operações")
    owner = ex.save_registry(db, "owner", None, "Bruno")
    budget = ex.save_budget(db, None, "2025-03", cat["id"], None, 100_000)
    both = ex.save_budget(db, None, "2025-03", cat["id"], dept["id"], 50_000)
    with pytest.raises(ConflictError):
        ex.save_budget(db, None, "2025-03", cat["id"], None, 1)
    with pytest.raises(ValidationError):
        ex.save_budget(db, None, "2025-03", None, None, 1)
    with pytest.raises(ValidationError):
        ex.save_budget(db, None, "2025-13", cat["id"], None, 1)

    _exp(db, category_id=cat["id"], department_id=dept["id"], owner_id=owner["id"], amount_cents=60_000)
    _exp(db, category_id=cat["id"], amount_cents=50_000, expense_date="2025-03-20", supplier="Hotel B", owner_id=owner["id"])
    _exp(db, category_id=cat["id"], amount_cents=99_999, status="rejected", supplier="Hotel C")  # rejeitada não consome
    _exp(db, category_id=cat["id"], amount_cents=70_000, expense_date="2025-04-02", supplier="Hotel D")  # outro mês

    rows = {b["id"]: b for b in ex.list_budgets(db, "2025-03")}
    assert rows[budget["id"]]["spent_cents"] == 110_000 and rows[budget["id"]]["remaining_cents"] == -10_000
    assert rows[budget["id"]]["over"] is True and rows[budget["id"]]["used_bps"] == 11_000
    assert rows[both["id"]]["spent_cents"] == 60_000 and rows[both["id"]]["over"] is True

    ex.save_limit(db, None, "monthly", "owner", owner["id"], 100_000)
    ex.save_limit(db, None, "per_expense", "category", cat["id"], 55_000)
    with pytest.raises(ConflictError):
        ex.save_limit(db, None, "monthly", "owner", owner["id"], 1)
    viol = {(v["period"], v["scope"]): v for v in ex.limit_violations(db, "2025-03")}
    assert viol[("monthly", "owner")]["spent_cents"] == 110_000 and viol[("monthly", "owner")]["excess_cents"] == 10_000
    assert viol[("per_expense", "category")]["excess_cents"] == 5_000 and len(viol[("per_expense", "category")]["expense_ids"]) == 1

    alerts = ex.alerts(db, "2025-03")
    assert len(alerts["budgets_over"]) == 2 and len(alerts["limit_violations"]) == 2
    with pytest.raises(ConflictError):
        ex.delete_registry(db, "owner", owner["id"])  # em uso por limite e despesas


def test_missing_receipt_alert(ws: WorkspaceManager, tmp_path: Path) -> None:
    db = ws.db()
    a = _exp(db, amount_cents=1_000)
    _exp(db, amount_cents=2_000, supplier="Outro")
    _exp(db, amount_cents=3_000, supplier="Rejeitada", status="rejected")
    al = ex.alerts(db, "2025-03")
    assert al["missing_receipts"]["count"] == 2 and al["missing_receipts"]["total_cents"] == 3_000
    pdf = tmp_path / "nota.pdf"
    pdf.write_bytes(b"%PDF-1.4\n%sintetico\n")
    ex.add_receipt(db, ex.receipts_dir(ws.data_dir, "personal"), a["id"], str(pdf))
    al = ex.alerts(db, "2025-03")
    assert al["missing_receipts"]["count"] == 1 and al["missing_receipts"]["rows"][0]["amount_cents"] == 2_000
    assert ex.list_expenses(db, ExpenseFilter(only_missing_receipt=True))["total"] == 2  # inclui a rejeitada


# ------------------------------------------------------------------------------ comprovantes


def test_receipt_is_copied_original_untouched(ws: WorkspaceManager, tmp_path: Path) -> None:
    db = ws.db()
    exp = _exp(db)
    src_dir = tmp_path / "origem"
    src_dir.mkdir()
    original = src_dir / "Recibo Hotel.pdf"
    original.write_bytes(b"%PDF-1.4\n" + bytes(range(256)) * 40)
    before = (_sha(original), original.stat().st_size, original.stat().st_mtime_ns)
    rdir = ex.receipts_dir(ws.data_dir, "personal")

    r = ex.add_receipt(db, rdir, exp["id"], str(original))
    assert r["sha256"] == before[0] and r["byte_size"] == before[1] and r["original_name"] == "Recibo Hotel.pdf"
    assert (_sha(original), original.stat().st_size, original.stat().st_mtime_ns) == before  # original intacto
    copies = list(rdir.iterdir())
    assert len(copies) == 1 and _sha(copies[0]) == before[0] and copies[0].parent == ws.data_dir / "receipts" / "personal"
    assert ex.verify_receipt(db, rdir, r["id"]) == {"exists": True, "intact": True}
    assert ex.get_expense(db, exp["id"])["receipt_count"] == 1

    with pytest.raises(ConflictError):
        ex.add_receipt(db, rdir, exp["id"], str(original))  # mesmo arquivo na mesma despesa
    other = _exp(db, supplier="Outro")
    again = ex.add_receipt(db, rdir, other["id"], str(original))
    assert again["also_attached_to"] == [exp["id"]]  # comprovante reutilizado é sinalizado

    fake = src_dir / "falso.pdf"
    fake.write_bytes(b"\x89PNG\r\n\x1a\n...")
    with pytest.raises(UnsupportedFileError):
        ex.add_receipt(db, rdir, exp["id"], str(fake))
    txt = src_dir / "nota.txt"
    txt.write_text("x")
    with pytest.raises(UnsupportedFileError):
        ex.add_receipt(db, rdir, exp["id"], str(txt))
    with pytest.raises(FileAccessError):
        ex.add_receipt(db, rdir, exp["id"], str(src_dir / "nao_existe.pdf"))
    png = src_dir / "foto.png"
    png.write_bytes(b"\x89PNG\r\n\x1a\n" + b"\x00" * 64)
    ex.add_receipt(db, rdir, exp["id"], str(png))

    removed = ex.remove_receipt(db, rdir, r["id"])
    assert removed == {"deleted": True, "copy_removed": True}
    assert original.exists() and _sha(original) == before[0]  # remover o anexo remove só a cópia
    assert len(list(rdir.iterdir())) == 2

    res = ex.delete_expense(db, rdir, exp["id"])  # exclusão remove os anexos (cópias) da despesa
    assert res["receipts_removed"] == 1 and len(list(rdir.iterdir())) == 1
    assert original.exists() and png.exists()
    assert db.query_one("SELECT COUNT(*) AS n FROM fin_exp_receipts WHERE expense_id = ?", (exp["id"],))["n"] == 0  # type: ignore[index]


def test_receipts_and_data_are_isolated_per_workspace(ws: WorkspaceManager, tmp_path: Path) -> None:
    pdf = tmp_path / "a.pdf"
    pdf.write_bytes(b"%PDF-1.7 demo")
    personal = _exp(ws.db("personal"))
    demo = _exp(ws.db("demo"), description="Despesa fictícia")
    ex.add_receipt(ws.db("demo"), ex.receipts_dir(ws.data_dir, "demo"), demo["id"], str(pdf))
    assert not (ws.data_dir / "receipts" / "personal").exists()
    assert len(list((ws.data_dir / "receipts" / "demo").iterdir())) == 1
    assert ex.list_expenses(ws.db("personal"), ExpenseFilter())["rows"][0]["id"] == personal["id"]
    assert ex.list_expenses(ws.db("personal"), ExpenseFilter())["total"] == 1
    with pytest.raises(ValidationError):
        ex.receipts_dir(ws.data_dir, "../outro")


# ------------------------------------------------------------------------------ comparação mensal


def test_monthly_comparison_without_base_is_not_growth(ws: WorkspaceManager) -> None:
    db = ws.db()
    cat_a = ex.save_registry(db, "category", None, "A")
    cat_b = ex.save_registry(db, "category", None, "B")
    _exp(db, category_id=cat_a["id"], amount_cents=10_000, expense_date="2025-05-10")
    r = ex.monthly_comparison(db, "2025-05", "category")
    assert r["has_previous"] is False and r["previous_month"] == "2025-04"
    assert r["rows"][0]["change_bps"] is None and r["rows"][0]["base"] == "none" and r["rows"][0]["previous_cents"] is None
    assert r["totals"]["change_bps"] is None

    _exp(db, category_id=cat_a["id"], amount_cents=8_000, expense_date="2025-04-10")
    _exp(db, category_id=cat_b["id"], amount_cents=5_000, expense_date="2025-05-11", supplier="X")  # B não existia em abril
    r = ex.monthly_comparison(db, "2025-05", "category")
    rows = {x["name"]: x for x in r["rows"]}
    assert rows["A"]["change_bps"] == 2_500 and rows["A"]["delta_cents"] == 2_000  # +25,00%
    assert rows["B"]["change_bps"] is None and rows["B"]["base"] == "none" and rows["B"]["previous_cents"] == 0
    assert r["totals"]["current_cents"] == 15_000 and r["totals"]["change_bps"] == 8_750

    jan = ex.monthly_comparison(db, "2026-01", "department")
    assert jan["previous_month"] == "2025-12" and jan["rows"] == []
    ov = ex.overview(db, "2025-05")
    assert ov["count"] == 2 and ov["net_cents"] == 15_000 and ov["change_bps"] == 8_750


# ------------------------------------------------------------------------------ importação


STATEMENT = """Data;Descrição;Valor;Fornecedor;Categoria;Departamento;Responsável
05/03/2025;Hotel centro;1.250,00;Hotel Central;Hospedagem;Comercial;Ana
05/03/2025;Hotel centro (repetido);1.250,00;HOTEL CENTRAL;Hospedagem;Comercial;Ana
06/03/2025;Táxi;45,90;Táxi Rápido;Transporte;Comercial;Ana
07/03/2025;Estorno táxi;-45,90;Táxi Rápido;Transporte;Comercial;Ana
31/02/2025;Data inexistente;10,00;X;Hospedagem;Comercial;Ana
07/03/25;Ano curto;10,00;X;Hospedagem;Comercial;Ana
08/03/2025;Três casas;10,123;X;Hospedagem;Comercial;Ana
08/03/2025;;10,00;X;Hospedagem;Comercial;Ana
09/03/2025;Categoria nova;99,00;Y;Lavanderia;Comercial;Ana
10/03/2025;Já cadastrada;300,00;Papelaria Sul;Hospedagem;Comercial;Ana
"""


def test_import_preview_rejections_duplicates_and_commit(ws: WorkspaceManager, tmp_path: Path) -> None:
    db = ws.db()
    hosp = ex.save_registry(db, "category", None, "Hospedagem")
    ex.save_registry(db, "category", None, "Transporte")
    ex.save_registry(db, "department", None, "Comercial")
    ex.save_registry(db, "owner", None, "Ana")
    existing = _exp(db, expense_date="2025-03-10", description="Papel", amount_cents=30_000, supplier="Papelaria Sul", category_id=hosp["id"])
    ds = _dataset(ws, tmp_path, "extrato", STATEMENT)
    mapping = ExpenseMapping(
        date="Data", description="Descrição", amount="Valor", supplier="Fornecedor", category="Categoria", department="Departamento", owner="Responsável"
    )
    cfg = ExpenseImportConfig(dataset_id=ds, mapping=mapping, money_style="br")

    pv = ex.preview_import(db, cfg, Progress())
    assert pv["total_rows"] == 10 and pv["rejected_rows"] == 5 and pv["valid_rows"] == 5 and pv["duplicate_rows"] == 2
    reasons = {r["row"]: r["reason"] for r in pv["rejected"]}
    assert "Data inexistente" in reasons[5] and "2 dígitos" in reasons[6] and "casas decimais" in reasons[7]
    assert "Descrição vazia" in reasons[8] and "Lavanderia" in reasons[9]
    dup = {d["row"]: d["reason"] for d in pv["duplicates"]}
    assert "linha 1" in dup[2] and f"#{existing['id']}" in dup[10]
    assert pv["valid_cents"] == 125_000 + 4_590 - 4_590  # sem as duplicadas prováveis
    assert pv["already_imported"] == []

    res = ex.commit_import(db, cfg, False, Progress())
    assert res == {"import_id": res["import_id"], "imported_rows": 3, "rejected_rows": 5, "skipped_duplicates": 2, "created_registries": {}}
    imported = ex.list_expenses(db, ExpenseFilter(), sort="id", descending=False)["rows"][1:]
    assert [r["amount_cents"] for r in imported] == [125_000, 4_590, -4_590]  # sinal preservado
    assert all(r["source"] == "import" and r["status"] == "pending" and r["department_name"] == "Comercial" for r in imported)
    assert imported[0]["source_row"] == 1

    pv2 = ex.preview_import(db, cfg, Progress())
    assert pv2["already_imported"][0]["import_id"] == res["import_id"] and pv2["duplicate_rows"] == 5  # reimportar = tudo suspeito

    # cadastros ausentes só são criados com opção explícita (e aparecem na prévia)
    cfg2 = ExpenseImportConfig(dataset_id=ds, mapping=mapping, money_style="br", create_missing_registries=True, invert_sign=True)
    pv3 = ex.preview_import(db, cfg2, Progress())
    assert pv3["to_create"] == {"category": ["Lavanderia"]}
    res3 = ex.commit_import(db, cfg2, True, Progress())
    assert res3["created_registries"] == {"category": ["Lavanderia"]} and res3["imported_rows"] == 6
    lav = next(r for r in ex.list_registry(db, "category") if r["name"] == "Lavanderia")
    assert lav["expenses"] == 1
    assert ex.list_expenses(db, ExpenseFilter(category_id=lav["id"]))["rows"][0]["amount_cents"] == -9_900  # invert_sign
    hist = db.query("SELECT kind, status, title FROM operations WHERE kind = 'expense_import'")
    assert len(hist) == 2 and all(h["status"] == "completed" for h in hist)


def test_import_refuses_month_first_dates_and_bad_mapping(ws: WorkspaceManager, tmp_path: Path) -> None:
    db = ws.db()
    ds = _dataset(ws, tmp_path, "us", "Date;Desc;Amount\n03/04/2025;A;10,00\n12/25/2025;B;20,00\n")
    cfg = ExpenseImportConfig(dataset_id=ds, mapping=ExpenseMapping(date="Date", description="Desc", amount="Amount"), money_style="br")
    with pytest.raises(ValidationError) as e:
        ex.preview_import(db, cfg, Progress())
    assert e.value.code == "date_order_month_first"
    bad = ExpenseImportConfig(dataset_id=ds, mapping=ExpenseMapping(date="Nope", description="Desc", amount="Amount"), money_style="br")
    with pytest.raises(ValidationError) as e:
        ex.preview_import(db, bad, Progress())
    assert e.value.code == "unknown_column"
    # Estilo americano explícito: 1,234.50 só é aceito quando o usuário escolhe "us".
    ds2 = _dataset(ws, tmp_path, "us2", "Data;Desc;Valor;Fornecedor\n03/04/2025;A;1,234.50;F\n")
    cfg_br = ExpenseImportConfig(dataset_id=ds2, mapping=ExpenseMapping(date="Data", description="Desc", amount="Valor"), money_style="br")
    assert ex.preview_import(db, cfg_br, Progress())["rejected_rows"] == 1
    cfg_us = cfg_br.model_copy(update={"money_style": "us"})
    pv = ex.preview_import(db, cfg_us, Progress())
    assert pv["valid_rows"] == 1 and pv["valid"][0]["amount_cents"] == 123_450
