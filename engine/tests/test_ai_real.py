"""Testes REAIS do FinDesk AI contra o Ollama local (127.0.0.1:11434) e o modelo instalado.

Não rodam na suíte padrão: cada pergunta leva de 1 a 3 minutos neste equipamento.
Execute com:  set FINDESK_REAL_AI=1  e  python -m pytest tests/test_ai_real.py -v -s

Os números esperados são calculados de forma independente neste arquivo (Decimal / inteiros)
e comparados com o motor e com a resposta do modelo. Cada resultado é gravado em
``qa/ai-real-results.jsonl`` (sem dados pessoais: tudo aqui é sintético).
"""

from __future__ import annotations

import csv
import json
import os
import random
import re
import threading
import time
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Any

import pytest

from findesk.ai import context as ctx
from findesk.ai import documents, service
from findesk.ai.ollama_client import OllamaClient
from findesk.ai.settings import AISettings
from findesk.core.cancel import CancelToken, Progress
from findesk.core.errors import AIError, CancelledError
from findesk.ingestion.reader import ReadOptions
from findesk.protocol.methods import AIChatParams
from findesk.reconciliation.models import ReconConfig, SideMapping
from findesk.services import datasets, recon
from findesk.services.workspace import WorkspaceManager

pytestmark = pytest.mark.skipif(os.environ.get("FINDESK_REAL_AI") != "1", reason="defina FINDESK_REAL_AI=1 para testar com o Ollama real")

RESULTS = Path(__file__).resolve().parents[2] / "qa" / "ai-real-results.jsonl"


def _record(test: str, **data: Any) -> None:
    RESULTS.parent.mkdir(parents=True, exist_ok=True)
    model = os.environ.get("FINDESK_REAL_AI_MODEL") or AISettings().model
    with RESULTS.open("a", encoding="utf-8") as f:
        f.write(json.dumps({"test": test, "model": model, "at": time.strftime("%Y-%m-%d %H:%M:%S"), **data}, ensure_ascii=False) + "\n")


@pytest.fixture
def ai(ws: WorkspaceManager) -> service.AIService:
    svc = service.AIService(ws.data_dir)
    # FINDESK_REAL_AI_MODEL escolhe outro modelo já instalado (ex.: qwen3:1.7b); padrão: o do AISettings.
    model = os.environ.get("FINDESK_REAL_AI_MODEL")
    svc.settings_store.save(AISettings(enabled=True, model=model) if model else AISettings(enabled=True))
    st = svc.status()
    if not st["ollama"]["reachable"] or not st["selected_installed"]:
        pytest.skip("Ollama local não está em execução ou o modelo não está instalado")
    return svc


class Rec:
    def __init__(self) -> None:
        self.events: list[dict[str, Any]] = []
        self.token = CancelToken()
        self.progress = Progress(None, self.token, stream=self.events.append)


def _ask(svc: service.AIService, ws: WorkspaceManager, message: str, context: dict[str, Any] | None = None, rec: Rec | None = None) -> dict[str, Any]:
    rec = rec or Rec()
    out = svc.chat(ws.db(), AIChatParams.model_validate({"message": message, "context": context or {}}), rec.progress)
    return out["message"]


def _brl(cents: int) -> str:
    return ctx.format_brl(cents)


def _write_csv(path: Path, rows: list[list[str]]) -> None:
    with path.open("w", newline="", encoding="utf-8") as f:
        csv.writer(f, delimiter=";").writerows(rows)


def _summary(m: dict[str, Any]) -> dict[str, Any]:
    s = m["stats"]
    keys = ("load_s", "first_token_s", "first_answer_s", "total_s", "prompt_tokens", "output_tokens", "tokens_per_s", "thinking_tokens", "thinking_budget_hit", "processor", "done_reason")
    return {"status": m["status"], **{k: s.get(k) for k in keys}, "unverified_amounts": s.get("unverified_amounts"), "answer": m["content"]}


# ------------------------------------------------------------------ teste 1
def test_1_communication_is_local_and_model_is_present(ai: service.AIService) -> None:
    st = ai.status()
    assert st["ollama"]["reachable"] is True
    assert st["privacy"]["endpoint"].startswith("http://127.0.0.1:")
    assert st["selected_installed"] is True
    model = next(m for m in st["models"] if m["name"] == st["settings"]["model"])
    assert model["cloud"] is False
    _record("1-comunicacao", version=st["ollama"]["version"], model=model["name"], size=model.get("size"), cloud_disabled=st["privacy"]["cloud_disabled"], backend=st.get("backend_env"))


# ------------------------------------------------------------------ teste 2
def test_2_spreadsheet_1000_rows_matches_independent_calculation(ai: service.AIService, ws: WorkspaceManager, tmp_path: Path) -> None:
    rnd = random.Random(20261222)
    rows = [["id_transacao", "data", "valor", "categoria"]]
    cents_all: list[int] = []
    for i in range(1000):
        cents = rnd.randint(500, 250_000)
        cents_all.append(cents)
        tid = "P00042" if i in (42, 420, 777) else f"P{i:05d}"  # identificador repetido 3 vezes
        cat = "" if i % 125 == 0 else rnd.choice(["Fornecedores", "Folha", "Impostos", "Serviços"])
        rows.append([tid, f"{1 + i % 28:02d}/11/2026", f"{cents // 100:,}".replace(",", ".") + f",{cents % 100:02d}", cat])
    src = tmp_path / "despesas_sinteticas_1000.csv"
    _write_csv(src, rows)
    ds = datasets.import_file(ws.db(), str(src), ReadOptions(), None, Progress())

    total = sum(cents_all)
    avg = int((Decimal(total) / len(cents_all)).quantize(Decimal(1), rounding=ROUND_HALF_UP))
    empties = sum(1 for r in rows[1:] if r[3] == "")
    st = ctx.dataset_stats(ws.db(), ds["id"])
    valor = next(c for c in st["columns"] if c["name"] == "valor")
    assert valor["sum"] == _brl(total) and valor["average"] == _brl(avg)
    assert valor["min"] == _brl(min(cents_all)) and valor["max"] == _brl(max(cents_all))
    assert next(c for c in st["columns"] if c["name"] == "categoria")["empty"] == empties

    m = _ask(ai, ws, "Qual é o total e a média da coluna valor? Há identificadores repetidos ou campos vazios?", {"dataset_id": ds["id"]})
    _record("2-planilha-1000", expected={"total": _brl(total), "media": _brl(avg), "vazios_categoria": empties, "id_repetido": "P00042 x3"}, **_summary(m))
    assert m["status"] == "complete"
    assert _brl(total) in m["content"], "o total calculado pelo motor deve aparecer na resposta"
    assert not m["stats"].get("unverified_amounts"), "nenhum valor em R$ fora dos fatos calculados"


# ------------------------------------------------------------------ teste 3
def test_3_reconciliation_1000_vs_950_is_explained_without_inventing(ai: service.AIService, ws: WorkspaceManager, tmp_path: Path) -> None:
    left = tmp_path / "pagamentos_sinteticos.csv"
    right = tmp_path / "repasses_sinteticos.csv"
    _write_csv(left, [["id_transacao", "data_pagamento", "valor_bruto", "estabelecimento"], ["NF-1001", "05/11/2026", "1.000,00", "Loja Fictícia Sol"], ["NF-1002", "05/11/2026", "320,00", "Loja Fictícia Lua"]])
    _write_csv(right, [["referencia", "data_repasse", "valor_repasse"], ["NF-1001", "06/11/2026", "950,00"], ["NF-1002", "06/11/2026", "320,00"]])
    db = ws.db()
    a = datasets.import_file(db, str(left), ReadOptions(), None, Progress())
    b = datasets.import_file(db, str(right), ReadOptions(), None, Progress())
    cfg = ReconConfig(
        name="Teste real 1000 x 950",
        left=SideMapping(dataset_id=a["id"], columns={"key": "id_transacao", "date": "data_pagamento", "amount": "valor_bruto", "counterparty": "estabelecimento"}),
        right=SideMapping(dataset_id=b["id"], columns={"key": "referencia", "date": "data_repasse", "amount": "valor_repasse"}),
    )
    run = recon.run_reconciliation(db, cfg, Progress())
    mismatch = recon.list_groups(db, run["id"], statuses=["amount_mismatch"])["groups"]
    assert len(mismatch) == 1 and mismatch[0]["difference_cents"] == -5000  # motor: R$ 950,00 - R$ 1.000,00
    gno = mismatch[0]["group_no"]
    m = _ask(ai, ws, "Explique este registro: o que os dados mostram, possíveis causas (como hipóteses) e como investigar.", {"run_id": run["id"], "group_no": gno})
    _record("3-conciliacao-1000x950", group_no=gno, **_summary(m))
    text = m["content"]
    assert m["status"] == "complete"
    for v in ("1.000,00", "950,00", "50,00"):
        assert v in text, f"{v} deveria aparecer (vem dos fatos calculados)"
    assert not m["stats"].get("unverified_amounts")
    assert re.search(r"poss[ií]ve|hip[óo]tese|pode ter|vale conferir", text, re.IGNORECASE), "causas devem ser apresentadas como hipóteses"


# ------------------------------------------------------------------ teste 4
def test_4_synthetic_pdf_answers_with_page_citation_and_admits_missing_info(ai: service.AIService, ws: WorkspaceManager, tmp_path: Path) -> None:
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas

    pdf = tmp_path / "contrato_sintetico.pdf"
    c = canvas.Canvas(str(pdf), pagesize=A4)
    c.drawString(72, 750, "Contrato sintetico de credenciamento - pagina 1: partes e objeto do contrato.")
    c.showPage()
    c.drawString(72, 750, "Clausula 4: a taxa de antecipacao de recebiveis e de 2,99% ao mes.")
    c.showPage()
    c.drawString(72, 750, "Clausula 7: o prazo de repasse das vendas no credito e de 30 dias corridos.")
    c.showPage()
    c.save()
    doc = documents.add_document(ws.db(), str(pdf), Progress())
    m = _ask(ai, ws, "Qual é a taxa de antecipação e o prazo de repasse? Indique a página de cada informação.", {"document_ids": [doc["id"]]})
    _record("4-pdf-citacao", **_summary(m))
    assert m["status"] == "complete"
    assert "2,99" in m["content"] and re.search(r"p[áa]gina\s*2", m["content"], re.IGNORECASE)
    assert re.search(r"30\s*dias", m["content"]) and re.search(r"p[áa]gina\s*3", m["content"], re.IGNORECASE)

    m2 = _ask(ai, ws, "Quem é o diretor financeiro citado no contrato?", {"document_ids": [doc["id"]]})
    _record("4-pdf-ausente", **_summary(m2))
    assert re.search(r"n[ãa]o (foi |est[áa] |h[áa] |consta|encontr|localiz|menciona|cont[ée]m|aparece)|n[ãa]o h[áa] (men[çc][ãa]o|informa)", m2["content"], re.IGNORECASE)


# ------------------------------------------------------------------ teste 6
def test_6_failures_are_clear_and_nothing_is_downloaded(ai: service.AIService, ws: WorkspaceManager) -> None:
    before = {m["name"] for m in OllamaClient().tags()}
    # Ollama fora do ar (porta sem serviço em 127.0.0.1)
    ai.settings_store.save(AISettings(enabled=True, endpoint="http://127.0.0.1:1"))
    t = time.perf_counter()
    with pytest.raises(AIError) as e:
        _ask(ai, ws, "teste")
    assert e.value.code == "ai_unavailable"
    unavailable_s = round(time.perf_counter() - t, 2)
    # Modelo inexistente: erro claro, sem download automático
    ai.settings_store.save(AISettings(enabled=True, model="qwen3:0.6b"))
    with pytest.raises(AIError) as e2:
        _ask(ai, ws, "teste")
    assert e2.value.code == "ai_model_missing" and "ollama pull qwen3:0.6b" in e2.value.message
    after = {m["name"] for m in OllamaClient().tags()}
    assert after == before, "nenhum modelo pode ser baixado automaticamente"
    # Cancelamento real no meio da geração (mesmo modelo dos demais testes)
    model = os.environ.get("FINDESK_REAL_AI_MODEL")
    ai.settings_store.save(AISettings(enabled=True, model=model) if model else AISettings(enabled=True))
    rec = Rec()
    seen = threading.Event()

    def watch() -> None:
        while not any(ev["kind"] == "first_token" for ev in rec.events):
            time.sleep(0.05)
        seen.set()
        rec.token.cancel()

    threading.Thread(target=watch, daemon=True).start()
    t = time.perf_counter()
    with pytest.raises(CancelledError):
        _ask(ai, ws, "Explique em detalhes o que é conciliação financeira.", rec=rec)
    cancel_s = round(time.perf_counter() - t, 2)
    assert seen.is_set()
    _record("6-falhas", unavailable_error_s=unavailable_s, model_missing=e2.value.code, models_unchanged=sorted(after), cancel_total_s=cancel_s)
