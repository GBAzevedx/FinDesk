import zipfile
from decimal import Decimal
from pathlib import Path

import pytest
from openpyxl import Workbook

from findesk.core.errors import FileAccessError, LimitExceededError, UnsupportedFileError, ValidationError
from findesk.ingestion.reader import ReadOptions, read_table
from findesk.security.paths import validate_input_file, validate_output_path


def write(tmp_path: Path, name: str, data: bytes) -> Path:
    p = tmp_path / name
    p.write_bytes(data)
    return p


def test_utf8_semicolon_brazilian(tmp_path: Path) -> None:
    p = write(tmp_path, "a.csv", "código;descrição;valor\n00123;Pão de açúcar;1.234,56\n".encode())
    table, total = read_table(p)
    assert table.encoding == "utf-8" and table.delimiter == ";"
    assert table.columns == ["código", "descrição", "valor"]
    assert table.rows == [["00123", "Pão de açúcar", "1.234,56"]]  # zeros à esquerda preservados
    assert total == 1


def test_utf8_bom(tmp_path: Path) -> None:
    p = write(tmp_path, "a.csv", b"\xef\xbb\xbfid,valor\n1,10.00\n")
    table, _ = read_table(p)
    assert table.encoding == "utf-8-sig" and table.columns == ["id", "valor"] and table.delimiter == ","


def test_windows_1252_fallback(tmp_path: Path) -> None:
    p = write(tmp_path, "a.csv", "nome;valor\nJoão;10,00\n".encode("cp1252"))
    table, _ = read_table(p)
    assert table.encoding == "cp1252"
    assert table.rows[0][0] == "João"
    assert any(w["code"] == "detection" for w in table.warnings)


def test_forced_wrong_encoding_reports_error(tmp_path: Path) -> None:
    p = write(tmp_path, "a.csv", "nome;valor\nJoão;10,00\n".encode("cp1252"))
    with pytest.raises(ValidationError) as exc:
        read_table(p, ReadOptions(encoding="utf-8"))
    assert exc.value.code == "encoding_error"


def test_tsv_and_pipe(tmp_path: Path) -> None:
    t1, _ = read_table(write(tmp_path, "a.tsv", b"a\tb\n1\t2\n"))
    assert t1.delimiter == "\t"
    t2, _ = read_table(write(tmp_path, "b.csv", b"a|b|c\n1|2|3\n4|5|6\n"))
    assert t2.delimiter == "|"


def test_quoted_semicolons_inside_values(tmp_path: Path) -> None:
    p = write(tmp_path, "a.csv", b'id;desc\n1;"texto; com ponto e virgula"\n')
    table, _ = read_table(p)
    assert table.rows[0] == ["1", "texto; com ponto e virgula"]


def test_duplicate_and_blank_headers(tmp_path: Path) -> None:
    p = write(tmp_path, "a.csv", b"valor;valor;;x\n1;2;3;4\n")
    table, _ = read_table(p)
    assert table.columns == ["valor", "valor (2)", "Coluna 3", "x"]
    assert any(w["code"] == "duplicate_column" for w in table.warnings)


def test_ragged_rows_and_empty_lines(tmp_path: Path) -> None:
    p = write(tmp_path, "a.csv", b"a;b\n1\n\n;;\n1;2;3\n")
    table, total = read_table(p)
    assert table.rows == [["1", None], ["1", "2"]]
    codes = {w["code"] for w in table.warnings}
    assert {"extra_cells", "empty_rows"} <= codes
    assert total == 2


def test_header_row_selection(tmp_path: Path) -> None:
    p = write(tmp_path, "a.csv", b"Relatorio X;\nGerado em;hoje\nid;valor\n1;2\n")
    table, _ = read_table(p, ReadOptions(header_row=3, delimiter=";"))
    assert table.columns == ["id", "valor"] and table.rows == [["1", "2"]]


def test_no_header(tmp_path: Path) -> None:
    p = write(tmp_path, "a.csv", b"1;2\n3;4\n")
    table, _ = read_table(p, ReadOptions(header_row=0))
    assert table.columns == ["Coluna 1", "Coluna 2"] and len(table.rows) == 2


def test_empty_file(tmp_path: Path) -> None:
    with pytest.raises(ValidationError) as exc:
        read_table(write(tmp_path, "a.csv", b""))
    assert exc.value.code == "empty_file"


def test_header_only_file_warns(tmp_path: Path) -> None:
    table, total = read_table(write(tmp_path, "a.csv", b"a;b\n"))
    assert total == 0 and any(w["code"] == "no_rows" for w in table.warnings)


def test_max_rows_truncates_with_warning(tmp_path: Path) -> None:
    p = write(tmp_path, "a.csv", b"a;b\n" + b"1;2\n" * 50)
    table, _ = read_table(p, ReadOptions(max_rows=10))
    assert table.truncated and len(table.rows) == 10


def test_malformed_csv(tmp_path: Path) -> None:
    p = write(tmp_path, "a.csv", b'a;b\n"' + b"x" * 200_000 + b"\n")
    with pytest.raises(ValidationError):
        read_table(p)


def _xlsx(tmp_path: Path, rows: list[list[object]], name: str = "a.xlsx") -> Path:
    wb = Workbook()
    ws = wb.active
    ws.title = "Dados"
    for r in rows:
        ws.append(r)
    wb.create_sheet("Outra")
    p = tmp_path / name
    wb.save(p)
    return p


def test_xlsx_types(tmp_path: Path) -> None:
    from datetime import datetime

    p = _xlsx(tmp_path, [["id", "valor", "data", "cod"], [1, 98.0, datetime(2025, 1, 2), "00123"], [2, 0.1 + 0.2, None, "=1+1"]])
    table, total = read_table(p)
    assert table.kind == "xlsx" and table.sheets == ["Dados", "Outra"] and total == 2
    assert table.rows[0][0] == Decimal(1) and table.rows[0][1] == Decimal("98.0")
    assert table.rows[0][3] == "00123"
    # Fórmula sem valor em cache: o motor lê vazio — nunca calcula/executa fórmulas importadas.
    assert table.rows[1][3] is None


def test_xlsx_sheet_selection(tmp_path: Path) -> None:
    p = _xlsx(tmp_path, [["a"], [1]])
    with pytest.raises(ValidationError) as exc:
        read_table(p, ReadOptions(sheet="Inexistente"))
    assert exc.value.code == "sheet_not_found"


def test_xlsx_with_macros_rejected(tmp_path: Path) -> None:
    p = _xlsx(tmp_path, [["a"], [1]])
    with zipfile.ZipFile(p, "a") as zf:
        zf.writestr("xl/vbaProject.bin", b"fake")
    with pytest.raises(UnsupportedFileError) as exc:
        read_table(p)
    assert exc.value.code == "macros_rejected"


def test_corrupted_xlsx(tmp_path: Path) -> None:
    p = write(tmp_path, "a.xlsx", b"not a zip at all")
    with pytest.raises(ValidationError) as exc:
        read_table(p)
    assert exc.value.code == "corrupted_file"


def test_zip_bomb_rejected(tmp_path: Path) -> None:
    p = tmp_path / "bomb.xlsx"
    with zipfile.ZipFile(p, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("xl/worksheets/sheet1.xml", b"0" * (30 * 1024 * 1024))
    with pytest.raises(LimitExceededError):
        read_table(p)


def test_path_validation(tmp_path: Path) -> None:
    good = write(tmp_path, "a.csv", b"a\n1\n")
    assert validate_input_file(str(good)) == good
    with pytest.raises(FileAccessError):
        validate_input_file("relativo.csv")
    with pytest.raises(FileAccessError) as e1:
        validate_input_file(str(tmp_path / "nao_existe.csv"))
    assert e1.value.code == "file_not_found"
    with pytest.raises(UnsupportedFileError):
        validate_input_file(str(write(tmp_path, "x.exe", b"MZ")))
    with pytest.raises(FileAccessError):
        validate_input_file(str(tmp_path))
    with pytest.raises(LimitExceededError):
        validate_input_file(str(good), max_bytes=1)
    with pytest.raises(FileAccessError):
        validate_input_file(str(good) + "\x00.csv")


def test_symlink_rejected(tmp_path: Path) -> None:
    target = write(tmp_path, "a.csv", b"a\n1\n")
    link = tmp_path / "link.csv"
    try:
        link.symlink_to(target)
    except OSError:
        pytest.skip("Criação de symlink não permitida neste ambiente")
    with pytest.raises(FileAccessError) as exc:
        validate_input_file(str(link))
    assert exc.value.code == "symlink_rejected"


def test_output_path_no_silent_overwrite(tmp_path: Path) -> None:
    existing = write(tmp_path, "out.xlsx", b"x")
    with pytest.raises(FileAccessError) as exc:
        validate_output_path(str(existing))
    assert exc.value.code == "output_exists"
    assert validate_output_path(str(existing), overwrite=True) == existing
    with pytest.raises(FileAccessError):
        validate_output_path(str(tmp_path / "nao_existe" / "a.xlsx"))
