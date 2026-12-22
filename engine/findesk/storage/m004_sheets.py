"""Migração 4 — módulo `sheets` (ferramentas de planilha).

Regras: nunca editar depois de aplicada em um banco real; tabelas com prefixo do módulo;
STRICT quando possível; dinheiro em INTEGER (centavos); chaves estrangeiras explícitas.

* ``datasets`` ganha colunas (``ALTER TABLE … ADD COLUMN``) para marcar conjuntos
  **derivados** (resultado de uma ferramenta). A tabela não é recriada: ela é
  referenciada por ``recon_runs``. ``source_kind`` mantém o CHECK original
  ('csv','xlsx','demo'): um derivado herda o tipo do primeiro conjunto de origem.
* ``sheets_templates`` guarda configurações reutilizáveis (modelos) de operações.
"""

SQL = """
ALTER TABLE datasets ADD COLUMN origin TEXT NOT NULL DEFAULT 'import' CHECK (origin IN ('import', 'derived'));
ALTER TABLE datasets ADD COLUMN parent_ids_json TEXT;
ALTER TABLE datasets ADD COLUMN operation TEXT;
ALTER TABLE datasets ADD COLUMN params_json TEXT;
ALTER TABLE datasets ADD COLUMN column_types_json TEXT;
CREATE INDEX ix_datasets_origin ON datasets(origin);

CREATE TABLE sheets_templates (
    id          INTEGER PRIMARY KEY,
    name        TEXT NOT NULL UNIQUE,
    operation   TEXT NOT NULL,
    params_json TEXT NOT NULL,
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL
) STRICT;
CREATE INDEX ix_sheets_templates_operation ON sheets_templates(operation);
"""
