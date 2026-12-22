"""Regras puras das automações (sem banco): gatilhos, placeholders, varredura de pasta, laços.

Placeholders aceitos nos parâmetros dos passos (são a ÚNICA forma de um passo receber caminhos):

- ``"$files"``: lista dos arquivos de entrada da execução;
- ``"$file"``: o arquivo atual (o passo roda uma vez por arquivo de entrada: ``for_each_file``);
- ``"$out_dir"``: a pasta de saída escolhida pelo usuário;
- ``"$out_file:<modelo>"``: um arquivo NOVO na pasta de saída, nunca sobrescrito. O modelo aceita
  ``{data}`` (AAAA-MM-DD), ``{hora}`` (HHMM) e ``{nome}`` (nome do arquivo atual sem extensão);
- ``"$prev.<campo>"`` / ``"$step<N>.<campo>"``: um campo do resultado de um passo anterior.
"""

from __future__ import annotations

import os
import re
import stat
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from findesk.core.errors import ValidationError

# Chaves de caminho dos métodos (preenchidas pelo motor) e de token (só a interface usa).
RESERVED_KEYS = frozenset({"path", "paths", "out_path", "out_dir_path", "folder_path", "file", "files", "out_file", "out_dir", "folder"})
MAX_STEPS = 12
MAX_FILES_PER_RUN = 200
MAX_RUNS_PER_HOUR = 12
MAX_CHAIN_DEPTH = 3
MAX_SCAN_ENTRIES = 5000
MAX_SCAN_DEPTH = 3
# Arquivos temporários de outros programas (planilha aberta no Excel, download em andamento...).
_TEMP_PATTERNS = re.compile(r"^(~\$|\.~lock\.|~)|(\.(tmp|part|crdownload|download|partial|swp)$)", re.I)
_PLACEHOLDER = re.compile(r"^\$(files|file|out_dir|out_file:.+|prev\.[a-z0-9_]+|step[0-9]{1,2}\.[a-z0-9_]+)$", re.I)


@dataclass(frozen=True)
class Schedule:
    every_minutes: int | None = None
    daily_at: str | None = None  # "HH:MM", hora local


def parse_schedule(raw: dict[str, Any]) -> Schedule:
    every, daily = raw.get("every_minutes"), raw.get("daily_at")
    if (every is None) == (daily is None):
        raise ValidationError("Escolha um intervalo OU um horário diário.", code="invalid_schedule")
    if every is not None:
        if not isinstance(every, int) or not 15 <= every <= 7 * 24 * 60:
            raise ValidationError("O intervalo deve ficar entre 15 minutos e 7 dias.", code="invalid_schedule")
        return Schedule(every_minutes=every)
    if not isinstance(daily, str) or not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", daily):
        raise ValidationError("Horário inválido. Use HH:MM (24 horas).", code="invalid_schedule")
    return Schedule(daily_at=daily)


def schedule_due(sch: Schedule, now: datetime, last_run: datetime | None, created: datetime) -> bool:
    """Execução devida agora? Só roda com o app aberto; perdida com o app fechado, roda UMA vez ao abrir."""
    if sch.every_minutes is not None:
        return now - (last_run or created) >= timedelta(minutes=sch.every_minutes)
    assert sch.daily_at is not None
    hh, mm = (int(x) for x in sch.daily_at.split(":"))
    slot = now.replace(hour=hh, minute=mm, second=0, microsecond=0)
    if slot > now:
        slot -= timedelta(days=1)
    reference = last_run or created
    return reference < slot <= now


def validate_steps(steps: list[dict[str, Any]], allowed: dict[str, Any]) -> None:
    if not steps:
        raise ValidationError("Adicione pelo menos um passo.", code="invalid_steps")
    if len(steps) > MAX_STEPS:
        raise ValidationError(f"No máximo {MAX_STEPS} passos por fluxo.", code="invalid_steps")
    for i, step in enumerate(steps, start=1):
        method = step.get("method")
        if method not in allowed:
            raise ValidationError(f"O passo {i} usa uma operação que não pode ser automatizada.", code="method_not_automatable")
        params = step.get("params", {})
        if not isinstance(params, dict):
            raise ValidationError(f"Parâmetros inválidos no passo {i}.", code="invalid_steps")
        _check_params(params, i)
        for ref in _refs(params):
            m = re.match(r"^\$step(\d+)\.", ref)
            if m and not 1 <= int(m.group(1)) < i:
                raise ValidationError(f"O passo {i} usa o resultado de um passo que ainda não rodou.", code="invalid_steps")
            if ref.startswith("$prev.") and i == 1:
                raise ValidationError("O primeiro passo não tem passo anterior.", code="invalid_steps")


def _check_params(value: Any, step_no: int, depth: int = 0) -> None:
    if depth > 6:
        raise ValidationError(f"Parâmetros aninhados demais no passo {step_no}.", code="invalid_steps")
    if isinstance(value, dict):
        for k, v in value.items():
            if not isinstance(k, str):
                raise ValidationError(f"Parâmetros inválidos no passo {step_no}.", code="invalid_steps")
            if k in RESERVED_KEYS and not _is_path_placeholder(v):
                # Caminhos só entram por placeholders resolvidos no motor, nunca digitados.
                raise ValidationError(f"O passo {step_no} não pode receber caminhos de arquivo diretamente.", code="invalid_steps")
            _check_params(v, step_no, depth + 1)
    elif isinstance(value, list):
        for v in value:
            _check_params(v, step_no, depth + 1)
    elif isinstance(value, str) and value.startswith("$") and not _PLACEHOLDER.match(value):
        raise ValidationError(f"Referência desconhecida no passo {step_no}: {value[:40]}", code="invalid_steps")


def _is_path_placeholder(v: Any) -> bool:
    if isinstance(v, list):
        return bool(v) and all(_is_path_placeholder(x) for x in v)
    return isinstance(v, str) and (v in ("$file", "$files", "$out_dir") or v.startswith("$out_file:"))


def _refs(value: Any) -> Iterator[str]:
    if isinstance(value, dict):
        for v in value.values():
            yield from _refs(v)
    elif isinstance(value, list):
        for v in value:
            yield from _refs(v)
    elif isinstance(value, str) and value.startswith("$"):
        yield value


@dataclass
class RunContext:
    files: list[Path]
    out_dir: Path | None
    now: datetime
    results: list[Any]  # resultado de cada passo já executado (lista, se rodou por arquivo)
    current: Path | None = None
    new_output: Callable[[Path, str], Path] | None = None


def resolve(value: Any, ctx: RunContext) -> Any:
    if isinstance(value, dict):
        return {k: resolve(v, ctx) for k, v in value.items()}
    if isinstance(value, list):
        return [resolve(v, ctx) for v in value]
    if not (isinstance(value, str) and value.startswith("$")):
        return value
    if value == "$files":
        if not ctx.files:
            raise ValidationError("Nenhum arquivo de entrada nesta execução.", code="no_input_files")
        return [str(p) for p in ctx.files]
    if value == "$file":
        if ctx.current is None:
            raise ValidationError("Este passo precisa rodar para cada arquivo.", code="invalid_steps")
        return str(ctx.current)
    if value == "$out_dir":
        return str(_need_out(ctx))
    if value.startswith("$out_file:"):
        name = value.split(":", 1)[1].format_map(
            {"data": ctx.now.strftime("%Y-%m-%d"), "hora": ctx.now.strftime("%H%M"), "nome": ctx.current.stem if ctx.current else "resultado"}
        )
        assert ctx.new_output is not None
        return str(ctx.new_output(_need_out(ctx), name))
    head, _, key = value[1:].partition(".")
    idx = len(ctx.results) - 1 if head == "prev" else int(head[4:]) - 1
    if not 0 <= idx < len(ctx.results):
        raise ValidationError("Referência a um passo inexistente.", code="invalid_steps")
    prior = ctx.results[idx]
    if isinstance(prior, list):
        return [r.get(key) if isinstance(r, dict) else None for r in prior]
    if not isinstance(prior, dict) or key not in prior:
        raise ValidationError(f"O passo anterior não devolveu “{key}”.", code="missing_step_result")
    return prior[key]


def _need_out(ctx: RunContext) -> Path:
    if ctx.out_dir is None:
        raise ValidationError("Escolha a pasta de saída do fluxo.", code="no_output_dir")
    if not ctx.out_dir.is_dir():
        raise ValidationError("A pasta de saída não está disponível (disco desconectado?).", code="output_dir_unavailable")
    return ctx.out_dir


def check_folders(folder: Path | None, out_dir: Path | None) -> None:
    """A saída nunca fica dentro da pasta vigiada (o fluxo reprocessaria os próprios arquivos)."""
    if folder is None or out_dir is None:
        return
    f, o = os.path.normcase(str(folder.resolve())), os.path.normcase(str(out_dir.resolve()))
    if o == f or o.startswith(f.rstrip("\\/") + os.sep):
        raise ValidationError(
            "A pasta de saída não pode ficar dentro da pasta vigiada: o fluxo processaria os próprios resultados.",
            code="output_inside_watched_folder",
        )


@dataclass(frozen=True)
class Seen:
    rel: str
    size: int
    mtime_ns: int


def scan_folder(folder: Path, extensions: set[str], *, recursive: bool, skip: Path | None = None) -> list[tuple[Path, Seen]]:
    """Arquivos candidatos, sem seguir links nem pontos de nova análise; ignora temporários e vazios."""
    out: list[tuple[Path, Seen]] = []
    skip_s = os.path.normcase(str(skip.resolve())) if skip else None
    count = 0

    def walk(d: Path, depth: int) -> None:
        nonlocal count
        try:
            entries = sorted(os.scandir(d), key=lambda e: e.name.lower())
        except OSError:
            return
        for e in entries:
            count += 1
            if count > MAX_SCAN_ENTRIES:
                return
            try:
                st = e.stat(follow_symlinks=False)
            except OSError:
                continue
            if stat.S_ISLNK(st.st_mode) or getattr(st, "st_file_attributes", 0) & 0x400:  # reparse point
                continue
            p = Path(e.path)
            if stat.S_ISDIR(st.st_mode):
                if recursive and depth < MAX_SCAN_DEPTH and (skip_s is None or os.path.normcase(str(p.resolve())) != skip_s):
                    walk(p, depth + 1)
                continue
            if not stat.S_ISREG(st.st_mode) or st.st_size == 0 or _TEMP_PATTERNS.search(e.name):
                continue
            if p.suffix.lower() not in extensions:
                continue
            out.append((p, Seen(p.relative_to(folder).as_posix(), st.st_size, st.st_mtime_ns)))

    walk(folder, 0)
    return out


def is_stable(prev: Seen | None, cur: Seen, now_ns: int, stable_seconds: int) -> bool:
    """Arquivo pronto: igual à varredura anterior e sem alteração há `stable_seconds` (cópia concluída)."""
    return prev is not None and prev.size == cur.size and prev.mtime_ns == cur.mtime_ns and now_ns - cur.mtime_ns >= stable_seconds * 1_000_000_000


def chain_has_cycle(edges: dict[int, int | None], start: int) -> bool:
    """`edges[a] = b` significa: o fluxo `a` roda depois do fluxo `b`."""
    seen = {start}
    cur = edges.get(start)
    while cur is not None:
        if cur in seen:
            return True
        seen.add(cur)
        cur = edges.get(cur)
    return False
