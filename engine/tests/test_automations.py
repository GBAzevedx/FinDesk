"""Central de automações: validação, gatilhos, proteções e execução real com o motor."""

from __future__ import annotations

import hashlib
import os
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from findesk.automations import logic
from findesk.automations import service as auto
from findesk.core.cancel import CancelToken, Progress
from findesk.core.errors import CancelledError, ConflictError, ValidationError
from findesk.protocol.methods import METHODS
from findesk.services import datasets
from findesk.services.workspace import WorkspaceManager

IMPORT_STEP = {"method": "dataset.import", "for_each_file": True, "params": {"path": "$file"}}


@pytest.fixture
def ws(tmp_path: Path) -> WorkspaceManager:
    return WorkspaceManager(tmp_path / "data")


def _csv(path: Path, rows: int = 3) -> Path:
    path.write_text("id;valor\n" + "".join(f"X{i};{i},00\n" for i in range(rows)), encoding="utf-8")
    return path


def _age(path: Path, seconds: int = 60) -> None:
    t = time.time() - seconds
    os.utime(path, (t, t))


# ------------------------------------------------------------------ validação
def test_steps_only_automatable_methods_and_no_typed_paths() -> None:
    allowed = {"dataset.import": "Importar"}
    logic.validate_steps([IMPORT_STEP], allowed)
    for bad, code in [
        ([{"method": "demo.reset", "params": {}}], "method_not_automatable"),
        ([{"method": "ai.chat", "params": {}}], "method_not_automatable"),
        ([{"method": "dataset.import", "params": {"path": "C:\\Users\\x\\a.csv"}}], "invalid_steps"),
        ([{"method": "dataset.import", "params": {"options": {"paths": ["C:\\x"]}}}], "invalid_steps"),
        ([{"method": "dataset.import", "params": {"path": "$file", "name": "$prev.id"}}], "invalid_steps"),
        ([{"method": "dataset.import", "params": {"path": "$etc/passwd"}}], "invalid_steps"),
        ([], "invalid_steps"),
    ]:
        with pytest.raises(ValidationError) as e:
            logic.validate_steps(bad, allowed)
        assert e.value.code == code
    with pytest.raises(ValidationError):  # referência a passo futuro
        logic.validate_steps([IMPORT_STEP, {"method": "dataset.import", "params": {"path": "$file", "name": "$step3.name"}}], allowed)


def test_schedules() -> None:
    created = datetime(2026, 12, 1, 8, 0).astimezone()
    every = logic.parse_schedule({"every_minutes": 60})
    assert not logic.schedule_due(every, created + timedelta(minutes=59), None, created)
    assert logic.schedule_due(every, created + timedelta(minutes=60), None, created)
    daily = logic.parse_schedule({"daily_at": "18:30"})
    day = created.replace(hour=18, minute=29)
    assert not logic.schedule_due(daily, day, None, created)
    assert logic.schedule_due(daily, day + timedelta(minutes=1), None, created)
    # Já rodou hoje depois do horário: não repete; app fechado no horário: roda uma vez ao abrir.
    assert not logic.schedule_due(daily, day + timedelta(hours=2), day + timedelta(minutes=5), created)
    assert logic.schedule_due(daily, day + timedelta(days=1, hours=3), day + timedelta(minutes=5), created)
    for bad in ({}, {"every_minutes": 5}, {"daily_at": "25:00"}, {"every_minutes": 60, "daily_at": "10:00"}):
        with pytest.raises(ValidationError):
            logic.parse_schedule(bad)


def test_scan_ignores_temporary_empty_and_unlisted_files(tmp_path: Path) -> None:
    _csv(tmp_path / "ok.csv")
    _csv(tmp_path / "~$aberto.xlsx")
    _csv(tmp_path / "baixando.csv.crdownload")
    (tmp_path / "vazio.csv").write_bytes(b"")
    _csv(tmp_path / "nota.pdf")
    (tmp_path / "sub").mkdir()
    _csv(tmp_path / "sub" / "dentro.csv")
    names = [s.rel for _, s in logic.scan_folder(tmp_path, {".csv", ".xlsx"}, recursive=False)]
    assert names == ["ok.csv"]
    assert [s.rel for _, s in logic.scan_folder(tmp_path, {".csv"}, recursive=True)] == ["ok.csv", "sub/dentro.csv"]
    assert [s.rel for _, s in logic.scan_folder(tmp_path, {".csv"}, recursive=True, skip=tmp_path / "sub")] == ["ok.csv"]


def test_output_folder_cannot_be_inside_watched_folder(tmp_path: Path) -> None:
    (tmp_path / "saida").mkdir()
    with pytest.raises(ValidationError) as e:
        logic.check_folders(tmp_path, tmp_path / "saida")
    assert e.value.code == "output_inside_watched_folder"
    with pytest.raises(ValidationError):
        logic.check_folders(tmp_path, tmp_path)
    logic.check_folders(tmp_path / "saida", tmp_path.parent)


# ------------------------------------------------------------------ cadastro
def _save(ws: WorkspaceManager, **kw: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "flow_id": None,
        "name": "Fluxo",
        "description": "",
        "template_id": None,
        "trigger": {"kind": "manual"},
        "steps": [IMPORT_STEP],
        "folder_path": None,
        "out_dir_path": None,
        "enabled": True,
    }
    base.update(kw)
    return auto.save_flow(ws.db(), **base)


def test_chained_flows_cannot_form_a_loop(ws: WorkspaceManager, tmp_path: Path) -> None:
    src = tmp_path / "entrada"
    src.mkdir()
    a = _save(ws, name="A", folder_path=str(src))
    b = _save(ws, name="B", trigger={"kind": "after", "after_flow_id": a["id"]}, folder_path=str(src))
    with pytest.raises(ValidationError) as e:
        _save(ws, flow_id=a["id"], name="A", trigger={"kind": "after", "after_flow_id": b["id"]})
    assert e.value.code == "automation_loop"
    with pytest.raises(ValidationError):
        _save(ws, flow_id=b["id"], name="B", trigger={"kind": "after", "after_flow_id": b["id"]})


def test_flow_with_input_files_requires_a_folder(ws: WorkspaceManager) -> None:
    with pytest.raises(ValidationError) as e:
        _save(ws)
    assert e.value.code == "no_folder"


# ------------------------------------------------------------------ execução
def test_folder_trigger_waits_for_complete_files_and_never_reprocesses(ws: WorkspaceManager, tmp_path: Path) -> None:
    src = tmp_path / "entrada"
    src.mkdir()
    _age(_csv(src / "antigo.csv"))
    flow = _save(ws, name="Importar", trigger={"kind": "folder", "extensions": [".csv"], "stable_seconds": 10}, folder_path=str(src))
    view = ws.view()
    # O arquivo que já existia não conta como novo.
    assert auto.tick(view, Progress())["ran"] == []
    novo = _csv(src / "novo.csv", rows=5)
    original = hashlib.sha256(novo.read_bytes()).hexdigest()
    # Primeira verificação: visto, mas ainda pode estar sendo copiado.
    assert auto.tick(view, Progress())["ran"] == []
    _age(novo)
    # Arquivo alterado entre verificações é tratado como incompleto de novo.
    assert auto.tick(view, Progress())["ran"] == []
    out = auto.tick(view, Progress())
    assert [r["status"] for r in out["ran"]] == ["completed"]
    names = [d["name"] for d in datasets.list_datasets(ws.db())]
    assert names == ["novo"]
    assert auto.tick(view, Progress())["ran"] == []  # processado: não repete
    assert hashlib.sha256(novo.read_bytes()).hexdigest() == original  # original intacto
    hist = auto.history(ws.db(), flow["id"])
    assert hist[0]["status"] == "completed" and hist[0]["files_count"] == 1 and hist[0]["detail"]["steps"][0]["result"]


def test_missing_folder_is_reported_without_failing(ws: WorkspaceManager, tmp_path: Path) -> None:
    src = tmp_path / "hd-externo"
    src.mkdir()
    _save(ws, name="HD", trigger={"kind": "folder", "extensions": [".csv"], "stable_seconds": 10}, folder_path=str(src))
    src.rmdir()  # disco desconectado
    out = auto.tick(ws.view(), Progress())
    assert out["ran"] == [] and out["waiting"][0]["reason"] == "folder_unavailable"
    flow = auto.list_flows(ws.db())[0]
    assert flow["folder_available"] is False


def test_manual_run_failure_is_recorded_and_stops(ws: WorkspaceManager, tmp_path: Path) -> None:
    src = tmp_path / "entrada"
    src.mkdir()
    (src / "quebrado.xlsx").write_bytes(b"isto nao e um xlsx" * 10)
    flow = _save(ws, name="Falha", folder_path=str(src))
    out = auto.run_manual(ws.view(), flow["id"], Progress())
    assert out["status"] == "failed" and out["error"]
    assert auto.history(ws.db(), flow["id"])[0]["status"] == "failed"


def test_chained_flow_runs_after_success(ws: WorkspaceManager, tmp_path: Path) -> None:
    src = tmp_path / "entrada"
    src.mkdir()
    _csv(src / "a.csv")
    a = _save(ws, name="A", folder_path=str(src))
    _save(ws, name="B", trigger={"kind": "after", "after_flow_id": a["id"]}, folder_path=str(src))
    out = auto.run_manual(ws.view(), a["id"], Progress())
    assert out["status"] == "completed" and out["chained"][0]["status"] == "completed"
    assert len(datasets.list_datasets(ws.db())) == 2


def test_cancel_and_concurrency(ws: WorkspaceManager, tmp_path: Path) -> None:
    src = tmp_path / "entrada"
    src.mkdir()
    _csv(src / "a.csv")
    flow = _save(ws, name="A", folder_path=str(src))
    token = CancelToken()
    token.cancel()
    with pytest.raises(CancelledError):
        auto.run_manual(ws.view(), flow["id"], Progress(token=token))
    assert auto.history(ws.db(), flow["id"])[0]["status"] == "cancelled"
    auto._running.add((str(ws.db().path), flow["id"]))
    try:
        with pytest.raises(ConflictError):
            auto.run_manual(ws.view(), flow["id"], Progress())
    finally:
        auto._running.clear()


def test_protocol_catalog_and_save_reject_typed_paths(ws: WorkspaceManager) -> None:
    catalog = METHODS["automations.catalog"].handler(ws.view(), METHODS["automations.catalog"].params(), Progress())
    assert {"method": "dataset.import", "label": "Importar planilha"} in catalog["methods"]
    assert any(t["id"] == "import_sheets_folder" and t["available"] for t in catalog["templates"])
    spec = METHODS["automations.save"]
    params = spec.params.model_validate(
        {"name": "x", "trigger": {"kind": "manual"}, "steps": [{"method": "dataset.import", "params": {"path": "C:\\segredo.csv"}}]}
    )
    with pytest.raises(ValidationError):
        spec.handler(ws.view(), params, Progress())
