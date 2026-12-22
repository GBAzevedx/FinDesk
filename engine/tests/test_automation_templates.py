"""Cada modelo de automação roda de ponta a ponta com arquivos sintéticos e nunca altera os originais."""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

import pytest
from PIL import Image
from pydantic import ValidationError as PydanticValidationError
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

from findesk.automations import service as auto
from findesk.automations.templates import TEMPLATES, available_templates
from findesk.core.cancel import Progress
from findesk.core.errors import ValidationError
from findesk.demo.generator import generate
from findesk.protocol.methods import METHODS
from findesk.reconciliation.models import FeeRule, ReconConfig, SideMapping
from findesk.services import recon
from findesk.services.datasets import store_table
from findesk.services.workspace import WorkspaceManager


def _pdf(path: Path, pages: int) -> Path:
    c = canvas.Canvas(str(path), pagesize=A4)
    for i in range(pages):
        c.drawString(72, 720, f"Pagina {i + 1}")
        c.showPage()
    c.save()
    return path


def _png(path: Path) -> Path:
    Image.new("RGB", (60, 40), (200, 30, 30)).save(path)
    return path


def _csv(path: Path) -> Path:
    path.write_text("id;valor\nA;1,00\nB;2,50\n", encoding="utf-8")
    return path


def _sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def _settlements_csv(path: Path, header: str = "referencia;data_repasse;valor_repasse;banco", seed: int = 8) -> Path:
    """Repasses de outro mês (semente diferente da conciliação de referência)."""
    data = generate(100, seed)
    lines = [";".join(str(c or "") for c in r) for r in data.settlements.rows]
    path.write_text(header + "\n" + "\n".join(lines) + "\n", encoding="utf-8")
    return path


def _base_run(ws: WorkspaceManager) -> int:
    """Conciliação de referência: pagamentos e repasses fictícios do gerador da demonstração."""
    db = ws.db()
    data = generate(100, 7)
    pay = store_table(db, data.payments, "Pagamentos", "p.csv", "csv", "base-pay", Progress())
    rep = store_table(db, data.settlements, "Repasses", "r.csv", "csv", "base-rep", Progress())
    cfg = ReconConfig(
        name="Referência",
        left=SideMapping(
            dataset_id=pay,
            columns={"key": "id_transacao", "date": "data_pagamento", "amount": "valor_bruto", "fee": "taxa", "status": "status"},
        ),
        right=SideMapping(dataset_id=rep, columns={"key": "referencia", "date": "data_repasse", "amount": "valor_repasse"}),
        fee=FeeRule(mode="column"),
    )
    return int(recon.run_reconciliation(db, cfg, Progress())["id"])


def _with_run(steps: list[dict[str, Any]], run_id: int | None) -> list[dict[str, Any]]:
    return [{**s, "params": {**s["params"], "run_id": run_id}} if s["method"] == "recon.rerun" else s for s in steps]


INPUTS = {
    "import_sheets_folder": lambda d: [_csv(d / "a.csv")],
    "csv_to_excel": lambda d: [_csv(d / "a.csv"), _csv(d / "b.csv")],
    "merge_pdfs": lambda d: [_pdf(d / "a.pdf", 1), _pdf(d / "b.pdf", 2)],
    "images_to_pdf": lambda d: [_png(d / "foto1.png"), _png(d / "foto2.png")],
    "organize_by_date": lambda d: [_pdf(d / "a.pdf", 1), _csv(d / "b.csv")],
    "weekly_duplicates": lambda d: [_csv(d / "a.csv"), _csv(d / "copia.csv")],
    "daily_backup": lambda d: [],
    "reconcile_after_import": lambda d: [_settlements_csv(d / "repasses-novos.csv")],
}


def test_every_template_is_available_and_uses_registered_methods() -> None:
    assert {t["id"] for t in TEMPLATES} == set(INPUTS)
    for t in available_templates():
        assert t["available"], t["id"]
        for s in t["steps"]:
            assert s["method"] in METHODS


@pytest.mark.parametrize("template_id", sorted(INPUTS))
def test_template_runs_end_to_end(template_id: str, tmp_path: Path) -> None:
    ws = WorkspaceManager(tmp_path / "data")
    try:
        t = next(x for x in TEMPLATES if x["id"] == template_id)
        src = tmp_path / "entrada"
        out = tmp_path / "saida"
        src.mkdir()
        out.mkdir()
        files = INPUTS[template_id](src)
        before = {p.name: _sha(p) for p in files}
        base_id = _base_run(ws) if "base_run" in t["needs"] else None
        base_summary = recon.get_run(ws.db(), base_id)["summary"] if base_id else None
        flow = auto.save_flow(
            ws.db(),
            flow_id=None,
            name=t["name"],
            description="",
            template_id=t["id"],
            trigger=t["trigger"],
            steps=_with_run(t["steps"], base_id),
            folder_path=str(src) if "folder" in t["needs"] else None,
            out_dir_path=str(out) if "out_dir" in t["needs"] else None,
            enabled=True,
            include_existing=True,
        )
        result: dict[str, Any] = auto.run_manual(ws.view(), flow["id"], Progress())
        assert result["status"] == "completed", result.get("error")
        # Originais intactos e nenhum arquivo novo na pasta de entrada.
        assert {p.name: _sha(p) for p in files} == before
        assert sorted(p.name for p in src.iterdir()) == sorted(before)
        produced = [p for p in out.rglob("*") if p.is_file()]
        if "out_dir" in t["needs"]:
            assert produced, "o modelo deveria gravar arquivos na pasta de saída"
        else:
            assert produced == []
        step = result["steps"][-1]["result"]
        if template_id == "weekly_duplicates":
            assert step["duplicate_files"] == 1
        if template_id == "daily_backup":
            assert list((tmp_path / "data").rglob(step["name"])), "o backup deveria existir"
        if template_id == "reconcile_after_import":
            assert base_id is not None and step["count"] == 1 and step["base_run_id"] == base_id
            # O histórico guarda só um resumo do passo; a conciliação nova é a mais recente.
            new_id = max(r["id"] for r in recon.list_runs(ws.db()))
            assert new_id != base_id
            new = recon.get_run(ws.db(), new_id)
            assert new["status"] == "completed" and new["left_dataset_id"] == recon.get_run(ws.db(), base_id)["left_dataset_id"]
            assert new["right_dataset_id"] != recon.get_run(ws.db(), base_id)["right_dataset_id"]
            assert new["summary"]["right_records"] == len(generate(100, 8).settlements.rows)
            assert recon.get_run(ws.db(), base_id)["summary"] == base_summary  # a referência não muda
    finally:
        ws.close()


def test_reconcile_after_import_requires_base_run_and_matching_columns(tmp_path: Path) -> None:
    ws = WorkspaceManager(tmp_path / "data")
    try:
        t = next(x for x in TEMPLATES if x["id"] == "reconcile_after_import")
        src = tmp_path / "entrada"
        src.mkdir()
        common = {
            "flow_id": None,
            "name": t["name"],
            "description": "",
            "template_id": t["id"],
            "trigger": t["trigger"],
            "folder_path": str(src),
            "out_dir_path": None,
            "enabled": True,
            "include_existing": True,
        }
        with pytest.raises(ValidationError) as exc:
            auto.save_flow(ws.db(), steps=t["steps"], **common)
        assert exc.value.code == "no_base_run"
        base_id = _base_run(ws)
        runs_before = len(recon.list_runs(ws.db()))
        # Planilha com outro layout: falha com mensagem clara e nenhuma conciliação nova é criada.
        _settlements_csv(src / "outro-layout.csv", header="ref;data;valor;banco")
        flow = auto.save_flow(ws.db(), steps=_with_run(t["steps"], base_id), **common)
        result = auto.run_manual(ws.view(), flow["id"], Progress())
        assert result["status"] == "failed" and "não tem as colunas" in (result["error"] or "")
        assert len(recon.list_runs(ws.db())) == runs_before
    finally:
        ws.close()


def test_recon_rerun_protocol_accepts_one_id_or_a_list(tmp_path: Path) -> None:
    ws = WorkspaceManager(tmp_path / "data")
    try:
        base_id = _base_run(ws)
        db = ws.db()
        data = generate(100, 8)
        a = store_table(db, data.settlements, "Repasses A", "a.csv", "csv", "rr-a", Progress())
        b = store_table(db, generate(100, 9).settlements, "Repasses B", "b.csv", "csv", "rr-b", Progress())
        spec = METHODS["recon.rerun"]
        one = spec.handler(ws.view(), spec.params.model_validate({"run_id": base_id, "side": "right", "dataset_ids": a}), Progress())
        assert one["count"] == 1
        many = spec.handler(ws.view(), spec.params.model_validate({"run_id": base_id, "side": "right", "dataset_ids": [a, b]}), Progress())
        assert many["count"] == 2 and many["reused"] == 1  # a primeira já existia: reprocessamento idempotente
        with pytest.raises(PydanticValidationError):
            spec.params.model_validate({"run_id": base_id, "side": "meio", "dataset_ids": [a]})
    finally:
        ws.close()
