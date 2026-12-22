"""Backup pelo protocolo stdin/stdout (motor real como processo filho, pasta temporária)."""

from __future__ import annotations

import json
import subprocess
import sys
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
        assert self.read()["type"] == "ready"
        self.n = 0

    def read(self) -> dict[str, Any]:
        assert self.proc.stdout
        line = self.proc.stdout.readline()
        assert line, "motor encerrou inesperadamente"
        return json.loads(line)

    def call(self, method: str, params: dict[str, Any] | None = None, ws: str | None = None) -> dict[str, Any]:
        self.n += 1
        req_id = f"b{self.n}"
        msg: dict[str, Any] = {"v": 1, "id": req_id, "method": method, "params": params or {}}
        if ws:
            msg["ws"] = ws
        assert self.proc.stdin
        self.proc.stdin.write(json.dumps(msg).encode() + b"\n")
        self.proc.stdin.flush()
        while True:
            m = self.read()
            if m["type"] == "result" and m["id"] == req_id:
                return m

    def close(self) -> None:
        if self.proc.poll() is None:
            assert self.proc.stdin
            self.proc.stdin.write(b'{"v":1,"id":"bye","method":"$shutdown"}\n')
            self.proc.stdin.flush()
            self.proc.wait(timeout=30)


@pytest.fixture
def engine(tmp_path: Path):  # type: ignore[no-untyped-def]
    e = Engine(tmp_path / "data")
    yield e
    e.close()


def test_backup_create_list_verify_restore_over_protocol(engine: Engine, fixtures_dir: Path, tmp_path: Path) -> None:
    st = engine.call("backup.status")
    assert st["ok"] and st["result"]["settings"]["auto_enabled"] is False and st["result"]["depends_on_app_open"] is True

    imp = engine.call("dataset.import", {"path": str(fixtures_dir / "exemplo_pagamentos.csv")})
    assert imp["ok"], imp
    created = engine.call("backup.create", {}, ws="personal")
    assert created["ok"], created
    name = created["result"]["name"]
    assert created["result"]["workspaces"] == ["personal"]
    assert str(tmp_path) not in json.dumps(created["result"])  # nenhum caminho completo na resposta

    listed = engine.call("backup.list")
    assert listed["ok"] and listed["result"]["items"][0]["name"] == name
    ver = engine.call("backup.verify", {"location": "default", "name": name})
    assert ver["ok"] and ver["result"]["ok"], ver

    # um dado novo depois do backup
    imp2 = engine.call("dataset.import", {"path": str(fixtures_dir / "exemplo_repasses.csv")})
    assert imp2["ok"]
    assert len(engine.call("dataset.list")["result"]) == 2

    # sem confirmação explícita, nada acontece
    r = engine.call("backup.restore", {"location": "default", "name": name, "workspaces": ["personal"]})
    assert r["error"]["code"] == "confirmation_required"
    # nome com caminho é recusado
    r = engine.call("backup.restore", {"location": "default", "name": "../personal.sqlite3", "workspaces": ["personal"], "confirm": True})
    assert r["error"]["code"] == "invalid_backup_name"

    r = engine.call("backup.restore", {"location": "default", "name": name, "workspaces": ["personal"], "confirm": True})
    assert r["ok"], r
    assert r["result"]["safety_backup"]
    datasets = engine.call("dataset.list")
    assert datasets["ok"] and len(datasets["result"]) == 1  # estado do backup, motor segue funcionando

    # destino escolhido que some (disco desconectado): erro claro, motor continua respondendo
    ext = tmp_path / "externo"
    ext.mkdir()
    assert engine.call("backup.settings.update", {"out_dir_path": str(ext)})["ok"]
    ext.rmdir()
    bad = engine.call("backup.create", {})
    assert bad["error"]["code"] == "backup_dir_unavailable"
    assert engine.call("engine.info")["ok"]
    assert engine.call("backup.settings.update", {"interval_hours": 5})["error"]["code"] == "invalid_interval"
    assert engine.call("backup.settings.update", {"destination": "default"})["ok"]
