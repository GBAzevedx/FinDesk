"""Exemplo obrigatório da especificação (seção 12).

Transação A: pagamento R$ 100,00, taxa R$ 2,00, repasse esperado R$ 98,00 → conciliada
Transação B: pagamento R$ 250,00, repasse R$ 240,00, sem taxa       → divergência de R$ 10,00
Transação C: pagamento R$ 80,00, nenhum repasse                      → pendente
Transação D: pagamento R$ 150,00, dois repasses idênticos            → duplicidade para revisão
"""

from findesk.reconciliation.engine import build_records, reconcile
from findesk.reconciliation.models import FeeRule, ReconConfig, SideMapping, Status

PAY_COLS = ["id_transacao", "data", "valor_bruto", "taxa", "estabelecimento"]
PAY_ROWS = [
    ["A", "01/12/2025", "100,00", "2,00", "Loja Fictícia Alfa"],
    ["B", "01/12/2025", "250,00", "", "Loja Fictícia Beta"],
    ["C", "02/12/2025", "80,00", "", "Loja Fictícia Gama"],
    ["D", "02/12/2025", "150,00", "", "Loja Fictícia Delta"],
]
SET_COLS = ["referencia", "data_repasse", "valor_repasse"]
SET_ROWS = [
    ["A", "03/12/2025", "98,00"],
    ["B", "03/12/2025", "240,00"],
    ["D", "04/12/2025", "150,00"],
    ["D", "04/12/2025", "150,00"],
]


def _config() -> ReconConfig:
    return ReconConfig(
        strategy="id_amount",
        left=SideMapping(
            dataset_id=1,
            columns={"key": "id_transacao", "date": "data", "amount": "valor_bruto", "fee": "taxa", "counterparty": "estabelecimento"},
        ),
        right=SideMapping(dataset_id=2, columns={"key": "referencia", "date": "data_repasse", "amount": "valor_repasse"}),
        fee=FeeRule(mode="column"),
    )


def _run():  # type: ignore[no-untyped-def]
    cfg = _config()
    left = build_records("L", PAY_COLS, PAY_ROWS, cfg.left, cfg)
    right = build_records("R", SET_COLS, SET_ROWS, cfg.right, cfg)
    return reconcile(left, right, cfg)


def _by_key(groups):  # type: ignore[no-untyped-def]
    return {(g.left[0].key if g.left else g.right[0].key): g for g in groups}


def test_mandatory_example_statuses() -> None:
    groups = _by_key(_run())
    assert groups["a"].status == Status.RECONCILED
    assert groups["b"].status == Status.AMOUNT_MISMATCH
    assert groups["c"].status == Status.PENDING
    assert groups["d"].status == Status.DUPLICATE


def test_mandatory_example_amounts() -> None:
    groups = _by_key(_run())
    a = groups["a"]
    assert a.expected_cents == 9800 and a.actual_cents == 9800 and a.difference_cents == 0
    b = groups["b"]
    assert b.expected_cents == 25000 and b.actual_cents == 24000
    assert b.difference_cents == -1000  # recebido R$ 10,00 a menos
    c = groups["c"]
    assert c.expected_cents == 8000 and c.right == []
    d = groups["d"]
    assert len(d.right) == 2 and d.reason == "duplicate_right"


def test_mandatory_example_every_record_once() -> None:
    groups = _run()
    left_ids = sorted(r.idx for g in groups for r in g.left)
    right_ids = sorted(r.idx for g in groups for r in g.right)
    assert left_ids == [0, 1, 2, 3]
    assert right_ids == [0, 1, 2, 3]
    assert len(groups) == 4
