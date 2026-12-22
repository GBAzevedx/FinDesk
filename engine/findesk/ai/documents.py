"""Documentos para o FinDesk AI: extração local, divisão em trechos e busca.

* PDF (texto já existente — sem OCR e sem remover proteções), TXT (inclui saídas
  de OCR salvas como texto), CSV/TSV e XLSX (pelo leitor seguro do motor).
* Cada trecho guarda sua origem (página, aba, linhas) para citação.
* Busca local por palavras-chave (TF-IDF simples), sem dependências pesadas.
O arquivo original nunca é alterado; o texto extraído fica no banco do ambiente.
"""

from __future__ import annotations

import json
import math
import re
import unicodedata
from collections import Counter
from pathlib import Path
from typing import Any

from findesk.core.cancel import Progress
from findesk.core.errors import FileAccessError, LimitExceededError, NotFoundError, UnsupportedFileError
from findesk.ingestion.reader import ReadOptions, read_table
from findesk.security.paths import MB, display_name, validate_input_file
from findesk.services.datasets import cell_to_display
from findesk.storage.db import Database, utcnow

DOC_EXTENSIONS = {".pdf", ".txt", ".csv", ".tsv", ".xlsx"}
MAX_DOC_BYTES = 50 * MB
MAX_DOC_CHARS = 3_000_000
MAX_PDF_PAGES = 2000
CHUNK_CHARS = 1100
ROWS_PER_CHUNK = 15

_STOP = set(
    "a o e de da do das dos em no na nos nas um uma uns umas para por com sem que se ao aos as os ou mais menos como qual quais "
    "quando onde este esta isso isto esse essa sobre entre ate pelo pela pelos pelas seu sua seus suas meu minha voce ele ela "
    "eles elas nao sim ja ha foi ser ter tem sao esta estao the and of to in documento arquivo planilha resuma resumo explique "
    "liste mostre informe qual quais existe existem algum alguma".split()
)


def _norm(text: str) -> str:
    return unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower()


def terms(text: str) -> list[str]:
    return [t for t in re.findall(r"[a-z0-9]+(?:[.,][0-9]+)*", _norm(text)) if (len(t) >= 3 or t.isdigit()) and t not in _STOP]


def _split_text(text: str, location: str) -> list[tuple[str, str]]:
    """Divide em trechos de ~CHUNK_CHARS respeitando parágrafos."""
    text = re.sub(r"[ \t]+", " ", text).strip()
    if not text:
        return []
    out: list[tuple[str, str]] = []
    buf = ""
    for para in re.split(r"\n\s*\n|\n", text):
        para = para.strip()
        if not para:
            continue
        while len(para) > CHUNK_CHARS:
            if buf:
                out.append((location, buf))
                buf = ""
            out.append((location, para[:CHUNK_CHARS]))
            para = para[CHUNK_CHARS:]
        if len(buf) + len(para) + 1 > CHUNK_CHARS and buf:
            out.append((location, buf))
            buf = para
        else:
            buf = f"{buf}\n{para}" if buf else para
    if buf:
        out.append((location, buf))
    return out


def _extract_pdf(path: Path, progress: Progress) -> tuple[list[tuple[str, str]], dict[str, Any]]:
    from pypdf import PdfReader
    from pypdf.errors import PdfReadError

    try:
        reader = PdfReader(str(path))
        if reader.is_encrypted:
            raise UnsupportedFileError(
                "Este PDF é protegido por senha. O FinDesk não remove proteções de documentos.", code="pdf_encrypted"
            )
        pages = reader.pages
        total = len(pages)
    except PdfReadError as exc:
        raise UnsupportedFileError("Não foi possível ler este PDF (arquivo inválido ou corrompido).", code="pdf_invalid") from exc
    if total > MAX_PDF_PAGES:
        raise LimitExceededError(f"O PDF tem {total} páginas; o limite é {MAX_PDF_PAGES}.", code="pdf_too_many_pages")
    chunks: list[tuple[str, str]] = []
    chars = 0
    empty_pages = 0
    for i, page in enumerate(pages, start=1):
        progress.update("Extraindo texto do PDF", i, total)
        try:
            text = page.extract_text() or ""
        except Exception:
            text = ""
        if not text.strip():
            empty_pages += 1
            continue
        chars += len(text)
        if chars > MAX_DOC_CHARS:
            raise LimitExceededError("O documento tem texto demais para o assistente.", code="doc_too_large")
        chunks.extend(_split_text(text, f"página {i}"))
    meta: dict[str, Any] = {"pages": total, "pages_without_text": empty_pages}
    if total and empty_pages == total:
        meta["note"] = "Nenhuma página contém texto selecionável (provavelmente digitalizado). Use um texto de OCR (.txt)."
    return chunks, meta


def _extract_txt(path: Path) -> tuple[list[tuple[str, str]], dict[str, Any]]:
    raw = path.read_bytes()
    for enc in ("utf-8-sig", "cp1252"):
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    else:  # pragma: no cover - cp1252 decodifica quase tudo
        raise UnsupportedFileError("Codificação do texto não reconhecida.", code="doc_encoding")
    if "\x00" in text[:4096]:
        raise UnsupportedFileError("O arquivo não parece ser texto.", code="doc_binary")
    if len(text) > MAX_DOC_CHARS:
        raise LimitExceededError("O documento tem texto demais para o assistente.", code="doc_too_large")
    lines = text.splitlines()
    chunks: list[tuple[str, str]] = []
    start = 0
    buf: list[str] = []
    size = 0
    for i, line in enumerate(lines, start=1):
        if size + len(line) > CHUNK_CHARS and buf:
            chunks.append((f"linhas {start}–{i - 1}", "\n".join(buf)))
            buf, size = [], 0
        if not buf:
            start = i
        buf.append(line[:CHUNK_CHARS])
        size += len(line) + 1
    if buf and "\n".join(buf).strip():
        chunks.append((f"linhas {start}–{len(lines)}", "\n".join(buf)))
    return [(loc, t) for loc, t in chunks if t.strip()], {"lines": len(lines)}


def _extract_table(path: Path, progress: Progress) -> tuple[list[tuple[str, str]], dict[str, Any]]:
    table, total = read_table(path, ReadOptions(), progress)
    sheet = f"aba “{table.sheet}”, " if getattr(table, "sheet", None) else ""
    chunks: list[tuple[str, str]] = []
    for start in range(0, len(table.rows), ROWS_PER_CHUNK):
        block = table.rows[start : start + ROWS_PER_CHUNK]
        lines = []
        for j, row in enumerate(block):
            # +2: linha 1 é o cabeçalho; índices começam em 0.
            cells = "; ".join(f"{c}={cell_to_display(v)}" for c, v in zip(table.columns, row, strict=False) if cell_to_display(v) != "")
            lines.append(f"Linha {start + j + 2}: {cells}")
        chunks.append((f"{sheet}linhas {start + 2}–{start + len(block) + 1}", "\n".join(lines)))
    return chunks, {"rows": total, "columns": table.columns[:50]}


def add_document(db: Database, raw_path: str, progress: Progress) -> dict[str, Any]:
    path = validate_input_file(raw_path, allowed_extensions=DOC_EXTENSIONS, max_bytes=MAX_DOC_BYTES)
    ext = path.suffix.lower()
    progress.update("Lendo documento", 0, 0, force=True)
    try:
        if ext == ".pdf":
            chunks, meta = _extract_pdf(path, progress)
        elif ext == ".txt":
            chunks, meta = _extract_txt(path)
        else:
            chunks, meta = _extract_table(path, progress)
    except OSError as exc:
        raise FileAccessError(f"Não foi possível ler “{display_name(path)}”.", code="doc_read_failed") from exc
    progress.token.check()
    name = display_name(path)
    with db.transaction() as conn:
        cur = conn.execute(
            "INSERT INTO ai_documents(name, kind, meta_json, chunk_count, char_count, created_at) VALUES (?,?,?,?,?,?)",
            (name, ext.lstrip("."), json.dumps(meta, ensure_ascii=False), len(chunks), sum(len(t) for _, t in chunks), utcnow()),
        )
        doc_id = int(cur.lastrowid or 0)
        conn.executemany(
            "INSERT INTO ai_doc_chunks(document_id, seq, location, text) VALUES (?,?,?,?)",
            [(doc_id, i, loc, text) for i, (loc, text) in enumerate(chunks)],
        )
    return get_document(db, doc_id)


def _doc_dict(r: Any) -> dict[str, Any]:
    return {
        "id": r["id"],
        "name": r["name"],
        "kind": r["kind"],
        "meta": json.loads(r["meta_json"]),
        "chunks": r["chunk_count"],
        "chars": r["char_count"],
        "created_at": r["created_at"],
    }


def get_document(db: Database, doc_id: int) -> dict[str, Any]:
    r = db.query_one("SELECT * FROM ai_documents WHERE id = ?", (doc_id,))
    if r is None:
        raise NotFoundError("Documento não encontrado.", code="document_not_found")
    return _doc_dict(r)


def list_documents(db: Database) -> list[dict[str, Any]]:
    return [_doc_dict(r) for r in db.query("SELECT * FROM ai_documents ORDER BY id DESC LIMIT 200")]


def remove_document(db: Database, doc_id: int) -> dict[str, Any]:
    get_document(db, doc_id)
    with db.transaction() as conn:
        conn.execute("DELETE FROM ai_documents WHERE id = ?", (doc_id,))
    return {"removed": doc_id}


def retrieve(db: Database, doc_ids: list[int], query: str, budget_chars: int) -> tuple[list[dict[str, Any]], dict[int, dict[str, Any]]]:
    """Seleciona os trechos mais relevantes dentro do orçamento de caracteres.

    Sem termos relevantes na pergunta (ex.: "resuma"), usa os trechos na ordem do
    documento. Devolve os trechos escolhidos e um resumo de cobertura por documento.
    """
    docs = {d: get_document(db, d) for d in doc_ids}
    rows: list[dict[str, Any]] = []
    for d in doc_ids:
        rows.extend(
            {"doc": d, "seq": r["seq"], "location": r["location"], "text": r["text"]}
            for r in db.query("SELECT seq, location, text FROM ai_doc_chunks WHERE document_id = ? ORDER BY seq", (d,))
        )
    q = Counter(terms(query))
    scored: list[tuple[float, dict[str, Any]]] = []
    if q and rows:
        df: Counter[str] = Counter()
        tf_cache = []
        for r in rows:
            tf = Counter(terms(r["text"]))
            tf_cache.append(tf)
            df.update(set(tf) & set(q))
        n = len(rows)
        for r, tf in zip(rows, tf_cache, strict=True):
            score = sum((1 + math.log(tf[t])) * math.log(1 + n / df[t]) for t in q if tf.get(t))
            if score > 0:
                scored.append((score, r))
        scored.sort(key=lambda x: (-x[0], x[1]["doc"], x[1]["seq"]))
    ordered = [r for _, r in scored] if scored else rows
    chosen: list[dict[str, Any]] = []
    used = 0
    for r in ordered:
        cost = len(r["text"]) + 60
        if used + cost > budget_chars:
            if chosen:
                break
            r = {**r, "text": r["text"][: max(200, budget_chars - 60)]}
            cost = len(r["text"]) + 60
        chosen.append(r)
        used += cost
    chosen.sort(key=lambda r: (r["doc"], r["seq"]))
    coverage = {
        d: {
            "name": docs[d]["name"],
            "total_chunks": docs[d]["chunks"],
            "included": sum(1 for c in chosen if c["doc"] == d),
            "matched": bool(scored) and any(r["doc"] == d for _, r in scored),
            "meta": docs[d]["meta"],
        }
        for d in doc_ids
    }
    return chosen, coverage
