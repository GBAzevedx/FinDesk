"""Imagens: abertura segura, miniaturas e conversão de imagens em PDF.

* Somente PNG, JPEG, TIFF e BMP (``Image.open(formats=...)``): formatos que
  acionariam programas externos (ex.: EPS/Ghostscript) nunca são abertos.
* Limite de pixels por imagem/quadro (antes de decodificar) e tratamento de
  ``DecompressionBombError``.
* A orientação EXIF é aplicada; JPEGs sem rotação são embutidos sem recompressão.
"""

from __future__ import annotations

import base64
import io
import logging
from pathlib import Path
from typing import Any

from PIL import Image, ImageOps, UnidentifiedImageError
from pypdf import PdfReader
from reportlab.lib.pagesizes import A4, LETTER
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas as rl_canvas

from findesk.core.cancel import Progress
from findesk.core.errors import LimitExceededError, UnsupportedFileError, ValidationError
from findesk.doctools.common import (
    MAX_IMAGE_BYTES,
    MAX_IMAGE_FRAMES,
    MAX_IMAGE_PIXELS,
    MAX_OUTPUT_PAGES,
    MAX_TOTAL_INPUT_BYTES,
    PDF_OUT,
    THUMB_PX,
    new_output_path,
    write_new_file,
)
from findesk.doctools.pdf import OutputValidationError, output_name
from findesk.security.paths import IMAGE_EXTENSIONS, display_name, validate_input_files

# Carrega os plugins (alguns com DLLs) na importação, que acontece na thread principal
# do motor — importar extensões nativas numa thread de trabalho pode travar no Windows.
Image.init()

log = logging.getLogger("findesk.doctools")

ALLOWED_FORMATS = ["PNG", "JPEG", "TIFF", "BMP"]
_EXIF_ORIENTATION = 0x0112
MAX_PAGE_PT = 14_400.0  # maior página aceita pela especificação PDF (200 polegadas)
PAGE_SIZES = {"a4": A4, "letter": LETTER}


def validate_image_inputs(raw_paths: list[str]) -> list[Path]:
    paths = validate_input_files(raw_paths, allowed_extensions=IMAGE_EXTENSIONS, max_bytes=MAX_IMAGE_BYTES)
    if sum(p.stat().st_size for p in paths) > MAX_TOTAL_INPUT_BYTES:
        raise LimitExceededError("As imagens selecionadas somam mais de 1 GB. Processe em partes menores.", code="total_too_large")
    return paths


def open_image(path: Path) -> Image.Image:
    name = display_name(path)
    try:
        im = Image.open(path, formats=ALLOWED_FORMATS)
    except Image.DecompressionBombError as exc:
        raise LimitExceededError(f"“{name}” tem pixels demais para ser processada com segurança.", code="image_too_large") from exc
    except (UnidentifiedImageError, OSError, ValueError, SyntaxError) as exc:
        raise UnsupportedFileError(f"“{name}” não é uma imagem válida ou está corrompida.", code="image_invalid") from exc
    w, h = im.size
    if w <= 0 or h <= 0 or w * h > MAX_IMAGE_PIXELS:
        im.close()
        raise LimitExceededError(
            f"“{name}” tem {w}×{h} pixels; o limite é {MAX_IMAGE_PIXELS // 1_000_000} megapixels.", code="image_too_large"
        )
    return im


def _orientation(im: Image.Image) -> int | None:
    try:
        value = im.getexif().get(_EXIF_ORIENTATION)
    except Exception:
        return None
    return int(value) if isinstance(value, int) else None


def _to_rgb(frame: Image.Image) -> Image.Image:
    if frame.mode in ("RGBA", "LA", "PA") or (frame.mode == "P" and "transparency" in frame.info):
        rgba = frame.convert("RGBA")
        bg = Image.new("RGB", rgba.size, "white")
        bg.paste(rgba, mask=rgba.getchannel("A"))
        return bg
    if frame.mode in ("RGB", "L"):
        return frame
    if frame.mode.startswith("I"):
        return frame.convert("I").point(lambda v: v / 256).convert("L")
    return frame.convert("RGB")


def _frame_count(im: Image.Image) -> int:
    return int(getattr(im, "n_frames", 1) or 1)


def _dpi(im: Image.Image) -> float:
    raw = im.info.get("dpi")
    try:
        value = float(raw[0]) if raw else 0.0
    except (TypeError, ValueError, IndexError):
        value = 0.0
    return value if 36 <= value <= 1200 else 150.0


# ------------------------------------------------------------ pré-visualização


def inspect_image(path: Path) -> dict[str, Any]:
    info: dict[str, Any] = {"kind": "image", "name": display_name(path), "size": path.stat().st_size}
    try:
        im = open_image(path)
    except (UnsupportedFileError, LimitExceededError) as exc:
        info["error"] = {"code": exc.code, "message": exc.message}
        return info
    try:
        orientation = _orientation(im)
        w, h = im.size
        if orientation in (5, 6, 7, 8):
            w, h = h, w
        info.update(width=w, height=h, format=im.format, mode=im.mode, frames=_frame_count(im), exif_rotated=orientation not in (None, 1))
        try:
            if im.format == "JPEG":
                im.draft("RGB", (THUMB_PX * 2, THUMB_PX * 2))
            thumb = _to_rgb(ImageOps.exif_transpose(im) or im)
            thumb.thumbnail((THUMB_PX, THUMB_PX))
            buf = io.BytesIO()
            thumb.save(buf, format="PNG", optimize=True)
            info["thumbnail"] = "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii")
        except Exception:
            info["thumbnail"] = None
            info["note"] = "Não foi possível gerar a miniatura."
    finally:
        im.close()
    return info


# ------------------------------------------------------------ imagens → PDF


def images_to_pdf(
    paths: list[Path],
    out_dir: Path,
    page_size: str,
    orientation: str,
    margin_mm: float,
    name: str | None,
    prog: Progress,
) -> dict[str, Any]:
    if page_size not in ("a4", "letter", "fit"):
        raise ValidationError("Tamanho de página inválido.", code="invalid_page_size")
    if orientation not in ("auto", "portrait", "landscape"):
        raise ValidationError("Orientação inválida.", code="invalid_orientation")
    if not 0 <= margin_mm <= 50:
        raise ValidationError("A margem deve ficar entre 0 e 50 mm.", code="invalid_margin")

    # Passo 1: abre tudo e conta páginas antes de gravar qualquer coisa.
    plan: list[tuple[Path, int]] = []
    warnings: list[str] = []
    for i, p in enumerate(paths, start=1):
        prog.update("Verificando imagens", i, len(paths))
        im = open_image(p)
        try:
            frames = _frame_count(im)
        finally:
            im.close()
        if frames > MAX_IMAGE_FRAMES:
            warnings.append(f"“{display_name(p)}” tem {frames} quadros; só os {MAX_IMAGE_FRAMES} primeiros foram usados.")
            frames = MAX_IMAGE_FRAMES
        plan.append((p, frames))
    expected = sum(f for _, f in plan)
    if expected > MAX_OUTPUT_PAGES:
        raise LimitExceededError(f"O PDF teria {expected} páginas; o limite é {MAX_OUTPUT_PAGES}.", code="pdf_too_many_pages")
    margin = margin_mm * 72 / 25.4

    def _write(tmp: Path) -> None:
        c = rl_canvas.Canvas(str(tmp), pageCompression=1)
        c.setTitle(Path(name or "Imagens").stem)
        c.setCreator("FinDesk")
        done = 0
        for p, frames in plan:  # ordem escolhida pelo usuário
            im = open_image(p)
            try:
                passthrough = im.format == "JPEG" and frames == 1 and _orientation(im) in (None, 1) and im.mode in ("RGB", "L")
                for f in range(frames):
                    prog.update("Convertendo imagens", done, expected)
                    if f:
                        im.seek(f)
                        if im.size[0] * im.size[1] > MAX_IMAGE_PIXELS:
                            raise LimitExceededError(f"Um quadro de “{display_name(p)}” é grande demais.", code="image_too_large")
                    if passthrough:
                        frame = im
                    elif f == 0:
                        frame = _to_rgb(ImageOps.exif_transpose(im) or im)
                    else:
                        frame = _to_rgb(im.copy())
                    iw, ih = frame.size
                    dpi = _dpi(im)
                    if page_size == "fit":
                        pw, ph = iw * 72 / dpi, ih * 72 / dpi
                        k = min(1.0, MAX_PAGE_PT / max(pw, ph))
                        pw, ph = pw * k, ph * k
                        box = (margin, margin, pw, ph)
                        pw, ph = pw + 2 * margin, ph + 2 * margin
                    else:
                        bw, bh = PAGE_SIZES[page_size]
                        landscape = orientation == "landscape" or (orientation == "auto" and iw > ih)
                        pw, ph = (max(bw, bh), min(bw, bh)) if landscape else (min(bw, bh), max(bw, bh))
                        aw, ah = pw - 2 * margin, ph - 2 * margin
                        k = min(aw / iw, ah / ih)
                        dw, dh = iw * k, ih * k
                        box = ((pw - dw) / 2, (ph - dh) / 2, dw, dh)
                    c.setPageSize((pw, ph))
                    source: Any = str(p) if passthrough else ImageReader(frame)
                    c.drawImage(source, box[0], box[1], box[2], box[3])
                    c.showPage()
                    done += 1
            finally:
                im.close()
        prog.update("Gravando e validando", expected, expected)
        c.save()

    def _validate(tmp: Path) -> None:
        try:
            n = len(PdfReader(str(tmp)).pages)
        except Exception as exc:
            raise OutputValidationError("O PDF gerado não pôde ser reaberto para validação.") from exc
        if n != expected:
            raise OutputValidationError(f"O PDF gerado tem {n} página(s); eram esperadas {expected}.")

    target = new_output_path(out_dir, output_name(name, "Imagens"), PDF_OUT)
    info = write_new_file(target, _write, _validate)
    info["pages"] = expected
    log.info("pdf de imagens gerado: %d página(s)", expected)
    return {"files": [info], "inputs": [{"name": display_name(p), "pages": f} for p, f in plan], "warnings": warnings}
