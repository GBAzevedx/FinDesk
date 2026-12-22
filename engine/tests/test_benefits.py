"""Benefícios empresariais: cenário sintético obrigatório de 500 beneficiários em 8 departamentos,
com inconsistências conhecidas, conferido em contagens e somas exatas (centavos) calculadas de
forma independente no próprio teste. Também: importações com rejeições, máscara de CPF,
comparação de lotes, integridade e exportações reabertas.
"""

from __future__ import annotations

import csv
import json
from collections import Counter
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path

import pytest
from openpyxl import load_workbook
from pypdf import PdfReader

from findesk.core.cancel import Progress
from findesk.core.errors import ConflictError, ValidationError
from findesk.finance import benefits as bn
from findesk.finance.common import cpf_check_digits_ok, mask_ident, parse_ident
from findesk.finance.models import BenefitImportConfig, BenefitMapping
from findesk.finance.reports import export_benefit_report
from findesk.ingestion.reader import ReadOptions
from findesk.services import datasets
from findesk.services.workspace import WorkspaceManager

DEPTS = ["Financeiro", "Comercial", "Operações", "TI", "RH", "Jurídico", "Marketing", "Logística"]
MISSING = list(range(10, 19))  # 9 previstos sem crédito (Alimentação)
DIVERGENT = dict(zip(range(20, 31), [100, -100, 1, -1, 2_500, -2_500, 12_345, -999, 50, -50, 7], strict=True))  # 11
DUP_PAY = list(range(40, 54, 2))  # 7 créditos de Refeição em dobro
DUP_EXPECTED = [70, 71]  # previsão de Alimentação repetida
UNEXPECTED = [61, 63, 65]  # Refeição creditada sem previsão (ímpares não têm Refeição)
UNREGISTERED = list(range(1001, 1006))  # 5 CPFs válidos fora do cadastro


def cpf(base9: str) -> str:
    digits = base9
    for n in (9, 10):
        total = sum(int(digits[i]) * (n + 1 - i) for i in range(n))
        digits += str((total * 10) % 11 % 10)
    assert cpf_check_digits_ok(digits)
    return digits


def fmt_brl(cents: int) -> str:
    sign = "-" if cents < 0 else ""
    reais, cent = divmod(abs(cents), 100)
    return f"{sign}{reais:,}".replace(",", ".") + f",{cent:02d}"


def alim(i: int) -> int:
    return 50_000 + (i % 10) * 1_000


def refe(i: int) -> int:
    return 30_000 + (i % 5) * 500


@dataclass
class Scenario:
    benefs: list[tuple[str, str, str]] = field(default_factory=list)
    expected: list[tuple[str, str, int]] = field(default_factory=list)
    credits: list[tuple[str, str, int]] = field(default_factory=list)
    dept_of_i: dict[int, str] = field(default_factory=dict)


def build() -> Scenario:
    s = Scenario()
    for i in range(1, 501):
        c = cpf(f"{i:09d}")  # todos com zeros à esquerda
        s.benefs.append((c, f"Pessoa {i:03d}", DEPTS[i % 8]))
        s.dept_of_i[i] = DEPTS[i % 8]
        s.expected.append((c, "Alimentação", alim(i)))
        if i % 2 == 0:
            s.expected.append((c, "Refeição", refe(i)))
        if i in DUP_EXPECTED:
            s.expected.append((c, "Alimentação", alim(i)))
        # créditos
        if i not in MISSING:
            s.credits.append((c, "Alimentação", alim(i) + DIVERGENT.get(i, 0)))
        if i % 2 == 0:
            s.credits.append((c, "Refeição", refe(i)))
            if i in DUP_PAY:
                s.credits.append((c, "Refeição", refe(i)))
        if i in UNEXPECTED:
            s.credits.append((c, "Refeição", 30_000))
    for j in UNREGISTERED:
        s.credits.append((cpf(f"{j:09d}"), "Alimentação", 40_000))
    return s


def _write(tmp_path: Path, name: str, header: str, lines: list[str]) -> Path:
    p = tmp_path / f"{name}.csv"
    p.write_text(header + "\n" + "\n".join(lines) + "\n", encoding="utf-8")
    return p


def _import_ds(ws: WorkspaceManager, path: Path) -> int:
    return int(datasets.import_file(ws.db(), str(path), ReadOptions(), path.stem, Progress())["id"])


def _punct(c: str) -> str:
    return f"{c[:3]}.{c[3:6]}.{c[6:9]}-{c[9:]}"


def load_scenario(ws: WorkspaceManager, tmp_path: Path, s: Scenario) -> tuple[int, dict[str, int]]:
    db = ws.db()
    # metade com pontuação, metade só dígitos: os dois viram o mesmo identificador
    b_lines = [f"{_punct(c) if n % 2 else c};{name};{dept}" for n, (c, name, dept) in enumerate(s.benefs)]
    ds_b = _import_ds(ws, _write(tmp_path, "beneficiarios", "CPF;Nome;Departamento", b_lines))
    cfg_b = BenefitImportConfig(kind="beneficiaries", dataset_id=ds_b, mapping=BenefitMapping(ident="CPF", name="Nome", department="Departamento"))
    pv = bn.preview_import(db, cfg_b, Progress())
    assert pv["valid_rows"] == 500 and pv["rejected_rows"] == 0
    assert bn.commit_import(db, cfg_b, False, Progress())["imported_rows"] == 500

    batch = bn.save_batch(db, None, "2025-03", "Março/2025")
    ds_e = _import_ds(ws, _write(tmp_path, "previstos", "CPF;Categoria;Valor", [f"{c};{cat};{fmt_brl(v)}" for c, cat, v in s.expected]))
    cfg_e = BenefitImportConfig(kind="expected", dataset_id=ds_e, batch_id=batch["id"], mapping=BenefitMapping(ident="CPF", category="Categoria", amount="Valor"))
    res_e = bn.commit_import(db, cfg_e, False, Progress())
    assert res_e["imported_rows"] == len(s.expected) and res_e["rejected_rows"] == 0

    valid_cpf = s.benefs[0][0]
    bad_cpf = valid_cpf[:-1] + str((int(valid_cpf[-1]) + 1) % 10)
    bad_lines = [
        f"{bad_cpf};Alimentação;10,00;05/03/2025;X1",  # dígito verificador inválido
        f"{valid_cpf};Alimentação;abc;05/03/2025;X2",  # valor inválido
        f"{valid_cpf};Alimentação;10,123;05/03/2025;X3",  # 3 casas decimais
        f"{valid_cpf};Saúde;10,00;05/03/2025;X4",  # categoria inexistente
        f"{valid_cpf};Alimentação;10,00;31/02/2025;X5",  # data inexistente
    ]
    c_lines = [f"{c};{cat};{fmt_brl(v)};05/03/2025;CR{n:05d}" for n, (c, cat, v) in enumerate(s.credits)] + bad_lines
    ds_c = _import_ds(ws, _write(tmp_path, "creditos", "CPF;Categoria;Valor;Data;Referencia", c_lines))
    cfg_c = BenefitImportConfig(
        kind="credits", dataset_id=ds_c, batch_id=batch["id"], mapping=BenefitMapping(ident="CPF", category="Categoria", amount="Valor", date="Data", reference="Referencia")
    )
    pv_c = bn.preview_import(db, cfg_c, Progress())
    assert pv_c["rejected_rows"] == 5 and pv_c["valid_rows"] == len(s.credits)
    assert pv_c["unregistered"] == len(UNREGISTERED) and pv_c["file_duplicates"] == len(DUP_PAY)
    res_c = bn.commit_import(db, cfg_c, False, Progress())
    assert res_c["imported_rows"] == len(s.credits)
    with pytest.raises(ConflictError):
        bn.commit_import(db, cfg_c, False, Progress())  # reimportar créditos exige confirmação explícita
    return batch["id"], {"benef": ds_b, "expected": ds_e, "credits": ds_c}


def test_scenario_500_beneficiaries_exact_counts_and_cents(ws: WorkspaceManager, tmp_path: Path) -> None:
    s = build()
    batch_id, _ = load_scenario(ws, tmp_path, s)
    db = ws.db()
    out = bn.compare(db, batch_id, limit=5000)
    summary = out["summary"]

    # ---- esperado calculado de forma independente (a partir das injeções conhecidas)
    total_keys = 500 + 250 + len(UNEXPECTED) + len(UNREGISTERED)
    expected_counts = {
        "missing_credit": len(MISSING),
        "divergent": len(DIVERGENT),
        "duplicate_payment": len(DUP_PAY),
        "duplicate_expected": len(DUP_EXPECTED),
        "unexpected_credit": len(UNEXPECTED),
        "unregistered_credit": len(UNREGISTERED),
    }
    expected_counts["ok"] = total_keys - sum(expected_counts.values())
    diff_by_status = {
        "ok": 0,
        "missing_credit": -sum(alim(i) for i in MISSING),
        "divergent": sum(DIVERGENT.values()),
        "duplicate_payment": sum(refe(i) for i in DUP_PAY),
        "duplicate_expected": -sum(alim(i) for i in DUP_EXPECTED),
        "unexpected_credit": 30_000 * len(UNEXPECTED),
        "unregistered_credit": 40_000 * len(UNREGISTERED),
    }
    positive = sum(d for d in DIVERGENT.values() if d > 0) + diff_by_status["duplicate_payment"] + diff_by_status["unexpected_credit"] + diff_by_status["unregistered_credit"]
    negative = sum(d for d in DIVERGENT.values() if d < 0) + diff_by_status["missing_credit"] + diff_by_status["duplicate_expected"]
    total_expected = sum(v for _, _, v in s.expected)
    total_credited = sum(v for _, _, v in s.credits)

    assert summary["keys"] == total_keys == out["total"] == 758
    assert {k: v["count"] for k, v in summary["by_status"].items()} == expected_counts
    assert expected_counts["ok"] == 721
    assert {k: v["difference_cents"] for k, v in summary["by_status"].items()} == diff_by_status
    assert summary["expected_cents"] == total_expected and summary["credited_cents"] == total_credited
    assert summary["expected_lines"] == len(s.expected) and summary["credit_lines"] == len(s.credits)
    assert summary["difference_positive_cents"] == positive
    assert summary["difference_negative_cents"] == negative
    assert summary["difference_net_cents"] == positive + negative == total_credited - total_expected
    assert summary["difference_abs_cents"] == positive - negative
    assert summary["inconsistent"] == total_keys - expected_counts["ok"] == 37
    assert summary["registered_without_expected"] == 0

    # ---- divergentes: diferença em centavos com sinal, por beneficiário
    divergent_rows = [r for r in out["rows"] if r["status"] == "divergent"]
    assert sorted(r["difference_cents"] for r in divergent_rows) == sorted(DIVERGENT.values())
    for r in divergent_rows:
        assert r["abs_difference_cents"] == abs(r["difference_cents"]) and r["category"] == "Alimentação"

    # ---- por departamento (independente): inconsistências por i → departamento
    incons_by_dept: Counter[str] = Counter()
    for group in (MISSING, list(DIVERGENT), DUP_PAY, DUP_EXPECTED, UNEXPECTED):
        for i in group:
            incons_by_dept[s.dept_of_i[i]] += 1
    incons_by_dept["Sem cadastro"] += len(UNREGISTERED)
    got = {d["name"]: d for d in summary["by_department"]}
    assert {k: v["inconsistent"] for k, v in got.items() if v["inconsistent"]} == dict(incons_by_dept)
    assert len([d for d in got if d != "Sem cadastro"]) == 8
    exp_by_dept: Counter[str] = Counter()
    dept_of_cpf = {c: d for c, _, d in s.benefs}
    for c, _, v in s.expected:
        exp_by_dept[dept_of_cpf[c]] += v
    assert {k: v["expected_cents"] for k, v in got.items() if k != "Sem cadastro"} == dict(exp_by_dept)
    for d in got.values():
        assert d["difference_net_cents"] == d["credited_cents"] - d["expected_cents"]
        assert d["difference_positive_cents"] + d["difference_negative_cents"] == d["difference_net_cents"]
    # ---- por categoria
    cats = {c["name"]: c for c in summary["by_category"]}
    assert cats["Alimentação"]["expected_cents"] == sum(v for _, cat, v in s.expected if cat == "Alimentação")
    assert cats["Refeição"]["credited_cents"] == sum(v for _, cat, v in s.credits if cat == "Refeição")

    # ---- privacidade: nenhum CPF completo sai na conferência mascarada nem no histórico
    blob = json.dumps(out, ensure_ascii=False)
    all_cpfs = [c for c, _, _ in s.benefs] + [cpf(f"{j:09d}") for j in UNREGISTERED]
    assert not any(c in blob for c in all_cpfs)
    assert all(r["ident"].startswith("***.") and r["ident"].endswith("-**") for r in out["rows"])
    hist = json.dumps([dict(r) for r in db.query("SELECT title, detail_json FROM operations")], ensure_ascii=False)
    assert not any(c in hist for c in all_cpfs)
    revealed = bn.compare(db, batch_id, statuses=["unregistered_credit"], reveal=True)
    assert revealed["total"] == 5 and all(len(r["ident"]) == 14 and "*" not in r["ident"] for r in revealed["rows"])

    # ---- filtros
    assert bn.compare(db, batch_id, statuses=["missing_credit"])["total"] == len(MISSING)
    assert bn.compare(db, batch_id, search="Pessoa 021")["total"] == 1
    assert bn.compare(db, batch_id, department="Sem cadastro")["total"] == 5


def test_ident_text_leading_zeros_and_masking(ws: WorkspaceManager, tmp_path: Path) -> None:
    c = cpf("000000191")
    assert c.startswith("000")
    assert parse_ident(_punct(c), "cpf") == (c, None)
    assert parse_ident(Decimal(c), "cpf")[1] is not None  # numérico do Excel perdeu zeros: rejeitado
    assert parse_ident("12345678900", "cpf")[1] is not None  # dígito inválido
    assert parse_ident("111.111.111-11", "cpf")[1] is not None  # repetido
    assert parse_ident("  0042 ", "matricula") == ("0042", None)
    assert mask_ident("12345678909", "cpf") == "***.456.789-**"
    ds = _import_ds(ws, _write(tmp_path, "matriculas", "Matricula;Nome", ["0042;A", "0042;B", "7;C", ";D"]))
    cfg = BenefitImportConfig(kind="beneficiaries", dataset_id=ds, ident_kind="matricula", mapping=BenefitMapping(ident="Matricula", name="Nome"))
    pv = bn.preview_import(ws.db(), cfg, Progress())
    assert pv["valid_rows"] == 2 and pv["rejected_rows"] == 2 and pv["file_duplicates"] == 1
    bn.commit_import(ws.db(), cfg, False, Progress())
    rows = bn.list_beneficiaries(ws.db())["rows"]
    assert sorted(r["ident"] for r in rows) == ["0042", "7"]
    # reimportar atualiza só os campos mapeados; não duplica
    cfg2 = BenefitImportConfig(kind="beneficiaries", dataset_id=ds, ident_kind="matricula", mapping=BenefitMapping(ident="Matricula"))
    assert bn.preview_import(ws.db(), cfg2, Progress())["updates"] == 2
    bn.commit_import(ws.db(), cfg2, True, Progress())
    assert sorted(r["name"] for r in bn.list_beneficiaries(ws.db())["rows"]) == ["A", "C"]


def test_categories_batches_integrity(ws: WorkspaceManager, tmp_path: Path) -> None:
    db = ws.db()
    names = [c["name"] for c in bn.list_categories(db)]
    assert names == ["Alimentação", "Refeição", "Mobilidade", "Cultura", "Premiação", "Benefícios flexíveis", "Outras"]
    cult = next(c for c in bn.list_categories(db) if c["name"] == "Cultura")
    assert bn.save_category(db, cult["id"], "Cultura e lazer", True, 4)["name"] == "Cultura e lazer"
    with pytest.raises(ConflictError):
        bn.save_category(db, None, "mobilidade")
    extra = bn.save_category(db, None, "Saúde")
    batch = bn.save_batch(db, None, "2025-03", "Lote A")
    with pytest.raises(ConflictError):
        bn.save_batch(db, None, "2025-03", "Lote A")
    with pytest.raises(ValidationError):
        bn.save_batch(db, None, "03/2025", "Lote B")
    ds = _import_ds(ws, _write(tmp_path, "prev", "CPF;Valor", [f"{cpf('000000191')};100,00", f"{cpf('000000272')};-5,00"]))
    cfg = BenefitImportConfig(kind="expected", dataset_id=ds, batch_id=batch["id"], fixed_category_id=extra["id"], mapping=BenefitMapping(ident="CPF", amount="Valor"))
    pv = bn.preview_import(db, cfg, Progress())
    assert pv["valid_rows"] == 1 and "negativo" in pv["rejected"][0]["reason"] and pv["unregistered"] == 1
    bn.commit_import(db, cfg, False, Progress())
    with pytest.raises(ConflictError):
        bn.delete_category(db, extra["id"])  # em uso (ON DELETE RESTRICT)
    with pytest.raises(ValidationError):
        bn.preview_import(db, BenefitImportConfig(kind="expected", dataset_id=ds, batch_id=batch["id"], mapping=BenefitMapping(ident="CPF", amount="Valor")), Progress())
    assert bn.delete_batch(db, batch["id"]) == {"deleted": True, "expected_rows": 1, "credit_rows": 0}
    assert db.query_one("SELECT COUNT(*) AS n FROM fin_ben_expected")["n"] == 0  # type: ignore[index]
    assert bn.delete_category(db, extra["id"]) == {"deleted": True}


def test_batch_comparison_competence_vs_competence(ws: WorkspaceManager, tmp_path: Path) -> None:
    s = build()
    base_id, _ = load_scenario(ws, tmp_path, s)
    db = ws.db()
    b2 = bn.save_batch(db, None, "2025-04", "Abril/2025")
    lines = []
    for c, _name, _dept in s.benefs:
        i = int(c[:9])
        if i > 490:
            continue  # 10 removidos
        lines.append(f"{c};Alimentação;{fmt_brl(alim(i) + (1_000 if i <= 20 else 0))}")  # 20 alterados
        if i % 2 == 0:
            lines.append(f"{c};Refeição;{fmt_brl(refe(i))}")
        if i % 2 == 1 and i <= 9:
            lines.append(f"{c};Refeição;{fmt_brl(25_000)}")  # 5 novos
    ds = _import_ds(ws, _write(tmp_path, "abril", "CPF;Categoria;Valor", lines))
    bn.commit_import(db, BenefitImportConfig(kind="expected", dataset_id=ds, batch_id=b2["id"], mapping=BenefitMapping(ident="CPF", category="Categoria", amount="Valor")), False, Progress())

    r = bn.compare_batches(db, base_id, b2["id"], "expected", limit=5000)
    removed = 10 + 5  # 491..500 Alimentação + Refeição dos pares 492..500
    changed = 20 + len(DUP_EXPECTED)  # +R$ 10,00 e as previsões que eram duplicadas no lote-base
    assert r["counts"] == {"new": 5, "removed": removed, "changed": changed, "same": 750 - removed - changed}
    base_total = sum(v for _, _, v in s.expected)
    cur_total = sum(int(Decimal(x.rsplit(";", 1)[1].replace(".", "").replace(",", ".")) * 100) for x in lines)
    assert r["totals"]["base_cents"] == base_total and r["totals"]["current_cents"] == cur_total
    assert r["totals"]["delta_cents"] == cur_total - base_total
    assert r["totals"]["increase_cents"] + r["totals"]["decrease_cents"] == r["totals"]["delta_cents"]
    assert r["totals"]["increase_cents"] == 20 * 1_000 + 5 * 25_000
    assert {c["name"]: c["delta_cents"] for c in r["by_category"]}["Refeição"] == 5 * 25_000 - sum(refe(i) for i in range(492, 501, 2))
    assert sum(d["delta_cents"] for d in r["by_department"]) == r["totals"]["delta_cents"]
    assert not any(c in json.dumps(r) for c, _, _ in s.benefs)
    with pytest.raises(ValidationError):
        bn.compare_batches(db, base_id, base_id)
    empty = bn.save_batch(db, None, "2025-05", "Vazio")
    assert bn.compare_batches(db, empty["id"], b2["id"])["totals"]["change_bps"] is None  # sem base


def test_benefit_exports_reopened_and_masked(ws: WorkspaceManager, tmp_path: Path) -> None:
    s = build()
    batch_id, _ = load_scenario(ws, tmp_path, s)
    db = ws.db()
    out_dir = tmp_path / "saida"
    out_dir.mkdir()
    payload = bn.export_payload(db, batch_id, reveal=False)
    assert len(payload["rows"]) == 37
    diff_total = sum(r["difference_cents"] for r in payload["rows"])
    all_cpfs = [c for c, _, _ in s.benefs] + [cpf(f"{j:09d}") for j in UNREGISTERED]

    x = export_benefit_report(db, payload, "xlsx", str(out_dir / "conf.xlsx"))
    assert x["validated"] and x["rows"] == 37
    wb = load_workbook(out_dir / "conf.xlsx", read_only=True)
    assert wb.sheetnames == ["Resumo", "Inconsistências", "Por departamento", "Por categoria", "Metodologia"]
    rows = list(wb["Inconsistências"].iter_rows(values_only=True))
    assert len(rows) == 38 and rows[0][7] == "Diferença (creditado − previsto)"
    assert sum(int(Decimal(repr(r[7])) * 100) for r in rows[1:]) == diff_total
    assert all(str(r[0]).startswith("***.") for r in rows[1:])
    wb.close()
    wb2 = load_workbook(out_dir / "conf.xlsx")
    ws_inc = wb2["Inconsistências"]
    assert ws_inc.freeze_panes == "A2" and ws_inc.auto_filter.ref is not None
    assert "R$" in ws_inc.cell(row=2, column=6).number_format
    wb2.close()

    c = export_benefit_report(db, payload, "csv", str(out_dir / "conf.csv"))
    raw = (out_dir / "conf.csv").read_bytes()
    assert raw.startswith(b"\xef\xbb\xbf") and c["rows"] == 37
    text = raw.decode("utf-8-sig")
    assert not any(cp in text for cp in all_cpfs)
    data = list(csv.reader(text.splitlines(), delimiter=";"))
    assert len(data) == 38 and sum(int(Decimal(r[7].replace(",", ".")) * 100) for r in data[1:]) == diff_total

    p = export_benefit_report(db, payload, "pdf", str(out_dir / "conf.pdf"))
    reader = PdfReader(str(out_dir / "conf.pdf"))
    first = reader.pages[0].extract_text() or ""
    assert p["validated"] and "Conferência de benefícios" in first and f"Página 1 de {len(reader.pages)}" in first
    pdf_text = "".join(pg.extract_text() or "" for pg in reader.pages)
    assert not any(cp in pdf_text for cp in all_cpfs)

    with pytest.raises(Exception) as e:
        export_benefit_report(db, payload, "csv", str(out_dir / "conf.csv"))  # nunca sobrescreve sem confirmação
    assert getattr(e.value, "code", "") == "output_exists"

    full = bn.export_payload(db, batch_id, reveal=True)
    export_benefit_report(db, full, "csv", str(out_dir / "completo.csv"))
    assert any(f"{c[:3]}.{c[3:6]}.{c[6:9]}-{c[9:]}" in (out_dir / "completo.csv").read_text(encoding="utf-8-sig") for c in all_cpfs)
