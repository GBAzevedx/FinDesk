import { MonthInput } from "@/components/ui/MonthInput";
import { FileUp, Layers, Pencil, Plus, Save, Trash2 } from "lucide-react";
import { useEffect, useState } from "react";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Card, CardHeader } from "@/components/ui/Card";
import { Dialog } from "@/components/ui/Dialog";
import { Field, Input } from "@/components/ui/Field";
import { EmptyState, ErrorState, Skeleton } from "@/components/ui/States";
import { formatMonth, monthOf } from "@/features/expenses/logic";
import { ConfirmDialog, Money, SimpleTable, toastError, toastOk } from "@/features/expenses/shared";
import { call } from "@/services/engine/client";
import { useUi } from "@/stores/ui";
import { formatCents, formatInt } from "@/utils/format";
import { validateBatchForm } from "./logic";
import type { Batch, BenefitCategory, BenefitImportKind } from "./types";

export function BatchesTab({
  batches,
  batchesError,
  reloadBatches,
  categories,
  onImport,
  onCompare,
}: {
  batches: Batch[] | null;
  batchesError: Parameters<typeof ErrorState>[0]["error"] | null;
  reloadBatches: () => void;
  categories: BenefitCategory[] | null;
  onImport: (kind: BenefitImportKind, batch: Batch) => void;
  onCompare: (batch: Batch) => void;
}) {
  const [editing, setEditing] = useState<Batch | "new" | null>(null);
  const [del, setDel] = useState<Batch | null>(null);
  return (
    <div className="grid gap-4 2xl:grid-cols-[1fr_380px]">
      <Card className="min-w-0">
        <CardHeader
          title="Lotes por competência"
          description="Cada lote reúne os valores previstos e os créditos realizados de uma competência."
          actions={
            <Button size="sm" variant="primary" icon={<Plus className="size-4" />} onClick={() => setEditing("new")}>
              Novo lote
            </Button>
          }
        />
        {batchesError ? (
          <ErrorState error={batchesError} onRetry={reloadBatches} compact />
        ) : !batches ? (
          <Skeleton className="m-4 h-32" />
        ) : batches.length === 0 ? (
          <EmptyState
            icon={<Layers />}
            title="Nenhum lote"
            description="Crie um lote para a competência e importe os valores previstos e os créditos realizados."
            actions={
              <Button variant="primary" icon={<Plus className="size-4" />} onClick={() => setEditing("new")}>
                Novo lote
              </Button>
            }
          />
        ) : (
          <SimpleTable
            caption="Lotes"
            rows={batches}
            rowKey={(b) => b.id}
            maxHeight={560}
            columns={[
              { key: "comp", header: "Competência", render: (b) => <span className="whitespace-nowrap">{formatMonth(b.competence)}</span> },
              { key: "name", header: "Lote", render: (b) => <span className="font-medium">{b.name}</span> },
              { key: "exp", header: "Previsto", align: "right", render: (b) => <span title={`${formatInt(b.expected_rows)} linha(s)`}><Money cents={b.expected_cents} /> <span className="text-xs text-subtle">({formatInt(b.expected_rows)})</span></span> },
              { key: "cred", header: "Creditado", align: "right", render: (b) => <span title={`${formatInt(b.credit_rows)} linha(s)`}><Money cents={b.credited_cents} /> <span className="text-xs text-subtle">({formatInt(b.credit_rows)})</span></span> },
              { key: "diff", header: "Diferença", align: "right", render: (b) => <Money cents={b.credited_cents - b.expected_cents} sign /> },
              {
                key: "act",
                header: <span className="sr-only">Ações</span>,
                align: "right",
                render: (b) => (
                  <span className="inline-flex flex-wrap justify-end gap-1">
                    <Button size="sm" variant="ghost" icon={<FileUp className="size-4" />} onClick={() => onImport("expected", b)}>
                      Previstos
                    </Button>
                    <Button size="sm" variant="ghost" icon={<FileUp className="size-4" />} onClick={() => onImport("credits", b)}>
                      Créditos
                    </Button>
                    <Button size="sm" variant="ghost" disabled={b.expected_rows + b.credit_rows === 0} onClick={() => onCompare(b)}>
                      Conferir
                    </Button>
                    <button type="button" aria-label={`Editar lote ${b.name}`} className="inline-flex size-8 items-center justify-center rounded-md text-muted hover:text-text" onClick={() => setEditing(b)}>
                      <Pencil className="size-4" aria-hidden />
                    </button>
                    <button type="button" aria-label={`Excluir lote ${b.name}`} className="inline-flex size-8 items-center justify-center rounded-md text-muted hover:text-danger" onClick={() => setDel(b)}>
                      <Trash2 className="size-4" aria-hidden />
                    </button>
                  </span>
                ),
              },
            ]}
          />
        )}
      </Card>
      <CategoriesCard categories={categories} />
      <BatchDialog editing={editing} onClose={() => setEditing(null)} />
      {del && (
        <ConfirmDialog
          open
          onOpenChange={(o) => !o && setDel(null)}
          danger
          title={`Excluir o lote “${del.name}”?`}
          description={`Serão excluídos ${formatInt(del.expected_rows)} valor(es) previsto(s) (${formatCents(del.expected_cents)}) e ${formatInt(del.credit_rows)} crédito(s) (${formatCents(del.credited_cents)}) deste lote. O cadastro de beneficiários e os arquivos de origem não são afetados.`}
          confirmLabel="Excluir lote"
          onConfirm={async () => {
            try {
              await call("benefit.batch.delete", { id: del.id });
              useUi.getState().bumpData();
              toastOk("Lote excluído");
            } catch (e) {
              toastError("Não foi possível excluir", e);
            }
          }}
        />
      )}
    </div>
  );
}

function BatchDialog({ editing, onClose }: { editing: Batch | "new" | null; onClose: () => void }) {
  const [competence, setCompetence] = useState(monthOf());
  const [name, setName] = useState("");
  const [busy, setBusy] = useState(false);
  const [touched, setTouched] = useState(false);
  useEffect(() => {
    if (!editing) return;
    const b = editing === "new" ? null : editing;
    setCompetence(b?.competence ?? monthOf());
    setName(b?.name ?? "");
    setTouched(false);
  }, [editing]);
  const errors = validateBatchForm(competence, name);

  async function save() {
    setTouched(true);
    if (errors.competence || errors.name) return;
    setBusy(true);
    try {
      await call("benefit.batch.save", { id: editing === "new" ? null : editing?.id, competence, name: name.trim() });
      useUi.getState().bumpData();
      toastOk("Lote salvo");
      onClose();
    } catch (e) {
      toastError("Não foi possível salvar", e);
    } finally {
      setBusy(false);
    }
  }

  return (
    <Dialog
      open={editing !== null}
      onOpenChange={(o) => !o && !busy && onClose()}
      title={editing === "new" ? "Novo lote" : "Editar lote"}
      size="sm"
      footer={
        <>
          <Button variant="ghost" onClick={onClose} disabled={busy}>
            Cancelar
          </Button>
          <Button variant="primary" icon={<Save className="size-4" />} loading={busy} onClick={save}>
            Salvar
          </Button>
        </>
      }
    >
      <form
        className="flex flex-col gap-3"
        onSubmit={(e) => {
          e.preventDefault();
          void save();
        }}
      >
        <Field label="Competência *" error={touched ? (errors.competence ?? null) : null}>
          {(id, d) => <MonthInput id={id} aria-describedby={d} value={competence} onChange={setCompetence} />}
        </Field>
        <Field label="Nome do lote *" hint="Ex.: Vale-refeição — fornecedor A" error={touched ? (errors.name ?? null) : null}>
          {(id, d) => <Input id={id} aria-describedby={d} value={name} maxLength={120} onChange={(e) => setName(e.target.value)} autoFocus />}
        </Field>
        <button type="submit" className="hidden" aria-hidden tabIndex={-1} />
      </form>
    </Dialog>
  );
}

function CategoriesCard({ categories }: { categories: BenefitCategory[] | null }) {
  const [editing, setEditing] = useState<BenefitCategory | "new" | null>(null);
  const [del, setDel] = useState<BenefitCategory | null>(null);
  return (
    <Card className="min-w-0">
      <CardHeader
        title="Categorias de benefício"
        description="Configuráveis; a conferência compara por beneficiário e categoria."
        actions={
          <Button size="sm" icon={<Plus className="size-4" />} onClick={() => setEditing("new")}>
            Nova
          </Button>
        }
      />
      {!categories ? (
        <Skeleton className="m-4 h-32" />
      ) : (
        <SimpleTable
          caption="Categorias de benefício"
          rows={categories}
          rowKey={(c) => c.id}
          maxHeight={460}
          columns={[
            { key: "name", header: "Nome", render: (c) => <span className={c.active ? "" : "text-subtle line-through"}>{c.name}</span> },
            { key: "st", header: "Situação", render: (c) => <Badge tone={c.active ? "success" : "neutral"}>{c.active ? "Ativa" : "Inativa"}</Badge> },
            { key: "use", header: "Linhas", align: "right", render: (c) => formatInt(c.usage) },
            {
              key: "act",
              header: <span className="sr-only">Ações</span>,
              align: "right",
              render: (c) => (
                <span className="inline-flex gap-1">
                  <button type="button" aria-label={`Editar ${c.name}`} className="inline-flex size-7 items-center justify-center rounded-md text-muted hover:text-text" onClick={() => setEditing(c)}>
                    <Pencil className="size-4" aria-hidden />
                  </button>
                  <button type="button" aria-label={`Excluir ${c.name}`} className="inline-flex size-7 items-center justify-center rounded-md text-muted hover:text-danger" onClick={() => setDel(c)}>
                    <Trash2 className="size-4" aria-hidden />
                  </button>
                </span>
              ),
            },
          ]}
        />
      )}
      <CategoryDialog editing={editing} onClose={() => setEditing(null)} />
      {del && (
        <ConfirmDialog
          open
          onOpenChange={(o) => !o && setDel(null)}
          danger
          title={`Excluir a categoria “${del.name}”?`}
          description={del.usage > 0 ? `Usada por ${formatInt(del.usage)} linha(s) de lotes: a exclusão será recusada. Desative a categoria para tirá-la das listas.` : "Categoria sem uso; pode ser excluída."}
          confirmLabel="Excluir"
          onConfirm={async () => {
            try {
              await call("benefit.category.delete", { id: del.id });
              useUi.getState().bumpData();
            } catch (e) {
              toastError("Exclusão recusada", e);
            }
          }}
        />
      )}
    </Card>
  );
}

function CategoryDialog({ editing, onClose }: { editing: BenefitCategory | "new" | null; onClose: () => void }) {
  const [name, setName] = useState("");
  const [active, setActive] = useState(true);
  const [order, setOrder] = useState("0");
  const [busy, setBusy] = useState(false);
  const [touched, setTouched] = useState(false);
  useEffect(() => {
    if (!editing) return;
    const c = editing === "new" ? null : editing;
    setName(c?.name ?? "");
    setActive(c?.active ?? true);
    setOrder(String(c?.sort_order ?? 0));
    setTouched(false);
  }, [editing]);
  const orderN = /^\d{1,5}$/.test(order) ? Number(order) : null;
  const err = !name.trim() ? "Informe o nome." : orderN === null || orderN > 10000 ? "Ordem deve ser um inteiro entre 0 e 10000." : null;

  async function save() {
    setTouched(true);
    if (err || orderN === null) return;
    setBusy(true);
    try {
      await call("benefit.category.save", { id: editing === "new" ? null : editing?.id, name: name.trim(), active, sort_order: orderN });
      useUi.getState().bumpData();
      onClose();
    } catch (e) {
      toastError("Não foi possível salvar", e);
    } finally {
      setBusy(false);
    }
  }

  return (
    <Dialog
      open={editing !== null}
      onOpenChange={(o) => !o && !busy && onClose()}
      title={editing === "new" ? "Nova categoria" : "Editar categoria"}
      size="sm"
      footer={
        <>
          <Button variant="ghost" onClick={onClose} disabled={busy}>
            Cancelar
          </Button>
          <Button variant="primary" icon={<Save className="size-4" />} loading={busy} onClick={save}>
            Salvar
          </Button>
        </>
      }
    >
      <div className="flex flex-col gap-3">
        <Field label="Nome *" error={touched ? err : null}>
          {(id, d) => <Input id={id} aria-describedby={d} value={name} maxLength={80} onChange={(e) => setName(e.target.value)} />}
        </Field>
        <Field label="Ordem de exibição">{(id) => <Input id={id} inputMode="numeric" className="w-28 tabular" value={order} onChange={(e) => setOrder(e.target.value)} />}</Field>
        <label className="inline-flex items-center gap-2 text-sm">
          <input type="checkbox" className="size-4 accent-[var(--primary)]" checked={active} onChange={(e) => setActive(e.target.checked)} />
          Ativa
        </label>
      </div>
    </Dialog>
  );
}
