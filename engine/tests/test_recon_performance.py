"""Desempenho do motor com dados sintéticos.

10 mil registros por lado rodam sempre (rápido). 50 mil e 100 mil só com ``FINDESK_PERF=1``:

    $env:FINDESK_PERF='1'; engine\\.venv\\Scripts\\python -m pytest engine\\tests\\test_recon_performance.py -q -s -o addopts=""

Os números medidos ficam registrados em docs/FINANCIAL_VALIDATION.md.
"""

from __future__ import annotations

import json
import os
import random
import time
import tracemalloc
from pathlib import Path
from typing import Any

import pytest

from findesk.core.money import format_brl
from findesk.reconciliation.engine import build_records, reconcile
from findesk.reconciliation.models import FeeRule, ReconConfig, SideMapping, SplitRule, Status

L_COLS = ["id", "data", "valor", "taxa", "status"]
R_COLS = ["id", "data", "valor"]


def synthetic(n: int, seed: int = 7) -> tuple[list[list[str]], list[list[str]]]:
    rng = random.Random(seed)
    left: list[list[str]] = []
    right: list[list[str]] = []
    for i in range(n):
        key = f"TX{i:07d}"
        day = 1 + rng.randrange(28)
        gross = rng.randint(5_00, 5_000_00)
        fee = gross * 3 // 100
        status = "estornado" if rng.random() < 0.01 else "aprovado"
        left.append([key, f"{day:02d}/03/2025", format_brl(gross), format_brl(fee), status])
        roll = rng.random()
        if status == "estornado" or roll < 0.03:
            continue  # pendente / estorno
        value = gross - fee - (rng.randint(1, 500) if roll < 0.06 else 0)
        sday = min(28, day + rng.randrange(3))
        right.append([key, f"{sday:02d}/03/2025", format_brl(value)])
        if roll > 0.99:
            right.append([key, f"{sday:02d}/03/2025", format_brl(value)])  # duplicado
    for j in range(max(1, n // 100)):
        right.append([f"EXTRA{j:06d}", "15/03/2025", format_brl(rng.randint(1_00, 999_00))])
    rng.shuffle(right)
    return left, right


def _cfg(strategy: str, **kw: Any) -> ReconConfig:
    lc = {"date": "data", "amount": "valor", "fee": "taxa", "status": "status"}
    rc = {"date": "data", "amount": "valor"}
    if strategy != "amount_date":
        lc["key"] = rc["key"] = "id"
    return ReconConfig(
        strategy=strategy,  # type: ignore[arg-type]
        left=SideMapping(dataset_id=1, columns=lc),
        right=SideMapping(dataset_id=2, columns=rc),
        fee=FeeRule(mode="column"),
        date_tolerance_days=kw.pop("date_tolerance_days", 2),
        **kw,
    )


def _run(lrows: list[list[str]], rrows: list[list[str]], cfg: ReconConfig) -> tuple[float, float, list[Any]]:
    t0 = time.perf_counter()
    left = build_records("L", L_COLS, lrows, cfg.left, cfg)
    right = build_records("R", R_COLS, rrows, cfg.right, cfg)
    t1 = time.perf_counter()
    groups = reconcile(left, right, cfg)
    t2 = time.perf_counter()
    return t1 - t0, t2 - t1, groups


def measure(n: int, strategy: str, *, memory: bool = True, **kw: Any) -> dict[str, Any]:
    """Tempo real sem tracemalloc (que deixa o Python bem mais lento); memória numa segunda passada."""
    lrows, rrows = synthetic(n)
    cfg = _cfg(strategy, **kw)
    parse_s, recon_s, groups = _run(lrows, rrows, cfg)
    assert sum(len(g.left) for g in groups) == len(lrows) and sum(len(g.right) for g in groups) == len(rrows)
    out: dict[str, Any] = {
        "n": n,
        "right": len(rrows),
        "strategy": strategy,
        "options": sorted(kw),
        "parse_s": round(parse_s, 2),
        "reconcile_s": round(recon_s, 2),
        "reconciled": sum(1 for g in groups if g.status == Status.RECONCILED),
        "groups": len(groups),
    }
    del groups
    if memory:
        tracemalloc.start()
        _run(lrows, rrows, cfg)
        _cur, peak = tracemalloc.get_traced_memory()
        tracemalloc.stop()
        out["peak_mb"] = round(peak / 2**20, 1)
    dest = os.environ.get("FINDESK_PERF_OUT")
    if dest:
        with open(dest, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(out) + "\n")
    return out


def test_performance_10k() -> None:
    r = measure(10_000, "id_amount")
    assert r["reconcile_s"] < 10 and r["reconciled"] > 8_000


@pytest.mark.skipif(os.environ.get("FINDESK_PERF") != "1", reason="defina FINDESK_PERF=1 para medir 50 mil e 100 mil")
@pytest.mark.parametrize("n", [10_000, 50_000, 100_000])
@pytest.mark.parametrize(
    ("strategy", "extra"),
    [
        ("id_amount", {}),
        ("id_amount_date", {"late_settlement_days": 10}),
        ("amount_date", {}),
        ("amount_date", {"split": SplitRule(one_to_many=True, many_to_one=True)}),
    ],
)
def test_performance_large(n: int, strategy: str, extra: dict[str, Any]) -> None:
    r = measure(n, strategy, **extra)
    assert r["groups"] > 0


@pytest.mark.skipif(os.environ.get("FINDESK_PERF") != "1", reason="defina FINDESK_PERF=1 para medir o fluxo completo")
@pytest.mark.parametrize("n", [10_000, 100_000])
def test_end_to_end_service(n: int, tmp_path: Path) -> None:
    """Importação de dois CSV, conciliação gravada no SQLite e as três exportações verificadas."""
    import csv as _csv

    from findesk.core.cancel import Progress
    from findesk.ingestion.reader import ReadOptions
    from findesk.reporting.recon_report import export_report
    from findesk.services import datasets, recon
    from findesk.services.workspace import WorkspaceManager

    lrows, rrows = synthetic(n)
    paths = []
    for name, cols, rows in (("referencia.csv", L_COLS, lrows), ("confirmacao.csv", R_COLS, rrows)):
        p = tmp_path / name
        with p.open("w", encoding="utf-8", newline="") as fh:
            w = _csv.writer(fh, delimiter=";")
            w.writerow(cols)
            w.writerows(rows)
        paths.append(p)
    manager = WorkspaceManager(tmp_path / "data")
    try:
        db = manager.db()
        times: dict[str, float] = {}
        t = time.perf_counter()
        a = datasets.import_file(db, str(paths[0]), ReadOptions(), None, Progress())
        b = datasets.import_file(db, str(paths[1]), ReadOptions(), None, Progress())
        times["import_s"] = time.perf_counter() - t
        cfg = _cfg("id_amount", date_tolerance_days=2).model_copy(
            update={
                "left": SideMapping(dataset_id=a["id"], columns=_cfg("id_amount").left.columns),
                "right": SideMapping(dataset_id=b["id"], columns=_cfg("id_amount").right.columns),
            }
        )
        t = time.perf_counter()
        run = recon.run_reconciliation(db, cfg, Progress())
        times["run_s"] = time.perf_counter() - t
        assert run["summary"]["left_records"] == len(lrows) and run["summary"]["right_records"] == len(rrows)
        t = time.perf_counter()
        again = recon.run_reconciliation(db, cfg, Progress())
        times["rerun_s"] = time.perf_counter() - t
        assert again["id"] == run["id"]  # reaproveitada, nada duplicado
        for kind in ("xlsx", "pdf", "csv"):
            t = time.perf_counter()
            meta = export_report(db, run["id"], kind, str(tmp_path / f"rel.{kind}"))
            times[f"export_{kind}_s"] = time.perf_counter() - t
            times[f"export_{kind}_mb"] = meta["bytes"] / 2**20
            assert meta["validated"]
    finally:
        manager.close()
    out = {"n": n, "flow": "end_to_end", **{k: round(v, 2) for k, v in times.items()}}
    dest = os.environ.get("FINDESK_PERF_OUT")
    if dest:
        with open(dest, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(out) + "\n")
