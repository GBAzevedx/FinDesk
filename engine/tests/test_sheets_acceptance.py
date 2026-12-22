"""Teste de aceitação das ferramentas de planilha (seção 7.4).

20 planilhas sintéticas são criadas fisicamente (XLSX e CSV; UTF-8, UTF-8 com BOM e
Windows-1252; datas brasileiras; valores "1.234,56"; códigos com zeros à esquerda; acentos),
com duplicidades conhecidas. O fluxo completo é executado pelo motor e o XLSX final é
reaberto com openpyxl e comparado com o esperado calculado **de forma independente** aqui.
"""

from __future__ import annotations

import hashlib
import random
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from pathlib import Path

from openpyxl import Workbook, load_workbook

from findesk.core.cancel import Progress
from findesk.ingestion.reader import ReadOptions
from findesk.services import datasets
from findesk.services.workspace import WorkspaceManager
from findesk.sheets import export as sx
from findesk.sheets import service

P = Progress()
NAMES = ["João Ávila", "Conceição Araújo", "José Lima", "Ana Luísa", "Mônica Brandão", "Érico Gonçalves", "Inês Pereira", "Caio Sá"]
HEADER = ["Código", "Cliente", "Data", "Valor"]


@dataclass
class Rec:
    code: str  # texto com zeros à esquerda
    client: str
    day: datetime
    cents: int


def br_money(cents: int) -> str:
    sign = "-" if cents < 0 else ""
    reais, cent = divmod(abs(cents), 100)
    return f"{sign}{reais:,}".replace(",", ".") + f",{cent:02d}"


def build_records() -> tuple[list[list[Rec]], int, int, int]:
    rnd = random.Random(20251222)
    files: list[list[Rec]] = []
    n = 0
    for _ in range(20):
        recs = []
        for _ in range(25):
            n += 1
            recs.append(
                Rec(
                    code=f"{n:06d}",
                    client=rnd.choice(NAMES),
                    day=datetime(2025, rnd.randint(1, 12), rnd.randint(1, 28)),
                    cents=rnd.choice([rnd.randint(1, 99), rnd.randint(100, 999_999), rnd.randint(1_000_000, 50_000_000)]),
                )
            )
        files.append(recs)
    # Duplicidades conhecidas: 10 códigos em 2 arquivos e 5 códigos em 3 arquivos (cópias idênticas).
    doubles = [files[i][i % 25] for i in range(10)]
    triples = [files[10 + i][(i * 3) % 25] for i in range(5)]
    for k, rec in enumerate(doubles):
        files[(k + 5) % 20].append(rec)
    for k, rec in enumerate(triples):
        files[(k + 1) % 20].append(rec)
        files[(k + 2) % 20].append(rec)
    groups = len(doubles) + len(triples)
    rows_in_groups = 2 * len(doubles) + 3 * len(triples)
    extra = rows_in_groups - groups
    return files, groups, rows_in_groups, extra


def write_files(folder: Path, files: list[list[Rec]]) -> list[Path]:
    paths = []
    for i, recs in enumerate(files):
        if i % 2 == 0:  # XLSX: datas nativas em metade, texto na outra; valores em texto BR
            p = folder / f"vendas_{i + 1:02d}.xlsx"
            wb = Workbook()
            ws = wb.active
            ws.title = "Vendas"
            ws.append(HEADER)
            for r in recs:
                ws.append([r.code, r.client, r.day if i % 4 == 0 else r.day.strftime("%d/%m/%Y"), br_money(r.cents)])
            wb.create_sheet("Observações").append(["Planilha sintética de teste"])
            wb.save(p)
        else:
            encoding = ["cp1252", "utf-8", "utf-8-sig"][i % 3]
            p = folder / f"vendas_{i + 1:02d}.csv"
            lines = [";".join(HEADER)] + [f"{r.code};{r.client};{r.day:%d/%m/%Y};{br_money(r.cents)}" for r in recs]
            p.write_bytes(("\r\n".join(lines) + "\r\n").encode(encoding))
        paths.append(p)
    return paths


def sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def test_twenty_spreadsheets_end_to_end(tmp_path: Path) -> None:
    originals = tmp_path / "originais"
    originals.mkdir()
    out_dir = tmp_path / "saida"
    out_dir.mkdir()
    files, exp_groups, exp_rows_in_groups, exp_extra = build_records()
    paths = write_files(originals, files)
    assert len(paths) == 20 and sum(p.suffix == ".xlsx" for p in paths) == 10
    hashes = {p.name: sha(p) for p in paths}

    ws = WorkspaceManager(tmp_path / "data")
    try:
        db = ws.db()
        # 1) Importação múltipla (codificação e separador detectados; aba padrão = primeira)
        res = datasets.import_files(db, [{"path": str(p), "options": ReadOptions(), "sheets": None, "name": None} for p in paths], P)
        assert res["failed"] == []
        imported = res["imported"]
        assert len(imported) == 20
        for d, recs, p in zip(imported, files, paths, strict=True):
            assert d["columns"] == HEADER and d["row_count"] == len(recs), p.name
        assert {d["encoding"] for d in imported if d["source_kind"] == "csv"} == {"cp1252", "utf-8", "utf-8-sig"}

        # 2) Consolidação com coluna de origem
        merged = service.run(db, "merge", {"dataset_ids": [d["id"] for d in imported]}, P, output_name="Consolidado")
        merged_id = merged["outputs"][0]["dataset_id"]
        total_rows = sum(len(r) for r in files)
        assert merged["stats"]["output_rows"] == total_rows and merged["validated"]

        # 3) Duplicidades esperadas (contagem exata)
        dup = service.run(db, "find_duplicates", {"dataset_id": merged_id, "columns": ["Código"]}, P)
        assert dup["summary"]["duplicate_groups"] == exp_groups
        assert dup["summary"]["rows_in_groups"] == exp_rows_in_groups
        assert dup["stats"]["duplicate_rows"] == exp_extra
        assert dup["stats"]["output_rows"] == exp_rows_in_groups

        # 4) Padronização de datas e valores (nada rejeitado: todos os dados são válidos)
        dates = service.run(db, "std_dates", {"dataset_id": merged_id, "columns": ["Data"]}, P)
        assert dates["stats"]["rejected_rows"] == 0 and dates["warnings"] == []
        money = service.run(db, "std_money", {"dataset_id": dates["outputs"][0]["dataset_id"], "columns": ["Valor"]}, P)
        assert money["stats"]["rejected_rows"] == 0 and money["summary"]["styles"] == {"Valor": "br"}
        final_id = money["outputs"][0]["dataset_id"]
        assert money["summary"]["totals_cents"]["Valor"] == sum(r.cents for recs in files for r in recs)

        # 5) Exportação XLSX (arquivo novo, atômico, validado)
        target = out_dir / "consolidado.xlsx"
        info = sx.export_dataset(db, final_id, "xlsx", str(target), P)
        assert info["validated"] and info["rows"] == total_rows
    finally:
        ws.close()

    # 6) Reabre o XLSX e compara com o esperado calculado de forma independente
    # Coluna de origem: nome do arquivo (e a aba, para XLSX).
    origin = {p.name: p.name + (" · Vendas" if p.suffix == ".xlsx" else "") for p in paths}
    expected = [[r.code, r.client, r.day, Decimal(r.cents) / 100, origin[p.name]] for recs, p in zip(files, paths, strict=True) for r in recs]
    wb = load_workbook(target, read_only=True)
    try:
        got = list(wb.worksheets[0].iter_rows(values_only=True))
    finally:
        wb.close()
    assert list(got[0]) == [*HEADER, "Arquivo de origem"]
    assert len(got) - 1 == len(expected)
    for row, exp in zip(got[1:], expected, strict=True):
        code, client, day, value, origin = row
        assert code == exp[0] and isinstance(code, str)  # zeros à esquerda preservados
        assert client == exp[1]  # acentos preservados (inclusive vindos de Windows-1252)
        assert day == exp[2]
        assert Decimal(str(value)).quantize(Decimal("0.01")) == exp[3]
        assert origin == exp[4]

    # 7) Originais intactos
    assert {p.name: sha(p) for p in paths} == hashes
    assert sorted(p.name for p in originals.iterdir()) == sorted(hashes)
