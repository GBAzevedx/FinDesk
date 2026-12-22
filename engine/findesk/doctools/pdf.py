"""Operações com PDF (pypdf): abrir com segurança, detectar assinatura, unir, separar,
extrair, reordenar, rotacionar e comprimir.

Os PDFs de origem só são lidos. Cada resultado é um arquivo novo, validado
reabrindo-o com o pypdf (número de páginas e, quando aplicável, rotação).
O pypdf já limita a descompressão de fluxos (``pypdf.filters.ZLIB_MAX_OUTPUT_LENGTH``),
o que protege contra "bombas" de descompressão.
"""

from __future__ import annotations

import io
import logging
import re
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from pypdf import PdfReader, PdfWriter
from pypdf.generic import ArrayObject, DictionaryObject

from findesk.core.cancel import Progress
from findesk.core.errors import ConflictError, FinDeskError, LimitExceededError, UnsupportedFileError, ValidationError
from findesk.doctools.common import (
    INSPECT_PAGE_ROWS,
    INSPECT_TEXT_PAGES,
    MAX_OUTPUT_PAGES,
    MAX_PDF_BYTES,
    MAX_PDF_PAGES,
    MAX_SPLIT_OUTPUTS,
    MAX_TOTAL_INPUT_BYTES,
    PDF_OUT,
    new_output_path,
    write_new_file,
)
from findesk.security.paths import PDF_EXTENSIONS, display_name, safe_file_name, validate_input_files

log = logging.getLogger("findesk.doctools")

MM_PER_PT = 25.4 / 72
EXCERPT_CHARS = 280
_MAX_FIELD_NODES = 5000


class OutputValidationError(FinDeskError):
    code = "output_validation_failed"


@dataclass
class LoadedPdf:
    path: Path
    reader: PdfReader
    pages: int
    signed: bool

    @property
    def name(self) -> str:
        return display_name(self.path)


# ---------------------------------------------------------------- abertura


def validate_pdf_inputs(raw_paths: list[str]) -> list[Path]:
    paths = validate_input_files(raw_paths, allowed_extensions=PDF_EXTENSIONS, max_bytes=MAX_PDF_BYTES)
    total = sum(p.stat().st_size for p in paths)
    if total > MAX_TOTAL_INPUT_BYTES:
        raise LimitExceededError("Os arquivos selecionados somam mais de 1 GB. Processe em partes menores.", code="total_too_large")
    return paths


def load_pdf(path: Path, *, max_pages: int = MAX_PDF_PAGES) -> LoadedPdf:
    """Abre um PDF para leitura. Recusa protegidos por senha, corrompidos, vazios e grandes demais."""
    name = display_name(path)
    try:
        reader = PdfReader(str(path), strict=False)
    except Exception as exc:  # pypdf lança tipos variados para arquivos inválidos
        raise UnsupportedFileError(f"“{name}” não pôde ser lido: o PDF é inválido ou está corrompido.", code="pdf_invalid") from exc
    if reader.is_encrypted:
        raise UnsupportedFileError(
            f"“{name}” é protegido por senha ou criptografado. O FinDesk não remove proteções de documentos; "
            "use uma cópia sem proteção fornecida pelo emissor.",
            code="pdf_encrypted",
        )
    try:
        pages = len(reader.pages)
    except Exception as exc:
        raise UnsupportedFileError(f"“{name}” não pôde ser lido: a estrutura de páginas está corrompida.", code="pdf_invalid") from exc
    if pages == 0:
        raise UnsupportedFileError(f"“{name}” não contém páginas.", code="pdf_empty")
    if pages > max_pages:
        raise LimitExceededError(f"“{name}” tem {pages} páginas; o limite por arquivo é {max_pages}.", code="pdf_too_many_pages")
    return LoadedPdf(path=path, reader=reader, pages=pages, signed=has_digital_signature(reader, path))


def _resolve(obj: Any) -> Any:
    """``get_object()`` tolerante: referências quebradas viram ``None``."""
    try:
        return obj.get_object() if obj is not None else None
    except Exception:
        log.debug("referência inválida ignorada na busca de assinatura")
        return None


def _walk_fields(fields: Any) -> bool:
    stack: list[Any] = list(fields) if isinstance(fields, (list, ArrayObject)) else []
    seen = 0
    while stack and seen < _MAX_FIELD_NODES:
        seen += 1
        node = _resolve(stack.pop())
        if not isinstance(node, DictionaryObject):
            continue
        value = _resolve(node.get("/V"))
        if node.get("/FT") == "/Sig" and value is not None:
            return True
        if isinstance(value, DictionaryObject) and "/ByteRange" in value:
            return True
        kids = _resolve(node.get("/Kids"))
        if isinstance(kids, (list, ArrayObject)):
            stack.extend(kids)
    return False


def has_digital_signature(reader: PdfReader, path: Path) -> bool:
    """Detecta assinatura digital: campos ``/Sig`` preenchidos, ``/SigFlags``, ``/Perms`` ou ``/ByteRange``."""
    try:
        root = reader.trailer["/Root"].get_object()
        if not isinstance(root, DictionaryObject):
            root = DictionaryObject()
        if "/Perms" in root:
            return True
        acro = root.get("/AcroForm")
        if acro is not None:
            acro = acro.get_object()
            flags = acro.get("/SigFlags")
            if flags is not None and int(flags) & 1:
                return True
            fields = acro.get("/Fields")
            if fields is not None and _walk_fields(fields.get_object()):
                return True
    except Exception:
        log.debug("estrutura de formulário ilegível ao procurar assinatura")
    # Varredura bruta (assinaturas ficam em objetos não comprimidos na prática).
    try:
        with path.open("rb") as fh:
            tail = b""
            while True:
                block = fh.read(1024 * 1024)
                if not block:
                    break
                if b"/ByteRange" in tail + block:
                    return True
                tail = block[-16:]
    except OSError:
        pass
    return False


def require_signature_ack(pdfs: list[LoadedPdf], confirmed: bool) -> None:
    signed = [p.name for p in pdfs if p.signed]
    if signed and not confirmed:
        raise ConflictError(
            "Há PDF com assinatura digital. O arquivo gerado não terá assinatura válida. Confirme para continuar.",
            code="signature_confirmation_required",
            details={"files": signed},
        )


# ---------------------------------------------------------- páginas (texto)

_RANGE = re.compile(r"^(\d{1,6})(?:[-–](\d{1,6}))?$")


def parse_page_groups(spec: str, total: int) -> list[list[int]]:
    """``"1-3,5,7-9"`` → ``[[0,1,2],[4],[6,7,8]]`` (índices 0-based, na ordem informada)."""
    text = (spec or "").strip()
    if not text:
        raise ValidationError("Informe as páginas, por exemplo: 1-3,5,7-9.", code="invalid_pages")
    if len(text) > 2000:
        raise ValidationError("A lista de páginas é longa demais.", code="invalid_pages")
    groups: list[list[int]] = []
    for raw in re.split(r"[,;]", text):
        part = raw.replace(" ", "")
        if not part:
            continue
        m = _RANGE.match(part)
        if not m:
            raise ValidationError(f"Intervalo inválido: “{part}”. Use, por exemplo, 1-3,5,7-9.", code="invalid_pages")
        a = int(m.group(1))
        b = int(m.group(2) or a)
        if a < 1 or b < 1:
            raise ValidationError("As páginas começam em 1.", code="invalid_pages")
        if a > b:
            raise ValidationError(f"O intervalo “{part}” está em ordem decrescente. Use {b}-{a}.", code="invalid_pages")
        if b > total:
            raise ValidationError(f"O PDF tem {total} página(s); “{part}” está fora do documento.", code="invalid_pages")
        groups.append(list(range(a - 1, b)))
    if not groups:
        raise ValidationError("Informe ao menos uma página.", code="invalid_pages")
    return groups


def parse_page_list(spec: str, total: int) -> list[int]:
    flat = [i for g in parse_page_groups(spec, total) for i in g]
    seen: set[int] = set()
    for i in flat:
        if i in seen:
            raise ValidationError(f"A página {i + 1} foi informada mais de uma vez.", code="invalid_pages")
        seen.add(i)
    return flat


def _label(indices: list[int]) -> str:
    """[0,1,2] → "1-3"; [4] → "5"; lista não contínua → "1-2_5"."""
    parts: list[str] = []
    start = prev = indices[0]
    for i in [*indices[1:], None]:
        if i is not None and i == prev + 1:
            prev = i
            continue
        parts.append(f"{start + 1}" if start == prev else f"{start + 1}-{prev + 1}")
        if i is not None:
            start = prev = i
    label = "_".join(parts)
    return label if len(label) <= 60 else f"{indices[0] + 1}-{indices[-1] + 1}"


def output_name(user_name: str | None, default: str) -> str:
    name = (user_name or "").strip() or default
    if not name.lower().endswith(".pdf"):
        name = f"{name}.pdf"
    return safe_file_name(name, default="documento.pdf")


# ---------------------------------------------------------------- gravação


def _write_pdf(
    out_dir: Path,
    name: str,
    writer: PdfWriter,
    expected_pages: int,
    check: Callable[[PdfReader], None] | None = None,
) -> dict[str, Any]:
    if expected_pages > MAX_OUTPUT_PAGES:
        raise LimitExceededError(f"O PDF gerado teria {expected_pages} páginas; o limite é {MAX_OUTPUT_PAGES}.", code="pdf_too_many_pages")
    target = new_output_path(out_dir, name, PDF_OUT)

    def _write(tmp: Path) -> None:
        with tmp.open("wb") as fh:
            writer.write(fh)

    def _validate(tmp: Path) -> None:
        try:
            r = PdfReader(str(tmp))
            n = len(r.pages)
        except Exception as exc:
            raise OutputValidationError("O PDF gerado não pôde ser reaberto para validação.") from exc
        if r.is_encrypted or n != expected_pages:
            raise OutputValidationError(f"O PDF gerado tem {n} página(s); eram esperadas {expected_pages}.")
        if check is not None:
            check(r)

    info = write_new_file(target, _write, _validate)
    info["pages"] = expected_pages
    log.info("pdf gerado: %d página(s)", expected_pages)
    return info


def _copy_pages(writer: PdfWriter, pdf: LoadedPdf, indices: list[int], prog: Progress, stage: str, done: int, total: int) -> int:
    for i in indices:
        writer.add_page(pdf.reader.pages[i])
        done += 1
        prog.update(stage, done, total)
    return done


# ---------------------------------------------------------------- operações


def merge(paths: list[Path], out_dir: Path, name: str | None, confirm_signature: bool, prog: Progress) -> dict[str, Any]:
    if len(paths) < 2:
        raise ValidationError("Selecione ao menos dois PDFs para unir.", code="need_two_files")
    pdfs = []
    for i, p in enumerate(paths, start=1):
        prog.update("Abrindo PDFs", i, len(paths))
        pdfs.append(load_pdf(p))
    require_signature_ack(pdfs, confirm_signature)
    total = sum(p.pages for p in pdfs)
    if total > MAX_OUTPUT_PAGES:
        raise LimitExceededError(f"A união teria {total} páginas; o limite é {MAX_OUTPUT_PAGES}.", code="pdf_too_many_pages")
    writer = PdfWriter()
    done = 0
    for pdf in pdfs:  # ordem escolhida pelo usuário
        done = _copy_pages(writer, pdf, list(range(pdf.pages)), prog, "Unindo páginas", done, total)
    prog.update("Gravando e validando", 0, 0, force=True)
    out = _write_pdf(out_dir, output_name(name, "PDFs unidos"), writer, total)
    return {"files": [out], "inputs": [{"name": p.name, "pages": p.pages} for p in pdfs], "warnings": _sig_warnings(pdfs)}


def split(
    path: Path,
    out_dir: Path,
    mode: str,
    ranges: str | None,
    every: int | None,
    confirm_signature: bool,
    prog: Progress,
) -> dict[str, Any]:
    pdf = load_pdf(path)
    require_signature_ack([pdf], confirm_signature)
    if mode == "ranges":
        groups = parse_page_groups(ranges or "", pdf.pages)
    elif mode == "every":
        n = every or 0
        if n < 1:
            raise ValidationError("Informe a quantidade de páginas por arquivo.", code="invalid_every")
        groups = [list(range(s, min(s + n, pdf.pages))) for s in range(0, pdf.pages, n)]
    elif mode == "single":
        groups = [[i] for i in range(pdf.pages)]
    else:
        raise ValidationError("Modo de separação inválido.", code="invalid_mode")
    if len(groups) > MAX_SPLIT_OUTPUTS:
        raise LimitExceededError(f"A separação geraria {len(groups)} arquivos; o limite é {MAX_SPLIT_OUTPUTS}.", code="too_many_outputs")
    stem = Path(pdf.name).stem
    files = []
    for gi, group in enumerate(groups, start=1):
        prog.update("Gerando arquivos", gi - 1, len(groups))
        writer = PdfWriter()
        for i in group:
            writer.add_page(pdf.reader.pages[i])
        files.append(_write_pdf(out_dir, output_name(None, f"{stem} - páginas {_label(group)}"), writer, len(group)))
    prog.update("Gerando arquivos", len(groups), len(groups))
    return {"files": files, "inputs": [{"name": pdf.name, "pages": pdf.pages}], "warnings": _sig_warnings([pdf])}


def extract(path: Path, out_dir: Path, pages: str, name: str | None, confirm_signature: bool, prog: Progress) -> dict[str, Any]:
    pdf = load_pdf(path)
    require_signature_ack([pdf], confirm_signature)
    indices = parse_page_list(pages, pdf.pages)
    writer = PdfWriter()
    _copy_pages(writer, pdf, indices, prog, "Extraindo páginas", 0, len(indices))
    out = _write_pdf(out_dir, output_name(name, f"{Path(pdf.name).stem} - páginas {_label(indices)}"), writer, len(indices))
    return {"files": [out], "inputs": [{"name": pdf.name, "pages": pdf.pages}], "warnings": _sig_warnings([pdf])}


def reorder(path: Path, out_dir: Path, order: list[int], name: str | None, confirm_signature: bool, prog: Progress) -> dict[str, Any]:
    pdf = load_pdf(path)
    require_signature_ack([pdf], confirm_signature)
    if sorted(order) != list(range(1, pdf.pages + 1)):
        raise ValidationError(
            f"A nova ordem deve conter cada página de 1 a {pdf.pages} exatamente uma vez.", code="invalid_order"
        )
    indices = [i - 1 for i in order]
    writer = PdfWriter()
    _copy_pages(writer, pdf, indices, prog, "Reordenando páginas", 0, len(indices))
    expected_sizes = [_page_signature(pdf.reader, i) for i in indices]

    def _check(r: PdfReader) -> None:
        got = [_page_signature(r, i) for i in range(len(r.pages))]
        if got != expected_sizes:
            raise OutputValidationError("A ordem das páginas no PDF gerado não confere.")

    out = _write_pdf(out_dir, output_name(name, f"{Path(pdf.name).stem} - reordenado"), writer, len(indices), _check)
    return {"files": [out], "inputs": [{"name": pdf.name, "pages": pdf.pages}], "warnings": _sig_warnings([pdf])}


def _page_signature(reader: PdfReader, i: int) -> tuple[float, float, int]:
    page = reader.pages[i]
    box = page.mediabox
    return (round(float(box.width), 2), round(float(box.height), 2), page.rotation % 360)


def rotate(
    path: Path, out_dir: Path, angle: int, pages: str | None, name: str | None, confirm_signature: bool, prog: Progress
) -> dict[str, Any]:
    if angle not in (90, 180, 270):
        raise ValidationError("A rotação deve ser de 90, 180 ou 270 graus.", code="invalid_angle")
    pdf = load_pdf(path)
    require_signature_ack([pdf], confirm_signature)
    selected = set(parse_page_list(pages, pdf.pages)) if pages and pages.strip() else set(range(pdf.pages))
    before = [pdf.reader.pages[i].rotation % 360 for i in range(pdf.pages)]
    expected = [(r + angle) % 360 if i in selected else r for i, r in enumerate(before)]
    writer = PdfWriter()
    for i in range(pdf.pages):
        page = writer.add_page(pdf.reader.pages[i])
        if i in selected:
            page.rotate(angle)
        prog.update("Rotacionando páginas", i + 1, pdf.pages)

    def _check(r: PdfReader) -> None:
        got = [r.pages[i].rotation % 360 for i in range(len(r.pages))]
        if got != expected:
            raise OutputValidationError("A rotação das páginas no PDF gerado não confere.")

    out = _write_pdf(out_dir, output_name(name, f"{Path(pdf.name).stem} - rotacionado"), writer, pdf.pages, _check)
    out["rotated_pages"] = len(selected)
    return {"files": [out], "inputs": [{"name": pdf.name, "pages": pdf.pages}], "warnings": _sig_warnings([pdf])}


def compress(paths: list[Path], out_dir: Path, confirm_signature: bool, prog: Progress) -> dict[str, Any]:
    """Compressão sem perdas: recomprime fluxos de conteúdo e remove objetos idênticos/órfãos.

    Não reduz a qualidade de imagens. Se o resultado não ficar menor, nada é gravado.
    """
    pdfs = [load_pdf(p) for p in paths]
    require_signature_ack(pdfs, confirm_signature)
    results: list[dict[str, Any]] = []
    files: list[dict[str, Any]] = []
    for n, pdf in enumerate(pdfs, start=1):
        prog.update("Comprimindo", n - 1, len(pdfs))
        before = pdf.path.stat().st_size
        writer = PdfWriter(clone_from=pdf.reader)
        for page in writer.pages:
            prog.token.check()
            try:
                page.compress_content_streams(level=9)
            except Exception:
                log.debug("fluxo de conteúdo mantido sem recompressão")
        writer.compress_identical_objects(remove_duplicates=True, remove_unreferenced=True)
        buf = io.BytesIO()
        writer.write(buf)
        data = buf.getvalue()
        after = len(data)
        item: dict[str, Any] = {"source": pdf.name, "before": before, "after": after, "pages": pdf.pages}
        if after >= before:
            item["status"] = "not_reduced"
            results.append(item)
            continue
        target = new_output_path(out_dir, output_name(None, f"{Path(pdf.name).stem} - comprimido"), PDF_OUT)
        expected = pdf.pages

        def _validate(tmp: Path, expected: int = expected) -> None:
            r = PdfReader(str(tmp))
            if len(r.pages) != expected:
                raise OutputValidationError("O PDF comprimido não tem o mesmo número de páginas.")

        info = write_new_file(target, _bytes_writer(data), _validate)
        info["pages"] = expected
        files.append(info)
        item.update(status="reduced", name=info["name"], saved_pct=round((before - after) * 100 / before, 1))
        results.append(item)
    prog.update("Comprimindo", len(pdfs), len(pdfs))
    return {"files": files, "results": results, "warnings": _sig_warnings(pdfs)}


def _bytes_writer(data: bytes) -> Callable[[Path], None]:
    def _write(tmp: Path) -> None:
        tmp.write_bytes(data)

    return _write


def _sig_warnings(pdfs: list[LoadedPdf]) -> list[str]:
    return [f"“{p.name}” tinha assinatura digital; o arquivo gerado não mantém assinatura válida." for p in pdfs if p.signed]


# ---------------------------------------------------------- pré-visualização


def inspect_pdf(path: Path) -> dict[str, Any]:
    info: dict[str, Any] = {"kind": "pdf", "name": display_name(path), "size": path.stat().st_size}
    try:
        pdf = load_pdf(path)
    except FinDeskError as exc:
        info.update(error={"code": exc.code, "message": exc.message}, encrypted=exc.code == "pdf_encrypted")
        return info
    pages: list[dict[str, Any]] = []
    text_pages = 0
    for i in range(min(pdf.pages, INSPECT_PAGE_ROWS)):
        try:
            page = pdf.reader.pages[i]
            box = page.mediabox
            row: dict[str, Any] = {
                "n": i + 1,
                "width_mm": round(float(box.width) * MM_PER_PT),
                "height_mm": round(float(box.height) * MM_PER_PT),
                "rotation": page.rotation % 360,
            }
        except Exception:
            pages.append({"n": i + 1, "error": "Página ilegível."})
            continue
        if i < INSPECT_TEXT_PAGES:
            try:
                text = page.extract_text() or ""
            except Exception:
                text = ""
            clean = re.sub(r"\s+", " ", text).strip()
            row["has_text"] = bool(clean)
            row["excerpt"] = clean[:EXCERPT_CHARS]
            text_pages += 1 if clean else 0
        pages.append(row)
    examined = min(pdf.pages, INSPECT_TEXT_PAGES)
    info.update(
        pages=pdf.pages,
        encrypted=False,
        signed=pdf.signed,
        has_text=text_pages > 0,
        text_pages_examined=examined,
        text_pages=text_pages,
        page_rows=pages,
        page_rows_truncated=pdf.pages > INSPECT_PAGE_ROWS,
    )
    if examined and text_pages == 0:
        info["note"] = "Nenhuma página examinada tem texto selecionável (provavelmente digitalizado)."
    return info
