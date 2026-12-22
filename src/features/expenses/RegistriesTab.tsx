import { Pencil, Plus, Save, Trash2 } from "lucide-react";
import { useEffect, useState } from "react";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Card, CardHeader } from "@/components/ui/Card";
import { Dialog } from "@/components/ui/Dialog";
import { Field, Input } from "@/components/ui/Field";
import { ErrorState, Skeleton } from "@/components/ui/States";
import { call, type EngineError } from "@/services/engine/client";
import { useUi } from "@/stores/ui";
import { formatInt } from "@/utils/format";
import { REGISTRY_KINDS, REGISTRY_META } from "./logic";
import { ConfirmDialog, SimpleTable, toastError, toastOk } from "./shared";
import type { Registries, RegistryItem, RegistryKind } from "./types";

export function RegistriesTab({ registries, error, reload }: { registries: Registries | null; error: EngineError | null; reload: () => void }) {
  if (error) return <ErrorState error={error} onRetry={reload} />;
  return (
    <div className="grid gap-4 xl:grid-cols-2">
      {REGISTRY_KINDS.map((k) => (
        <RegistryCard key={k} kind={k} items={registries?.[k] ?? null} />
      ))}
    </div>
  );
}

function RegistryCard({ kind, items }: { kind: RegistryKind; items: RegistryItem[] | null }) {
  const meta = REGISTRY_META[kind];
  const [editing, setEditing] = useState<RegistryItem | "new" | null>(null);
  const [del, setDel] = useState<RegistryItem | null>(null);
  return (
    <Card className="min-w-0">
      <CardHeader
        title={meta.plural}
        description={items ? `${formatInt(items.length)} cadastrado(s)` : undefined}
        actions={
          <Button size="sm" icon={<Plus className="size-4" />} onClick={() => setEditing("new")}>
            Adicionar
          </Button>
        }
      />
      {!items ? (
        <Skeleton className="m-4 h-24" />
      ) : (
        <SimpleTable
          caption={meta.plural}
          rows={items}
          rowKey={(r) => r.id}
          empty={`Nenhum(a) ${meta.label.toLowerCase()} cadastrado(a).`}
          maxHeight={300}
          columns={[
            { key: "name", header: "Nome", render: (r) => <span className={r.active ? "" : "text-subtle line-through"}>{r.name}</span> },
            { key: "code", header: "Código", render: (r) => r.code || <span className="text-subtle">—</span> },
            { key: "status", header: "Situação", render: (r) => <Badge tone={r.active ? "success" : "neutral"}>{r.active ? "Ativo" : "Inativo"}</Badge> },
            { key: "use", header: "Despesas", align: "right", render: (r) => formatInt(r.expenses) },
            {
              key: "act",
              header: <span className="sr-only">Ações</span>,
              align: "right",
              render: (r) => (
                <span className="inline-flex gap-1">
                  <button type="button" aria-label={`Editar ${r.name}`} className="inline-flex size-7 items-center justify-center rounded-md text-muted hover:text-text" onClick={() => setEditing(r)}>
                    <Pencil className="size-4" aria-hidden />
                  </button>
                  <button type="button" aria-label={`Excluir ${r.name}`} className="inline-flex size-7 items-center justify-center rounded-md text-muted hover:text-danger" onClick={() => setDel(r)}>
                    <Trash2 className="size-4" aria-hidden />
                  </button>
                </span>
              ),
            },
          ]}
        />
      )}
      <RegistryDialog kind={kind} editing={editing} onClose={() => setEditing(null)} />
      {del && (
        <ConfirmDialog
          open
          onOpenChange={(o) => !o && setDel(null)}
          danger
          title={`Excluir “${del.name}”?`}
          description={del.usage > 0 ? `Em uso por ${formatInt(del.usage)} registro(s) (despesas, orçamentos ou limites): a exclusão será recusada. Desative o item para tirá-lo das listas.` : `${meta.label} sem uso; pode ser excluído.`}
          confirmLabel="Excluir"
          onConfirm={async () => {
            try {
              await call("expense.registry.delete", { kind, id: del.id });
              useUi.getState().bumpData();
              toastOk("Cadastro excluído");
            } catch (e) {
              toastError("Exclusão recusada", e);
            }
          }}
        />
      )}
    </Card>
  );
}

function RegistryDialog({ kind, editing, onClose }: { kind: RegistryKind; editing: RegistryItem | "new" | null; onClose: () => void }) {
  const meta = REGISTRY_META[kind];
  const [name, setName] = useState("");
  const [code, setCode] = useState("");
  const [active, setActive] = useState(true);
  const [busy, setBusy] = useState(false);
  const [touched, setTouched] = useState(false);
  useEffect(() => {
    if (!editing) return;
    const it = editing === "new" ? null : editing;
    setName(it?.name ?? "");
    setCode(it?.code ?? "");
    setActive(it?.active ?? true);
    setTouched(false);
  }, [editing]);
  const err = name.trim() ? null : "Informe o nome.";

  async function save() {
    setTouched(true);
    if (err) return;
    setBusy(true);
    try {
      await call("expense.registry.save", { kind, id: editing === "new" ? null : editing?.id, name: name.trim(), code: code.trim(), active });
      useUi.getState().bumpData();
      toastOk(`${meta.label} salvo(a)`);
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
      title={editing === "new" ? `Novo(a) ${meta.label.toLowerCase()}` : `Editar ${meta.label.toLowerCase()}`}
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
        <Field label="Nome *" error={touched ? err : null}>
          {(id, d) => <Input id={id} aria-describedby={d} value={name} maxLength={80} onChange={(e) => setName(e.target.value)} autoFocus />}
        </Field>
        <Field label="Código" hint="Opcional (ex.: código contábil)">
          {(id, d) => <Input id={id} aria-describedby={d} value={code} maxLength={30} onChange={(e) => setCode(e.target.value)} />}
        </Field>
        <label className="inline-flex items-center gap-2 text-sm">
          <input type="checkbox" className="size-4 accent-[var(--primary)]" checked={active} onChange={(e) => setActive(e.target.checked)} />
          Ativo (aparece nas listas de escolha)
        </label>
        <button type="submit" className="hidden" aria-hidden tabIndex={-1} />
      </form>
    </Dialog>
  );
}
