"""Simulação de uma empresa fictícia (§22): 500 funcionários em 8 departamentos, 10 mil transações,
500 benefícios, 300 despesas e 50 documentos, passando pelos serviços reais do motor.

Todos os totais são recalculados de forma independente a partir dos dados gerados aqui e comparados
com o resultado do motor em centavos exatos. Os tempos de cada etapa são impressos (rode com ``-s``).
Dados 100% sintéticos: CPFs válidos só no dígito verificador, nomes marcados como fictícios.
"""

from __future__ import annotations

import hashlib
import random
import time
from collections import Counter
from decimal import Decimal
from pathlib import Path
from typing import Any

from pypdf import PdfReader
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

from findesk.core.cancel import Progress
from findesk.demo.generator import generate
from findesk.doctools import pdf as docpdf
from findesk.finance import benefits as bn
from findesk.finance import expenses as ex
from findesk.finance.models import BenefitImportConfig, BenefitMapping, ExpenseFilter, ExpenseImportConfig, ExpenseMapping
from findesk.ingestion.reader import ReadOptions
from findesk.reconciliation.models import FeeRule, ReconConfig, SideMapping
from findesk.services import datasets, recon
from findesk.services.datasets import store_table
from findesk.services.workspace import WorkspaceManager
from findesk.transactions import query as q
from findesk.transactions import store as st
from findesk.transactions.models import SourceConfig, TxFilters

DEPARTMENTS = ["Financeiro", "Comercial", "Operações", "Tecnologia", "Pessoas", "Jurídico", "Marketing", "Logística"]
CATEGORIES = ["Hospedagem", "Transporte", "Alimentação em viagem", "Material de escritório", "Treinamento"]
MISSING = set(range(0, 500, 41))  # sem crédito de Alimentação
DIVERGENT = {i: (-1_500 if i % 2 else 2_250) for i in range(7, 500, 53)}  # crédito de Alimentação diferente


def _cpf(n: int) -> str:
    digits = f"{100_000_000 + n * 7919:09d}"[:9]
    for size in (9, 10):
        total = sum(int(digits[i]) * (size + 1 - i) for i in range(size))
        digits += str((total * 10) % 11 % 10)
    return digits


def _brl(cents: int) -> str:
    sign = "-" if cents < 0 else ""
    reais, cent = divmod(abs(cents), 100)
    return f"{sign}{reais:,}".replace(",", ".") + f",{cent:02d}"


def _cents(text: str) -> int:
    return int(Decimal(text.replace(".", "").replace(",", ".")) * 100) if text else 0


def _csv(path: Path, header: str, lines: list[str]) -> Path:
    path.write_text(header + "\n" + "\n".join(lines) + "\n", encoding="utf-8")
    return path


def _import(ws: WorkspaceManager, path: Path) -> int:
    return int(datasets.import_file(ws.db(), str(path), ReadOptions(), path.stem, Progress())["id"])


def _alim(i: int) -> int:
    return 60_000 + (i % 8) * 2_500


def _refe(i: int) -> int:
    return 35_000 + (i % 5) * 1_000


def test_company_simulation_end_to_end(tmp_path: Path) -> None:
    rng = random.Random(22)
    ws = WorkspaceManager(tmp_path / "data")
    times: dict[str, float] = {}

    def timed(name: str, fn: Any) -> Any:
        t0 = time.perf_counter()
        out = fn()
        times[name] = round(time.perf_counter() - t0, 2)
        return out

    try:
        db = ws.db()
        employees = [(_cpf(i), f"Funcionário {i:03d} (fictício)", DEPARTMENTS[i % 8]) for i in range(500)]
        assert len({c for c, _, _ in employees}) == 500
        assert Counter(d for _, _, d in employees) == dict.fromkeys(DEPARTMENTS, 62) | dict.fromkeys(DEPARTMENTS[:4], 63)

        # ------------------------------------------------------------ benefícios
        ds_b = _import(ws, _csv(tmp_path / "funcionarios.csv", "CPF;Nome;Departamento", [";".join(e) for e in employees]))
        cfg_b = BenefitImportConfig(
            kind="beneficiaries", dataset_id=ds_b, mapping=BenefitMapping(ident="CPF", name="Nome", department="Departamento")
        )
        assert timed("beneficiarios_500", lambda: bn.commit_import(db, cfg_b, False, Progress()))["imported_rows"] == 500
        batch = bn.save_batch(db, None, "2026-12", "Dezembro/2026 (simulação)")
        expected = [(c, "Alimentação", _alim(i)) for i, (c, _, _) in enumerate(employees)] + [
            (c, "Refeição", _refe(i)) for i, (c, _, _) in enumerate(employees)
        ]
        credits: list[tuple[str, str, int]] = []
        for i, (c, _, _) in enumerate(employees):
            if i not in MISSING:
                credits.append((c, "Alimentação", _alim(i) + DIVERGENT.get(i, 0)))
            credits.append((c, "Refeição", _refe(i)))
        ds_e = _import(ws, _csv(tmp_path / "previstos.csv", "CPF;Categoria;Valor", [f"{c};{k};{_brl(v)}" for c, k, v in expected]))
        ds_c = _import(
            ws,
            _csv(
                tmp_path / "creditos.csv",
                "CPF;Categoria;Valor;Data;Referencia",
                [f"{c};{k};{_brl(v)};05/12/2026;CR{n:05d}" for n, (c, k, v) in enumerate(credits)],
            ),
        )
        map_e = BenefitMapping(ident="CPF", category="Categoria", amount="Valor")
        map_c = BenefitMapping(ident="CPF", category="Categoria", amount="Valor", date="Data", reference="Referencia")
        bn.commit_import(db, BenefitImportConfig(kind="expected", dataset_id=ds_e, batch_id=batch["id"], mapping=map_e), False, Progress())
        bn.commit_import(db, BenefitImportConfig(kind="credits", dataset_id=ds_c, batch_id=batch["id"], mapping=map_c), False, Progress())
        cmp = timed("conferencia_beneficios", lambda: bn.compare(db, batch["id"], limit=5000))["summary"]
        by = {k: v["count"] for k, v in cmp["by_status"].items()}
        assert by.get("missing_credit", 0) == len(MISSING)
        assert by.get("divergent", 0) == len(DIVERGENT)
        assert by.get("ok", 0) == 1000 - len(MISSING) - len(DIVERGENT)
        assert cmp["expected_cents"] == sum(v for _, _, v in expected)
        assert cmp["credited_cents"] == sum(v for _, _, v in credits)
        assert cmp["difference_net_cents"] == sum(v for _, _, v in credits) - sum(v for _, _, v in expected)

        # ------------------------------------------------------------ despesas
        exp_rows = []
        for i in range(300):
            cents = 1_000 + i * 137 + rng.randint(0, 99)
            day = 1 + i % 28
            exp_rows.append(
                (
                    f"{day:02d}/12/2026",
                    f"Despesa simulada {i:03d}",
                    cents,
                    f"Fornecedor {i % 17} (fictício)",
                    CATEGORIES[i % 5],
                    DEPARTMENTS[i % 8],
                    employees[i][1],
                )
            )
        ds_x = _import(
            ws,
            _csv(
                tmp_path / "despesas.csv",
                "Data;Descrição;Valor;Fornecedor;Categoria;Departamento;Responsável",
                [f"{d};{desc};{_brl(v)};{f};{c};{dep};{o}" for d, desc, v, f, c, dep, o in exp_rows],
            ),
        )
        cfg_x = ExpenseImportConfig(
            dataset_id=ds_x,
            mapping=ExpenseMapping(
                date="Data",
                description="Descrição",
                amount="Valor",
                supplier="Fornecedor",
                category="Categoria",
                department="Departamento",
                owner="Responsável",
            ),
            money_style="br",
            create_missing_registries=True,
        )
        res_x = timed("despesas_300", lambda: ex.commit_import(db, cfg_x, True, Progress()))
        assert res_x["imported_rows"] == 300 and res_x["rejected_rows"] == 0 and res_x["skipped_duplicates"] == 0
        listed = ex.list_expenses(db, ExpenseFilter(), limit=500)["rows"]
        assert len(listed) == 300
        assert sum(r["amount_cents"] for r in listed) == sum(r[2] for r in exp_rows)
        per_dept: Counter[str] = Counter()
        for r in listed:
            per_dept[r["department_name"]] += r["amount_cents"]
        expected_dept: Counter[str] = Counter()
        for _, _, v, _, _, dep, _ in exp_rows:
            expected_dept[dep] += v
        assert per_dept == expected_dept

        # ------------------------------------------------------------ transações e conciliação
        data = generate(10_000, 2026)
        pay = store_table(db, data.payments, "Pagamentos (simulação)", "pag.csv", "csv", "sim-pay", Progress())
        rep = store_table(db, data.settlements, "Repasses (simulação)", "rep.csv", "csv", "sim-rep", Progress())
        cfg_r = ReconConfig(
            name="Simulação",
            left=SideMapping(
                dataset_id=pay,
                columns={"key": "id_transacao", "date": "data_pagamento", "amount": "valor_bruto", "fee": "taxa", "status": "status"},
            ),
            right=SideMapping(dataset_id=rep, columns={"key": "referencia", "date": "data_repasse", "amount": "valor_repasse"}),
            fee=FeeRule(mode="column"),
        )
        run = timed("conciliacao_10k", lambda: recon.run_reconciliation(db, cfg_r, Progress()))
        summary = run["summary"]
        assert run["status"] == "completed"
        assert sum(v["groups"] for v in summary["by_status"].values()) == summary["groups"]
        assert summary["left_records"] == 10_000 and summary["right_records"] == len(data.settlements.rows)
        assert summary["by_status"]["reconciled"]["groups"] >= data.scenario_counts["exato"]
        s_pay = timed(
            "transacoes_pagamentos",
            lambda: st.add_source(
                db,
                pay,
                None,
                "expected",
                SourceConfig(
                    mapping={
                        "identifier": "id_transacao",
                        "date": "data_pagamento",
                        "merchant": "estabelecimento",
                        "category": "forma_pagamento",
                        "amount": "valor_bruto",
                        "fee": "taxa",
                        "status": "status",
                    }
                ),
                Progress(),
            ),
        )
        s_rep = timed(
            "transacoes_repasses",
            lambda: st.add_source(
                db,
                rep,
                None,
                "settlement",
                SourceConfig(mapping={"identifier": "referencia", "date": "data_repasse", "amount": "valor_repasse"}),
                Progress(),
            ),
        )
        assert s_pay["row_count"] == 10_000 and s_pay["rejected_count"] == 0
        assert s_rep["row_count"] == len(data.settlements.rows) and s_rep["rejected_count"] == 0
        total = 10_000 + len(data.settlements.rows)
        assert q.query(db, TxFilters(), limit=1)["total"] == total
        gross_pay = sum(_cents(r[4] or "") for r in data.payments.rows)
        gross_rep = sum(_cents(r[2] or "") for r in data.settlements.rows)
        stored = db.query_one(
            "SELECT SUM(CASE WHEN role='expected' THEN amount_cents END) AS p, SUM(CASE WHEN role='settlement' THEN amount_cents END) AS r FROM tx_transactions"
        )
        assert stored is not None and (stored["p"], stored["r"]) == (gross_pay, gross_rep)
        timed("indicadores_transacoes", lambda: q.summary(db, TxFilters()))

        # ------------------------------------------------------------ documentos
        docs = tmp_path / "documentos"
        docs.mkdir()
        pages = []
        for i in range(50):
            n = 1 + i % 3
            c = canvas.Canvas(str(docs / f"nota-{i:02d}.pdf"), pagesize=A4)
            for p in range(n):
                c.drawString(72, 720, f"Nota fiscal simulada {i} — página {p + 1} (fictícia)")
                c.showPage()
            c.save()
            pages.append(n)
        before = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in docs.iterdir()}
        out = tmp_path / "saida"
        out.mkdir()
        merged = timed("unir_50_pdfs", lambda: docpdf.merge(sorted(docs.iterdir()), out, "notas-dezembro", False, Progress()))
        merged_file = next(out.glob("*.pdf"))
        assert len(PdfReader(merged_file).pages) == sum(pages) == 99  # 16 ciclos de 1+2+3 = 96, mais 1+2
        assert {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in docs.iterdir()} == before
        assert merged is not None
    finally:
        ws.close()
    print("\nTempos da simulação (s):", times)
