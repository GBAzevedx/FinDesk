"""Propriedades da conferência previsto × realizado (hypothesis).

1. Toda linha prevista e todo crédito aparecem em exatamente um resultado.
2. Somas: previsto/creditado dos resultados = somas das entradas; diferença líquida =
   creditado − previsto = positivas + negativas; por departamento e por categoria também batem.
3. Determinismo: mesma entrada (em qualquer ordem) ⇒ mesma saída.
4. Situações coerentes com as quantidades de linhas da chave.
"""

from __future__ import annotations

import random

from hypothesis import given, settings
from hypothesis import strategies as st

from findesk.finance.benefits import Line, classify, summarize
from findesk.finance.common import signed_totals

IDENTS = [f"{i:011d}" for i in range(1, 9)]
CATS = [1, 2, 3]

line_st = st.tuples(st.sampled_from(IDENTS), st.sampled_from(CATS), st.integers(min_value=-500_000, max_value=500_000).filter(lambda v: v != 0))


@st.composite
def scenario(draw: st.DrawFn) -> tuple[list[Line], list[Line], set[str]]:
    exp = draw(st.lists(line_st, max_size=40))
    cred = draw(st.lists(line_st, max_size=40))
    registered = set(draw(st.lists(st.sampled_from(IDENTS), max_size=len(IDENTS), unique=True)))
    expected = [Line(n, i, c, v) for n, (i, c, v) in enumerate(exp)]
    credits = [Line(10_000 + n, i, c, v) for n, (i, c, v) in enumerate(cred)]
    return expected, credits, registered


@settings(max_examples=300, deadline=None)
@given(scenario())
def test_every_line_in_exactly_one_result_and_sums_match(data: tuple[list[Line], list[Line], set[str]]) -> None:
    expected, credits, registered = data
    results = classify(expected, credits, registered)

    seen_e = [i for r in results for i in r.expected_ids]
    seen_c = [i for r in results for i in r.credit_ids]
    assert sorted(seen_e) == sorted(x.id for x in expected)  # exatamente uma vez
    assert sorted(seen_c) == sorted(x.id for x in credits)
    assert len({(r.ident, r.category_id) for r in results}) == len(results)

    assert sum(r.expected_cents for r in results) == sum(x.amount_cents for x in expected)
    assert sum(r.credited_cents for r in results) == sum(x.amount_cents for x in credits)
    totals = signed_totals(r.difference_cents for r in results)
    assert totals["net_cents"] == sum(x.amount_cents for x in credits) - sum(x.amount_cents for x in expected)
    assert totals["positive_cents"] >= 0 >= totals["negative_cents"]
    assert totals["positive_cents"] + totals["negative_cents"] == totals["net_cents"]

    for r in results:
        ne, nc = len(r.expected_ids), len(r.credit_ids)
        assert ne + nc >= 1
        if r.status == "ok":
            assert ne == nc == 1 and r.difference_cents == 0 and r.registered
        elif r.status == "divergent":
            assert ne == nc == 1 and r.difference_cents != 0
        elif r.status == "missing_credit":
            assert ne == 1 and nc == 0 and r.difference_cents == -r.expected_cents
        elif r.status == "unexpected_credit":
            assert ne == 0 and nc == 1 and r.registered
        elif r.status == "duplicate_payment":
            assert nc > 1 and ne <= 1
        elif r.status == "duplicate_expected":
            assert ne > 1
        else:
            assert r.status == "unregistered_credit" and nc >= 1 and not r.registered

    dept_of = {i: f"D{int(i) % 3}" for i in IDENTS}
    s = summarize(results, dept_of, {1: "A", 2: "B", 3: "C"})
    assert sum(v["count"] for v in s["by_status"].values()) == len(results) == s["keys"]
    assert sum(v["difference_cents"] for v in s["by_status"].values()) == s["difference_net_cents"]
    for groups in (s["by_department"], s["by_category"]):
        assert sum(g["keys"] for g in groups) == len(results)
        assert sum(g["expected_cents"] for g in groups) == s["expected_cents"]
        assert sum(g["credited_cents"] for g in groups) == s["credited_cents"]
        assert sum(g["difference_positive_cents"] for g in groups) == s["difference_positive_cents"]
        assert sum(g["difference_negative_cents"] for g in groups) == s["difference_negative_cents"]
        for g in groups:
            assert g["difference_net_cents"] == g["credited_cents"] - g["expected_cents"]


@settings(max_examples=100, deadline=None)
@given(scenario(), st.randoms(use_true_random=False))
def test_classification_is_order_independent(data: tuple[list[Line], list[Line], set[str]], rnd: random.Random) -> None:
    expected, credits, registered = data
    a = classify(expected, credits, registered)
    e2, c2 = list(expected), list(credits)
    rnd.shuffle(e2)
    rnd.shuffle(c2)
    b = classify(e2, c2, registered)
    assert [(r.ident, r.category_id, r.status, r.expected_cents, r.credited_cents, sorted(r.expected_ids), sorted(r.credit_ids)) for r in a] == [
        (r.ident, r.category_id, r.status, r.expected_cents, r.credited_cents, sorted(r.expected_ids), sorted(r.credit_ids)) for r in b
    ]
