"""Testes do protocolo stdin/stdout executando o motor como processo filho real."""

from __future__ import annotations

import json
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import pytest

ENGINE_DIR = Path(__file__).resolve().parents[1]


class Engine:
    def __init__(self, data_dir: Path):
        self.proc = subprocess.Popen(
            [sys.executable, "-m", "findesk", "--data-dir", str(data_dir)],
            cwd=ENGINE_DIR,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        ready = self.read()
        assert ready["type"] == "ready" and ready["protocol"] == 1

    def write_raw(self, data: bytes) -> None:
        assert self.proc.stdin
        self.proc.stdin.write(data)
        self.proc.stdin.flush()

    def send(self, msg: dict[str, Any]) -> None:
        self.write_raw(json.dumps(msg).encode() + b"\n")

    def read(self) -> dict[str, Any]:
        assert self.proc.stdout
        line = self.proc.stdout.readline()
        assert line, "motor encerrou inesperadamente"
        return json.loads(line)

    def call(self, method: str, params: dict[str, Any] | None = None, req_id: str = "t1") -> dict[str, Any]:
        self.send({"v": 1, "id": req_id, "method": method, "params": params or {}})
        while True:
            msg = self.read()
            if msg["type"] == "result" and msg["id"] == req_id:
                return msg

    def close(self) -> None:
        if self.proc.poll() is None:
            self.send({"v": 1, "id": "bye", "method": "$shutdown"})
            self.proc.wait(timeout=10)


@pytest.fixture
def engine(tmp_path: Path):  # type: ignore[no-untyped-def]
    e = Engine(tmp_path / "data")
    yield e
    e.close()


def test_info_and_envelope_errors(engine: Engine) -> None:
    info = engine.call("engine.info")
    assert info["ok"] and info["result"]["protocol"] == 1 and info["result"]["workspace"] == "personal"
    engine.write_raw(b"isto nao e json\n")
    assert engine.read()["error"]["code"] == "invalid_json"
    engine.send({"v": 1, "id": "x", "method": "os.system", "params": {"cmd": "calc"}})
    assert engine.read()["error"]["code"] == "unknown_method"
    engine.send({"v": 99, "id": "x", "method": "engine.info"})
    assert engine.read()["error"]["code"] == "protocol_mismatch"
    engine.send({"v": 1, "id": "../../etc", "method": "engine.info"})
    assert engine.read()["error"]["code"] == "invalid_envelope"
    r = engine.call("dataset.rows", {"dataset_id": "abc"})
    assert r["error"]["code"] == "invalid_params"
    r = engine.call("dataset.list", {"extra": 1})
    assert r["error"]["code"] == "invalid_params"


def test_message_too_large(engine: Engine) -> None:
    engine.write_raw(b'{"v":1,"id":"big","method":"engine.info","params":{"x":"' + b"a" * (1024 * 1024 + 10) + b'"}}\n')
    assert engine.read()["error"]["code"] == "message_too_large"
    assert engine.call("engine.info")["ok"]  # continua funcionando


def test_full_flow_over_protocol(engine: Engine, fixtures_dir: Path, tmp_path: Path) -> None:
    pay = engine.call("dataset.import", {"path": str(fixtures_dir / "exemplo_pagamentos.csv")})["result"]
    rep = engine.call("dataset.import", {"path": str(fixtures_dir / "exemplo_repasses.csv")})["result"]
    cfg = {
        "left": {"dataset_id": pay["id"], "columns": {"key": "id_transacao", "amount": "valor_bruto", "fee": "taxa"}},
        "right": {"dataset_id": rep["id"], "columns": {"key": "referencia", "amount": "valor_repasse"}},
        "fee": {"mode": "column"},
    }
    run = engine.call("recon.run", {"config": cfg})
    assert run["ok"], run
    assert run["result"]["summary"]["groups"] == 4
    out = tmp_path / "saida.pdf"
    exp = engine.call("export.run", {"run_id": run["result"]["id"], "kind": "pdf", "path": str(out)})
    assert exp["ok"] and out.exists()
    bad = engine.call(
        "recon.run", {"config": {**cfg, "fee": {"mode": "column"}, "left": {"dataset_id": pay["id"], "columns": {"amount": "valor_bruto"}}}}
    )
    assert bad["error"]["code"] == "invalid_params" and "chave" in bad["error"]["message"]


def test_file_errors_are_friendly(engine: Engine, tmp_path: Path) -> None:
    r = engine.call("dataset.inspect", {"path": str(tmp_path / "nao_existe.csv")})
    assert r["error"]["code"] == "file_not_found" and "não foi encontrado" in r["error"]["message"]
    assert str(tmp_path) not in r["error"]["message"]  # caminho completo não é exposto


def test_demo_requires_demo_workspace_and_cancel(engine: Engine) -> None:
    r = engine.call("demo.load", {"volume": 100})
    assert r["error"]["code"] == "wrong_workspace"
    assert engine.call("workspace.set", {"workspace": "demo"})["ok"]
    ok = engine.call("demo.load", {"volume": 100})
    assert ok["ok"] and ok["result"]["scenarios"]["exato"] > 0
    assert engine.call("demo.load", {"volume": 100})["error"]["code"] == "demo_loaded"

    # cancelamento de uma carga grande
    engine.send({"v": 1, "id": "big", "method": "demo.load", "params": {"volume": 100000, "replace": True}})
    first = engine.read()
    assert first["type"] == "progress"
    engine.send({"v": 1, "id": "c1", "method": "$cancel", "params": {"target": "big"}})
    results: dict[str, Any] = {}
    deadline = time.time() + 60
    while len(results) < 2 and time.time() < deadline:
        msg = engine.read()
        if msg["type"] == "result":
            results[msg["id"]] = msg
    assert results["c1"]["result"]["cancelled"] is True
    assert results["big"]["error"]["code"] == "cancelled"
    assert engine.call("engine.info")["ok"]


def _call_ws(engine: Engine, method: str, ws: str, params: dict[str, Any] | None = None, req_id: str = "w1") -> dict[str, Any]:
    engine.send({"v": 1, "id": req_id, "method": method, "params": params or {}, "ws": ws})
    while True:
        msg = engine.read()
        if msg["type"] == "result" and msg["id"] == req_id:
            return msg


def test_workspace_mismatch_is_refused(engine: Engine) -> None:
    # Interface acredita estar na demonstração, mas o motor está no pessoal: nada é lido nem gravado.
    r = _call_ws(engine, "dataset.list", "demo")
    assert r["ok"] is False
    assert r["error"]["code"] == "workspace_mismatch"
    assert r["error"]["details"]["active"] == "personal"
    # Métodos neutros continuam permitidos para a ressincronização.
    assert _call_ws(engine, "engine.info", "demo", req_id="w2")["ok"] is True
    assert _call_ws(engine, "workspace.set", "personal", {"workspace": "demo"}, req_id="w3")["ok"] is True
    assert _call_ws(engine, "dataset.list", "demo", req_id="w4")["ok"] is True
    # Ambiente desconhecido no envelope é rejeitado.
    bad = _call_ws(engine, "dataset.list", "outro", req_id="w5")
    assert bad["error"]["code"] == "invalid_envelope"


def test_exports_over_protocol_do_not_hang(engine: Engine, tmp_path: Path) -> None:
    """Regressão: exportação em thread de trabalho travava ao importar numpy (Windows)."""
    fx = Path(__file__).resolve().parents[2] / "fixtures" / "synthetic"
    a = engine.call("dataset.import", {"path": str(fx / "exemplo_pagamentos.csv")}, req_id="i1")["result"]["id"]
    b = engine.call("dataset.import", {"path": str(fx / "exemplo_repasses.csv")}, req_id="i2")["result"]["id"]
    cfg = {
        "name": "exportação",
        "strategy": "id_amount",
        "left": {"dataset_id": a, "columns": {"key": "id_transacao", "amount": "valor_bruto", "fee": "taxa"}},
        "right": {"dataset_id": b, "columns": {"key": "referencia", "amount": "valor_repasse"}},
        "fee": {"mode": "column"},
    }
    run_id = engine.call("recon.run", {"config": cfg}, req_id="r1")["result"]["id"]
    for kind in ("xlsx", "pdf", "csv"):
        r = engine.call("export.run", {"run_id": run_id, "kind": kind, "path": str(tmp_path / f"rel.{kind}")}, req_id=f"e-{kind}")
        assert r["ok"] and r["result"]["validated"], r


def test_ai_methods_over_protocol_with_streaming(tmp_path: Path) -> None:
    from tests.test_ai import FakeOllama

    fake = FakeOllama()
    data = tmp_path / "data"
    data.mkdir()
    (data / "ai_settings.json").write_text(json.dumps({"enabled": True, "endpoint": fake.endpoint}), encoding="utf-8")
    e = Engine(data)
    try:
        st = e.call("ai.status", req_id="s1")
        assert st["ok"] and st["result"]["ollama"]["reachable"] and st["result"]["selected_installed"]
        # O endereço do Ollama não pode ser alterado pela interface.
        bad = e.call("ai.settings.update", {"endpoint": "http://192.168.0.2:11434"}, req_id="s2")
        assert bad["ok"] is False and bad["error"]["code"] == "invalid_params"
        e.send({"v": 1, "id": "c1", "method": "ai.chat", "params": {"message": "Olá"}})
        kinds: list[str] = []
        while True:
            msg = e.read()
            if msg["type"] == "stream":
                kinds.append(msg["kind"])
            if msg["type"] == "result" and msg["id"] == "c1":
                break
        assert msg["ok"], msg
        assert "start" in kinds and kinds.count("content") >= 1
        conv = e.call("ai.conversation.list", req_id="l1")["result"]
        assert len(conv) == 1 and conv[0]["messages"] == 2
        assert e.call("ai.history.clear", req_id="h1")["result"] == {"deleted": 1}
        off = e.call("ai.settings.update", {"enabled": False}, req_id="s3")
        assert off["ok"] and off["result"]["enabled"] is False
        denied = e.call("ai.chat", {"message": "Olá"}, req_id="c2")
        assert denied["error"]["code"] == "ai_disabled"
    finally:
        e.close()
        fake.close()
