"""Benchmark reproduzível do motor: geração demo + gravação + conciliação.

Uso: engine/.venv/Scripts/python.exe scripts/bench_engine.py [volume ...]
Registra hardware, volume, tempo, pico de memória e se o resultado é coerente.
"""

from __future__ import annotations

import platform
import sys
import tempfile
import time
import ctypes
import ctypes.wintypes
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "engine"))

from findesk import __version__  # noqa: E402
from findesk.core.cancel import Progress  # noqa: E402
from findesk.protocol.methods import DemoLoadParams, _demo_load  # noqa: E402
from findesk.services import recon  # noqa: E402
from findesk.services.workspace import WorkspaceManager  # noqa: E402


def peak_rss() -> float:
    """Pico de memória do processo (Working Set) — somente Windows; 0 nos demais."""
    if platform.system() != "Windows":
        return 0.0

    class PMC(ctypes.Structure):
        _fields_ = [("cb", ctypes.wintypes.DWORD), ("PageFaultCount", ctypes.wintypes.DWORD),
                    ("PeakWorkingSetSize", ctypes.c_size_t), ("WorkingSetSize", ctypes.c_size_t),
                    ("QuotaPeakPagedPoolUsage", ctypes.c_size_t), ("QuotaPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t), ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                    ("PagefileUsage", ctypes.c_size_t), ("PeakPagefileUsage", ctypes.c_size_t)]

    pmc = PMC()
    pmc.cb = ctypes.sizeof(PMC)
    kernel32, psapi = ctypes.WinDLL("kernel32"), ctypes.WinDLL("psapi")
    kernel32.GetCurrentProcess.restype = ctypes.wintypes.HANDLE
    psapi.GetProcessMemoryInfo.argtypes = [ctypes.wintypes.HANDLE, ctypes.POINTER(PMC), ctypes.wintypes.DWORD]
    psapi.GetProcessMemoryInfo.restype = ctypes.wintypes.BOOL
    if not psapi.GetProcessMemoryInfo(kernel32.GetCurrentProcess(), ctypes.byref(pmc), pmc.cb):
        return 0.0
    return float(pmc.PeakWorkingSetSize)


def bench(volume: int) -> None:
    with tempfile.TemporaryDirectory() as tmp:
        ws = WorkspaceManager(Path(tmp))
        ws.set_active("demo")
        t0 = time.perf_counter()
        out = _demo_load(ws, DemoLoadParams(volume=volume), Progress())
        elapsed = time.perf_counter() - t0
        peak = peak_rss()
        run = recon.get_run(ws.db(), out["run_id"])
        s = run["summary"]
        consistent = s["left_records"] == volume and s["groups"] == sum(v["groups"] for v in s["by_status"].values())
        t1 = time.perf_counter()
        recon.list_groups(ws.db(), out["run_id"], statuses=["amount_mismatch"], sort="abs_difference", descending=True, limit=200)
        page_ms = (time.perf_counter() - t1) * 1000
        print(f"| {volume:>7,} | {s['left_records'] + s['right_records']:>8,} | {elapsed:7.2f} s | {peak / 1e6:7.1f} MB | {page_ms:6.1f} ms | {'sim' if consistent else 'NÃO'} |")
        ws.close()


if __name__ == "__main__":
    volumes = [int(v) for v in sys.argv[1:]] or [1_000, 10_000, 100_000]
    print(f"FinDesk engine {__version__} · Python {platform.python_version()} · {platform.processor() or platform.machine()} · {platform.system()} {platform.release()}")
    print("| Volume  | Registros | Tempo total | Pico do processo* | Página filtrada | Coerente |")
    print("|---|---|---|---|---|---|")
    for v in volumes:
        bench(v)
    print("* Pico acumulado do processo até aquele volume (inclui interpretador e bibliotecas).")
