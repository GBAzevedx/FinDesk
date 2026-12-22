"""Módulo Transações: normalização, filtros, paginação, indicadores, comparação e exportação.

Todos os dados são sintéticos e gerados no próprio teste. Os indicadores esperados são
calculados de forma independente (Python puro sobre as listas de entrada), não a partir
das funções do módulo.
"""

from __future__ import annotations

import csv
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from findesk.core.cancel import CancelToken, Progress
from findesk.core.errors import CancelledError, ConflictError, ValidationError
from findesk.ingestion.reader import Table
from findesk.reconciliation.models import FeeRule, ReconConfig, SideMapping
from findesk.services import recon
from findesk.services.datasets import store_table
from findesk.services.workspace import WorkspaceManager
from findesk.storage.db import Database
from findesk.transactions import export as tx_export
from findesk.transactions import query as q
from findesk.transactions import store as st
from findesk.transactions.models import SourceConfig, TxFilters
from findesk.transactions.normalize import Normalized, Normalizer, Rejected

TODAY = date(2025, 12, 20)

PAY_COLS = ["id_transacao", "data_pagamento", "estabelecimento", "valor_bruto", "taxa", "status", "categoria"]
PAY_ROWS: list[list[Any]] = [
    ["A", "01/12/2025", "Loja Fictícia Alfa", "100,00", "2,00", "Aprovado", "Crédito"],
    ["B", "01/12/2025", "Loja Fictícia Beta", "250,00", "", "Aprovado", "Débito"],
    ["C", "02/12/2025", "Loja Fictícia Gama", "80,00", "", "Aprovado", "Pix"],
    ["D", "02/12/2025", "Loja Fictícia Delta", "150,00", "", "Aprovado", "Crédito"],
]
SET_COLS = ["referencia", "data_repasse", "valor_repasse"]
SET_ROWS: list[list[Any]] = [
    ["A", "03/12/2025", "98,00"],
    ["B", "03/12/2025", "240,00"],
    ["D", "04/12/2025", "150,00"],
    ["D", "04/12/2025", "150,00"],
]
PAY_MAP = {"identifier": "id_transacao", "date": "data_pagamento", "merchant": "estabelecimento", "amount": "valor_bruto", "fee": "taxa", "status": "status", "category": "categoria"}
SET_MAP = {"identifier": "referencia", "date": "data_repasse", "amount": "valor_repasse"}


def _cents(text: str) -> int:
    """Conversão independente do módulo (só para os valores simples deste teste)."""
    return int(Decimal(text.replace(".", "").replace(",", ".")) * 100) if text else 0


def _dataset(db: Database, cols: list[str], rows: list[list[Any]], name: str) -> int:
    return store_table(db, Table(columns=cols, rows=rows, kind="csv"), name, f"{name}.csv", "csv", f"sha-{name}-{len(rows)}", Progress())


def _add(db: Database, ds: int, role: str, mapping: dict[str, str], **kw: Any) -> dict[str, Any]:
    return st.add_source(db, ds, kw.pop("name", None), role, SourceConfig(mapping=mapping, **kw), Progress())  # type: ignore[arg-type]


def _recon(db: Database, pay: int, rep: int, **kw: Any) -> dict[str, Any]:
    cfg = ReconConfig(
        name=kw.pop("name", "A–D"),
        strategy="id_amount",
        left=SideMapping(dataset_id=pay, columns={"key": "id_transacao", "date": "data_pagamento", "amount": "valor_bruto", "fee": "taxa", "status": "status"}),
        right=SideMapping(dataset_id=rep, columns={"key": "referencia", "date": "data_repasse", "amount": "valor_repasse"}),
        fee=FeeRule(mode="column"),
        **kw,
    )
    return recon.run_reconciliation(db, cfg, Progress())


@pytest.fixture
def db(ws: WorkspaceManager) -> Database:
    return ws.db()


@pytest.fixture
def example(db: Database) -> dict[str, int]:
    pay = _dataset(db, PAY_COLS, PAY_ROWS, "pagamentos")
    rep = _dataset(db, SET_COLS, SET_ROWS, "repasses")
    run = _recon(db, pay, rep)
    s_pay = _add(db, pay, "expected", PAY_MAP, name="Pagamentos")
    s_rep = _add(db, rep, "settlement", SET_MAP, name="Repasses")
    return {"pay": pay, "rep": rep, "run": run["id"], "s_pay": s_pay["id"], "s_rep": s_rep["id"]}


# ------------------------------------------------------------------ normalização


def test_normalizer_rejects_ambiguous_and_invalid_rows() -> None:
    cols = ["id", "data", "valor", "liquido", "taxa", "situacao"]
    cfg = SourceConfig(mapping={"identifier": "id", "date": "data", "amount": "valor", "net": "liquido", "fee": "taxa", "status": "situacao"})
    n = Normalizer(cols, cfg)
    cases: list[tuple[list[Any], str | None]] = [
        (["1", "01/12/2025", "10,00", "", "", "Aprovado"], None),
        (["2", "01/12/25", "10,00", "", "", ""], "invalid_date"),  # ano com 2 dígitos
        (["3", "31/02/2025", "10,00", "", "", ""], "invalid_date"),  # inexistente
        (["4", "", "10,00", "", "", ""], "missing_date"),
        (["5", "01/12/2025", "", "", "", ""], "missing_amount"),
        (["6", "01/12/2025", "10,123", "", "", ""], "invalid_amount"),  # 3 casas
        (["7", "01/12/2025", "100.50", "", "", ""], "invalid_amount"),  # ponto decimal no estilo br
        (["8", "01/12/2025", "10,00", "abc", "", ""], "invalid_net"),
        (["9", "01/12/2025", "10,00", "", "1,2,3", ""], "invalid_fee"),
        (["10", "01/01/1850", "10,00", "", "", ""], "date_out_of_range"),
        (["11", "2025-12-01T10:30:00", "(10,00)", "", "", "ESTORNADO"], None),
        (["12", "01/12/2025", "100,00", "97,00", "2,00", ""], None),
    ]
    out = [n.normalize(i, row) for i, (row, _) in enumerate(cases)]
    for res, (_, expected) in zip(out, cases, strict=True):
        if expected is None:
            assert isinstance(res, Normalized), res
        else:
            assert isinstance(res, Rejected) and res.reason == expected, res
    rev = out[10]
    assert isinstance(rev, Normalized)
    assert rev.amount_cents == -1000 and rev.kind == "reversal" and rev.tx_time == "10:30:00" and rev.tx_date == "2025-12-01"
    mismatch = out[11]
    assert isinstance(mismatch, Normalized) and mismatch.fee_mismatch and mismatch.effective_cents == 9700
    ok = out[0]
    assert isinstance(ok, Normalized) and ok.effective_cents == 1000 and ok.kind == "normal"


def test_month_first_column_refuses_whole_source(db: Database) -> None:
    ds = _dataset(db, ["id", "data", "valor"], [["1", "03/04/2025", "1,00"], ["2", "12/25/2025", "2,00"]], "us")
    with pytest.raises(ValidationError) as e:
        _add(db, ds, "general", {"identifier": "id", "date": "data", "amount": "valor"})
    assert e.value.code == "date_order_month_first"
    src = db.query_one("SELECT status, row_count, last_error FROM tx_sources WHERE dataset_id = ?", (ds,))
    assert src is not None and src["status"] == "failed" and src["row_count"] == 0 and "date_order_month_first" in src["last_error"]
    assert db.query_one("SELECT COUNT(*) n FROM tx_transactions")["n"] == 0  # type: ignore[index]


def test_sync_stores_rejections_with_reasons_and_preview_matches(db: Database) -> None:
    rows = [["1", "01/12/2025", "10,00"], ["2", "01/12/25", "5,00"], ["3", "02/12/2025", "1,234"], ["4", "02/12/2025", "7,50"]]
    ds = _dataset(db, ["id", "data", "valor"], rows, "rej")
    cfg = SourceConfig(mapping={"identifier": "id", "date": "data", "amount": "valor"})
    prev = st.preview_source(db, ds, cfg)
    assert prev["accepted"] == 2 and prev["rejected"] == 2 and prev["error"] is None
    src = st.add_source(db, ds, None, "general", cfg, Progress())
    assert src["row_count"] == 2 and src["rejected_count"] == 2 and src["status"] == "ready" and not src["stale"]
    rej = st.list_rejections(db, src["id"], 0, 100)
    assert [(r["row_index"], r["reason"]) for r in rej["rows"]] == [(1, "invalid_date"), (2, "invalid_amount")]
    assert rej["rows"][0]["cells"] == ["2", "01/12/25", "5,00"]  # células originais exibidas
    assert "2 dígitos" in rej["rows"][0]["reason_label"]


def test_one_source_per_dataset_and_unknown_columns(db: Database) -> None:
    ds = _dataset(db, ["id", "data", "valor"], [["1", "01/12/2025", "1,00"]], "dup")
    _add(db, ds, "general", {"date": "data", "amount": "valor"})
    with pytest.raises(ConflictError):
        _add(db, ds, "general", {"date": "data", "amount": "valor"})
    other = _dataset(db, ["id", "data", "valor"], [["1", "01/12/2025", "1,00"]], "cols")
    with pytest.raises(ValidationError) as e:
        _add(db, other, "general", {"date": "data", "amount": "nao_existe"})
    assert e.value.code == "column_not_found"
    with pytest.raises(ValueError, match="obrigatórias"):
        SourceConfig(mapping={"date": "data"})


def test_resync_on_mapping_change_and_remove_keeps_dataset(db: Database, example: dict[str, int]) -> None:
    sid = example["s_rep"]
    before = q.query(db, TxFilters(source_ids=[sid]), today=TODAY)
    assert {r["category"] for r in before["rows"]} == {None}
    new_cfg = SourceConfig(mapping={**SET_MAP, "category": "referencia"})
    upd = st.update_source(db, sid, name=None, role=None, config=new_cfg, progress=Progress())
    assert upd["sync"]["accepted"] == 4 and not upd["stale"]
    after = q.query(db, TxFilters(source_ids=[sid]), today=TODAY)
    assert {r["category"] for r in after["rows"]} == {"A", "B", "D"}
    # Só o papel: não re-sincroniza.
    same = st.update_source(db, sid, name="Repasses renomeados", role="general", config=None, progress=Progress())
    assert "sync" not in same and same["role"] == "general" and same["name"] == "Repasses renomeados"
    res = st.remove_source(db, sid)
    assert res["removed_rows"] == 4
    assert db.query_one("SELECT COUNT(*) n FROM tx_transactions WHERE source_id = ?", (sid,))["n"] == 0  # type: ignore[index]
    assert db.query_one("SELECT COUNT(*) n FROM dataset_rows WHERE dataset_id = ?", (example["rep"],))["n"] == 4  # type: ignore[index]
    assert db.query_one("SELECT COUNT(*) n FROM datasets WHERE id = ?", (example["rep"],))["n"] == 1  # type: ignore[index]


def test_cancelled_resync_keeps_previous_rows(db: Database) -> None:
    """Cancelar no meio (após o 1º lote de 5.000) desfaz tudo: ficam as linhas da sincronização anterior."""
    rows = [[f"T{i}", "01/12/2025", "1,00", f"cat{i % 3}"] for i in range(12_000)]
    ds = _dataset(db, ["id", "data", "valor", "cat"], rows, "cancel")
    sid = _add(db, ds, "general", {"identifier": "id", "date": "data", "amount": "valor"})["id"]
    token = CancelToken()
    seen: list[int] = []

    def emit(stage: str, done: int, total: int) -> None:
        seen.append(done)
        if done >= st.SYNC_BATCH:
            token.cancel()

    new_cfg = SourceConfig(mapping={"identifier": "id", "date": "data", "amount": "valor", "category": "cat"})
    with pytest.raises(CancelledError):
        st.update_source(db, sid, name=None, role=None, config=new_cfg, progress=Progress(emit, token, min_interval=0))
    assert max(seen) == st.SYNC_BATCH  # cancelou no meio, não no fim
    src = st.get_source(db, sid)
    assert src["status"] == "ready" and src["row_count"] == 12_000 and src["stale"]  # mapeamento novo ainda não aplicado
    n = db.query_one("SELECT COUNT(*) n, COUNT(category) c FROM tx_transactions WHERE source_id = ?", (sid,))
    assert n is not None and n["n"] == 12_000 and n["c"] == 0
    ok = st.sync_source(db, sid, Progress())
    assert ok["sync"]["accepted"] == 12_000 and not ok["stale"]


# ------------------------------------------------------------- filtros e paginação


def _many(db: Database, n: int = 60) -> int:
    rows = []
    cats = ["Crédito", "Débito", "Pix"]
    for i in range(n):
        d = date(2025, 10, 1) + timedelta(days=i % 75)
        rows.append([f"TX{i:04d}", d.strftime("%d/%m/%Y"), f"Loja {i % 7}", f"{(i % 10) * 10 + 5},00", cats[i % 3], "Estornado" if i % 13 == 0 else "Aprovado"])
    ds = _dataset(db, ["id", "data", "loja", "valor", "categoria", "status"], rows, "many")
    src = _add(db, ds, "general", {"identifier": "id", "date": "data", "merchant": "loja", "amount": "valor", "category": "categoria", "status": "status"})
    return int(src["id"])


def test_filters_and_combinations(db: Database) -> None:
    _many(db)
    allrows = q.query(db, TxFilters(), limit=1000, today=TODAY)["rows"]
    assert len(allrows) == 60

    def ids(f: TxFilters) -> set[str]:
        return {r["identifier"] for r in q.query(db, f, limit=1000, today=TODAY)["rows"]}

    def expect(pred: Any) -> set[str]:
        return {r["identifier"] for r in allrows if pred(r)}

    assert ids(TxFilters(categories=["Pix"])) == expect(lambda r: r["category"] == "Pix")
    assert ids(TxFilters(min_cents=5000, max_cents=7500)) == expect(lambda r: 5000 <= r["amount_cents"] <= 7500)
    assert ids(TxFilters(statuses=["ESTORNADO"])) == expect(lambda r: r["status"] == "Estornado")  # sem diferença de maiúsculas
    assert ids(TxFilters(kinds=["reversal"])) == expect(lambda r: r["kind"] == "reversal")
    assert ids(TxFilters(search="loja 3")) == expect(lambda r: r["merchant"] == "Loja 3")
    assert ids(TxFilters(search="tx001")) == expect(lambda r: r["identifier"].startswith("TX001"))
    assert ids(TxFilters(recon_statuses=["none"])) == expect(lambda r: True)
    assert ids(TxFilters(recon_statuses=["reconciled"])) == set()
    nov = TxFilters(period="custom", start="2025-11-01", end="2025-11-30")
    assert ids(nov) == expect(lambda r: "2025-11-01" <= r["date"] <= "2025-11-30")
    combo = TxFilters(period="custom", start="2025-11-01", end="2025-11-30", categories=["Crédito", "Débito"], min_cents=3000, search="loja")
    want = expect(lambda r: "2025-11-01" <= r["date"] <= "2025-11-30" and r["category"] in ("Crédito", "Débito") and r["amount_cents"] >= 3000)
    assert ids(combo) == want and want
    # Mês corrente/anterior relativos a "hoje" (20/12/2025).
    assert ids(TxFilters(period="prev_month")) == expect(lambda r: r["date"].startswith("2025-11"))
    assert ids(TxFilters(period="this_month")) == expect(lambda r: "2025-12-01" <= r["date"] <= "2025-12-20")
    with pytest.raises(ValidationError):
        q.query(db, TxFilters(min_cents=10, max_cents=1), today=TODAY)
    with pytest.raises(ValidationError):
        q.query(db, TxFilters(period="custom", start="2025-12-10", end="2025-12-01"), today=TODAY)


@pytest.mark.parametrize("sort", ["amount", "date", "merchant", "category", "status", "identifier", "recon_status", "row"])
def test_pagination_is_stable_and_complete(db: Database, sort: str) -> None:
    _many(db)
    for desc in (False, True):
        seen: list[int] = []
        offset = 0
        while True:
            page = q.query(db, TxFilters(), sort=sort, descending=desc, offset=offset, limit=7, today=TODAY)
            if not page["rows"]:
                break
            seen += [r["id"] for r in page["rows"]]
            offset += 7
        assert len(seen) == 60 and len(set(seen)) == 60
        again = [r["id"] for r in q.query(db, TxFilters(), sort=sort, descending=desc, limit=60, today=TODAY)["rows"]]
        assert again == seen  # mesma ordem em páginas e numa consulta só


def test_facets_and_detail_show_original_row(db: Database, example: dict[str, int]) -> None:
    fc = q.facets(db, TxFilters())
    assert {c["label"] for c in fc["categories"]} == {"Crédito", "Débito", "Pix", "(sem categoria)"}
    assert fc["date_range"] == {"min": "2025-12-01", "max": "2025-12-04"}
    assert {s["role"] for s in fc["sources"]} == {"expected", "settlement"}
    row = q.query(db, TxFilters(search="beta"), today=TODAY)["rows"][0]
    det = q.get_transaction(db, row["id"])
    assert det["origin"]["file_name"] == "pagamentos.csv" and det["origin"]["data_row_number"] == 2 and det["origin"]["file_line"] == 3
    assert [o["value"] for o in det["original"]] == PAY_ROWS[1]
    assert {o["column"]: o["field"] for o in det["original"]}["valor_bruto"] == "amount"
    assert det["recon"]["status"] == "amount_mismatch" and det["recon"]["difference_cents"] == -1000
    assert det["origin"]["imported_at"] and det["origin"]["synced_at"]  # data da importação ≠ data da transação
    assert det["date"] == "2025-12-01"


# ------------------------------------------------------------------- indicadores


def test_kpis_example_ad_without_double_counting(db: Database, example: dict[str, int]) -> None:
    s = q.summary(db, TxFilters(period="this_month"), today=TODAY)
    cur = s["current"]
    # Cálculo independente sobre as listas de entrada.
    gross = [_cents(r[3]) for r in PAY_ROWS]
    received = [_cents(r[2]) for r in SET_ROWS]
    assert cur["volume_cents"] == sum(gross) == 58000  # só o lado esperado
    assert cur["volume_cents"] != sum(gross) + sum(received)  # o erro clássico seria 1.218,00
    assert cur["count"] == 4
    assert cur["ticket_cents"] == 14500
    assert cur["received_cents"] == sum(received) == 63800
    assert cur["pending"] == 1 and cur["pending_cents"] == _cents(PAY_ROWS[2][3]) == 8000  # C sem repasse
    assert cur["linked"] == 4 and cur["divergent"] == 2  # B (valor) e D (duplicado)
    assert cur["divergence_bps"] == 5000
    assert cur["reversals"] == 0
    assert s["warnings"] == []
    # Período anterior (11/11–30/11) sem dados: sem base, nenhuma variação calculada.
    assert s["comparison"]["status"] == "no_base"
    assert all(d["pct_bps"] is None for d in s["deltas"].values())


def test_kpis_follow_manual_decisions_and_new_runs(db: Database, example: dict[str, int]) -> None:
    groups = recon.list_groups(db, example["run"], search="b")["groups"]
    b = next(g for g in groups if g["key"] == "B")
    recon.decide(db, example["run"], [b["group_no"]], "reconciled", "Diferença explicada pelo contrato")
    cur = q.summary(db, TxFilters(), today=TODAY)["current"]
    assert cur["divergent"] == 1 and cur["divergence_bps"] == 2500
    # Nova execução (tolerância explícita de R$ 10,00) passa a ser a referência do vínculo.
    run2 = _recon(db, example["pay"], example["rep"], name="tolerância", amount_tolerance_cents=1000)
    assert run2["id"] != example["run"]
    assert st.get_source(db, example["s_pay"])["recon_run_id"] in (None, example["run"])  # ainda não revinculado
    cur2 = q.summary(db, TxFilters(), today=TODAY)["current"]
    assert st.get_source(db, example["s_pay"])["recon_run_id"] == run2["id"]
    assert cur2["divergent"] == 1  # só D (duplicado); B fica conciliado dentro da tolerância
    rows = q.query(db, TxFilters(recon_statuses=["reconciled"], source_ids=[example["s_pay"]]), today=TODAY)["rows"]
    assert {r["identifier"] for r in rows} == {"A", "B"}


def test_double_count_warning_when_roles_do_not_pair(db: Database) -> None:
    pay = _dataset(db, PAY_COLS, PAY_ROWS, "p2")
    rep = _dataset(db, SET_COLS, SET_ROWS, "r2")
    _recon(db, pay, rep)
    _add(db, pay, "general", PAY_MAP)
    _add(db, rep, "general", SET_MAP)
    s = q.summary(db, TxFilters(), today=TODAY)
    assert [w["code"] for w in s["warnings"]] == ["possible_double_count"]
    assert s["current"]["volume_cents"] == 58000 + 63800  # o aviso explica por que este número está inflado


def test_reversals_excluded_from_volume(db: Database) -> None:
    rows = [["1", "01/12/2025", "100,00", "Aprovado"], ["2", "02/12/2025", "40,00", "Estornado"], ["3", "03/12/2025", "60,00", "aprovado"]]
    ds = _dataset(db, ["id", "data", "valor", "status"], rows, "rev")
    _add(db, ds, "general", {"identifier": "id", "date": "data", "amount": "valor", "status": "status"})
    cur = q.summary(db, TxFilters(), today=TODAY)["current"]
    assert cur["volume_cents"] == 16000 and cur["count"] == 2 and cur["reversals"] == 1 and cur["reversals_cents"] == 4000
    assert cur["ticket_cents"] == 8000 and cur["divergence_bps"] is None  # sem conciliação, sem percentual
    assert cur["received_cents"] == 0


def test_period_comparison_with_base_partial_and_rounding(db: Database) -> None:
    rows = [
        ["1", "05/10/2025", "10,00"],  # antes do período anterior: base completa
        ["2", "15/11/2025", "100,00"],
        ["3", "16/11/2025", "100,00"],
        ["4", "05/12/2025", "300,00"],
    ]
    ds = _dataset(db, ["id", "data", "valor"], rows, "cmp")
    _add(db, ds, "general", {"identifier": "id", "date": "data", "amount": "valor"})
    f = TxFilters(period="custom", start="2025-12-01", end="2025-12-30")  # 30 dias; anterior 01/11–30/11
    s = q.summary(db, f, today=TODAY)
    assert s["comparison"]["period"] == {"start": "2025-11-01", "end": "2025-11-30"}
    assert s["comparison"]["status"] == "ok"
    assert s["deltas"]["volume_cents"] == {"previous": 20000, "pct_bps": 5000}  # +50,00%
    assert s["deltas"]["count"] == {"previous": 2, "pct_bps": -5000}
    assert s["deltas"]["ticket_cents"] == {"previous": 10000, "pct_bps": 20000}
    # Dados começam no meio do período anterior ⇒ base parcial, sem variação.
    f2 = TxFilters(period="custom", start="2025-11-20", end="2025-12-20")  # anterior 20/10–19/11
    db.conn.execute("DELETE FROM tx_transactions WHERE identifier = '1'")
    s2 = q.summary(db, f2, today=TODAY)
    assert s2["comparison"]["status"] == "partial_base" and s2["deltas"]["volume_cents"]["pct_bps"] is None
    assert q.summary(db, TxFilters(), today=TODAY)["comparison"]["status"] == "not_applicable"
    # Ticket médio com arredondamento meio-para-cima: 100,00 / 3 = 33,33; 0,05 / 2 → 0,03.
    ds2 = _dataset(db, ["id", "data", "valor"], [["a", "01/01/2024", "0,02"], ["b", "02/01/2024", "0,03"]], "round")
    src = _add(db, ds2, "general", {"identifier": "id", "date": "data", "amount": "valor"})
    cur = q.summary(db, TxFilters(source_ids=[src["id"]]), today=TODAY)["current"]
    assert cur["ticket_cents"] == 3  # 2,5 centavos → 3 (half-up)


# ------------------------------------------------------------------- exportação


def test_export_xlsx_csv_pdf_reopened_and_formula_safe(db: Database, tmp_path: Path) -> None:
    rows = [["=HYPERLINK(\"x\")", "01/12/2025", "@loja", "10,00"], ["0007", "02/12/2025", "Loja", "-5,50"]]
    ds = _dataset(db, ["id", "data", "loja", "valor"], rows, "exp")
    _add(db, ds, "general", {"identifier": "id", "date": "data", "merchant": "loja", "amount": "valor"})
    for kind in ("xlsx", "csv", "pdf"):
        out = tmp_path / f"tx.{kind}"
        r = tx_export.export_transactions(db, TxFilters(), kind, str(out), sort="date", descending=False, today=TODAY)
        assert r["validated"] and r["rows"] == 2 and out.exists() and r["bytes"] == out.stat().st_size
    from openpyxl import load_workbook

    wb = load_workbook(tmp_path / "tx.xlsx", read_only=True)
    sheet = list(wb["Transações"].iter_rows(values_only=True))
    wb.close()
    assert sheet[1][2] == "'=HYPERLINK(\"x\")" and sheet[1][3] == "'@loja" and sheet[2][2] == "0007"
    assert sheet[1][7] == 10.0 and sheet[2][7] == -5.5
    with (tmp_path / "tx.csv").open(encoding="utf-8-sig", newline="") as fh:
        data = list(csv.reader(fh, delimiter=";"))
    assert data[1][2] == "'=HYPERLINK(\"x\")" and data[2][7] == "-5,50" and len(data) == 3
    # Selecionadas: só os ids escolhidos.
    first = q.query(db, TxFilters(), today=TODAY)["rows"][0]["id"]
    r = tx_export.export_transactions(db, TxFilters(), "csv", str(tmp_path / "sel.csv"), ids=[first], today=TODAY)
    assert r["rows"] == 1
    # Nunca sobrescreve sem confirmação.
    with pytest.raises(Exception) as e:
        tx_export.export_transactions(db, TxFilters(), "csv", str(tmp_path / "sel.csv"), today=TODAY)
    assert getattr(e.value, "code", "") == "output_exists"
    assert db.query_one("SELECT COUNT(*) n FROM exports WHERE run_id IS NULL")["n"] == 4  # type: ignore[index]
