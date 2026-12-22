"""Leitura segura de planilhas (CSV, TSV e XLSX).

Princípios:

* Os arquivos originais são abertos **somente para leitura** e nunca alterados.
* Todas as células de texto são preservadas como texto (zeros à esquerda,
  CPF/CNPJ, códigos). Nenhuma conversão automática de tipo é feita aqui:
  conversão monetária e de datas acontece depois, com regras explícitas.
* Células numéricas do XLSX viram ``Decimal`` (via ``repr`` do float) e datas
  viram ``datetime``. Fórmulas não são executadas: lê-se o valor em cache.
* Macros (``vbaProject.bin``) fazem o arquivo ser recusado.
* Limites protegem contra arquivos gigantes e "zip bombs".
"""

from __future__ import annotations

import codecs
import csv
import io
import zipfile
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import date, datetime, time
from decimal import Decimal
from pathlib import Path
from typing import Literal

from findesk.core.cancel import Progress
from findesk.core.errors import FileAccessError, LimitExceededError, UnsupportedFileError, ValidationError
from findesk.security.paths import display_name

Cell = str | Decimal | datetime | None
EncodingOption = Literal["auto", "utf-8", "utf-8-sig", "cp1252", "utf-16"]
DelimiterOption = Literal["auto", ",", ";", "\t", "|"]

DELIMITER_CANDIDATES = (";", ",", "\t", "|")
MAX_ROWS = 1_000_000
MAX_COLUMNS = 512
MAX_CELL_CHARS = 32_767  # limite de célula do Excel
MAX_XLSX_UNCOMPRESSED = 1024 * 1024 * 1024  # 1 GiB descompactado
MAX_XLSX_RATIO = 200  # razão de compressão máxima por entrada

ENCODING_LABELS = {
    "utf-8": "UTF-8",
    "utf-8-sig": "UTF-8 com BOM",
    "cp1252": "Windows-1252",
    "utf-16": "UTF-16",
}


@dataclass
class ReadOptions:
    encoding: EncodingOption = "auto"
    delimiter: DelimiterOption = "auto"
    sheet: str | None = None
    header_row: int = 1  # 1 = primeira linha; 0 = arquivo sem cabeçalho
    max_rows: int = MAX_ROWS
    # Nomes de coluna definidos pelo usuário (na ordem das colunas). Substituem os do arquivo;
    # colunas além da lista mantêm o nome lido. Nomes vazios ou repetidos são recusados.
    custom_headers: list[str] | None = None


@dataclass
class Table:
    columns: list[str]
    rows: list[list[Cell]]
    kind: Literal["csv", "xlsx"]
    encoding: str | None = None
    delimiter: str | None = None
    sheet: str | None = None
    sheets: list[str] = field(default_factory=list)
    header_row: int = 1
    warnings: list[dict[str, object]] = field(default_factory=list)
    truncated: bool = False


def _warn(table_warnings: list[dict[str, object]], code: str, message: str, **details: object) -> None:
    table_warnings.append({"code": code, "message": message, "details": details})


# --------------------------------------------------------------------------- CSV


def _detect_encoding(path: Path) -> tuple[str, list[str]]:
    notes: list[str] = []
    with path.open("rb") as fh:
        head = fh.read(4)
    if head.startswith(codecs.BOM_UTF8):
        return "utf-8-sig", notes
    if head.startswith(codecs.BOM_UTF16_LE) or head.startswith(codecs.BOM_UTF16_BE):
        return "utf-16", notes
    decoder = codecs.getincrementaldecoder("utf-8")(errors="strict")
    try:
        with path.open("rb") as fh:
            while chunk := fh.read(1024 * 1024):
                decoder.decode(chunk)
            decoder.decode(b"", final=True)
        return "utf-8", notes
    except UnicodeDecodeError:
        notes.append("O arquivo não é UTF-8 válido; foi lido como Windows-1252 (padrão do Excel no Brasil).")
        return "cp1252", notes


def _detect_delimiter(sample_lines: list[str]) -> str | None:
    """Escolhe o separador que produz o maior número de linhas com a mesma largura (≥ 2 colunas)."""
    best: tuple[int, int, int] | None = None
    best_delim: str | None = None
    for priority, delim in enumerate(DELIMITER_CANDIDATES):
        try:
            widths = [len(row) for row in csv.reader(sample_lines, delimiter=delim) if row and any(c.strip() for c in row)]
        except csv.Error:
            continue
        multi = [w for w in widths if w >= 2]
        if not multi:
            continue
        counts = Counter(multi)
        width, consistency = max(counts.items(), key=lambda kv: (kv[1], kv[0]))
        score = (consistency, width, -priority)
        if best is None or score > best:
            best, best_delim = score, delim
    return best_delim


def _open_text(path: Path, encoding: str) -> io.TextIOWrapper:
    try:
        return path.open("r", encoding=encoding, errors="strict", newline="")
    except PermissionError as exc:
        raise FileAccessError(
            f"Não foi possível abrir “{display_name(path)}” porque ele está em uso ou sem permissão de leitura. "
            "Feche o arquivo no Excel ou selecione uma cópia.",
            code="file_locked",
        ) from exc


def _iter_csv_rows(path: Path, encoding: str, delimiter: str) -> Iterator[list[Cell]]:
    csv.field_size_limit(MAX_CELL_CHARS * 4)
    with _open_text(path, encoding) as fh:
        try:
            yield from csv.reader(fh, delimiter=delimiter)
        except UnicodeDecodeError as exc:
            raise ValidationError(
                f"O arquivo contém caracteres inválidos para a codificação {ENCODING_LABELS.get(encoding, encoding)}. "
                "Selecione outra codificação.",
                code="encoding_error",
            ) from exc
        except csv.Error as exc:
            raise ValidationError(
                "O arquivo CSV está malformado (aspas não fechadas ou célula grande demais).",
                code="malformed_csv",
            ) from exc


def _resolve_csv_params(path: Path, options: ReadOptions) -> tuple[str, str, list[str]]:
    notes: list[str] = []
    if options.encoding == "auto":
        encoding, notes = _detect_encoding(path)
    else:
        encoding = options.encoding
    if options.delimiter != "auto":
        return encoding, options.delimiter, notes
    if path.suffix.lower() == ".tsv":
        return encoding, "\t", notes
    sample: list[str] = []
    with _open_text(path, encoding) as fh:
        try:
            for _ in range(50):
                line = fh.readline()
                if not line:
                    break
                sample.append(line)
        except UnicodeDecodeError as exc:
            raise ValidationError(
                "Não foi possível decodificar o início do arquivo. Selecione a codificação manualmente.",
                code="encoding_error",
            ) from exc
    delimiter = _detect_delimiter(sample)
    if delimiter is None:
        # Arquivo de uma única coluna: aceitável, mas avisamos.
        delimiter = ","
        notes.append("Não foi possível identificar um separador; o arquivo foi lido como coluna única.")
    return encoding, delimiter, notes


# -------------------------------------------------------------------------- XLSX


def _check_xlsx_container(path: Path) -> list[str]:
    notes: list[str] = []
    try:
        with zipfile.ZipFile(path) as zf:
            total = 0
            for info in zf.infolist():
                total += info.file_size
                if info.compress_size > 0 and info.file_size / info.compress_size > MAX_XLSX_RATIO and info.file_size > 10 * 1024 * 1024:
                    raise LimitExceededError("A planilha tem taxa de compressão suspeita e foi recusada por segurança.", code="zip_bomb")
                name = info.filename.lower()
                if name.endswith("vbaproject.bin"):
                    raise UnsupportedFileError(
                        "A planilha contém macros (VBA). Por segurança, salve uma cópia como .xlsx sem macros.",
                        code="macros_rejected",
                    )
                if name.startswith("xl/externallinks/"):
                    if not any("referências externas" in n for n in notes):
                        notes.append("A planilha possui referências externas; elas não foram carregadas.")
            if total > MAX_XLSX_UNCOMPRESSED:
                raise LimitExceededError("A planilha descompactada excede 1 GB e foi recusada.", code="zip_bomb")
    except zipfile.BadZipFile as exc:
        raise ValidationError("O arquivo .xlsx está corrompido ou não é uma planilha válida do Excel.", code="corrupted_file") from exc
    return notes


def _xlsx_cell(value: object) -> Cell:
    if value is None:
        return None
    if isinstance(value, bool):
        return "VERDADEIRO" if value else "FALSO"
    if isinstance(value, datetime):
        return value.replace(tzinfo=None)
    if isinstance(value, date):
        return datetime(value.year, value.month, value.day)
    if isinstance(value, time):
        return value.isoformat()
    if isinstance(value, int):
        return Decimal(value)
    if isinstance(value, float):
        return Decimal(repr(value))
    text = str(value)
    if len(text) > MAX_CELL_CHARS:
        text = text[:MAX_CELL_CHARS]
    return text


def list_sheets(path: Path) -> list[str]:
    from openpyxl import load_workbook

    _check_xlsx_container(path)
    wb = load_workbook(path, read_only=True, data_only=True, keep_links=False)
    try:
        return [ws.title for ws in wb.worksheets]
    finally:
        wb.close()


def _iter_xlsx_rows(path: Path, sheet: str | None) -> tuple[Iterator[list[Cell]], list[str], str, object]:
    from openpyxl import load_workbook

    try:
        wb = load_workbook(path, read_only=True, data_only=True, keep_links=False)
    except PermissionError as exc:
        raise FileAccessError(
            f"Não foi possível abrir “{display_name(path)}” porque ele está em uso. Feche o arquivo no Excel ou selecione uma cópia.",
            code="file_locked",
        ) from exc
    except Exception as exc:  # openpyxl levanta vários tipos para arquivos inválidos
        raise ValidationError("Não foi possível ler a planilha: o arquivo parece corrompido.", code="corrupted_file") from exc
    sheets = [ws.title for ws in wb.worksheets]
    if not sheets:
        wb.close()
        raise ValidationError("A planilha não possui abas.", code="empty_file")
    name = sheet if sheet is not None else sheets[0]
    if name not in sheets:
        wb.close()
        raise ValidationError(f"A aba “{name}” não existe nesta planilha.", code="sheet_not_found")
    ws = wb[name]

    def rows() -> Iterator[list[Cell]]:
        for raw in ws.iter_rows(values_only=True):
            yield [_xlsx_cell(v) for v in raw]

    return rows(), sheets, name, wb


# ------------------------------------------------------------------ Tabulação


def _cell_is_empty(cell: Cell) -> bool:
    return cell is None or (isinstance(cell, str) and cell.strip() == "")


def _build_columns(header: list[Cell], width: int) -> tuple[list[str], list[str]]:
    notes: list[str] = []
    names: list[str] = []
    seen: dict[str, int] = {}
    for i in range(width):
        raw = header[i] if i < len(header) else None
        if isinstance(raw, datetime):
            raw = raw.strftime("%d/%m/%Y")
        name = str(raw).strip() if raw is not None else ""
        if name == "":
            name = f"Coluna {i + 1}"
        base = name
        if base in seen:
            seen[base] += 1
            name = f"{base} ({seen[base]})"
            notes.append(f"Coluna duplicada “{base}” renomeada para “{name}”.")
        else:
            seen[base] = 1
        names.append(name)
    return names, notes


def apply_custom_headers(columns: list[str], custom: list[str]) -> list[str]:
    """Aplica nomes personalizados. Recusa nomes vazios, repetidos ou em número maior que as colunas."""
    if len(custom) > len(columns):
        raise ValidationError(
            f"Foram informados {len(custom)} nomes, mas o arquivo tem {len(columns)} coluna(s).", code="invalid_custom_headers"
        )
    names = [c.strip() for c in custom]
    if any(n == "" for n in names):
        raise ValidationError("Os nomes de coluna personalizados não podem ficar vazios.", code="invalid_custom_headers")
    if any(len(n) > 255 for n in names):
        raise ValidationError("Nomes de coluna devem ter no máximo 255 caracteres.", code="invalid_custom_headers")
    out = names + columns[len(names) :]
    seen: set[str] = set()
    for n in out:
        if n in seen:
            raise ValidationError(f"O nome de coluna “{n}” está repetido.", code="invalid_custom_headers")
        seen.add(n)
    return out


def _tabulate(
    row_iter: Iterator[list[Cell]],
    options: ReadOptions,
    progress: Progress | None,
    *,
    preview_limit: int | None = None,
) -> tuple[list[str], list[list[Cell]], list[dict[str, object]], bool, int]:
    warnings: list[dict[str, object]] = []
    header_row = options.header_row
    if header_row < 0:
        raise ValidationError("A linha de cabeçalho deve ser 0 (sem cabeçalho) ou maior.", code="invalid_option")

    header: list[Cell] | None = None
    body: list[list[Cell]] = []
    skipped_empty = 0
    wider_rows = 0
    truncated = False
    line_no = 0
    total_rows = 0
    max_width = 0

    for raw in row_iter:
        line_no += 1
        if line_no < header_row:
            continue
        if line_no == header_row:
            header = raw
            continue
        # remove células vazias à direita (comum em XLSX com formatação residual)
        while raw and _cell_is_empty(raw[-1]):
            raw = raw[:-1]
        if not raw:
            skipped_empty += 1
            continue
        if len(raw) > MAX_COLUMNS:
            raise LimitExceededError(f"O arquivo possui mais de {MAX_COLUMNS} colunas.", code="too_many_columns")
        total_rows += 1
        if total_rows > options.max_rows:
            truncated = True
            break
        max_width = max(max_width, len(raw))
        if preview_limit is None or len(body) < preview_limit:
            body.append(raw)
        if progress is not None and total_rows % 5000 == 0:
            progress.update("Lendo linhas", total_rows, 0)

    if header_row > 0 and header is None:
        raise ValidationError("O arquivo está vazio ou não possui a linha de cabeçalho indicada.", code="empty_file")

    if header is not None:
        while header and _cell_is_empty(header[-1]):
            header = header[:-1]
        width = max(len(header), 1)
    else:
        width = max(max_width, 1)

    if max_width > width:
        wider_rows = sum(1 for r in body if len(r) > width)
    columns, col_notes = _build_columns(header or [], width)
    for note in col_notes:
        _warn(warnings, "duplicate_column", note)
    if options.custom_headers:
        columns = apply_custom_headers(columns, options.custom_headers)
        _warn(warnings, "custom_headers", "Nomes de coluna definidos pelo usuário foram aplicados.")

    normalized: list[list[Cell]] = []
    for r in body:
        if len(r) < width:
            r = r + [None] * (width - len(r))
        elif len(r) > width:
            r = r[:width]
        normalized.append(r)

    if wider_rows:
        _warn(
            warnings,
            "extra_cells",
            f"{wider_rows} linha(s) possuem mais células que o cabeçalho; as células excedentes foram ignoradas.",
            rows=wider_rows,
        )
    if skipped_empty:
        _warn(warnings, "empty_rows", f"{skipped_empty} linha(s) totalmente vazias foram ignoradas.", rows=skipped_empty)
    if truncated:
        _warn(warnings, "truncated", f"O arquivo excede {options.max_rows:,} linhas; somente as primeiras foram lidas.".replace(",", "."))
    if total_rows == 0:
        _warn(warnings, "no_rows", "Nenhuma linha de dados foi encontrada abaixo do cabeçalho.")
    return columns, normalized, warnings, truncated, total_rows


def read_table(
    path: Path, options: ReadOptions | None = None, progress: Progress | None = None, *, preview_limit: int | None = None
) -> tuple[Table, int]:
    """Lê o arquivo e retorna ``(tabela, total_de_linhas)``.

    Com ``preview_limit`` somente as primeiras linhas são mantidas em memória,
    mas o arquivo inteiro é percorrido para contar as linhas.
    """
    options = options or ReadOptions()
    ext = path.suffix.lower()
    if ext in {".csv", ".tsv", ".txt"}:
        encoding, delimiter, notes = _resolve_csv_params(path, options)
        columns, rows, warnings, truncated, total = _tabulate(
            _iter_csv_rows(path, encoding, delimiter), options, progress, preview_limit=preview_limit
        )
        for note in notes:
            warnings.insert(0, {"code": "detection", "message": note, "details": {}})
        table = Table(
            columns,
            rows,
            "csv",
            encoding=encoding,
            delimiter=delimiter,
            header_row=options.header_row,
            warnings=warnings,
            truncated=truncated,
        )
        return table, total
    if ext == ".xlsx":
        notes = _check_xlsx_container(path)
        row_iter, sheets, sheet, wb = _iter_xlsx_rows(path, options.sheet)
        try:
            columns, rows, warnings, truncated, total = _tabulate(row_iter, options, progress, preview_limit=preview_limit)
        finally:
            wb.close()  # type: ignore[attr-defined]
        for note in notes:
            warnings.insert(0, {"code": "xlsx_notice", "message": note, "details": {}})
        warnings.append(
            {
                "code": "xlsx_values_only",
                "message": "Foram lidos os valores das células. Fórmulas, estilos e macros não são executados nem preservados.",
                "details": {},
            }
        )
        table = Table(
            columns, rows, "xlsx", sheet=sheet, sheets=sheets, header_row=options.header_row, warnings=warnings, truncated=truncated
        )
        return table, total
    raise UnsupportedFileError(f"Formato “{ext}” não suportado.", code="unsupported_extension")
