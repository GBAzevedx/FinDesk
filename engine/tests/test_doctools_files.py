"""Testes de renomear em massa (cópias), organizar por categoria/data e duplicados."""

from __future__ import annotations

import hashlib
import os
from datetime import date, datetime
from pathlib import Path
from typing import Any

import pytest

from findesk.core.cancel import CancelToken, Progress
from findesk.core.errors import CancelledError, FileAccessError
from findesk.doctools import files
from findesk.protocol import m_documents
from findesk.services.workspace import WorkspaceManager


def call(ws: WorkspaceManager, method: str, params: dict[str, Any], prog: Progress | None = None) -> Any:
    spec = m_documents.METHODS[method]
    return spec.handler(ws.view(), spec.params.model_validate(params), prog or Progress())


def write(path: Path, content: bytes = b"x", mtime: datetime | None = None) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    if mtime is not None:
        ts = mtime.timestamp()
        os.utime(path, (ts, ts))
    return path


def snapshot(root: Path) -> dict[str, str]:
    return {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(root.rglob("*")) if p.is_file()}


@pytest.fixture
def out(tmp_path: Path) -> Path:
    d = tmp_path / "saida"
    d.mkdir()
    return d


# ------------------------------------------------------------ renomear


def test_new_name_rules() -> None:
    rule = files.RenameRule(prefix="NF ", find="boleto", replace="pagamento", numbering=True, start=7, digits=3)
    assert files.new_name("boleto_marco.PDF", 0, 0, rule, date(2024, 1, 1)) == "NF pagamento_marco_007.pdf"
    rule = files.RenameRule(date="today", date_format="dd-mm-yyyy", date_position="suffix", separator="-")
    assert files.new_name("a.txt", 0, 0, rule, date(2024, 3, 9)) == "a-09-03-2024.txt"
    rule = files.RenameRule(find="X", replace="y", case_sensitive=False)
    assert files.new_name("xXx.csv", 0, 0, rule, date.today()) == "yyy.csv"
    assert files.new_name("a.txt", 0, 0, files.RenameRule(find="a"), date.today()) == ""
    rule = files.RenameRule(prefix="a/b:")
    assert files.new_name("c.txt", 0, 0, rule, date.today()) == "a_b_c.txt"  # sem separadores de pasta


def test_rename_preview_detects_conflicts(ws: WorkspaceManager, tmp_path: Path, out: Path) -> None:
    a = write(tmp_path / "src" / "relatorio 1.txt")
    b = write(tmp_path / "src" / "relatorio 2.txt")
    c = write(tmp_path / "src" / "outro.csv")
    write(out / "outro.csv", b"ja existe")
    rule = {"find": " 1", "replace": " 2"}
    r = call(ws, "documents.files.rename_preview", {"paths": [str(a), str(b), str(c)], "rule": rule, "out_dir_path": str(out)})
    assert [(x["old"], x["new"], x["status"]) for x in r["plan"]] == [
        ("relatorio 1.txt", "relatorio 2.txt", "ok"),
        ("relatorio 2.txt", "relatorio 2.txt", "conflict"),
        ("outro.csv", "outro.csv", "exists"),
    ]


def test_rename_creates_copies_only(ws: WorkspaceManager, tmp_path: Path, out: Path) -> None:
    src = tmp_path / "src"
    a = write(src / "b.txt", b"conteudo b", datetime(2023, 5, 1, 12))
    b = write(src / "a.txt", b"conteudo a", datetime(2024, 6, 2, 12))
    before = snapshot(src)
    rule = {"prefix": "doc_", "numbering": True, "digits": 2, "number_position": "prefix", "date": "modified", "date_position": "suffix"}
    r = call(ws, "documents.files.rename", {"paths": [str(a), str(b)], "rule": rule, "out_dir_path": str(out)})
    names = [f["name"] for f in r["files"]]
    assert names == ["01_doc_b_2023-05-01.txt", "02_doc_a_2024-06-02.txt"]  # numeração segue a ordem escolhida
    assert (out / names[0]).read_bytes() == b"conteudo b"
    assert snapshot(src) == before  # originais intactos (nada renomeado nem movido)
    assert (out / names[0]).stat().st_mtime == pytest.approx(a.stat().st_mtime, abs=1)


def test_rename_conflicts_get_numbers(ws: WorkspaceManager, tmp_path: Path, out: Path) -> None:
    a = write(tmp_path / "x" / "nota.txt", b"1")
    b = write(tmp_path / "y" / "nota.txt", b"2")
    write(out / "nota.txt", b"anterior")
    r = call(ws, "documents.files.rename", {"paths": [str(a), str(b)], "rule": {}, "out_dir_path": str(out)})
    assert [f["name"] for f in r["files"]] == ["nota (2).txt", "nota (3).txt"]
    assert (out / "nota.txt").read_bytes() == b"anterior"


# ------------------------------------------------------------ pastas


def test_walk_skips_links_hidden_and_respects_limits(tmp_path: Path) -> None:
    root = tmp_path / "pasta"
    write(root / "a.pdf")
    write(root / "sub" / "b.txt")
    write(root / "sub" / "fundo" / "c.txt")
    write(root / "desktop.ini")
    write(root / "~$planilha.xlsx")
    write(root / ".oculto" / "d.txt")
    linked = False
    try:
        os.symlink(root / "a.pdf", root / "atalho.pdf")
        linked = True
    except OSError:
        pass  # criar links simbólicos exige privilégio no Windows
    got = files.walk(root)
    assert [s.rel for s in got.items] == ["a.pdf", "sub/b.txt", "sub/fundo/c.txt"]
    assert got.skipped_hidden == 3
    if linked:
        assert got.skipped_links == 1
    shallow = files.walk(root, max_depth=1)
    assert [s.rel for s in shallow.items] == ["a.pdf", "sub/b.txt"] and shallow.depth_limited
    few = files.walk(root, max_files=2)
    assert len(few.items) == 2 and few.truncated and "2 arquivos" in few.warnings[0]
    flat = files.walk(root, recursive=False)
    assert [s.rel for s in flat.items] == ["a.pdf"]


def test_folder_and_files_are_exclusive(ws: WorkspaceManager, tmp_path: Path) -> None:
    a = write(tmp_path / "a.txt")
    with pytest.raises(Exception, match="somente um"):
        call(ws, "documents.files.duplicates", {"paths": [str(a)], "folder_path": str(tmp_path)})
    with pytest.raises(Exception, match="somente um"):
        call(ws, "documents.files.duplicates", {})
    with pytest.raises(FileAccessError):
        call(ws, "documents.files.duplicates", {"folder_path": str(tmp_path / "nao-existe")})


# ------------------------------------------------------------ organizar


def test_organize_by_category_from_folder(ws: WorkspaceManager, tmp_path: Path) -> None:
    root = tmp_path / "pasta"
    write(root / "extrato.pdf", b"pdf")
    write(root / "foto.JPG", b"jpg")
    write(root / "sub" / "dados.xlsx", b"xlsx")
    write(root / "notas.xml", b"xml")
    write(root / "programa.bin", b"bin")
    out = root / "Organizado"  # saída dentro da pasta de origem: não pode ser relida
    out.mkdir()
    before = snapshot(root)
    prev = call(ws, "documents.files.organize_preview", {"folder_path": str(root), "mode": "category", "out_dir_path": str(out)})
    assert {p["source"]: p["folder"] for p in prev["plan"]} == {
        "extrato.pdf": "PDFs",
        "foto.JPG": "Imagens",
        "notas.xml": "XML e notas fiscais",
        "programa.bin": "Outros",
        "sub/dados.xlsx": "Planilhas",
    }
    r = call(ws, "documents.files.organize", {"folder_path": str(root), "mode": "category", "out_dir_path": str(out)})
    assert (out / "PDFs" / "extrato.pdf").read_bytes() == b"pdf"
    assert (out / "Planilhas" / "dados.xlsx").exists()
    assert {f["folder"] for f in r["folders"]} == {"PDFs", "Imagens", "XML e notas fiscais", "Outros", "Planilhas"}
    after = snapshot(root)
    assert {k: v for k, v in after.items() if not k.startswith("Organizado/")} == before
    # Segunda execução: a pasta de saída é ignorada na leitura e nada é sobrescrito.
    r2 = call(ws, "documents.files.organize", {"folder_path": str(root), "mode": "category", "out_dir_path": str(out)})
    assert len(r2["files"]) == 5 and (out / "PDFs" / "extrato (2).pdf").exists()


def test_organize_by_date(ws: WorkspaceManager, tmp_path: Path, out: Path) -> None:
    a = write(tmp_path / "extrato_2024-03-15.pdf", mtime=datetime(2020, 1, 1, 12))
    b = write(tmp_path / "nota 15-01-2023.txt", mtime=datetime(2020, 1, 1, 12))
    c = write(tmp_path / "sem data.txt", mtime=datetime(2022, 7, 10, 12))
    d = write(tmp_path / "boleto 20211231.pdf", mtime=datetime(2020, 1, 1, 12))
    e = write(tmp_path / "ambiguo 01-02-24.txt", mtime=datetime(2020, 1, 1, 12))
    paths = [str(p) for p in (a, b, c, d, e)]
    by_name = call(ws, "documents.files.organize_preview", {"paths": paths, "mode": "date", "date_source": "name"})
    assert [p["folder"] for p in by_name["plan"]] == [
        "2024/03 - Março",
        "2023/01 - Janeiro",
        "Sem data no nome",
        "2021/12 - Dezembro",
        "Sem data no nome",  # ano com 2 dígitos é ambíguo: não é convertido
    ]
    by_mtime = call(ws, "documents.files.organize_preview", {"paths": paths, "mode": "date", "date_source": "modified", "granularity": "year"})
    assert [p["folder"] for p in by_mtime["plan"]] == ["2020", "2020", "2022", "2020", "2020"]
    r = call(ws, "documents.files.organize", {"paths": paths, "mode": "date", "date_source": "name", "out_dir_path": str(out)})
    assert (out / "2024" / "03 - Março" / "extrato_2024-03-15.pdf").exists()
    assert len(r["files"]) == 5 and a.exists() and b.exists()


def test_organize_refuses_file_named_like_folder(ws: WorkspaceManager, tmp_path: Path, out: Path) -> None:
    a = write(tmp_path / "a.pdf")
    write(out / "PDFs", b"um arquivo com nome de pasta")
    with pytest.raises(FileAccessError):
        call(ws, "documents.files.organize", {"paths": [str(a)], "mode": "category", "out_dir_path": str(out)})
    assert (out / "PDFs").read_bytes() == b"um arquivo com nome de pasta"


# ------------------------------------------------------------ duplicados


def test_duplicates_by_hash_nothing_deleted(ws: WorkspaceManager, tmp_path: Path) -> None:
    root = tmp_path / "pasta"
    write(root / "a.pdf", b"mesmo conteudo")
    write(root / "copia de a.pdf", b"mesmo conteudo")
    write(root / "sub" / "a (1).pdf", b"mesmo conteudo")
    write(root / "b.pdf", b"outro conteudo")
    write(root / "c.pdf", b"mesmo tamanho!")  # mesmo tamanho, conteúdo diferente
    before = snapshot(root)
    r = call(ws, "documents.files.duplicates", {"folder_path": str(root)})
    assert len(r["groups"]) == 1
    g = r["groups"][0]
    assert sorted(f["rel"] for f in g["files"]) == ["a.pdf", "copia de a.pdf", "sub/a (1).pdf"]
    assert g["sha256"] == hashlib.sha256(b"mesmo conteudo").hexdigest()
    assert r["duplicate_files"] == 2 and r["wasted_bytes"] == 2 * len(b"mesmo conteudo")
    assert r["scanned"] == 5
    assert snapshot(root) == before


def test_duplicates_cancel(ws: WorkspaceManager, tmp_path: Path) -> None:
    root = tmp_path / "pasta"
    for i in range(3):
        write(root / f"{i}.txt", b"igual")
    token = CancelToken()
    token.cancel()
    with pytest.raises(CancelledError):
        call(ws, "documents.files.duplicates", {"folder_path": str(root)}, Progress(token=token))
