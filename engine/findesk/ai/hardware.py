"""Detecção de hardware para o painel de IA — sem executar programas externos.

Fontes: registro do Windows (nome da CPU, GPU e VRAM informada pelo driver),
``GlobalMemoryStatusEx`` via ctypes (RAM) e ``os.cpu_count``. Em outros sistemas,
os campos indisponíveis ficam ``None``. Nada aqui inclui números de série.
"""

from __future__ import annotations

import ctypes
import os
import sys
from functools import lru_cache
from pathlib import Path
from typing import Any

_GPU_CLASS = r"SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}"


def _ram() -> dict[str, int] | None:
    if sys.platform != "win32":
        return None

    class MemoryStatus(ctypes.Structure):
        _fields_ = [
            ("dwLength", ctypes.c_ulong),
            ("dwMemoryLoad", ctypes.c_ulong),
            ("ullTotalPhys", ctypes.c_ulonglong),
            ("ullAvailPhys", ctypes.c_ulonglong),
            ("ullTotalPageFile", ctypes.c_ulonglong),
            ("ullAvailPageFile", ctypes.c_ulonglong),
            ("ullTotalVirtual", ctypes.c_ulonglong),
            ("ullAvailVirtual", ctypes.c_ulonglong),
            ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
        ]

    st = MemoryStatus()
    st.dwLength = ctypes.sizeof(MemoryStatus)
    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(st)):
        return None
    return {"total_bytes": int(st.ullTotalPhys), "available_bytes": int(st.ullAvailPhys)}


@lru_cache(maxsize=1)
def _static() -> dict[str, Any]:
    cpu: str | None = None
    gpus: list[dict[str, Any]] = []
    if sys.platform == "win32":
        import winreg

        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") as k:
                cpu = str(winreg.QueryValueEx(k, "ProcessorNameString")[0]).strip()
        except OSError:
            cpu = None
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, _GPU_CLASS) as cls:
                i = 0
                while True:
                    try:
                        sub = winreg.EnumKey(cls, i)
                    except OSError:
                        break
                    i += 1
                    if not sub.isdigit():
                        continue
                    try:
                        with winreg.OpenKey(cls, sub) as g:
                            name = str(winreg.QueryValueEx(g, "DriverDesc")[0])
                            try:
                                vram = int(winreg.QueryValueEx(g, "HardwareInformation.qwMemorySize")[0])
                            except (OSError, ValueError, TypeError):
                                vram = None
                            try:
                                driver = str(winreg.QueryValueEx(g, "DriverVersion")[0])
                            except OSError:
                                driver = None
                            if not any(x["name"] == name for x in gpus):
                                gpus.append({"name": name, "vram_bytes": vram, "driver": driver})
                    except OSError:
                        continue
        except OSError:
            pass
    return {"cpu": cpu, "logical_cpus": os.cpu_count(), "gpus": gpus}


def detect() -> dict[str, Any]:
    return {**_static(), "ram": _ram(), "platform": sys.platform}


def user_env(name: str) -> str | None:
    """Variável de ambiente do usuário (registro), útil quando o motor foi iniciado antes de ela existir."""
    if sys.platform != "win32":
        return os.environ.get(name)
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as k:
            return str(winreg.QueryValueEx(k, name)[0])
    except OSError:
        return None


def models_directory() -> dict[str, Any]:
    """Diretório de modelos que o Ollama usará: OLLAMA_MODELS (do usuário) ou o padrão."""
    custom = user_env("OLLAMA_MODELS") or os.environ.get("OLLAMA_MODELS")
    path = Path(custom) if custom else Path.home() / ".ollama" / "models"
    exists = path.is_dir()
    free = None
    if exists:
        try:
            import shutil

            free = shutil.disk_usage(path).free
        except OSError:
            free = None
    # Só o nome da unidade e a pasta final — sem expor o caminho pessoal completo na interface.
    shown = f"{path.drive}\\…\\{path.parent.name}\\{path.name}" if path.drive else path.name
    return {"custom": bool(custom), "display": shown, "available": exists, "free_bytes": free}
