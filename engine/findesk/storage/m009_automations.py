"""Migração 9 — módulo `automations` (fluxos sem programação).

Regras: nunca editar depois de aplicada em um banco real; tabelas com prefixo do módulo;
STRICT; chaves estrangeiras explícitas.

- `automation_flows`: o fluxo (gatilho + passos). Pastas escolhidas pelo usuário (diálogo
  nativo) ficam guardadas aqui para os gatilhos automáticos; a interface nunca as envia em texto.
- `automation_runs`: cada execução, com o resultado resumido de cada passo.
- `automation_files`: arquivos vistos por um gatilho de pasta (evita reprocessar e garante que o
  arquivo parou de mudar antes de ser lido).
"""

SQL = """
CREATE TABLE automation_flows (
    id             INTEGER PRIMARY KEY,
    name           TEXT NOT NULL,
    description    TEXT NOT NULL DEFAULT '',
    template_id    TEXT,
    trigger_kind   TEXT NOT NULL CHECK (trigger_kind IN ('manual','schedule','folder','after')),
    trigger_json   TEXT NOT NULL DEFAULT '{}',
    steps_json     TEXT NOT NULL,
    folder_path    TEXT,
    out_dir_path   TEXT,
    after_flow_id  INTEGER REFERENCES automation_flows(id) ON DELETE SET NULL,
    enabled        INTEGER NOT NULL DEFAULT 1 CHECK (enabled IN (0,1)),
    created_at     TEXT NOT NULL,
    updated_at     TEXT NOT NULL,
    last_run_at    TEXT
) STRICT;

CREATE TABLE automation_runs (
    id           INTEGER PRIMARY KEY,
    flow_id      INTEGER NOT NULL REFERENCES automation_flows(id) ON DELETE CASCADE,
    trigger      TEXT NOT NULL,
    status       TEXT NOT NULL CHECK (status IN ('running','completed','failed','cancelled','interrupted')),
    steps_total  INTEGER NOT NULL,
    steps_done   INTEGER NOT NULL DEFAULT 0,
    files_count  INTEGER NOT NULL DEFAULT 0,
    detail_json  TEXT NOT NULL DEFAULT '{}',
    error        TEXT,
    started_at   TEXT NOT NULL,
    finished_at  TEXT
) STRICT;
CREATE INDEX ix_automation_runs_flow ON automation_runs(flow_id, started_at);

CREATE TABLE automation_files (
    flow_id      INTEGER NOT NULL REFERENCES automation_flows(id) ON DELETE CASCADE,
    rel_path     TEXT NOT NULL,
    size         INTEGER NOT NULL,
    mtime_ns     INTEGER NOT NULL,
    first_seen   TEXT NOT NULL,
    processed_at TEXT,
    PRIMARY KEY (flow_id, rel_path)
) STRICT, WITHOUT ROWID;

"""
