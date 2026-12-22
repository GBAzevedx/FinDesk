"""Desempenho com 100.000 transações sintéticas (dados fictícios do gerador de demonstração).

Mede o tempo real de sincronização e de consulta e confere os indicadores com um cálculo
independente sobre as linhas de entrada. Os tempos são impressos (rode com ``-s``) e
registrados em docs/modules/TRANSACTIONS.md. Os limites dos asserts são folgados de
propósito: servem para pegar regressões grosseiras, não para medir a máquina.
"""

from __future__ import annotations

import time
from decimal import Decimal
from pathlib import Path

from findesk.core.cancel import Progress
from findesk.demo.generator import generate
from findesk.reconciliation.models import FeeRule, ReconConfig, SideMapping
from findesk.services import recon
from findesk.services.datasets import store_table
from findesk.services.workspace import WorkspaceManager
from findesk.transactions import export as tx_export
from findesk.transactions import query as q
from findesk.transactions import store as st
from findesk.transactions.models import SourceConfig, TxFilters


def _c(text: str) -> int:
    return int(Decimal(text.replace(".", "").replace(",", ".")) * 100) if text else 0


def test_100k_sync_query_and_kpis(ws: WorkspaceManager, tmp_path: Path) -> None:
    db = ws.db()
    data = generate(100_000, 2025)
    pay = store_table(db, data.payments, "Pagamentos 100k", "pag.csv", "csv", "perf-pay", Progress())
    rep = store_table(db, data.settlements, "Repasses 100k", "rep.csv", "csv", "perf-rep", Progress())
    t: dict[str, float] = {}

    def timed(name: str, fn):  # type: ignore[no-untyped-def]
        t0 = time.perf_counter()
        out = fn()
        t[name] = time.perf_counter() - t0
        return out

    cfg = ReconConfig(
        name="perf",
        left=SideMapping(dataset_id=pay, columns={"key": "id_transacao", "date": "data_pagamento", "amount": "valor_bruto", "fee": "taxa", "status": "status"}),
        right=SideMapping(dataset_id=rep, columns={"key": "referencia", "date": "data_repasse", "amount": "valor_repasse"}),
        fee=FeeRule(mode="column"),
    )
    timed("recon_run (módulo de conciliação, referência)", lambda: recon.run_reconciliation(db, cfg, Progress()))
    s_pay = timed(
        "sync_pagamentos_100k",
        lambda: st.add_source(
            db, pay, None, "expected",
            SourceConfig(mapping={"identifier": "id_transacao", "date": "data_pagamento", "merchant": "estabelecimento", "category": "forma_pagamento", "amount": "valor_bruto", "fee": "taxa", "status": "status"}),
            Progress(),
        ),
    )
    s_rep = timed(
        "sync_repasses",
        lambda: st.add_source(db, rep, None, "settlement", SourceConfig(mapping={"identifier": "referencia", "date": "data_repasse", "amount": "valor_repasse"}), Progress()),
    )
    assert s_pay["row_count"] == len(data.payments.rows) == 100_000 and s_pay["rejected_count"] == 0
    assert s_rep["row_count"] == len(data.settlements.rows)

    total = len(data.payments.rows) + len(data.settlements.rows)
    first = timed("query_1a_pagina_data_desc", lambda: q.query(db, TxFilters(), limit=200))
    assert first["total"] == total and len(first["rows"]) == 200
    deep = timed("query_offset_profundo", lambda: q.query(db, TxFilters(), sort="amount", offset=total - 200, limit=200))
    assert len(deep["rows"]) == 200
    timed("query_busca_texto", lambda: q.query(db, TxFilters(search="aurora"), limit=200))
    combo = TxFilters(period="custom", start="2025-10-01", end="2025-10-31", min_cents=10_000, categories=["Pix simulado"], recon_statuses=["reconciled", "amount_mismatch"])
    timed("query_filtros_combinados", lambda: q.query(db, combo, limit=200))
    timed("facets", lambda: q.facets(db, TxFilters()))
    s = timed("summary_kpis", lambda: q.summary(db, TxFilters(period="custom", start="2025-10-01", end="2025-12-31")))
    t0 = time.perf_counter()
    q.summary(db, TxFilters())
    t["summary_kpis_todo_historico"] = time.perf_counter() - t0
    timed("export_csv_100k", lambda: tx_export.export_transactions(db, TxFilters(roles=["expected"]), "csv", str(tmp_path / "p.csv")))

    # Indicadores conferidos de forma independente (Python puro sobre as linhas geradas).
    cols = data.payments.columns
    i_date, i_amt, i_st = cols.index("data_pagamento"), cols.index("valor_bruto"), cols.index("status")
    in_period = [r for r in data.payments.rows if "2025-10-01" <= "-".join(reversed(str(r[i_date]).split("/"))) <= "2025-12-31"]
    normal = [r for r in in_period if str(r[i_st]).casefold() not in ("estorno", "estornado", "estornada")]
    assert s["current"]["volume_cents"] == sum(_c(str(r[i_amt])) for r in normal)
    assert s["current"]["count"] == len(normal)
    scols = data.settlements.columns
    sd, sa = scols.index("data_repasse"), scols.index("valor_repasse")
    srows = [r for r in data.settlements.rows if "2025-10-01" <= "-".join(reversed(str(r[sd]).split("/"))) <= "2025-12-31"]
    assert s["current"]["received_cents"] == sum(_c(str(r[sa])) for r in srows)
    assert s["warnings"] == []

    print("\n[transactions perf 100k] " + " · ".join(f"{k}={v * 1000:.0f} ms" for k, v in t.items()))
    assert t["sync_pagamentos_100k"] < 120
    for k in ("query_1a_pagina_data_desc", "query_offset_profundo", "query_filtros_combinados", "summary_kpis"):
        assert t[k] < 5, (k, t[k])
