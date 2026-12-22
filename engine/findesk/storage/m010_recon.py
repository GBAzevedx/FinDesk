"""Migração 10 — conciliação (revisão 2 do motor).

* ``recon_groups`` ganha a composição do valor esperado (bruto, desconto, taxa, estorno) e a
  regra aplicada. As colunas são anuláveis: grupos de execuções anteriores ficam com ``NULL``
  (os relatórios mostram "—" nesses casos). Nada existente é removido ou renomeado.
* ``recon_notes``: observações manuais por grupo. Trilha **somente inserção** (como
  ``recon_decisions``): os gatilhos abortam ``UPDATE`` e ``DELETE``.

Regras: nunca editar depois de aplicada em um banco real; dinheiro em INTEGER (centavos).
"""

SQL = """
ALTER TABLE recon_groups ADD COLUMN gross_cents INTEGER;
ALTER TABLE recon_groups ADD COLUMN discount_cents INTEGER;
ALTER TABLE recon_groups ADD COLUMN fee_cents INTEGER;
ALTER TABLE recon_groups ADD COLUMN reversal_cents INTEGER;
ALTER TABLE recon_groups ADD COLUMN rule TEXT;

CREATE TABLE recon_notes (
    id          INTEGER PRIMARY KEY,
    run_id      INTEGER NOT NULL REFERENCES recon_runs(id),
    group_no    INTEGER NOT NULL,
    note        TEXT NOT NULL CHECK (length(note) BETWEEN 1 AND 2000),
    created_at  TEXT NOT NULL,
    FOREIGN KEY (run_id, group_no) REFERENCES recon_groups(run_id, group_no)
);
CREATE INDEX ix_recon_notes_group ON recon_notes(run_id, group_no, id);
CREATE TRIGGER recon_notes_no_update BEFORE UPDATE ON recon_notes
BEGIN SELECT RAISE(ABORT, 'recon notes are append-only'); END;
CREATE TRIGGER recon_notes_no_delete BEFORE DELETE ON recon_notes
BEGIN SELECT RAISE(ABORT, 'recon notes are append-only'); END;
"""
