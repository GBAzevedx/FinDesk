"""Validação de listas de arquivos, pastas e nomes de saída que nunca sobrescrevem."""

from __future__ import annotations

from pathlib import Path

import pytest

from findesk.core.errors import FileAccessError, LimitExceededError, UnsupportedFileError
from findesk.security.paths import (
    INPUT_EXTENSIONS,
    safe_file_name,
    unique_output_path,
    validate_directory,
    validate_input_files,
)


def test_validate_input_files_rejects_duplicates_and_limits(tmp_path: Path) -> None:
    a = tmp_path / "a.csv"
    a.write_text("x\n1\n", encoding="utf-8")
    b = tmp_path / "b.xlsx"
    b.write_bytes(b"PK")
    assert validate_input_files([str(a), str(b)], allowed_extensions=INPUT_EXTENSIONS) == [a, b]
    with pytest.raises(FileAccessError) as e:
        validate_input_files([str(a), str(a)], allowed_extensions=INPUT_EXTENSIONS)
    assert e.value.code == "duplicate_file"
    with pytest.raises(LimitExceededError):
        validate_input_files([str(a)] * 3, allowed_extensions=INPUT_EXTENSIONS, max_files=2)
    with pytest.raises(FileAccessError):
        validate_input_files([], allowed_extensions=INPUT_EXTENSIONS)
    with pytest.raises(UnsupportedFileError):
        validate_input_files([str(a)], allowed_extensions={".pdf"})


def test_validate_directory(tmp_path: Path) -> None:
    assert validate_directory(str(tmp_path)) == tmp_path
    for bad in ["", "relativo", str(tmp_path / "nao-existe")]:
        with pytest.raises(FileAccessError):
            validate_directory(bad)
    f = tmp_path / "f.txt"
    f.write_text("x", encoding="utf-8")
    with pytest.raises(FileAccessError) as e:
        validate_directory(str(f))
    assert e.value.code == "not_a_folder"


def test_unique_output_path_never_overwrites(tmp_path: Path) -> None:
    p1 = unique_output_path(tmp_path, "Consolidado.xlsx")
    assert p1 == tmp_path / "Consolidado.xlsx"
    p1.write_bytes(b"1")
    p2 = unique_output_path(tmp_path, "Consolidado.xlsx")
    assert p2 == tmp_path / "Consolidado (2).xlsx"
    p2.write_bytes(b"2")
    assert unique_output_path(tmp_path, "Consolidado.xlsx").name == "Consolidado (3).xlsx"
    with pytest.raises(UnsupportedFileError):
        unique_output_path(tmp_path, "virus.exe")
    assert unique_output_path(tmp_path, "..\\..\\x.csv").parent == tmp_path


def test_safe_file_name() -> None:
    assert safe_file_name('a<b>:c"/d\\e|f?g*.csv') == "a_b__c__d_e_f_g_.csv"
    assert safe_file_name("CON.csv") == "_CON.csv"
    assert safe_file_name("   ") == "arquivo"
    assert len(safe_file_name("x" * 500)) == 150
