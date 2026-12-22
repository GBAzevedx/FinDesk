"""Módulo Transações pelo servidor real (processo filho, JSON-lines), com os exemplos A–D."""

from __future__ import annotations

from pathlib import Path

from tests.test_protocol import Engine


def test_transactions_flow_over_protocol(tmp_path: Path, fixtures_dir: Path) -> None:
    e = Engine(tmp_path / "data")
    try:
        pay = e.call("dataset.import", {"path": str(fixtures_dir / "exemplo_pagamentos.csv")}, req_id="i1")["result"]["id"]
        rep = e.call("dataset.import", {"path": str(fixtures_dir / "exemplo_repasses.csv")}, req_id="i2")["result"]["id"]
        cfg = {
            "left": {"dataset_id": pay, "columns": {"key": "id_transacao", "date": "data_pagamento", "amount": "valor_bruto", "fee": "taxa"}},
            "right": {"dataset_id": rep, "columns": {"key": "referencia", "date": "data_repasse", "amount": "valor_repasse"}},
            "fee": {"mode": "column"},
        }
        assert e.call("recon.run", {"config": cfg}, req_id="r1")["ok"]

        sug = e.call("transactions.source.suggest", {"dataset_id": pay}, req_id="s1")["result"]
        assert sug["mapping"]["identifier"] == "id_transacao" and sug["mapping"]["date"] == "data_pagamento"
        assert sug["mapping"]["amount"] == "valor_bruto" and sug["suggested_money_style"] == "br"
        prev = e.call("transactions.source.preview", {"dataset_id": pay, "config": {"mapping": sug["mapping"]}}, req_id="p1")["result"]
        assert prev["accepted"] == 4 and prev["rejected"] == 0

        a = e.call("transactions.source.add", {"dataset_id": pay, "role": "expected", "config": {"mapping": sug["mapping"]}}, req_id="a1")
        assert a["ok"], a
        b = e.call(
            "transactions.source.add",
            {"dataset_id": rep, "role": "settlement", "config": {"mapping": {"identifier": "referencia", "date": "data_repasse", "amount": "valor_repasse"}}},
            req_id="a2",
        )
        assert b["ok"], b
        dup = e.call("transactions.source.add", {"dataset_id": rep, "role": "general", "config": {"mapping": {"date": "data_repasse", "amount": "valor_repasse"}}}, req_id="a3")
        assert dup["error"]["code"] == "tx_source_exists"

        s = e.call("transactions.summary", {"filters": {"period": "custom", "start": "2025-12-01", "end": "2025-12-31"}}, req_id="k1")["result"]
        assert s["current"]["volume_cents"] == 58000 and s["current"]["received_cents"] == 63800
        assert s["current"]["pending_cents"] == 8000 and s["current"]["divergence_bps"] == 5000
        assert s["comparison"]["status"] == "no_base"

        page = e.call("transactions.query", {"filters": {"recon_statuses": ["pending"]}, "sort": "amount"}, req_id="q1")["result"]
        assert page["total"] == 1 and page["rows"][0]["identifier"] == "C"
        det = e.call("transactions.get", {"tx_id": page["rows"][0]["id"]}, req_id="g1")["result"]
        assert det["origin"]["file_name"] == "exemplo_pagamentos.csv" and det["recon"]["status"] == "pending"

        out = tmp_path / "tx.xlsx"
        ex = e.call("transactions.export", {"kind": "xlsx", "out_path": str(out), "filters": {}}, req_id="x1")
        assert ex["ok"] and ex["result"]["validated"] and ex["result"]["rows"] == 8 and out.exists()

        bad = e.call("transactions.query", {"filters": {"recon_statuses": ["hack"]}}, req_id="q2")
        assert bad["error"]["code"] == "invalid_params"
        bad2 = e.call("transactions.query", {"sort": "amount; DROP TABLE x"}, req_id="q3")
        assert bad2["error"]["code"] == "invalid_params"

        sources = e.call("transactions.sources", {}, req_id="l1")["result"]
        assert [x["role"] for x in sources] == ["expected", "settlement"]
        rm = e.call("transactions.source.remove", {"source_id": sources[1]["id"]}, req_id="d1")["result"]
        assert rm["removed_rows"] == 4
        assert e.call("dataset.rows", {"dataset_id": rep}, req_id="d2")["result"]["total"] == 4  # conjunto original intacto
    finally:
        e.close()
