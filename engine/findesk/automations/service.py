"""Casos de uso das automações: cadastro, execução, gatilhos (agenda e pasta) e histórico.

Execução sempre dentro do motor e só com o app aberto (a interface chama `automations.tick`
periodicamente). Nada é registrado no Agendador de Tarefas nem na inicialização do Windows.
Cada passo chama um método do protocolo listado em AUTOMATABLE, com os mesmos validadores da
interface; caminhos só entram por placeholders resolvidos aqui (ver logic.py).
"""

from __future__ import annotations

import json
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any

from findesk.automations import logic
from findesk.core.cancel import Progress
from findesk.core.errors import CancelledError, ConflictError, FinDeskError, NotFoundError, ValidationError
from findesk.security.paths import display_name, unique_output_path
from findesk.services.workspace import WorkspaceView, log_operation_end, log_operation_start
from findesk.storage.db import Database, utcnow

# Operações que um fluxo pode usar: método do protocolo → rótulo exibido. Só entram operações que
# criam dados ou arquivos NOVOS; nada que apague, restaure, mova dinheiro ou fale com a IA.
# Operações que um fluxo pode chamar. Só entram as que gravam arquivos NOVOS ou dados no banco
# do ambiente; nada que mova, renomeie ou apague arquivos do usuário.
AUTOMATABLE: dict[str, str] = {
    "dataset.import": "Importar planilha",
    "sheets.convert": "Converter planilhas",
    "documents.pdf.merge": "Unir PDFs",
    "documents.images.to_pdf": "Imagens para PDF",
    "documents.files.organize": "Organizar cópias em pastas",
    "documents.files.duplicates": "Procurar arquivos duplicados",
    "backup.create": "Criar backup",
    # Cria conciliações NOVAS com a configuração de uma existente; a original não muda.
    "recon.rerun": "Conciliar de novo",
}

_running: set[tuple[str, int]] = set()
_running_lock = threading.Lock()


def _now() -> datetime:
    return datetime.now().astimezone()


def _parse_ts(v: str | None) -> datetime | None:
    return datetime.fromisoformat(v).astimezone() if v else None


def _row(r: Any) -> dict[str, Any]:
    return {
        "id": r["id"],
        "name": r["name"],
        "description": r["description"],
        "template_id": r["template_id"],
        "trigger": {"kind": r["trigger_kind"], **json.loads(r["trigger_json"]), "after_flow_id": r["after_flow_id"]},
        "steps": json.loads(r["steps_json"]),
        "folder": display_name(r["folder_path"]) if r["folder_path"] else None,
        "folder_available": bool(r["folder_path"]) and Path(r["folder_path"]).is_dir(),
        "out_dir": display_name(r["out_dir_path"]) if r["out_dir_path"] else None,
        "out_dir_available": bool(r["out_dir_path"]) and Path(r["out_dir_path"]).is_dir(),
        "enabled": bool(r["enabled"]),
        "created_at": r["created_at"],
        "updated_at": r["updated_at"],
        "last_run_at": r["last_run_at"],
    }


def list_flows(db: Database) -> list[dict[str, Any]]:
    rows = db.query("SELECT * FROM automation_flows ORDER BY name COLLATE NOCASE")
    out = []
    for r in rows:
        item = _row(r)
        last = db.query_one("SELECT status, error, finished_at FROM automation_runs WHERE flow_id=? ORDER BY id DESC LIMIT 1", (r["id"],))
        item["last_status"] = last["status"] if last else None
        out.append(item)
    return out


def get_flow(db: Database, flow_id: int) -> dict[str, Any]:
    r = db.query_one("SELECT * FROM automation_flows WHERE id=?", (flow_id,))
    if r is None:
        raise NotFoundError("Fluxo não encontrado.", code="flow_not_found")
    return _row(r)


def _raw(db: Database, flow_id: int) -> Any:
    r = db.query_one("SELECT * FROM automation_flows WHERE id=?", (flow_id,))
    if r is None:
        raise NotFoundError("Fluxo não encontrado.", code="flow_not_found")
    return r


def save_flow(
    db: Database,
    *,
    flow_id: int | None,
    name: str,
    description: str,
    template_id: str | None,
    trigger: dict[str, Any],
    steps: list[dict[str, Any]],
    folder_path: str | None,
    out_dir_path: str | None,
    enabled: bool,
    include_existing: bool = False,
) -> dict[str, Any]:
    name = name.strip()
    if not 1 <= len(name) <= 120:
        raise ValidationError("Dê um nome de até 120 caracteres ao fluxo.", code="invalid_name")
    kind = trigger.get("kind")
    if kind not in ("manual", "schedule", "folder", "after"):
        raise ValidationError("Gatilho inválido.", code="invalid_trigger")
    logic.validate_steps(steps, AUTOMATABLE)
    for s_ in steps:
        if s_.get("method") == "recon.rerun":
            p_ = s_.get("params", {})
            run_ref = p_.get("run_id")
            if not isinstance(run_ref, int) or isinstance(run_ref, bool):
                raise ValidationError("Escolha a conciliação de referência.", code="no_base_run")
            if p_.get("side") not in ("left", "right"):
                raise ValidationError("Escolha qual lado recebe a planilha nova.", code="invalid_side")
            base = db.query_one("SELECT status FROM recon_runs WHERE id = ?", (run_ref,))
            if base is None or base["status"] != "completed":
                raise ValidationError("A conciliação de referência não existe ou não terminou.", code="no_base_run")
    current = _raw(db, flow_id) if flow_id else None
    folder = folder_path or (current["folder_path"] if current else None)
    out_dir = out_dir_path or (current["out_dir_path"] if current else None)
    tjson: dict[str, Any] = {}
    after: int | None = None
    if kind == "schedule":
        sch = logic.parse_schedule(trigger)
        tjson = {"every_minutes": sch.every_minutes} if sch.every_minutes else {"daily_at": sch.daily_at}
    if kind == "folder":
        if not folder:
            raise ValidationError("Escolha a pasta a ser vigiada.", code="no_folder")
        exts = trigger.get("extensions") or []
        if not exts or not all(isinstance(e, str) and e.startswith(".") and len(e) <= 8 for e in exts):
            raise ValidationError("Escolha os tipos de arquivo que disparam o fluxo.", code="invalid_trigger")
        stable = trigger.get("stable_seconds", 10)
        if not isinstance(stable, int) or not 5 <= stable <= 600:
            raise ValidationError("A espera por arquivos completos deve ficar entre 5 e 600 segundos.", code="invalid_trigger")
        tjson = {"extensions": sorted({e.lower() for e in exts}), "stable_seconds": stable, "recursive": bool(trigger.get("recursive", False))}
    if kind == "after":
        after = trigger.get("after_flow_id")
        if not isinstance(after, int):
            raise ValidationError("Escolha o fluxo que vem antes.", code="invalid_trigger")
        _raw(db, after)
    if any(isinstance(v, str) and v in ("$file", "$files") for s in steps for v in _flat(s.get("params", {}))) and kind in ("manual", "schedule") and not folder:
        raise ValidationError("Este fluxo usa arquivos de entrada: escolha a pasta de onde eles vêm.", code="no_folder")
    logic.check_folders(Path(folder) if folder else None, Path(out_dir) if out_dir else None)
    now = utcnow()
    with db.transaction() as conn:
        if current is None:
            cur = conn.execute(
                "INSERT INTO automation_flows(name, description, template_id, trigger_kind, trigger_json, steps_json, folder_path,"
                " out_dir_path, after_flow_id, enabled, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                (name, description.strip()[:500], template_id, kind, json.dumps(tjson), json.dumps(steps, ensure_ascii=False), folder, out_dir, after, int(enabled), now, now),
            )
            fid = int(cur.lastrowid or 0)
        else:
            fid = int(current["id"])
            conn.execute(
                "UPDATE automation_flows SET name=?, description=?, trigger_kind=?, trigger_json=?, steps_json=?, folder_path=?, out_dir_path=?,"
                " after_flow_id=?, enabled=?, updated_at=? WHERE id=?",
                (name, description.strip()[:500], kind, json.dumps(tjson), json.dumps(steps, ensure_ascii=False), folder, out_dir, after, int(enabled), now, fid),
            )
        if kind == "after":
            edges = {int(r["id"]): r["after_flow_id"] for r in conn.execute("SELECT id, after_flow_id FROM automation_flows").fetchall()}
            if after == fid or logic.chain_has_cycle(edges, fid):
                raise ValidationError("Esse encadeamento criaria um laço: um fluxo acabaria disparando a si mesmo.", code="automation_loop")
    if kind == "folder" and folder and not include_existing and (current is None or current["folder_path"] != folder):
        # "Arquivo novo" = chegou depois de o fluxo ser criado: os atuais ficam como já vistos.
        _baseline(db, fid, Path(folder), tjson)
    return get_flow(db, fid)


def _flat(v: Any) -> list[Any]:
    if isinstance(v, dict):
        return [x for i in v.values() for x in _flat(i)]
    if isinstance(v, list):
        return [x for i in v for x in _flat(i)]
    return [v]


def _baseline(db: Database, fid: int, folder: Path, tjson: dict[str, Any]) -> None:
    files = logic.scan_folder(folder, set(tjson["extensions"]), recursive=tjson["recursive"])
    now = utcnow()
    with db.transaction() as conn:
        for _, seen in files:
            conn.execute(
                "INSERT OR REPLACE INTO automation_files(flow_id, rel_path, size, mtime_ns, first_seen, processed_at) VALUES (?,?,?,?,?,?)",
                (fid, seen.rel, seen.size, seen.mtime_ns, now, now),
            )


def delete_flow(db: Database, flow_id: int) -> None:
    _raw(db, flow_id)
    if any(k == (str(db.path), flow_id) for k in _running):
        raise ConflictError("O fluxo está em execução. Aguarde ou cancele antes de excluir.", code="flow_running")
    with db.transaction() as conn:
        conn.execute("DELETE FROM automation_flows WHERE id=?", (flow_id,))


def set_enabled(db: Database, flow_id: int, enabled: bool) -> dict[str, Any]:
    _raw(db, flow_id)
    with db.transaction() as conn:
        conn.execute("UPDATE automation_flows SET enabled=?, updated_at=? WHERE id=?", (int(enabled), utcnow(), flow_id))
    return get_flow(db, flow_id)


def history(db: Database, flow_id: int | None, limit: int = 50) -> list[dict[str, Any]]:
    rows = db.query(
        "SELECT r.*, f.name AS flow_name FROM automation_runs r JOIN automation_flows f ON f.id = r.flow_id"
        " WHERE (? IS NULL OR r.flow_id = ?) ORDER BY r.id DESC LIMIT ?",
        (flow_id, flow_id, limit),
    )
    return [
        {
            "id": r["id"],
            "flow_id": r["flow_id"],
            "flow_name": r["flow_name"],
            "trigger": r["trigger"],
            "status": r["status"],
            "steps_total": r["steps_total"],
            "steps_done": r["steps_done"],
            "files_count": r["files_count"],
            "detail": json.loads(r["detail_json"]),
            "error": r["error"],
            "started_at": r["started_at"],
            "finished_at": r["finished_at"],
        }
        for r in rows
    ]


def recover_interrupted(db: Database) -> None:
    with db.transaction() as conn:
        conn.execute("UPDATE automation_runs SET status='interrupted', finished_at=? WHERE status='running'", (utcnow(),))


# ------------------------------------------------------------------ execução
def _summary(result: Any) -> Any:
    """Resumo pequeno do resultado de um passo para o histórico (sem conteúdo nem caminhos)."""
    if isinstance(result, dict):
        out: dict[str, Any] = {}
        for k, v in list(result.items())[:20]:
            if "path" in k:
                continue
            if isinstance(v, (int, float, bool)) or v is None:
                out[k] = v
            elif isinstance(v, str):
                out[k] = v[:120]
            elif isinstance(v, list):
                out[k] = f"{len(v)} itens"
        return out
    if isinstance(result, list):
        return {"execuções": len(result)}
    return {}


def run_flow(view: WorkspaceView, flow_id: int, trigger: str, progress: Progress, *, files: list[Path] | None = None, depth: int = 0) -> dict[str, Any]:
    from findesk.protocol.methods import METHODS  # import tardio: methods.py importa este módulo

    db = view.db()
    r = _raw(db, flow_id)
    flow = _row(r)
    key = (str(db.path), flow_id)
    with _running_lock:
        if key in _running:
            raise ConflictError("Este fluxo já está em execução.", code="flow_running")
        _running.add(key)
    try:
        recent = db.query_one("SELECT COUNT(*) AS n FROM automation_runs WHERE flow_id=? AND started_at >= datetime('now','-1 hour')", (flow_id,))
        if recent and recent["n"] >= logic.MAX_RUNS_PER_HOUR and trigger != "manual":
            raise ConflictError("Limite de execuções por hora atingido para este fluxo.", code="automation_rate_limited")
        steps: list[dict[str, Any]] = flow["steps"]
        logic.validate_steps(steps, AUTOMATABLE)  # o catálogo pode ter mudado desde o cadastro
        input_files = files if files is not None else []
        started = utcnow()
        with db.transaction() as conn:
            run_id = int(
                conn.execute(
                    "INSERT INTO automation_runs(flow_id, trigger, status, steps_total, files_count, started_at) VALUES (?,?,?,?,?,?)",
                    (flow_id, trigger, "running", len(steps), len(input_files), started),
                ).lastrowid
                or 0
            )
        op = log_operation_start(db, "automation", f"Automação: {flow['name']}", {"run_id": run_id, "trigger": trigger})
        ctx = logic.RunContext(
            files=input_files,
            out_dir=Path(r["out_dir_path"]) if r["out_dir_path"] else None,
            now=_now(),
            results=[],
            new_output=unique_output_path,
        )
        details: list[dict[str, Any]] = []
        status, error = "completed", None
        try:
            for i, step in enumerate(steps, start=1):
                progress.token.check()
                spec = METHODS[step["method"]]
                label = step.get("label") or AUTOMATABLE[step["method"]]
                progress.update(f"Passo {i} de {len(steps)}: {label}", i - 1, len(steps), force=True)
                t0 = time.perf_counter()
                targets: list[Path | None] = list(ctx.files) if step.get("for_each_file") else [None]
                if step.get("for_each_file") and not targets:
                    raise ValidationError("Nenhum arquivo de entrada para este passo.", code="no_input_files")
                outs: list[Any] = []
                for target in targets:
                    ctx.current = target
                    params = spec.params.model_validate(logic.resolve(step.get("params", {}), ctx))
                    outs.append(spec.handler(view, params, Progress(token=progress.token)))
                ctx.current = None
                result = outs if step.get("for_each_file") else outs[0]
                ctx.results.append(result)
                details.append({"step": i, "method": step["method"], "label": label, "seconds": round(time.perf_counter() - t0, 2), "result": _summary(result)})
                with db.transaction() as conn:
                    conn.execute("UPDATE automation_runs SET steps_done=?, detail_json=? WHERE id=?", (i, json.dumps({"steps": details}, ensure_ascii=False), run_id))
        except CancelledError:
            status, error = "cancelled", "Execução cancelada."
        except FinDeskError as exc:
            status, error = "failed", exc.message
        except Exception:  # erro inesperado: o detalhe técnico fica fora da interface
            status, error = "failed", "Erro inesperado ao executar o passo. Os arquivos originais não foram alterados."
        finished = utcnow()
        with db.transaction() as conn:
            conn.execute(
                "UPDATE automation_runs SET status=?, error=?, detail_json=?, finished_at=? WHERE id=?",
                (status, error, json.dumps({"steps": details}, ensure_ascii=False), finished, run_id),
            )
            conn.execute("UPDATE automation_flows SET last_run_at=? WHERE id=?", (finished, flow_id))
        log_operation_end(db, op, status, ref_id=run_id)
    finally:
        with _running_lock:
            _running.discard(key)
    chained: list[dict[str, Any]] = []
    out: dict[str, Any] = {"run_id": run_id, "flow_id": flow_id, "status": status, "error": error, "steps": details, "chained": chained}
    if status == "completed" and depth < logic.MAX_CHAIN_DEPTH:
        for nxt in db.query("SELECT id FROM automation_flows WHERE after_flow_id=? AND enabled=1 AND trigger_kind='after'", (flow_id,)):
            try:
                chained.append(run_flow(view, int(nxt["id"]), "after", progress, files=files, depth=depth + 1))
            except FinDeskError as exc:
                chained.append({"flow_id": int(nxt["id"]), "status": "skipped", "error": exc.message})
    if status == "cancelled":
        raise CancelledError()
    return out


def run_manual(view: WorkspaceView, flow_id: int, progress: Progress) -> dict[str, Any]:
    r = _raw(view.db(), flow_id)
    files: list[Path] | None = None
    if r["folder_path"]:
        folder = Path(r["folder_path"])
        if not folder.is_dir():
            raise ValidationError("A pasta de entrada não está disponível (disco desconectado?).", code="folder_unavailable")
        tj = json.loads(r["trigger_json"])
        exts = set(tj.get("extensions") or AUTOMATION_DEFAULT_EXTS)
        files = [p for p, _ in logic.scan_folder(folder, exts, recursive=bool(tj.get("recursive")), skip=_out(r))][: logic.MAX_FILES_PER_RUN]
    return run_flow(view, flow_id, "manual", progress, files=files)


AUTOMATION_DEFAULT_EXTS = {".csv", ".tsv", ".txt", ".xlsx", ".pdf", ".png", ".jpg", ".jpeg"}


def _out(r: Any) -> Path | None:
    return Path(r["out_dir_path"]) if r["out_dir_path"] else None


def tick(view: WorkspaceView, progress: Progress, now: datetime | None = None) -> dict[str, Any]:
    """Verifica agendas e pastas vigiadas do ambiente ativo e executa o que estiver pronto."""
    db = view.db()
    now = now or _now()
    ran: list[dict[str, Any]] = []
    waiting: list[dict[str, Any]] = []
    for r in db.query("SELECT * FROM automation_flows WHERE enabled=1 AND trigger_kind IN ('schedule','folder') ORDER BY id"):
        progress.token.check()
        fid = int(r["id"])
        if (str(db.path), fid) in _running:
            continue
        try:
            if r["trigger_kind"] == "schedule":
                tj = json.loads(r["trigger_json"])
                sch = logic.parse_schedule(tj)
                created = _parse_ts(r["created_at"])
                assert created is not None
                if logic.schedule_due(sch, now, _parse_ts(r["last_run_at"]), created):
                    ran.append(run_manual(view, fid, progress) if r["folder_path"] else run_flow(view, fid, "schedule", progress))
                continue
            ready = _ready_files(db, r, now)
            if ready is None:
                waiting.append({"flow_id": fid, "reason": "folder_unavailable"})
                continue
            if ready:
                result = run_flow(view, fid, "folder", progress, files=[p for p, _ in ready])
                if result["status"] == "completed":
                    _mark_processed(db, fid, [s for _, s in ready])
                ran.append(result)
        except CancelledError:
            raise
        except FinDeskError as exc:
            ran.append({"flow_id": fid, "status": "skipped", "error": exc.message})
    return {"ran": ran, "waiting": waiting, "checked_at": now.isoformat(timespec="seconds")}


def _ready_files(db: Database, r: Any, now: datetime) -> list[tuple[Path, logic.Seen]] | None:
    folder = Path(r["folder_path"])
    if not folder.is_dir():
        return None
    tj = json.loads(r["trigger_json"])
    fid = int(r["id"])
    known = {
        row["rel_path"]: (logic.Seen(row["rel_path"], row["size"], row["mtime_ns"]), row["processed_at"])
        for row in db.query("SELECT rel_path, size, mtime_ns, processed_at FROM automation_files WHERE flow_id=?", (fid,))
    }
    ready: list[tuple[Path, logic.Seen]] = []
    stamp = utcnow()
    now_ns = int(now.timestamp() * 1_000_000_000)
    with db.transaction() as conn:
        for path, seen in logic.scan_folder(folder, set(tj["extensions"]), recursive=bool(tj.get("recursive")), skip=_out(r)):
            prev = known.get(seen.rel)
            if prev and prev[1] and prev[0].size == seen.size and prev[0].mtime_ns == seen.mtime_ns:
                continue  # já processado e inalterado
            if logic.is_stable(prev[0] if prev and not prev[1] else None, seen, now_ns, int(tj["stable_seconds"])):
                ready.append((path, seen))
            else:
                # Primeira vez visto (ou mudou): registra e espera a próxima verificação.
                conn.execute(
                    "INSERT OR REPLACE INTO automation_files(flow_id, rel_path, size, mtime_ns, first_seen, processed_at) VALUES (?,?,?,?,?,NULL)",
                    (fid, seen.rel, seen.size, seen.mtime_ns, stamp),
                )
    return ready[: logic.MAX_FILES_PER_RUN]


def _mark_processed(db: Database, fid: int, seen: list[logic.Seen]) -> None:
    stamp = utcnow()
    with db.transaction() as conn:
        for s in seen:
            conn.execute(
                "INSERT OR REPLACE INTO automation_files(flow_id, rel_path, size, mtime_ns, first_seen, processed_at) VALUES (?,?,?,?,?,?)",
                (fid, s.rel, s.size, s.mtime_ns, stamp, stamp),
            )
