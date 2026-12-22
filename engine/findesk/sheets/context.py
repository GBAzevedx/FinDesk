"""Infraestrutura comum das ferramentas: leitura em lotes, saídas, estatísticas e prévia.

* **Leitura em lotes** (``Source.batches``): as linhas do conjunto são lidas do SQLite em blocos de
  ``BATCH`` linhas, nunca todas de uma vez (exceto quando a operação precisa, como ordenar — que
  guarda só chaves e índices).
* **Saídas** (``Ctx.output``): na prévia, apenas uma amostra das primeiras linhas é guardada e as
  contagens são completas; na execução, as linhas vão para um conjunto **novo** em
  ``dataset_rows``, numa única transação (cancelar ou falhar desfaz tudo).
* **Rejeitados**: linhas que a operação não pôde tratar sem adivinhar vão para um conjunto
  "rejeitados" (com a coluna "Motivo") em vez de serem convertidas.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Any, Literal

from findesk.core.cancel import Progress
from findesk.core.errors import NotFoundError
from findesk.ingestion.reader import Cell
from findesk.services.datasets import cell_to_display
from findesk.storage.db import Database, decode_row, encode_row, utcnow

BATCH = 5000
INSERT_BATCH = 2000
SAMPLE_ROWS = 50
CHANGE_SAMPLE = 30
REJECT_SAMPLE = 50
MAX_OUTPUTS = 200
REJECT_REASON_COLUMN = "Motivo da rejeição"

Mode = Literal["preview", "run"]


@dataclass
class Source:
    """Conjunto de origem (somente leitura)."""

    db: Database
    id: int
    name: str
    source_name: str
    source_kind: str
    sheet: str | None
    columns: list[str]
    column_types: dict[str, str]
    row_count: int
    sha256: str

    @classmethod
    def load(cls, db: Database, dataset_id: int) -> Source:
        row = db.query_one("SELECT * FROM datasets WHERE id = ?", (dataset_id,))
        if row is None:
            raise NotFoundError(f"Conjunto de dados nº {dataset_id} não encontrado.", code="dataset_not_found")
        keys = row.keys()
        types = json.loads(row["column_types_json"]) if "column_types_json" in keys and row["column_types_json"] else {}
        return cls(
            db=db,
            id=int(row["id"]),
            name=row["name"],
            source_name=row["source_name"],
            source_kind=row["source_kind"],
            sheet=row["sheet"],
            columns=json.loads(row["columns_json"]),
            column_types=types,
            row_count=int(row["row_count"]),
            sha256=row["sha256"],
        )

    def index_of(self, column: str) -> int:
        try:
            return self.columns.index(column)
        except ValueError:
            from findesk.core.errors import ValidationError

            raise ValidationError(f"A coluna “{column}” não existe em “{self.name}”.", code="column_not_found", details={"column": column}) from None

    def batches(self, size: int = BATCH) -> Iterator[list[tuple[int, list[Cell]]]]:
        """Linhas em lotes ``[(row_index, células)]`` em ordem; linhas curtas são completadas com ``None``."""
        width = len(self.columns)
        last = -1
        while True:
            rows = self.db.query(
                "SELECT row_index, data_json FROM dataset_rows WHERE dataset_id = ? AND row_index > ? ORDER BY row_index LIMIT ?",
                (self.id, last, size),
            )
            if not rows:
                return
            out: list[tuple[int, list[Cell]]] = []
            for r in rows:
                cells = decode_row(r["data_json"])
                if len(cells) < width:
                    cells = cells + [None] * (width - len(cells))
                elif len(cells) > width:
                    cells = cells[:width]
                out.append((int(r["row_index"]), cells))
            last = out[-1][0]
            yield out

    def fetch(self, indexes: list[int]) -> dict[int, list[Cell]]:
        """Linhas por índice (em blocos de 500, consulta parametrizada)."""
        width = len(self.columns)
        out: dict[int, list[Cell]] = {}
        for start in range(0, len(indexes), 500):
            chunk = indexes[start : start + 500]
            marks = ",".join("?" * len(chunk))
            for r in self.db.query(
                f"SELECT row_index, data_json FROM dataset_rows WHERE dataset_id = ? AND row_index IN ({marks})",  # noqa: S608 - só marcadores
                (self.id, *chunk),
            ):
                cells = decode_row(r["data_json"])
                out[int(r["row_index"])] = (cells + [None] * (width - len(cells)))[:width]
        return out


@dataclass
class Stats:
    input_rows: int = 0
    output_rows: int = 0
    modified_rows: int = 0
    modified_cells: int = 0
    duplicate_rows: int = 0
    rejected_rows: int = 0

    def as_dict(self) -> dict[str, int]:
        return dict(self.__dict__)


class Output:
    """Destino de linhas: amostra (prévia) ou conjunto novo no banco (execução)."""

    def __init__(self, ctx: Ctx, key: str, name: str, columns: list[str], types: dict[str, str], *, counts_as_result: bool):
        self.ctx = ctx
        self.key = key
        self.name = name[:120]
        self.columns = columns
        self.types = {k: v for k, v in types.items() if k in columns}
        self.counts_as_result = counts_as_result
        self.rows = 0
        self.sample: list[list[str]] = []
        self.dataset_id: int | None = None
        self._buffer: list[tuple[int, int, str]] = []
        self._hash = hashlib.sha256()
        if ctx.mode == "run":
            assert ctx.conn is not None
            parent = ctx.sources[0] if ctx.sources else None
            cur = ctx.conn.execute(
                """INSERT INTO datasets(name, source_name, source_kind, sha256, row_count, columns_json, encoding, delimiter, sheet,
                       header_row, warnings_json, imported_at, origin, parent_ids_json, operation, params_json, column_types_json)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    self.name,
                    ctx.source_label[:255],
                    parent.source_kind if parent else "csv",
                    "",
                    0,
                    json.dumps(columns, ensure_ascii=False),
                    None,
                    None,
                    None,
                    1,
                    "[]",
                    utcnow(),
                    "derived",
                    json.dumps([s.id for s in ctx.sources]),
                    ctx.operation,
                    json.dumps(ctx.params, ensure_ascii=False, default=str),
                    json.dumps(self.types, ensure_ascii=False),
                ),
            )
            self.dataset_id = int(cur.lastrowid or 0)

    def write(self, row: list[Cell]) -> None:
        if self.ctx.mode == "preview":
            if len(self.sample) < self.ctx.sample_rows:
                self.sample.append([cell_to_display(c, self.types.get(col)) for c, col in zip(row, self.columns, strict=False)])
        else:
            encoded = encode_row(row)
            self._hash.update(encoded.encode())
            self._hash.update(b"\n")
            assert self.dataset_id is not None
            self._buffer.append((self.dataset_id, self.rows, encoded))
            if len(self._buffer) >= INSERT_BATCH:
                self._flush()
        self.rows += 1
        if self.counts_as_result:
            self.ctx.stats.output_rows += 1

    def _flush(self) -> None:
        if self._buffer:
            assert self.ctx.conn is not None
            self.ctx.conn.executemany("INSERT INTO dataset_rows(dataset_id, row_index, data_json) VALUES (?,?,?)", self._buffer)
            self._buffer.clear()

    def close(self, warnings: list[dict[str, Any]]) -> None:
        if self.ctx.mode != "run":
            return
        self._flush()
        assert self.ctx.conn is not None
        self.ctx.conn.execute(
            "UPDATE datasets SET row_count = ?, sha256 = ?, warnings_json = ? WHERE id = ?",
            (self.rows, self._hash.hexdigest(), json.dumps(warnings, ensure_ascii=False), self.dataset_id),
        )

    def describe(self, *, with_sample: bool) -> dict[str, Any]:
        d: dict[str, Any] = {
            "key": self.key,
            "name": self.name,
            "columns": self.columns,
            "column_types": self.types,
            "row_count": self.rows,
            "dataset_id": self.dataset_id,
        }
        if with_sample:
            d["sample"] = self.sample
        return d


@dataclass
class Ctx:
    db: Database
    prog: Progress
    mode: Mode
    operation: str
    params: dict[str, Any]
    sources: list[Source]
    conn: sqlite3.Connection | None = None
    output_name: str | None = None
    sample_rows: int = SAMPLE_ROWS
    stats: Stats = field(default_factory=Stats)
    warnings: list[dict[str, Any]] = field(default_factory=list)
    changes: list[dict[str, Any]] = field(default_factory=list)
    summary: dict[str, Any] = field(default_factory=dict)
    outputs: list[Output] = field(default_factory=list)
    reject_columns: list[str] = field(default_factory=list)
    rejected_sample: list[list[str]] = field(default_factory=list)
    _rejected: Output | None = None
    _done: int = 0
    _total: int = 0
    _stage: str = "Processando"

    # -- identificação
    @property
    def source_label(self) -> str:
        names = ", ".join(s.name for s in self.sources[:3])
        more = f" (+{len(self.sources) - 3})" if len(self.sources) > 3 else ""
        return f"Derivado de {names}{more}"

    def default_name(self, label: str) -> str:
        if self.output_name:
            return self.output_name
        base = self.sources[0].name if self.sources else "Resultado"
        return f"{base} · {label}"

    # -- progresso
    def begin(self, stage: str, total: int) -> None:
        self._stage, self._done, self._total = stage, 0, total
        self.prog.update(stage, 0, total, force=True)

    def advance(self, n: int) -> None:
        self._done += n
        self.prog.update(self._stage, min(self._done, self._total), self._total)

    # -- saídas
    def output(self, key: str, name: str, columns: list[str], types: dict[str, str] | None = None, *, result: bool = True) -> Output:
        if len(self.outputs) >= MAX_OUTPUTS:
            from findesk.core.errors import LimitExceededError

            raise LimitExceededError(f"A operação geraria mais de {MAX_OUTPUTS} conjuntos.", code="too_many_outputs")
        out = Output(self, key, name, columns, types or {}, counts_as_result=result)
        self.outputs.append(out)
        return out

    def reject(self, row: list[Cell], reason: str) -> None:
        self.stats.rejected_rows += 1
        if len(self.rejected_sample) < REJECT_SAMPLE:
            self.rejected_sample.append([*(cell_to_display(c) for c in row), reason])
        if self.mode == "run":
            if self._rejected is None:
                self._rejected = self.output(
                    "rejected", f"{self.default_name('rejeitados')[:100]} (rejeitados)", [*self.reject_columns, REJECT_REASON_COLUMN], result=False
                )
            self._rejected.write([*row, reason])

    def change(self, row_index: int, column: str, before: Cell, after: Cell) -> None:
        self.stats.modified_cells += 1
        if len(self.changes) < CHANGE_SAMPLE:
            self.changes.append({"row": row_index + 1, "column": column, "before": cell_to_display(before), "after": cell_to_display(after)})

    def warn(self, code: str, message: str, **details: Any) -> None:
        if not any(w["code"] == code and w["message"] == message for w in self.warnings):
            self.warnings.append({"code": code, "message": message, "details": details})

    def close(self) -> None:
        for out in self.outputs:
            out.close(self.warnings)
