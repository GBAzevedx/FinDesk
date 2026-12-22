"""Migração 5 — módulo `finance` (Despesas corporativas e Benefícios empresariais).

Regras: nunca editar depois de aplicada em um banco real; tabelas com prefixo ``fin_``;
STRICT; dinheiro em INTEGER (centavos); chaves estrangeiras explícitas. Cadastros em uso
são protegidos por ``ON DELETE RESTRICT``. Documentação: docs/modules/EXPENSES.md e
docs/modules/BENEFITS.md.
"""

SQL = """
-- ------------------------------------------------------------------ configurações do módulo
CREATE TABLE fin_settings (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
) STRICT;

-- ------------------------------------------------------------------ Despesas: cadastros simples
CREATE TABLE fin_exp_categories (
    id         INTEGER PRIMARY KEY,
    name       TEXT NOT NULL COLLATE NOCASE UNIQUE CHECK (length(trim(name)) BETWEEN 1 AND 80),
    code       TEXT NOT NULL DEFAULT '' CHECK (length(code) <= 30),
    active     INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0, 1)),
    created_at TEXT NOT NULL
) STRICT;

CREATE TABLE fin_exp_cost_centers (
    id         INTEGER PRIMARY KEY,
    name       TEXT NOT NULL COLLATE NOCASE UNIQUE CHECK (length(trim(name)) BETWEEN 1 AND 80),
    code       TEXT NOT NULL DEFAULT '' CHECK (length(code) <= 30),
    active     INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0, 1)),
    created_at TEXT NOT NULL
) STRICT;

CREATE TABLE fin_exp_departments (
    id         INTEGER PRIMARY KEY,
    name       TEXT NOT NULL COLLATE NOCASE UNIQUE CHECK (length(trim(name)) BETWEEN 1 AND 80),
    code       TEXT NOT NULL DEFAULT '' CHECK (length(code) <= 30),
    active     INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0, 1)),
    created_at TEXT NOT NULL
) STRICT;

CREATE TABLE fin_exp_owners (
    id         INTEGER PRIMARY KEY,
    name       TEXT NOT NULL COLLATE NOCASE UNIQUE CHECK (length(trim(name)) BETWEEN 1 AND 80),
    code       TEXT NOT NULL DEFAULT '' CHECK (length(code) <= 30),
    active     INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0, 1)),
    created_at TEXT NOT NULL
) STRICT;

-- ------------------------------------------------------------------ Despesas: importações
CREATE TABLE fin_exp_imports (
    id            INTEGER PRIMARY KEY,
    dataset_id    INTEGER REFERENCES datasets(id) ON DELETE SET NULL,
    dataset_name  TEXT NOT NULL,
    config_json   TEXT NOT NULL,
    total_rows    INTEGER NOT NULL,
    imported_rows INTEGER NOT NULL,
    rejected_rows INTEGER NOT NULL,
    skipped_duplicates INTEGER NOT NULL,
    created_at    TEXT NOT NULL
) STRICT;

-- ------------------------------------------------------------------ Despesas: lançamentos
CREATE TABLE fin_expenses (
    id             INTEGER PRIMARY KEY,
    expense_date   TEXT NOT NULL CHECK (expense_date GLOB '[0-9][0-9][0-9][0-9]-[0-1][0-9]-[0-3][0-9]'),
    description    TEXT NOT NULL CHECK (length(trim(description)) BETWEEN 1 AND 300),
    amount_cents   INTEGER NOT NULL CHECK (amount_cents <> 0),
    category_id    INTEGER REFERENCES fin_exp_categories(id) ON DELETE RESTRICT,
    cost_center_id INTEGER REFERENCES fin_exp_cost_centers(id) ON DELETE RESTRICT,
    department_id  INTEGER REFERENCES fin_exp_departments(id) ON DELETE RESTRICT,
    owner_id       INTEGER REFERENCES fin_exp_owners(id) ON DELETE RESTRICT,
    supplier       TEXT NOT NULL DEFAULT '' CHECK (length(supplier) <= 160),
    payment_method TEXT NOT NULL DEFAULT '' CHECK (length(payment_method) <= 60),
    status         TEXT NOT NULL DEFAULT 'pending'
                   CHECK (status IN ('pending', 'submitted', 'approved', 'rejected', 'reimbursed')),
    notes          TEXT NOT NULL DEFAULT '' CHECK (length(notes) <= 2000),
    source         TEXT NOT NULL DEFAULT 'manual' CHECK (source IN ('manual', 'import')),
    import_id      INTEGER REFERENCES fin_exp_imports(id) ON DELETE SET NULL,
    source_row     INTEGER,
    created_at     TEXT NOT NULL,
    updated_at     TEXT NOT NULL
) STRICT;
CREATE INDEX ix_fin_exp_date ON fin_expenses(expense_date);
CREATE INDEX ix_fin_exp_category ON fin_expenses(category_id, expense_date);
CREATE INDEX ix_fin_exp_department ON fin_expenses(department_id, expense_date);
CREATE INDEX ix_fin_exp_owner ON fin_expenses(owner_id, expense_date);
CREATE INDEX ix_fin_exp_cost_center ON fin_expenses(cost_center_id);
CREATE INDEX ix_fin_exp_status ON fin_expenses(status);
CREATE INDEX ix_fin_exp_dup ON fin_expenses(amount_cents, expense_date);

-- Anotações (histórico de comentários de uma despesa).
CREATE TABLE fin_exp_notes (
    id         INTEGER PRIMARY KEY,
    expense_id INTEGER NOT NULL REFERENCES fin_expenses(id) ON DELETE CASCADE,
    body       TEXT NOT NULL CHECK (length(trim(body)) BETWEEN 1 AND 2000),
    created_at TEXT NOT NULL
) STRICT;
CREATE INDEX ix_fin_exp_notes ON fin_exp_notes(expense_id, id);

-- Comprovantes: cópia interna em <dados>/receipts/<ambiente>/; o original nunca é tocado.
CREATE TABLE fin_exp_receipts (
    id            INTEGER PRIMARY KEY,
    expense_id    INTEGER NOT NULL REFERENCES fin_expenses(id) ON DELETE CASCADE,
    original_name TEXT NOT NULL,
    stored_name   TEXT NOT NULL UNIQUE,
    extension     TEXT NOT NULL,
    sha256        TEXT NOT NULL CHECK (length(sha256) = 64),
    byte_size     INTEGER NOT NULL CHECK (byte_size >= 0),
    created_at    TEXT NOT NULL
) STRICT;
CREATE INDEX ix_fin_exp_receipts ON fin_exp_receipts(expense_id);

-- ------------------------------------------------------------------ Despesas: orçamento e limites
-- Orçamento mensal por categoria e/ou departamento.
CREATE TABLE fin_exp_budgets (
    id            INTEGER PRIMARY KEY,
    month         TEXT NOT NULL CHECK (month GLOB '[0-9][0-9][0-9][0-9]-[0-1][0-9]'),
    category_id   INTEGER REFERENCES fin_exp_categories(id) ON DELETE RESTRICT,
    department_id INTEGER REFERENCES fin_exp_departments(id) ON DELETE RESTRICT,
    amount_cents  INTEGER NOT NULL CHECK (amount_cents > 0),
    created_at    TEXT NOT NULL,
    CHECK (category_id IS NOT NULL OR department_id IS NOT NULL)
) STRICT;
CREATE UNIQUE INDEX ux_fin_exp_budgets ON fin_exp_budgets(month, IFNULL(category_id, 0), IFNULL(department_id, 0));

-- Limite de gasto por categoria, departamento ou responsável (exatamente um),
-- mensal (soma do mês) ou por despesa (cada lançamento).
CREATE TABLE fin_exp_limits (
    id            INTEGER PRIMARY KEY,
    period        TEXT NOT NULL CHECK (period IN ('monthly', 'per_expense')),
    category_id   INTEGER REFERENCES fin_exp_categories(id) ON DELETE RESTRICT,
    department_id INTEGER REFERENCES fin_exp_departments(id) ON DELETE RESTRICT,
    owner_id      INTEGER REFERENCES fin_exp_owners(id) ON DELETE RESTRICT,
    amount_cents  INTEGER NOT NULL CHECK (amount_cents > 0),
    created_at    TEXT NOT NULL,
    CHECK ((category_id IS NOT NULL) + (department_id IS NOT NULL) + (owner_id IS NOT NULL) = 1)
) STRICT;
CREATE UNIQUE INDEX ux_fin_exp_limits ON fin_exp_limits(period, IFNULL(category_id, 0), IFNULL(department_id, 0), IFNULL(owner_id, 0));

-- ------------------------------------------------------------------ Benefícios
CREATE TABLE fin_ben_categories (
    id         INTEGER PRIMARY KEY,
    name       TEXT NOT NULL COLLATE NOCASE UNIQUE CHECK (length(trim(name)) BETWEEN 1 AND 80),
    active     INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0, 1)),
    sort_order INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
) STRICT;
INSERT INTO fin_ben_categories(name, sort_order, created_at) VALUES
    ('Alimentação', 1, strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now')),
    ('Refeição', 2, strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now')),
    ('Mobilidade', 3, strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now')),
    ('Cultura', 4, strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now')),
    ('Premiação', 5, strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now')),
    ('Benefícios flexíveis', 6, strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now')),
    ('Outras', 7, strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now'));

CREATE TABLE fin_ben_imports (
    id            INTEGER PRIMARY KEY,
    kind          TEXT NOT NULL CHECK (kind IN ('beneficiaries', 'expected', 'credits')),
    batch_id      INTEGER REFERENCES fin_ben_batches(id) ON DELETE CASCADE,
    dataset_id    INTEGER REFERENCES datasets(id) ON DELETE SET NULL,
    dataset_name  TEXT NOT NULL,
    config_json   TEXT NOT NULL,
    total_rows    INTEGER NOT NULL,
    imported_rows INTEGER NOT NULL,
    rejected_rows INTEGER NOT NULL,
    created_at    TEXT NOT NULL
) STRICT;

-- Identificador (CPF/matrícula) sempre TEXT: zeros à esquerda preservados.
CREATE TABLE fin_ben_beneficiaries (
    id         INTEGER PRIMARY KEY,
    ident      TEXT NOT NULL UNIQUE CHECK (length(ident) BETWEEN 1 AND 40),
    ident_kind TEXT NOT NULL CHECK (ident_kind IN ('cpf', 'matricula')),
    name       TEXT NOT NULL DEFAULT '' CHECK (length(name) <= 160),
    department TEXT NOT NULL DEFAULT '' CHECK (length(department) <= 80),
    active     INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0, 1)),
    import_id  INTEGER REFERENCES fin_ben_imports(id) ON DELETE SET NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
) STRICT;
CREATE INDEX ix_fin_ben_benef_dept ON fin_ben_beneficiaries(department);

-- Lote = competência (aaaa-mm) com nome livre.
CREATE TABLE fin_ben_batches (
    id         INTEGER PRIMARY KEY,
    competence TEXT NOT NULL CHECK (competence GLOB '[0-9][0-9][0-9][0-9]-[0-1][0-9]'),
    name       TEXT NOT NULL CHECK (length(trim(name)) BETWEEN 1 AND 120),
    created_at TEXT NOT NULL,
    UNIQUE (competence, name)
) STRICT;

CREATE TABLE fin_ben_expected (
    id           INTEGER PRIMARY KEY,
    batch_id     INTEGER NOT NULL REFERENCES fin_ben_batches(id) ON DELETE CASCADE,
    import_id    INTEGER REFERENCES fin_ben_imports(id) ON DELETE SET NULL,
    ident        TEXT NOT NULL,
    category_id  INTEGER NOT NULL REFERENCES fin_ben_categories(id) ON DELETE RESTRICT,
    amount_cents INTEGER NOT NULL,
    source_row   INTEGER
) STRICT;
CREATE INDEX ix_fin_ben_expected ON fin_ben_expected(batch_id, ident, category_id);

CREATE TABLE fin_ben_credits (
    id           INTEGER PRIMARY KEY,
    batch_id     INTEGER NOT NULL REFERENCES fin_ben_batches(id) ON DELETE CASCADE,
    import_id    INTEGER REFERENCES fin_ben_imports(id) ON DELETE SET NULL,
    ident        TEXT NOT NULL,
    category_id  INTEGER NOT NULL REFERENCES fin_ben_categories(id) ON DELETE RESTRICT,
    amount_cents INTEGER NOT NULL,
    credit_date  TEXT,
    reference    TEXT NOT NULL DEFAULT '',
    source_row   INTEGER
) STRICT;
CREATE INDEX ix_fin_ben_credits ON fin_ben_credits(batch_id, ident, category_id);
"""
