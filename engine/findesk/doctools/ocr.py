"""OCR local opcional com o Tesseract.

* O executável só é procurado em caminhos **fixos** de instalação (não vem da
  interface, do usuário nem de variáveis de ambiente) e é revalidado: arquivo
  regular, sem link simbólico/ponto de nova análise, nome ``tesseract.exe``.
* Execução com lista de argumentos fixa (sem shell), idioma de uma lista fechada,
  entrada convertida para um PNG temporário (limites de pixels já aplicados),
  tempo limite e cancelamento.
* Nada é baixado: se o Tesseract não estiver instalado, a interface explica como
  habilitar e as demais ferramentas continuam funcionando.
* Só imagens: não há renderizador de páginas de PDF no motor.
"""

from __future__ import annotations

import logging
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

from PIL import ImageOps

from findesk.core.cancel import Progress
from findesk.core.errors import FileAccessError, FinDeskError, UnsupportedFileError, ValidationError
from findesk.doctools.common import TXT_OUT, new_output_path, write_new_file
from findesk.doctools.images import _to_rgb, open_image
from findesk.doctools.text import txt_name
from findesk.security.paths import _is_link_or_reparse, display_name

log = logging.getLogger("findesk.doctools")

CANDIDATES: tuple[Path, ...] = (
    Path(r"C:\Program Files\Tesseract-OCR\tesseract.exe"),
    Path(r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe"),
)
LANGUAGES = ("por", "eng", "por+eng")
TIMEOUT_S = 180
LIST_TIMEOUT_S = 15
MAX_OUTPUT_BYTES = 5 * 1024 * 1024

HOW_TO_ENABLE = (
    "O OCR é opcional e funciona offline. Para habilitar, instale o Tesseract OCR para Windows na pasta padrão "
    r"(C:\Program Files\Tesseract-OCR) incluindo o idioma português (por) e reabra esta tela. "
    "O FinDesk não baixa nem instala programas."
)


class OcrError(FinDeskError):
    code = "ocr_failed"


def find_tesseract() -> Path | None:
    for candidate in CANDIDATES:
        try:
            if candidate.name.lower() != "tesseract.exe" or _is_link_or_reparse(candidate) or not candidate.is_file():
                continue
        except OSError:
            continue
        return candidate
    return None


def _creationflags() -> int:
    return int(getattr(subprocess, "CREATE_NO_WINDOW", 0)) if sys.platform == "win32" else 0


def _run(args: list[str], timeout: float, prog: Progress | None = None) -> tuple[int, bytes]:
    """Executa o Tesseract (lista de argumentos, sem shell) com tempo limite e cancelamento."""
    proc = subprocess.Popen(  # noqa: S603 - executável em caminho fixo validado, argumentos fixos, sem shell
        args,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        shell=False,
        creationflags=_creationflags(),
    )
    waited = 0.0
    while True:
        try:
            out, _err = proc.communicate(timeout=0.5)
            return proc.returncode, out[:MAX_OUTPUT_BYTES]
        except subprocess.TimeoutExpired:
            waited += 0.5
            cancelled = prog is not None and prog.token.cancelled
            if cancelled or waited >= timeout:
                proc.kill()
                proc.communicate()
                if cancelled:
                    prog.token.check()  # type: ignore[union-attr]
                raise OcrError("O OCR excedeu o tempo limite e foi interrompido.", code="ocr_timeout") from None


def list_languages(exe: Path) -> list[str]:
    try:
        code, out = _run([str(exe), "--list-langs"], LIST_TIMEOUT_S)
    except (OSError, OcrError):
        return []
    if code != 0:
        return []
    langs = [ln.strip() for ln in out.decode("utf-8", "replace").splitlines()[1:]]
    return sorted(lang for lang in langs if lang and lang.isascii() and len(lang) <= 20)


def status() -> dict[str, Any]:
    exe = find_tesseract()
    if exe is None:
        return {"available": False, "languages": [], "how_to_enable": HOW_TO_ENABLE, "validated": False}
    langs = list_languages(exe)
    return {
        "available": True,
        "languages": langs,
        "has_portuguese": "por" in langs,
        "how_to_enable": HOW_TO_ENABLE,
        "validated": False,  # o FinDesk nunca validou o OCR nesta instalação; o resultado sempre vai para revisão
    }


def ocr_image(path: Path, lang: str, prog: Progress) -> dict[str, Any]:
    if lang not in LANGUAGES:
        raise ValidationError("Idioma de OCR inválido.", code="invalid_language")
    exe = find_tesseract()
    if exe is None:
        raise UnsupportedFileError("O OCR não está disponível: o Tesseract não foi encontrado. " + HOW_TO_ENABLE, code="ocr_unavailable")
    prog.update("Preparando imagem", 0, 0, force=True)
    im = open_image(path)
    try:
        frame = _to_rgb(ImageOps.exif_transpose(im) or im)
        with tempfile.TemporaryDirectory(prefix="findesk-ocr-") as tmp:
            src = Path(tmp) / "entrada.png"
            frame.save(src, format="PNG")
            prog.update("Reconhecendo texto (OCR)", 0, 0, force=True)
            try:
                code, out = _run([str(exe), str(src), "stdout", "-l", lang, "--psm", "3"], TIMEOUT_S, prog)
            except OSError as exc:
                raise OcrError("Não foi possível executar o Tesseract.", code="ocr_failed") from exc
    finally:
        im.close()
    if code != 0:
        raise OcrError("O Tesseract não conseguiu processar a imagem (verifique se o idioma escolhido está instalado).")
    text = out.decode("utf-8", "replace").replace("\r\n", "\n").strip()
    log.info("ocr concluído: %d caractere(s)", len(text))
    return {"name": display_name(path), "text": text, "chars": len(text), "lang": lang, "review_required": True}


MAX_EXPORT_CHARS = 500_000


def export_ocr(path: Path, out_dir: Path, text: str, name: str | None) -> dict[str, Any]:
    """Grava o texto do OCR **revisado pelo usuário** (pode ter sido corrigido na interface)."""
    if len(text) > MAX_EXPORT_CHARS:
        raise ValidationError("O texto é longo demais para salvar de uma vez.", code="text_too_large")
    content = text.replace("\r\n", "\n").strip() + "\n"
    target = new_output_path(out_dir, txt_name(name, f"{path.stem} - OCR"), TXT_OUT)
    encoded = content.replace("\n", "\r\n").encode("utf-8")

    def _write(tmp: Path) -> None:
        tmp.write_bytes(encoded)

    def _validate(tmp: Path) -> None:
        if tmp.read_bytes() != encoded:
            raise FileAccessError("O texto gravado não confere.", code="output_validation_failed")

    info = write_new_file(target, _write, _validate)
    info["chars"] = len(content)
    return {"files": [info], "warnings": ["Texto obtido por OCR: revise antes de usar."]}
