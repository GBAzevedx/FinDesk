"""Ferramentas de documentos chamadas pelo servidor JSON-lines real (processo filho)."""

from __future__ import annotations

import hashlib
import re
from collections.abc import Iterator
from pathlib import Path

import pytest
from pypdf import PdfReader
from reportlab.pdfgen import canvas

from findesk.protocol import m_documents
from tests.test_protocol import Engine

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def engine(tmp_path: Path) -> Iterator[Engine]:
    e = Engine(tmp_path / "data")
    yield e
    e.close()


def _pdf(path: Path, pages: int) -> Path:
    c = canvas.Canvas(str(path))
    for i in range(pages):
        c.drawString(72, 780, f"Pagina {i + 1}")
        c.showPage()
    c.save()
    return path


def test_merge_over_protocol(engine: Engine, tmp_path: Path) -> None:
    a, b = _pdf(tmp_path / "a.pdf", 2), _pdf(tmp_path / "b.pdf", 1)
    out = tmp_path / "saida"
    out.mkdir()
    h = hashlib.sha256(a.read_bytes()).hexdigest()
    caps = engine.call("documents.capabilities")
    assert caps["ok"] and "ocr" in caps["result"]
    r = engine.call("documents.pdf.merge", {"paths": [str(a), str(b)], "out_dir_path": str(out)})
    assert r["ok"], r
    assert len(PdfReader(str(out / r["result"]["files"][0]["name"])).pages) == 3
    assert hashlib.sha256(a.read_bytes()).hexdigest() == h
    bad = engine.call("documents.pdf.rotate", {"path": str(a), "out_dir_path": str(out), "angle": 45})
    assert bad["error"]["code"] == "invalid_params"
    missing = engine.call("documents.pdf.split", {"path": str(tmp_path / "nao.pdf"), "out_dir_path": str(out), "mode": "single"})
    assert missing["error"]["code"] == "file_not_found" and str(tmp_path) not in missing["error"]["message"]


def test_rust_allowlist_matches_methods() -> None:
    src = (ROOT / "src-tauri" / "src" / "allow" / "documents.rs").read_text(encoding="utf-8")
    rust = re.findall(r'^\s+"([a-z_.]+)",$', src, flags=re.MULTILINE)
    assert sorted(rust) == sorted(m_documents.METHODS)
