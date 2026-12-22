"""Testes das ferramentas de PDF, imagens, texto/tabelas e OCR (módulo Documentos).

Todos os arquivos são sintéticos, criados no próprio teste (reportlab, pypdf, pillow).
"""

from __future__ import annotations

import csv
import hashlib
import subprocess
from pathlib import Path
from typing import Any

import pytest
from PIL import Image
from pypdf import PdfReader, PdfWriter
from pypdf.generic import ArrayObject, DictionaryObject, NameObject, NumberObject, TextStringObject
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

from findesk.core.cancel import CancelToken, Progress
from findesk.core.errors import CancelledError, ConflictError, FinDeskError, LimitExceededError, UnsupportedFileError, ValidationError
from findesk.doctools import common, images, ocr, pdf, text
from findesk.protocol import m_documents
from findesk.services.workspace import WorkspaceManager

# ------------------------------------------------------------------ fábricas


def make_pdf(path: Path, pages: int, *, label: str = "Pagina", compress: bool = True, lines: int = 1) -> Path:
    c = canvas.Canvas(str(path), pagesize=A4, pageCompression=1 if compress else 0)
    for i in range(1, pages + 1):
        for k in range(lines):
            c.drawString(72, 780 - 14 * k, f"{label} {i} linha {k} conteudo sintetico")
        c.showPage()
    c.save()
    return path


def make_encrypted(path: Path) -> Path:
    w = PdfWriter()
    w.add_blank_page(200, 200)
    w.encrypt("senha-de-teste")
    with path.open("wb") as fh:
        w.write(fh)
    return path


def make_signed(path: Path, *, with_byte_range: bool = True) -> Path:
    """PDF com um campo de assinatura /Sig mínimo (não é uma assinatura criptográfica real)."""
    src = make_pdf(path.with_suffix(".base.pdf"), 1)
    w = PdfWriter(clone_from=PdfReader(str(src)))
    sig = DictionaryObject({NameObject("/Type"): NameObject("/Sig"), NameObject("/Filter"): NameObject("/Adobe.PPKLite")})
    if with_byte_range:
        sig[NameObject("/ByteRange")] = ArrayObject([NumberObject(0), NumberObject(10), NumberObject(20), NumberObject(30)])
    field = DictionaryObject(
        {
            NameObject("/FT"): NameObject("/Sig"),
            NameObject("/T"): TextStringObject("Assinatura1"),
            NameObject("/V"): w._add_object(sig),
        }
    )
    acro = DictionaryObject({NameObject("/Fields"): ArrayObject([w._add_object(field)]), NameObject("/SigFlags"): NumberObject(3)})
    w._root_object[NameObject("/AcroForm")] = w._add_object(acro)
    with path.open("wb") as fh:
        w.write(fh)
    src.unlink()
    return path


def make_image(path: Path, size: tuple[int, int], *, mode: str = "RGB", orientation: int | None = None) -> Path:
    im = Image.new(mode, size, (200, 30, 30) if mode == "RGB" else (200, 30, 30, 128))
    if orientation is not None:
        exif = Image.Exif()
        exif[0x0112] = orientation
        im.save(path, exif=exif)
    else:
        im.save(path)
    return path


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def page_texts(path: Path) -> list[str]:
    return [(p.extract_text() or "").split(" linha")[0] for p in PdfReader(str(path)).pages]


@pytest.fixture
def out(tmp_path: Path) -> Path:
    d = tmp_path / "saida"
    d.mkdir()
    return d


def call(ws: WorkspaceManager, method: str, params: dict[str, Any], prog: Progress | None = None) -> Any:
    spec = m_documents.METHODS[method]
    return spec.handler(ws.view(), spec.params.model_validate(params), prog or Progress())


# ------------------------------------------------------------------ união


def test_merge_respects_order_and_keeps_originals(ws: WorkspaceManager, tmp_path: Path, out: Path) -> None:
    a = make_pdf(tmp_path / "a.pdf", 2, label="A")
    b = make_pdf(tmp_path / "b.pdf", 3, label="B")
    before = {p: sha(p) for p in (a, b)}
    r = call(ws, "documents.pdf.merge", {"paths": [str(b), str(a)], "out_dir_path": str(out), "name": "junto"})
    created = out / r["files"][0]["name"]
    assert created.name == "junto.pdf" and r["files"][0]["pages"] == 5
    assert page_texts(created) == ["B 1", "B 2", "B 3", "A 1", "A 2"]
    assert {p: sha(p) for p in (a, b)} == before
    assert r["files"][0]["sha256"] == sha(created)
    hist = ws.db().query("SELECT kind, status FROM operations ORDER BY id DESC LIMIT 1")
    assert hist[0]["kind"] == "documents" and hist[0]["status"] == "completed"


def test_merge_needs_two(ws: WorkspaceManager, tmp_path: Path, out: Path) -> None:
    a = make_pdf(tmp_path / "a.pdf", 1)
    with pytest.raises(ValidationError):
        call(ws, "documents.pdf.merge", {"paths": [str(a)], "out_dir_path": str(out)})


def test_unique_output_never_overwrites(ws: WorkspaceManager, tmp_path: Path, out: Path) -> None:
    a = make_pdf(tmp_path / "a.pdf", 1)
    b = make_pdf(tmp_path / "b.pdf", 1)
    existing = out / "PDFs unidos.pdf"
    existing.write_bytes(b"conteudo anterior")
    r1 = call(ws, "documents.pdf.merge", {"paths": [str(a), str(b)], "out_dir_path": str(out)})
    r2 = call(ws, "documents.pdf.merge", {"paths": [str(a), str(b)], "out_dir_path": str(out)})
    assert existing.read_bytes() == b"conteudo anterior"
    assert [r1["files"][0]["name"], r2["files"][0]["name"]] == ["PDFs unidos (2).pdf", "PDFs unidos (3).pdf"]


def test_write_new_file_refuses_race(tmp_path: Path) -> None:
    target = tmp_path / "x.txt"

    def writer(tmp: Path) -> None:
        tmp.write_text("novo")
        target.write_text("outro programa")  # alguém cria o mesmo nome durante a gravação

    with pytest.raises(ConflictError):
        common.write_new_file(target, writer, lambda _tmp: None)
    assert target.read_text() == "outro programa"
    assert [p.name for p in tmp_path.iterdir()] == ["x.txt"]  # temporário removido


# ---------------------------------------------------------- separar/extrair


def test_split_modes(ws: WorkspaceManager, tmp_path: Path, out: Path) -> None:
    src = make_pdf(tmp_path / "doc.pdf", 5)
    h = sha(src)
    r = call(ws, "documents.pdf.split", {"path": str(src), "out_dir_path": str(out), "mode": "ranges", "ranges": "1-2, 4"})
    assert [f["pages"] for f in r["files"]] == [2, 1]
    assert page_texts(out / r["files"][1]["name"]) == ["Pagina 4"]
    assert r["files"][0]["name"] == "doc - páginas 1-2.pdf"
    r = call(ws, "documents.pdf.split", {"path": str(src), "out_dir_path": str(out), "mode": "every", "every": 2})
    assert [f["pages"] for f in r["files"]] == [2, 2, 1]
    r = call(ws, "documents.pdf.split", {"path": str(src), "out_dir_path": str(out), "mode": "single"})
    assert len(r["files"]) == 5 and all(f["pages"] == 1 for f in r["files"])
    assert sha(src) == h


@pytest.mark.parametrize("spec", ["3-1", "7", "a-b", "", "0"])
def test_invalid_ranges(spec: str) -> None:
    with pytest.raises(ValidationError):
        pdf.parse_page_groups(spec, 5)


def test_page_list_rejects_repeats() -> None:
    assert pdf.parse_page_list("3,1-2", 5) == [2, 0, 1]
    with pytest.raises(ValidationError):
        pdf.parse_page_list("1-3,2", 5)


def test_extract_pages(ws: WorkspaceManager, tmp_path: Path, out: Path) -> None:
    src = make_pdf(tmp_path / "doc.pdf", 6)
    r = call(ws, "documents.pdf.extract", {"path": str(src), "out_dir_path": str(out), "pages": "5,2-3"})
    assert page_texts(out / r["files"][0]["name"]) == ["Pagina 5", "Pagina 2", "Pagina 3"]


# --------------------------------------------------------- reordenar/rotacionar


def test_reorder(ws: WorkspaceManager, tmp_path: Path, out: Path) -> None:
    src = make_pdf(tmp_path / "doc.pdf", 3)
    r = call(ws, "documents.pdf.reorder", {"path": str(src), "out_dir_path": str(out), "order": [3, 1, 2]})
    assert page_texts(out / r["files"][0]["name"]) == ["Pagina 3", "Pagina 1", "Pagina 2"]
    with pytest.raises(ValidationError):
        call(ws, "documents.pdf.reorder", {"path": str(src), "out_dir_path": str(out), "order": [1, 1, 2]})


def test_rotate_selected_pages(ws: WorkspaceManager, tmp_path: Path, out: Path) -> None:
    src = make_pdf(tmp_path / "doc.pdf", 3)
    h = sha(src)
    r = call(ws, "documents.pdf.rotate", {"path": str(src), "out_dir_path": str(out), "angle": 90, "pages": "1,3"})
    rotated = PdfReader(str(out / r["files"][0]["name"]))
    assert [p.rotation for p in rotated.pages] == [90, 0, 90]
    r = call(ws, "documents.pdf.rotate", {"path": str(src), "out_dir_path": str(out), "angle": 270})
    assert [p.rotation for p in PdfReader(str(out / r["files"][0]["name"])).pages] == [270, 270, 270]
    assert sha(src) == h
    assert all(p.rotation == 0 for p in PdfReader(str(src)).pages)


def test_rotate_rejects_invalid_angle(ws: WorkspaceManager, tmp_path: Path, out: Path) -> None:
    src = make_pdf(tmp_path / "doc.pdf", 1)
    with pytest.raises(Exception, match="angle"):
        call(ws, "documents.pdf.rotate", {"path": str(src), "out_dir_path": str(out), "angle": 45})


# ---------------------------------------------------------------- compressão


def test_compress_reports_sizes_honestly(ws: WorkspaceManager, tmp_path: Path, out: Path) -> None:
    big = make_pdf(tmp_path / "grande.pdf", 3, compress=False, lines=40)
    r = call(ws, "documents.pdf.compress", {"paths": [str(big)], "out_dir_path": str(out)})
    res = r["results"][0]
    assert res["status"] == "reduced" and res["after"] < res["before"] == big.stat().st_size
    created = out / res["name"]
    assert created.stat().st_size == res["after"] and len(PdfReader(str(created)).pages) == 3


def test_compress_does_not_write_when_not_reduced(ws: WorkspaceManager, tmp_path: Path, out: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    src = make_pdf(tmp_path / "doc.pdf", 1)
    real_write = PdfWriter.write

    def bigger(self: PdfWriter, stream: Any) -> Any:
        res = real_write(self, stream)
        stream.write(b"\n%" + b"x" * 100_000)  # simula um resultado maior que o original
        return res

    monkeypatch.setattr(PdfWriter, "write", bigger)
    r = call(ws, "documents.pdf.compress", {"paths": [str(src)], "out_dir_path": str(out)})
    assert r["results"][0]["status"] == "not_reduced" and r["files"] == []
    assert list(out.iterdir()) == []


# ------------------------------------------------------- segurança de PDF


def test_encrypted_pdf_is_refused(ws: WorkspaceManager, tmp_path: Path, out: Path) -> None:
    enc = make_encrypted(tmp_path / "protegido.pdf")
    ok = make_pdf(tmp_path / "ok.pdf", 1)
    with pytest.raises(UnsupportedFileError) as exc:
        call(ws, "documents.pdf.merge", {"paths": [str(ok), str(enc)], "out_dir_path": str(out)})
    assert exc.value.code == "pdf_encrypted" and "senha" in exc.value.message
    assert list(out.iterdir()) == []
    info = call(ws, "documents.inspect", {"paths": [str(enc)]})["items"][0]
    assert info["encrypted"] is True and info["error"]["code"] == "pdf_encrypted"
    hist = ws.db().query("SELECT status FROM operations ORDER BY id DESC LIMIT 1")
    assert hist[0]["status"] == "failed"


def test_corrupted_pdf_has_clear_error(ws: WorkspaceManager, tmp_path: Path, out: Path) -> None:
    bad = tmp_path / "quebrado.pdf"
    bad.write_bytes(b"%PDF-1.4\nisto nao e um pdf de verdade\n")
    with pytest.raises(UnsupportedFileError) as exc:
        call(ws, "documents.pdf.split", {"path": str(bad), "out_dir_path": str(out), "mode": "single"})
    assert exc.value.code in {"pdf_invalid", "pdf_empty"}
    assert str(tmp_path) not in exc.value.message
    info = call(ws, "documents.inspect", {"paths": [str(bad)]})["items"][0]
    assert info["error"]["code"] in {"pdf_invalid", "pdf_empty"}


def test_signature_requires_confirmation(ws: WorkspaceManager, tmp_path: Path, out: Path) -> None:
    signed = make_signed(tmp_path / "assinado.pdf")
    plain = make_pdf(tmp_path / "comum.pdf", 1)
    info = call(ws, "documents.inspect", {"paths": [str(signed), str(plain)]})["items"]
    assert info[0]["signed"] is True and info[1]["signed"] is False
    params = {"paths": [str(signed), str(plain)], "out_dir_path": str(out)}
    with pytest.raises(ConflictError) as exc:
        call(ws, "documents.pdf.merge", params)
    assert exc.value.code == "signature_confirmation_required" and exc.value.details["files"] == ["assinado.pdf"]
    assert list(out.iterdir()) == []
    r = call(ws, "documents.pdf.merge", {**params, "confirm_signature": True})
    assert r["files"][0]["pages"] == 2 and "assinatura" in r["warnings"][0]


def test_signature_detected_structurally(tmp_path: Path) -> None:
    # Sem /ByteRange no arquivo: a detecção vem do campo /FT /Sig preenchido e de /SigFlags.
    p = make_signed(tmp_path / "s.pdf", with_byte_range=False)
    assert b"/ByteRange" not in p.read_bytes()
    assert pdf.load_pdf(p).signed is True
    assert pdf.load_pdf(make_pdf(tmp_path / "n.pdf", 1)).signed is False


def test_page_limit(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    src = make_pdf(tmp_path / "doc.pdf", 4)
    with pytest.raises(LimitExceededError):
        pdf.load_pdf(src, max_pages=3)


def test_inspect_pdf_details(ws: WorkspaceManager, tmp_path: Path) -> None:
    src = make_pdf(tmp_path / "doc.pdf", 2)
    info = call(ws, "documents.inspect", {"paths": [str(src)]})["items"][0]
    assert info["pages"] == 2 and info["has_text"] and not info["encrypted"]
    assert info["page_rows"][0] == {
        "n": 1,
        "width_mm": 210,
        "height_mm": 297,
        "rotation": 0,
        "has_text": True,
        "excerpt": "Pagina 1 linha 0 conteudo sintetico",
    }


# ---------------------------------------------------------------- cancelamento


def test_cancel_before_writing(ws: WorkspaceManager, tmp_path: Path, out: Path) -> None:
    a = make_pdf(tmp_path / "a.pdf", 5)
    b = make_pdf(tmp_path / "b.pdf", 5)
    token = CancelToken()
    calls = {"n": 0}

    def emit(stage: str, done: int, total: int) -> None:
        calls["n"] += 1
        if stage == "Unindo páginas":
            token.cancel()

    with pytest.raises(CancelledError):
        call(ws, "documents.pdf.merge", {"paths": [str(a), str(b)], "out_dir_path": str(out)}, Progress(emit, token, min_interval=0))
    assert list(out.iterdir()) == []
    hist = ws.db().query("SELECT status FROM operations ORDER BY id DESC LIMIT 1")
    assert hist[0]["status"] == "cancelled"


# ---------------------------------------------------------------- imagens


def test_images_to_pdf_order_size_and_exif(ws: WorkspaceManager, tmp_path: Path, out: Path) -> None:
    wide = make_image(tmp_path / "larga.png", (400, 200))
    rotated = make_image(tmp_path / "foto.jpg", (400, 200), orientation=6)  # exibida em pé (200×400)
    alpha = make_image(tmp_path / "transp.png", (100, 100), mode="RGBA")
    hashes = [sha(p) for p in (wide, rotated, alpha)]
    r = call(ws, "documents.images.to_pdf", {"paths": [str(rotated), str(wide), str(alpha)], "out_dir_path": str(out), "page_size": "a4"})
    reader = PdfReader(str(out / r["files"][0]["name"]))
    sizes = [(float(p.mediabox.width), float(p.mediabox.height)) for p in reader.pages]
    assert len(sizes) == 3
    assert sizes[0][0] < sizes[0][1]  # EXIF aplicado: retrato
    assert sizes[1][0] > sizes[1][1]  # imagem larga: paisagem (orientação automática)
    assert round(sizes[2][0]) == 595 and round(sizes[2][1]) == 842  # A4 retrato
    assert [sha(p) for p in (wide, rotated, alpha)] == hashes


def test_images_fit_page(ws: WorkspaceManager, tmp_path: Path, out: Path) -> None:
    im = Image.new("RGB", (300, 150), "white")
    p = tmp_path / "a.png"
    im.save(p, dpi=(150, 150))
    r = call(ws, "documents.images.to_pdf", {"paths": [str(p)], "out_dir_path": str(out), "page_size": "fit", "margin_mm": 0})
    page = PdfReader(str(out / r["files"][0]["name"])).pages[0]
    assert round(float(page.mediabox.width)) == 144 and round(float(page.mediabox.height)) == 72


def test_giant_and_invalid_images(ws: WorkspaceManager, tmp_path: Path, out: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    p = make_image(tmp_path / "a.png", (100, 100))
    monkeypatch.setattr(images, "MAX_IMAGE_PIXELS", 5_000)
    with pytest.raises(LimitExceededError):
        call(ws, "documents.images.to_pdf", {"paths": [str(p)], "out_dir_path": str(out)})
    info = call(ws, "documents.inspect", {"paths": [str(p)]})["items"][0]
    assert info["error"]["code"] == "image_too_large"
    monkeypatch.undo()
    bad = tmp_path / "falsa.png"
    bad.write_bytes(b"\x89PNG\r\n\x1a\nlixo")
    with pytest.raises(UnsupportedFileError):
        call(ws, "documents.images.to_pdf", {"paths": [str(bad)], "out_dir_path": str(out)})
    assert list(out.iterdir()) == []


def test_decompression_bomb_is_handled(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    p = make_image(tmp_path / "a.png", (200, 200))
    monkeypatch.setattr(Image, "MAX_IMAGE_PIXELS", 10_000)  # 40.000 px > 2× limite → DecompressionBombError
    with pytest.raises(LimitExceededError):
        images.open_image(p)


def test_image_thumbnail(ws: WorkspaceManager, tmp_path: Path) -> None:
    p = make_image(tmp_path / "foto.jpg", (1200, 600), orientation=6)
    info = call(ws, "documents.inspect", {"paths": [str(p)]})["items"][0]
    assert info["width"] == 600 and info["height"] == 1200 and info["exif_rotated"] is True
    assert info["thumbnail"].startswith("data:image/png;base64,")
    import base64
    import io

    thumb = Image.open(io.BytesIO(base64.b64decode(info["thumbnail"].split(",", 1)[1])))
    assert max(thumb.size) <= common.THUMB_PX and thumb.size[1] > thumb.size[0]


# ---------------------------------------------------------- texto e tabelas


def make_table_pdf(path: Path) -> Path:
    c = canvas.Canvas(str(path), pagesize=A4)
    c.setFont("Helvetica", 10)
    c.drawString(72, 790, "Relatorio de despesas")
    rows = [("Data", "Descricao", "Valor"), ("01/02/2024", "Aluguel escritorio", "1.234,56"), ("05/02/2024", "=SOMA(A1)", "210,00")]
    y = 750
    for row in rows:
        for x, v in zip((72, 200, 420), row, strict=True):
            c.drawString(x, y, v)
        y -= 16
    c.drawString(72, 600, "Texto livre depois da tabela.")
    c.showPage()
    c.drawString(72, 790, "Segunda pagina sem tabela")
    c.save()
    return path


def test_text_extract_and_export(ws: WorkspaceManager, tmp_path: Path, out: Path) -> None:
    src = make_pdf(tmp_path / "doc.pdf", 3)
    r = call(ws, "documents.text.extract", {"path": str(src), "pages": "2-3"})
    assert [p["n"] for p in r["pages"]] == [2, 3] and r["pages"][0]["text"].startswith("Pagina 2")
    e = call(ws, "documents.text.export", {"path": str(src), "out_dir_path": str(out)})
    body = (out / e["files"][0]["name"]).read_text(encoding="utf-8")
    assert "===== Página 1 =====" in body and "Pagina 3 linha 0" in body
    assert e["files"][0]["name"] == "doc - texto.txt"


def test_text_extract_scanned_note(ws: WorkspaceManager, tmp_path: Path) -> None:
    w = PdfWriter()
    w.add_blank_page(200, 200)
    p = tmp_path / "digitalizado.pdf"
    with p.open("wb") as fh:
        w.write(fh)
    r = call(ws, "documents.text.extract", {"path": str(p)})
    assert r["pages_without_text"] == 1 and "digitalizado" in r["note"]


def test_detect_tables_pure() -> None:
    lines = [
        "Titulo",
        "Nome        Qtd     Valor",
        "Caneta      10      2,50",
        "Papel A4            30,00",
        "",
        "fim",
    ]
    t = text.detect_tables(lines)
    assert len(t) == 1 and t[0]["columns"] == 3
    assert t[0]["rows"][2] == ["Papel A4", "", "30,00"]  # coluna vazia respeitada pelo alinhamento
    assert t[0]["irregular_rows"] == 1


def test_tables_extract_and_export(ws: WorkspaceManager, tmp_path: Path, out: Path) -> None:
    src = make_table_pdf(tmp_path / "despesas.pdf")
    r = call(ws, "documents.tables.extract", {"path": str(src)})
    assert r["experimental"] is True and len(r["tables"]) == 1
    t = r["tables"][0]
    assert t["page"] == 1 and t["columns"] == 3
    assert t["rows"][1] == ["01/02/2024", "Aluguel escritorio", "1.234,56"]  # valores ficam como texto
    e = call(ws, "documents.tables.export", {"path": str(src), "out_dir_path": str(out), "format": "csv", "tables": [0]})
    with (out / e["files"][0]["name"]).open(encoding="utf-8-sig", newline="") as fh:
        rows = list(csv.reader(fh, delimiter=";"))
    assert rows[2][1] == "'=SOMA(A1)"  # injeção de fórmula neutralizada
    x = call(ws, "documents.tables.export", {"path": str(src), "out_dir_path": str(out), "format": "xlsx"})
    import openpyxl

    wb = openpyxl.load_workbook(out / x["files"][0]["name"])
    assert wb.worksheets[0]["C2"].value == "1.234,56"


# ---------------------------------------------------------------- OCR


def test_ocr_absent(ws: WorkspaceManager, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ocr, "CANDIDATES", (tmp_path / "nao-existe" / "tesseract.exe",))
    caps = call(ws, "documents.capabilities", {})
    assert caps["ocr"]["available"] is False and "Tesseract" in caps["ocr"]["how_to_enable"]
    img = make_image(tmp_path / "a.png", (50, 50))
    with pytest.raises(UnsupportedFileError) as exc:
        call(ws, "documents.ocr.extract", {"path": str(img)})
    assert exc.value.code == "ocr_unavailable"


def test_ocr_with_stub(ws: WorkspaceManager, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, out: Path) -> None:
    fake = tmp_path / "Tesseract-OCR" / "tesseract.exe"
    fake.parent.mkdir()
    fake.write_bytes(b"")
    monkeypatch.setattr(ocr, "CANDIDATES", (fake,))
    seen: list[list[str]] = []

    def fake_run(args: list[str], timeout: float, prog: Progress | None = None) -> tuple[int, bytes]:
        seen.append(args)
        if args[1] == "--list-langs":
            return 0, b"List of available languages (2):\neng\npor\n"
        assert Path(args[1]).exists() and Path(args[1]).suffix == ".png"
        return 0, "Nota fiscal nº 123\r\nTotal".encode()

    monkeypatch.setattr(ocr, "_run", fake_run)
    img = make_image(tmp_path / "recibo.jpg", (80, 40))
    h = sha(img)
    assert call(ws, "documents.capabilities", {})["ocr"]["languages"] == ["eng", "por"]
    r = call(ws, "documents.ocr.extract", {"path": str(img), "lang": "por+eng"})
    assert r["text"] == "Nota fiscal nº 123\nTotal" and r["review_required"] is True
    args = seen[-1]
    assert args[0] == str(fake) and args[2:] == ["stdout", "-l", "por+eng", "--psm", "3"]
    assert args[1] != str(img)  # entrada normalizada num PNG temporário
    e = call(ws, "documents.ocr.export", {"path": str(img), "out_dir_path": str(out), "text": "Texto revisado"})
    assert (out / e["files"][0]["name"]).read_text(encoding="utf-8").strip() == "Texto revisado"
    assert sha(img) == h
    with pytest.raises(Exception, match="lang"):
        call(ws, "documents.ocr.extract", {"path": str(img), "lang": "por; rm -rf"})


def test_ocr_rejects_link_or_wrong_name(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    other = tmp_path / "calc.exe"
    other.write_bytes(b"")
    monkeypatch.setattr(ocr, "CANDIDATES", (other,))
    assert ocr.find_tesseract() is None


class _FakeProc:
    def __init__(self) -> None:
        self.killed = False
        self.returncode = 0

    def communicate(self, timeout: float | None = None) -> tuple[bytes, bytes]:
        if self.killed:
            return b"", b""
        raise subprocess.TimeoutExpired("tesseract", timeout or 0)

    def kill(self) -> None:
        self.killed = True


def test_ocr_run_timeout_and_cancel(monkeypatch: pytest.MonkeyPatch) -> None:
    procs: list[_FakeProc] = []
    captured: dict[str, Any] = {}

    def fake_popen(args: list[str], **kw: Any) -> _FakeProc:
        captured.update(kw)
        procs.append(_FakeProc())
        return procs[-1]

    monkeypatch.setattr(ocr.subprocess, "Popen", fake_popen)
    with pytest.raises(FinDeskError) as exc:
        ocr._run(["tesseract.exe", "x.png", "stdout"], timeout=1.0)
    assert exc.value.code == "ocr_timeout" and procs[-1].killed
    assert captured["shell"] is False
    token = CancelToken()
    token.cancel()
    with pytest.raises(CancelledError):
        ocr._run(["tesseract.exe", "x.png", "stdout"], timeout=60, prog=Progress(token=token))
    assert procs[-1].killed
