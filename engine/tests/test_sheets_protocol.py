"""Métodos `sheets.*` chamados pelo servidor JSON-lines real (processo filho)."""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from findesk.protocol import m_sheets
from findesk.protocol.methods import METHODS

ENGINE_DIR = Path(__file__).resolve().parents[1]
RUST_ALLOW = ENGINE_DIR.parent / "src-tauri" / "src" / "allow" / "sheets.rs"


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

    def read(self) -> dict[str, Any]:
        assert self.proc.stdout
        line = self.proc.stdout.readline()
        assert line, "motor encerrou inesperadamente"
        return json.loads(line)

    def call(self, method: str, params: dict[str, Any], req_id: str = "s1") -> tuple[dict[str, Any], list[dict[str, Any]]]:
        assert self.proc.stdin
        self.proc.stdin.write(json.dumps({"v": 1, "id": req_id, "method": method, "params": params}).encode() + b"\n")
        self.proc.stdin.flush()
        progress = []
        while True:
            msg = self.read()
            if msg["type"] == "progress":
                progress.append(msg)
            elif msg["type"] == "result" and msg["id"] == req_id:
                return msg, progress

    def close(self) -> None:
        if self.proc.poll() is None:
            assert self.proc.stdin
            self.proc.stdin.write(b'{"v": 1, "id": "bye", "method": "$shutdown"}\n')
            self.proc.stdin.flush()
            self.proc.wait(timeout=10)


@pytest.fixture
def engine(tmp_path: Path):  # type: ignore[no-untyped-def]
    e = Engine(tmp_path / "data")
    yield e
    e.close()


def test_allowlist_mirrors_python_methods() -> None:
    rust = set(re.findall(r'"(sheets\.[a-z_.]+)"', RUST_ALLOW.read_text(encoding="utf-8")))
    assert rust == set(m_sheets.METHODS)
    assert set(m_sheets.METHODS) <= set(METHODS)


def test_import_preview_run_export_via_server(engine: Engine, tmp_path: Path) -> None:
    a = tmp_path / "a.csv"
    a.write_bytes("código;valor\n001;1.234,56\n002;10,00\n001;1.234,56\n".encode("cp1252"))
    b = tmp_path / "b.csv"
    b.write_text("código;valor\n003;5,00\n", encoding="utf-8")
    r, prog = engine.call("sheets.import", {"paths": [str(a), str(b)], "items": [{"name": "Primeiro"}]})
    assert r["ok"], r
    ids = [d["id"] for d in r["result"]["imported"]]
    assert [d["name"] for d in r["result"]["imported"]] == ["Primeiro", "b"] and prog

    r, _ = engine.call("sheets.preview", {"operation": "merge", "params": {"dataset_ids": ids}})
    assert r["ok"] and r["result"]["mode"] == "preview" and r["result"]["stats"]["output_rows"] == 4
    assert r["result"]["outputs"][0]["sample"][0] == ["001", "1.234,56", "a.csv"]
    listed, _ = engine.call("dataset.list", {})
    assert len(listed["result"]) == 2  # prévia não grava nada

    r, _ = engine.call("sheets.run", {"operation": "dedupe", "params": {"dataset_id": ids[0], "columns": ["código"]}, "output_name": "Sem duplicados"})
    assert r["ok"] and r["result"]["validated"] and r["result"]["stats"]["duplicate_rows"] == 1
    new_id = r["result"]["outputs"][0]["dataset_id"]
    rows, _ = engine.call("dataset.rows", {"dataset_id": new_id})
    assert [x["cells"] for x in rows["result"]["rows"]] == [["001", "1.234,56"], ["002", "10,00"]]

    out = tmp_path / "x.xlsx"
    r, _ = engine.call("sheets.export", {"dataset_id": new_id, "kind": "xlsx", "out_path": str(out)})
    assert r["ok"] and r["result"]["validated"] and out.exists()

    r, _ = engine.call("sheets.preview", {"operation": "std_money", "params": {"dataset_id": ids[0], "columns": ["nao existe"]}})
    assert not r["ok"] and r["error"]["code"] == "column_not_found"
    r, _ = engine.call("sheets.preview", {"operation": "eval", "params": {}})
    assert not r["ok"] and r["error"]["code"] == "unknown_operation"
    r, _ = engine.call("sheets.run", {"operation": "trim", "params": {"dataset_id": ids[0]}, "path": "C:\\x"})
    assert not r["ok"] and r["error"]["code"] == "invalid_params"


def test_templates_via_server(engine: Engine) -> None:
    r, _ = engine.call("sheets.template.save", {"name": "Datas BR", "operation": "std_dates", "params": {"dataset_id": 3, "columns": ["Data"]}})
    assert r["ok"] and r["result"]["params"] == {"columns": ["Data"]}
    r, _ = engine.call("sheets.template.list", {"operation": "std_dates"})
    assert [t["name"] for t in r["result"]] == ["Datas BR"]
    r, _ = engine.call("sheets.template.save", {"name": "Datas BR", "operation": "std_dates", "params": {"columns": ["X"]}})
    assert not r["ok"] and r["error"]["code"] == "template_name_taken"
    r, _ = engine.call("sheets.catalog", {})
    assert {"id": "lookup", "label": "Cruzar por identificador (PROCV/PROCX)", "category": "compare"} in r["result"]
