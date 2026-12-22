"""Banco SQLite local com migrações versionadas.

* Um arquivo por ambiente: ``personal.sqlite3`` e ``demo.sqlite3``. Os dados
  de demonstração nunca compartilham arquivo com os dados pessoais.
* Todas as consultas são parametrizadas.
* Migrações rodam em transação; antes de migrar um banco existente é feito
  backup (``backups/<nome>.<versão>.bak``).
* O banco **não é criptografado**. Ver docs/SECURITY.md.
"""

from __future__ import annotations

import json
import shutil
import sqlite3
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any, Literal

Workspace = Literal["personal", "demo"]
DB_FILES: dict[Workspace, str] = {"personal": "personal.sqlite3", "demo": "demo.sqlite3"}

MIGRATIONS: list[tuple[int, str]] = [
    (
        1,
        """
        CREATE TABLE datasets (
            id            INTEGER PRIMARY KEY,
            name          TEXT NOT NULL,
            source_name   TEXT NOT NULL,
            source_kind   TEXT NOT NULL CHECK (source_kind IN ('csv','xlsx','demo')),
            sha256        TEXT NOT NULL,
            row_count     INTEGER NOT NULL,
            columns_json  TEXT NOT NULL,
            encoding      TEXT,
            delimiter     TEXT,
            sheet         TEXT,
            header_row    INTEGER NOT NULL,
            warnings_json TEXT NOT NULL DEFAULT '[]',
            imported_at   TEXT NOT NULL
        );
        CREATE TABLE dataset_rows (
            dataset_id INTEGER NOT NULL REFERENCES datasets(id) ON DELETE CASCADE,
            row_index  INTEGER NOT NULL,
            data_json  TEXT NOT NULL,
            PRIMARY KEY (dataset_id, row_index)
        ) WITHOUT ROWID;

        CREATE TABLE recon_runs (
            id               INTEGER PRIMARY KEY,
            name             TEXT NOT NULL,
            left_dataset_id  INTEGER NOT NULL REFERENCES datasets(id),
            right_dataset_id INTEGER NOT NULL REFERENCES datasets(id),
            config_json      TEXT NOT NULL,
            fingerprint      TEXT NOT NULL UNIQUE,
            status           TEXT NOT NULL CHECK (status IN ('running','completed','interrupted','failed')),
            summary_json     TEXT NOT NULL DEFAULT '{}',
            engine_version   TEXT NOT NULL,
            created_at       TEXT NOT NULL,
            finished_at      TEXT
        );
        CREATE TABLE recon_groups (
            run_id           INTEGER NOT NULL REFERENCES recon_runs(id) ON DELETE CASCADE,
            group_no         INTEGER NOT NULL,
            computed_status  TEXT NOT NULL,
            status           TEXT NOT NULL,
            reason           TEXT NOT NULL,
            confidence       TEXT,
            match_key        TEXT,
            left_rows_json   TEXT NOT NULL,
            right_rows_json  TEXT NOT NULL,
            left_date        TEXT,
            right_date       TEXT,
            counterparty     TEXT,
            description      TEXT,
            expected_cents   INTEGER NOT NULL,
            actual_cents     INTEGER NOT NULL,
            difference_cents INTEGER NOT NULL,
            PRIMARY KEY (run_id, group_no)
        ) WITHOUT ROWID;
        CREATE INDEX ix_groups_status ON recon_groups(run_id, status);
        CREATE INDEX ix_groups_key ON recon_groups(run_id, match_key);

        -- Trilha de auditoria: somente inserção. Nunca UPDATE/DELETE.
        CREATE TABLE recon_decisions (
            id              INTEGER PRIMARY KEY,
            run_id          INTEGER NOT NULL REFERENCES recon_runs(id) ON DELETE CASCADE,
            group_no        INTEGER NOT NULL,
            previous_status TEXT NOT NULL,
            new_status      TEXT NOT NULL,
            justification   TEXT NOT NULL,
            decided_at      TEXT NOT NULL
        );
        CREATE TRIGGER recon_decisions_no_update BEFORE UPDATE ON recon_decisions
        BEGIN SELECT RAISE(ABORT, 'audit trail is append-only'); END;

        CREATE TABLE operations (
            id          INTEGER PRIMARY KEY,
            kind        TEXT NOT NULL,
            title       TEXT NOT NULL,
            status      TEXT NOT NULL CHECK (status IN ('running','completed','failed','cancelled','interrupted')),
            ref_id      INTEGER,
            detail_json TEXT NOT NULL DEFAULT '{}',
            started_at  TEXT NOT NULL,
            finished_at TEXT
        );
        CREATE INDEX ix_operations_started ON operations(started_at);

        CREATE TABLE exports (
            id          INTEGER PRIMARY KEY,
            run_id      INTEGER REFERENCES recon_runs(id) ON DELETE SET NULL,
            kind        TEXT NOT NULL CHECK (kind IN ('xlsx','pdf','csv')),
            file_name   TEXT NOT NULL,
            sha256      TEXT NOT NULL,
            byte_size   INTEGER NOT NULL,
            created_at  TEXT NOT NULL
        );

        CREATE TABLE settings (
            key   TEXT PRIMARY KEY,
            value TEXT NOT NULL
        );
        """,
    ),
    (
        2,
        """
        -- A trilha de auditoria também não pode ser apagada (nem em cascata pela execução).
        CREATE TRIGGER recon_decisions_no_delete BEFORE DELETE ON recon_decisions
        BEGIN SELECT RAISE(ABORT, 'audit trail is append-only'); END;
        """,
    ),
    (
        3,
        """
        -- FinDesk AI: conversas e documentos ficam no banco do próprio ambiente
        -- (pessoal e demonstração continuam separados). Sem dados de modelos.
        CREATE TABLE ai_conversations (
            id               INTEGER PRIMARY KEY,
            title            TEXT NOT NULL,
            context_json     TEXT NOT NULL DEFAULT '{}',
            summary          TEXT,
            summarized_upto  INTEGER NOT NULL DEFAULT 0,
            created_at       TEXT NOT NULL,
            updated_at       TEXT NOT NULL
        );

        CREATE TABLE ai_messages (
            id               INTEGER PRIMARY KEY,
            conversation_id  INTEGER NOT NULL REFERENCES ai_conversations(id) ON DELETE CASCADE,
            role             TEXT NOT NULL CHECK (role IN ('user', 'assistant')),
            content          TEXT NOT NULL,
            status           TEXT NOT NULL DEFAULT 'complete' CHECK (status IN ('complete', 'stopped', 'truncated')),
            model            TEXT,
            stats_json       TEXT NOT NULL DEFAULT '{}',
            created_at       TEXT NOT NULL
        );
        CREATE INDEX ai_messages_conversation ON ai_messages(conversation_id, id);

        CREATE TABLE ai_documents (
            id           INTEGER PRIMARY KEY,
            name         TEXT NOT NULL,
            kind         TEXT NOT NULL,
            meta_json    TEXT NOT NULL DEFAULT '{}',
            chunk_count  INTEGER NOT NULL,
            char_count   INTEGER NOT NULL,
            created_at   TEXT NOT NULL
        );

        CREATE TABLE ai_doc_chunks (
            document_id  INTEGER NOT NULL REFERENCES ai_documents(id) ON DELETE CASCADE,
            seq          INTEGER NOT NULL,
            location     TEXT NOT NULL,
            text         TEXT NOT NULL,
            PRIMARY KEY (document_id, seq)
        );
        """,
    ),
]
# Migrações dos módulos (números reservados; arquivos storage/mNNN_<modulo>.py).
# Uma migração vazia ainda não foi escrita e é ignorada.
from findesk.storage import (  # noqa: E402
    m004_sheets,
    m005_finance,
    m006_transactions,
    m007_documents,
    m008_backup,
    m009_automations,
    m010_recon,
)

MIGRATIONS += [
    (v, mod.SQL)
    for v, mod in (
        (4, m004_sheets),
        (5, m005_finance),
        (6, m006_transactions),
        (7, m007_documents),
        (8, m008_backup),
        (9, m009_automations),
        (10, m010_recon),
    )
    if mod.SQL.strip()
]
SCHEMA_VERSION = MIGRATIONS[-1][0]


def utcnow() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()  # noqa: UP017


# ---------------------------------------------------------------- serialização de células


def encode_cell(cell: object) -> object:
    if cell is None or isinstance(cell, str):
        return cell
    if isinstance(cell, Decimal):
        return {"$n": format(cell, "f")}
    if isinstance(cell, datetime):
        return {"$d": cell.isoformat()}
    return str(cell)


def decode_cell(value: object) -> object:
    if isinstance(value, dict):
        if "$n" in value:
            return Decimal(value["$n"])
        if "$d" in value:
            return datetime.fromisoformat(value["$d"])
    return value


def encode_row(row: list[Any]) -> str:
    return json.dumps([encode_cell(c) for c in row], ensure_ascii=False, separators=(",", ":"))


def decode_row(text: str) -> list[Any]:
    return [decode_cell(c) for c in json.loads(text)]


# --------------------------------------------------------------------------- conexão


class Database:
    """Conexão única serializada por lock (o motor processa poucas tarefas por vez)."""

    def __init__(self, path: Path):
        self.path = path
        self._lock = threading.RLock()
        path.parent.mkdir(parents=True, exist_ok=True)
        existed = path.exists()
        self.conn = sqlite3.connect(path, check_same_thread=False, isolation_level=None, timeout=10)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys = ON")
        self.conn.execute("PRAGMA journal_mode = WAL")
        self.conn.execute("PRAGMA synchronous = NORMAL")
        self._migrate(existed)
        self._recover_interrupted()

    # -- migrações
    def _current_version(self) -> int:
        return int(self.conn.execute("PRAGMA user_version").fetchone()[0])

    def _migrate(self, existed: bool) -> None:
        version = self._current_version()
        if version > SCHEMA_VERSION:
            raise RuntimeError("O banco de dados foi criado por uma versão mais nova do FinDesk.")
        pending = [(v, sql) for v, sql in MIGRATIONS if v > version]
        if not pending:
            return
        if existed and version > 0:
            backup_dir = self.path.parent / "backups"
            backup_dir.mkdir(exist_ok=True)
            self.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            shutil.copy2(self.path, backup_dir / f"{self.path.stem}.v{version}.bak")
        for v, sql in pending:
            # executescript não aceita parâmetros; ``v`` é um inteiro interno (não vem do usuário).
            with self._lock:
                try:
                    self.conn.executescript(f"BEGIN IMMEDIATE;\n{sql}\nPRAGMA user_version = {int(v)};\nCOMMIT;")
                except BaseException:
                    if self.conn.in_transaction:
                        self.conn.execute("ROLLBACK")
                    raise

    def _recover_interrupted(self) -> None:
        """Operações que estavam em andamento quando o motor parou são marcadas."""
        with self.transaction():
            self.conn.execute("UPDATE recon_runs SET status='interrupted', finished_at=? WHERE status='running'", (utcnow(),))
            self.conn.execute("UPDATE operations SET status='interrupted', finished_at=? WHERE status='running'", (utcnow(),))

    # -- transações
    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            self.conn.execute("BEGIN IMMEDIATE")
            try:
                yield self.conn
            except BaseException:
                self.conn.execute("ROLLBACK")
                raise
            else:
                self.conn.execute("COMMIT")

    def query(self, sql: str, params: tuple[Any, ...] | dict[str, Any] = ()) -> list[sqlite3.Row]:
        with self._lock:
            return self.conn.execute(sql, params).fetchall()

    def query_one(self, sql: str, params: tuple[Any, ...] | dict[str, Any] = ()) -> sqlite3.Row | None:
        with self._lock:
            row: sqlite3.Row | None = self.conn.execute(sql, params).fetchone()
            return row

    # -- backup online (módulo backup)
    def schema_version(self) -> int:
        """Versão do esquema deste banco (``PRAGMA user_version``)."""
        with self._lock:
            return self._current_version()

    def backup_to(self, target: Path, *, pages: int = 256, progress: Callable[[int, int], None] | None = None) -> None:
        """Cópia consistente do banco em uso para ``target`` (arquivo novo).

        Usa a API de backup online do SQLite (``sqlite3.Connection.backup``), que lê as
        páginas pela própria conexão e, portanto, inclui o que ainda está no WAL. O arquivo
        do banco nunca é copiado diretamente. O lock da conexão é mantido durante a cópia:
        nenhuma gravação deste processo acontece no meio (o resultado é um instantâneo).
        A cópia sai em modo ``journal_mode=DELETE`` (arquivo único, sem -wal/-shm).
        ``progress(restantes, total)`` pode lançar exceção para cancelar.
        """
        if target.exists():
            raise FileExistsError(target.name)

        def _cb(_status: int, remaining: int, total: int) -> None:
            if progress is not None:
                progress(remaining, total)

        with self._lock:
            dst = sqlite3.connect(target, isolation_level=None)
            try:
                self.conn.backup(dst, pages=pages, progress=_cb)
                dst.execute("PRAGMA journal_mode = DELETE")
            finally:
                dst.close()

    def close(self) -> None:
        with self._lock:
            self.conn.close()
