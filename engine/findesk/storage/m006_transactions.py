"""Migração 6 — módulo `transactions` (fontes de transações e linhas normalizadas).

Regras: nunca editar depois de aplicada em um banco real; tabelas com prefixo do módulo;
STRICT quando possível; dinheiro em INTEGER (centavos); chaves estrangeiras explícitas.

* ``tx_sources``: um conjunto importado registrado como fonte (no máximo uma fonte por
  conjunto, para que as mesmas linhas nunca sejam contadas duas vezes). Apagar a fonte
  apaga só as linhas normalizadas (cascata); o conjunto original em ``datasets`` fica.
* ``tx_transactions``: linhas aceitas, com valores em centavos e data ISO ``aaaa-mm-dd``.
  ``recon_run_id``/``recon_group_no`` apontam para o grupo da conciliação mais recente que
  usa o conjunto; ``recon_status`` é uma cópia da situação **atual** desse grupo, atualizada
  quando surge uma execução nova ou uma decisão manual (``tx_sources.recon_decision_seen``
  guarda o último ``recon_decisions.id`` aplicado). ``role`` repete o papel da fonte para que
  os indicadores leiam uma única tabela (atualizado junto quando o papel muda).
* ``tx_rejections``: linhas recusadas na normalização, com o motivo (nada é convertido em
  silêncio).
"""

SQL = """
CREATE TABLE tx_sources (
    id                   INTEGER PRIMARY KEY,
    dataset_id           INTEGER NOT NULL UNIQUE REFERENCES datasets(id) ON DELETE CASCADE,
    name                 TEXT NOT NULL,
    role                 TEXT NOT NULL CHECK (role IN ('expected', 'settlement', 'general')),
    config_json          TEXT NOT NULL,
    config_hash          TEXT NOT NULL,
    status               TEXT NOT NULL CHECK (status IN ('pending', 'syncing', 'ready', 'failed')),
    synced_hash          TEXT,
    dataset_sha256       TEXT,
    row_count            INTEGER NOT NULL DEFAULT 0,
    rejected_count       INTEGER NOT NULL DEFAULT 0,
    warning_count        INTEGER NOT NULL DEFAULT 0,
    recon_run_id         INTEGER,
    recon_decision_seen  INTEGER NOT NULL DEFAULT 0,
    last_error           TEXT,
    sync_ms              INTEGER,
    created_at           TEXT NOT NULL,
    updated_at           TEXT NOT NULL,
    synced_at            TEXT
) STRICT;

CREATE TABLE tx_transactions (
    id               INTEGER PRIMARY KEY,
    source_id        INTEGER NOT NULL REFERENCES tx_sources(id) ON DELETE CASCADE,
    role             TEXT NOT NULL CHECK (role IN ('expected', 'settlement', 'general')),
    row_index        INTEGER NOT NULL,
    tx_date          TEXT NOT NULL,
    tx_time          TEXT,
    amount_cents     INTEGER NOT NULL,
    net_cents        INTEGER,
    fee_cents        INTEGER,
    effective_cents  INTEGER NOT NULL,
    identifier       TEXT,
    identifier_norm  TEXT,
    merchant         TEXT,
    merchant_norm    TEXT,
    category         TEXT,
    status           TEXT,
    status_norm      TEXT,
    description      TEXT,
    kind             TEXT NOT NULL CHECK (kind IN ('normal', 'reversal')),
    fee_mismatch     INTEGER NOT NULL DEFAULT 0 CHECK (fee_mismatch IN (0, 1)),
    recon_run_id     INTEGER,
    recon_group_no   INTEGER,
    recon_status     TEXT,
    UNIQUE (source_id, row_index)
) STRICT;
CREATE INDEX ix_tx_date ON tx_transactions(tx_date, tx_time, id);
CREATE INDEX ix_tx_source_date ON tx_transactions(source_id, tx_date);
CREATE INDEX ix_tx_amount ON tx_transactions(amount_cents);
CREATE INDEX ix_tx_category ON tx_transactions(category);
CREATE INDEX ix_tx_status ON tx_transactions(status_norm);
CREATE INDEX ix_tx_recon ON tx_transactions(recon_run_id, recon_group_no);
CREATE INDEX ix_tx_recon_status ON tx_transactions(recon_status);

CREATE TABLE tx_rejections (
    source_id  INTEGER NOT NULL REFERENCES tx_sources(id) ON DELETE CASCADE,
    row_index  INTEGER NOT NULL,
    reason     TEXT NOT NULL,
    field      TEXT,
    detail     TEXT,
    PRIMARY KEY (source_id, row_index)
) STRICT, WITHOUT ROWID;
"""
