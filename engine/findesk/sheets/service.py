"""Orquestração das ferramentas: validação de parâmetros, prévia, execução e validação.

Fluxo (docs/modules/SHEETS.md): selecionar → configurar → **prévia** (contagens completas,
amostra das primeiras linhas) → executar (novo conjunto, transação única) → validar (relê as
contagens gravadas) → exportar.
"""

from __future__ import annotations

import sqlite3
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel
from pydantic import ValidationError as PydanticValidationError

from findesk.core.cancel import Progress
from findesk.core.errors import CancelledError, ConflictError, NotFoundError, ValidationError
from findesk.ingestion.profile import PROFILE_SAMPLE, is_empty, profile_values
from findesk.services.workspace import log_operation_end, log_operation_start
from findesk.sheets import models as m
from findesk.sheets.context import REJECT_REASON_COLUMN, Ctx, Source
from findesk.sheets.ops_analysis import op_conditional, op_group
from findesk.sheets.ops_columns import op_dates, op_drop, op_money, op_rename, op_reorder, op_text, op_trim
from findesk.sheets.ops_compare import op_compare, op_lookup
from findesk.sheets.ops_rows import op_dedupe, op_filter, op_find_duplicates, op_find_empty, op_merge, op_sort, op_split
from findesk.storage.db import Database

PREVIEW_SAMPLE_OUTPUTS = 5


@dataclass(frozen=True)
class OpSpec:
    label: str
    category: str
    model: type[BaseModel]
    fn: Callable[[Ctx, Any], None]
    sources: Callable[[Any], list[int]]


def _one(p: Any) -> list[int]:
    return [int(p.dataset_id)]


def _two(p: Any) -> list[int]:
    if p.left_id == p.right_id:
        raise ValidationError("Escolha dois conjuntos diferentes.", code="same_dataset")
    return [int(p.left_id), int(p.right_id)]


OPS: dict[str, OpSpec] = {
    "merge": OpSpec("Unificar planilhas", "combine", m.MergeParams, op_merge, lambda p: list(p.dataset_ids)),
    "split": OpSpec("Separar por coluna", "combine", m.SplitParams, op_split, _one),
    "dedupe": OpSpec("Remover duplicados", "clean", m.DedupeParams, op_dedupe, _one),
    "find_duplicates": OpSpec("Identificar duplicidades", "analyze", m.FindDuplicatesParams, op_find_duplicates, _one),
    "find_empty": OpSpec("Identificar campos vazios", "analyze", m.FindEmptyParams, op_find_empty, _one),
    "std_dates": OpSpec("Padronizar datas", "clean", m.DatesParams, op_dates, _one),
    "std_money": OpSpec("Padronizar valores monetários", "clean", m.MoneyParams, op_money, _one),
    "trim": OpSpec("Limpar espaços", "clean", m.TrimParams, op_trim, _one),
    "std_text": OpSpec("Padronizar textos", "clean", m.TextParams, op_text, _one),
    "rename": OpSpec("Renomear colunas", "clean", m.RenameParams, op_rename, _one),
    "drop": OpSpec("Excluir colunas da cópia", "clean", m.DropParams, op_drop, _one),
    "reorder": OpSpec("Reordenar colunas", "clean", m.ReorderParams, op_reorder, _one),
    "filter": OpSpec("Filtrar linhas", "analyze", m.FilterParams, op_filter, _one),
    "sort": OpSpec("Ordenar", "analyze", m.SortParams, op_sort, _one),
    "group": OpSpec("Agrupar e totalizar", "analyze", m.GroupParams, op_group, _one),
    "conditional": OpSpec("SOMASE / CONT.SE", "analyze", m.ConditionalParams, op_conditional, _one),
    "compare": OpSpec("Comparar duas planilhas", "compare", m.CompareParams, op_compare, _two),
    "lookup": OpSpec("Cruzar por identificador (PROCV/PROCX)", "compare", m.LookupParams, op_lookup, _two),
}


def parse_params(operation: str, raw: dict[str, Any]) -> tuple[OpSpec, BaseModel]:
    spec = OPS.get(operation)
    if spec is None:
        raise ValidationError("Operação desconhecida.", code="unknown_operation")
    try:
        params = spec.model.model_validate(raw)
    except PydanticValidationError as exc:
        errors = exc.errors()
        where = ".".join(str(x) for x in errors[0]["loc"]) if errors else ""
        raise ValidationError(
            f"Parâmetros inválidos para “{spec.label}”" + (f" (campo {where})." if where else "."),
            code="invalid_params",
            details={"fields": [".".join(str(x) for x in e.get("loc", ())) for e in exc.errors()[:10]]},
        ) from None
    return spec, params


def _make_ctx(db: Database, prog: Progress, mode: str, operation: str, params: BaseModel, spec: OpSpec, output_name: str | None) -> Ctx:
    ids = spec.sources(params)
    sources = [Source.load(db, i) for i in ids]
    return Ctx(
        db=db,
        prog=prog,
        mode=mode,  # type: ignore[arg-type]
        operation=operation,
        params=params.model_dump(mode="json"),
        sources=sources,
        output_name=(output_name or "").strip()[:120] or None,
    )


def _result(ctx: Ctx, spec: OpSpec, started: float) -> dict[str, Any]:
    preview = ctx.mode == "preview"
    outputs = [o for o in ctx.outputs if o.key != "rejected"]
    rejected = next((o for o in ctx.outputs if o.key == "rejected"), None)
    return {
        "mode": ctx.mode,
        "operation": ctx.operation,
        "label": spec.label,
        "sources": [{"id": s.id, "name": s.name, "rows": s.row_count} for s in ctx.sources],
        "stats": ctx.stats.as_dict(),
        "warnings": ctx.warnings,
        "outputs": [o.describe(with_sample=preview and n < PREVIEW_SAMPLE_OUTPUTS) for n, o in enumerate(outputs)],
        "outputs_total": len(outputs),
        "rejected": {
            "columns": [*ctx.reject_columns, REJECT_REASON_COLUMN],
            "rows": ctx.rejected_sample,
            "dataset_id": rejected.dataset_id if rejected else None,
        },
        "changes": ctx.changes,
        "summary": ctx.summary,
        "elapsed_ms": round((time.perf_counter() - started) * 1000),
    }


def preview(db: Database, operation: str, raw: dict[str, Any], prog: Progress, *, sample_rows: int = 50) -> dict[str, Any]:
    """Processa todas as linhas (contagens completas) sem gravar nada; guarda só a amostra."""
    started = time.perf_counter()
    spec, params = parse_params(operation, raw)
    ctx = _make_ctx(db, prog, "preview", operation, params, spec, None)
    ctx.sample_rows = max(1, min(sample_rows, 500))
    spec.fn(ctx, params)
    prog.update("Prévia pronta", 1, 1, force=True)
    return _result(ctx, spec, started)


def run(db: Database, operation: str, raw: dict[str, Any], prog: Progress, *, output_name: str | None = None) -> dict[str, Any]:
    """Executa e grava os conjuntos derivados numa única transação; depois valida as contagens."""
    started = time.perf_counter()
    spec, params = parse_params(operation, raw)
    ctx = _make_ctx(db, prog, "run", operation, params, spec, output_name)
    op = log_operation_start(db, "sheets", spec.label, {"operation": operation, "sources": [s.id for s in ctx.sources]})
    try:
        with db.transaction() as conn:
            ctx.conn = conn
            spec.fn(ctx, params)
            ctx.close()
    except BaseException as exc:
        status = "cancelled" if isinstance(exc, CancelledError) else "failed"
        log_operation_end(db, op, status, detail={"operation": operation, "error": getattr(exc, "code", "internal_error")})
        raise
    # Validação: o que foi gravado confere com o que foi produzido.
    validated = True
    for o in ctx.outputs:
        row = db.query_one("SELECT COUNT(*) AS n FROM dataset_rows WHERE dataset_id = ?", (o.dataset_id,))
        meta = db.query_one("SELECT row_count FROM datasets WHERE id = ?", (o.dataset_id,))
        if row is None or meta is None or int(row["n"]) != o.rows or int(meta["row_count"]) != o.rows:
            validated = False
    result = _result(ctx, spec, started)
    result["validated"] = validated
    main = next((o for o in ctx.outputs if o.key != "rejected"), None)
    log_operation_end(
        db,
        op,
        "completed" if validated else "failed",
        ref_id=main.dataset_id if main else None,
        detail={"operation": operation, "outputs": len(result["outputs"]), "stats": ctx.stats.as_dict()},
    )
    if not validated:
        raise ValidationError("A verificação do resultado gravado falhou.", code="run_validation_failed")
    return result


# --------------------------------------------------------------------- perfil e exclusão


def profile_dataset(db: Database, dataset_id: int, prog: Progress) -> dict[str, Any]:
    """Tipos detectados (amostra) e campos vazios (contagem completa) de cada coluna."""
    src = Source.load(db, dataset_id)
    sample: list[list[Any]] = []
    empties = [0] * len(src.columns)
    done = 0
    for batch in src.batches():
        for _, row in batch:
            if len(sample) < PROFILE_SAMPLE:
                sample.append(row)
            for i, v in enumerate(row):
                if is_empty(v):
                    empties[i] += 1
        done += len(batch)
        prog.update("Analisando colunas", done, src.row_count)
    cols = []
    for i, name in enumerate(src.columns):
        prof = profile_values([r[i] for r in sample])
        known = src.column_types.get(name)
        if known == "money":
            prof.update(type="money_br", type_label="Dinheiro (padronizado)", invalid=0, examples_invalid=[])
        elif known == "date":
            prof.update(type="date", type_label="Data (padronizada)", invalid=0, examples_invalid=[])
        prof["name"] = name
        prof["empty"] = empties[i]
        cols.append(prof)
    return {"dataset_id": src.id, "row_count": src.row_count, "columns": cols, "column_types": src.column_types}


def delete_derived(db: Database, dataset_id: int) -> dict[str, Any]:
    """Exclui um conjunto **derivado** (resultado de ferramenta). Importações não são excluídas por aqui."""
    row = db.query_one("SELECT origin FROM datasets WHERE id = ?", (dataset_id,))
    if row is None:
        raise NotFoundError("Conjunto de dados não encontrado.", code="dataset_not_found")
    if row["origin"] != "derived":
        raise ValidationError("Somente conjuntos gerados pelas ferramentas podem ser excluídos aqui.", code="not_derived")
    try:
        with db.transaction() as conn:
            conn.execute("DELETE FROM datasets WHERE id = ?", (dataset_id,))
    except sqlite3.IntegrityError as exc:
        raise ConflictError("Este conjunto é usado por uma conciliação e não pode ser excluído.", code="dataset_in_use") from exc
    return {"deleted": dataset_id}


def catalog() -> list[dict[str, str]]:
    return [{"id": k, "label": v.label, "category": v.category} for k, v in OPS.items()]
