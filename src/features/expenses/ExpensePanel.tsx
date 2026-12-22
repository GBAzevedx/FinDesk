import { FileText, Image as ImageIcon, Paperclip, Pencil, Plus, Trash2 } from "lucide-react";
import { useState } from "react";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Field, Select, Textarea } from "@/components/ui/Field";
import { ErrorState, Skeleton } from "@/components/ui/States";
import { useEngineQuery } from "@/hooks/useEngineQuery";
import { call, getTransport } from "@/services/engine/client";
import { useUi } from "@/stores/ui";
import { formatBytes, formatDate, formatDateTime } from "@/utils/format";
import { EXPENSE_STATUS, EXPENSE_STATUS_ORDER } from "./logic";
import { ConfirmDialog, DetailRow, Money, SidePanel, toastError, toastOk } from "./shared";
import type { ExpenseDetail, ExpenseStatus } from "./types";

export function ExpensePanel({ id, onClose, onEdit }: { id: number; onClose: () => void; onEdit: (e: ExpenseDetail) => void }) {
  const q = useEngineQuery<ExpenseDetail>("expense.get", { id });
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [confirm, setConfirm] = useState<null | { kind: "expense" } | { kind: "receipt"; id: number; name: string } | { kind: "note"; id: number }>(null);
  const e = q.data;
  const bump = () => useUi.getState().bumpData();

  async function attach() {
    const files = await getTransport().pickSourceFiles("pdf_images", false);
    const f = files[0];
    if (!f) return;
    setBusy(true);
    try {
      const r = await call<{ original_name: string; also_attached_to: number[] }>("expense.receipt.add", { expense_id: id, file: f.token });
      bump();
      toastOk(
        "Comprovante anexado",
        r.also_attached_to.length ? `O mesmo arquivo também está anexado à(s) despesa(s) ${r.also_attached_to.map((x) => `nº ${x}`).join(", ")}.` : `Cópia interna de ${r.original_name}; o arquivo original não foi alterado.`,
      );
    } catch (err) {
      toastError("Não foi possível anexar", err);
    } finally {
      setBusy(false);
    }
  }

  async function setStatus(status: ExpenseStatus) {
    try {
      await call("expense.status.set", { ids: [id], status });
      bump();
    } catch (err) {
      toastError("Não foi possível alterar a situação", err);
    }
  }

  async function addNote() {
    if (!note.trim()) return;
    try {
      await call("expense.note.add", { expense_id: id, body: note.trim() });
      setNote("");
      bump();
    } catch (err) {
      toastError("Não foi possível salvar a anotação", err);
    }
  }

  return (
    <SidePanel
      title={e ? `Despesa nº ${e.id}` : "Despesa"}
      onClose={onClose}
      footer={
        e && (
          <>
            <Button size="sm" icon={<Pencil className="size-4" />} onClick={() => onEdit(e)}>
              Editar
            </Button>
            <Button size="sm" icon={<Paperclip className="size-4" />} loading={busy} onClick={attach}>
              Anexar comprovante
            </Button>
            <Button size="sm" variant="ghost" className="text-danger" icon={<Trash2 className="size-4" />} onClick={() => setConfirm({ kind: "expense" })}>
              Excluir
            </Button>
          </>
        )
      }
    >
      {q.error ? (
        <ErrorState error={q.error} onRetry={q.reload} compact />
      ) : !e ? (
        <div className="flex flex-col gap-2">
          {[0, 1, 2, 3, 4].map((i) => (
            <Skeleton key={i} className="h-7" />
          ))}
        </div>
      ) : (
        <div className="flex flex-col gap-4">
          <div>
            <p className="text-base font-medium break-words">{e.description}</p>
            <p className="mt-1 text-2xl font-semibold">
              <Money cents={e.amount_cents} />
            </p>
            <div className="mt-2 flex flex-wrap gap-1.5">
              <Badge tone={EXPENSE_STATUS[e.status].tone}>{EXPENSE_STATUS[e.status].label}</Badge>
              {e.receipt_count === 0 && <Badge tone="warning">Sem comprovante</Badge>}
              {e.duplicate_group && <Badge tone="danger">Duplicidade provável (grupo {e.duplicate_group})</Badge>}
              {e.source === "import" && <Badge tone="neutral">Importada · linha {e.source_row}</Badge>}
            </div>
            {e.duplicate_of.length > 0 && <p className="mt-2 text-sm text-muted">Coincide com: {e.duplicate_of.map((x) => `nº ${x}`).join(", ")} (mesmo valor e fornecedor, datas na janela configurada).</p>}
          </div>
          <dl>
            <DetailRow label="Data">
              <span className="whitespace-nowrap tabular">{formatDate(e.expense_date)}</span>
            </DetailRow>
            <DetailRow label="Fornecedor">{e.supplier || "—"}</DetailRow>
            <DetailRow label="Forma de pagamento">{e.payment_method || "—"}</DetailRow>
            <DetailRow label="Categoria">{e.category_name ?? "—"}</DetailRow>
            <DetailRow label="Centro de custo">{e.cost_center_name ?? "—"}</DetailRow>
            <DetailRow label="Departamento">{e.department_name ?? "—"}</DetailRow>
            <DetailRow label="Responsável">{e.owner_name ?? "—"}</DetailRow>
            <DetailRow label="Observações">{e.notes || "—"}</DetailRow>
            <DetailRow label="Atualizada em">
              <span className="whitespace-nowrap tabular">{formatDateTime(e.updated_at)}</span>
            </DetailRow>
          </dl>
          <Field label="Prestação de contas">
            {(fid) => (
              <Select id={fid} value={e.status} onChange={(ev) => void setStatus(ev.target.value as ExpenseStatus)}>
                {EXPENSE_STATUS_ORDER.map((s) => (
                  <option key={s} value={s}>
                    {EXPENSE_STATUS[s].label}
                  </option>
                ))}
              </Select>
            )}
          </Field>
          <section aria-label="Comprovantes">
            <h3 className="mb-1.5 text-xs font-semibold tracking-wide text-subtle uppercase">Comprovantes ({e.receipts.length})</h3>
            {e.receipts.length === 0 ? (
              <p className="rounded-md border border-dashed border-border px-3 py-3 text-center text-sm text-muted">Nenhum comprovante. Anexe PDF ou imagem; o arquivo original não é alterado.</p>
            ) : (
              <ul className="flex flex-col gap-1.5">
                {e.receipts.map((r) => (
                  <li key={r.id} className="flex items-center gap-2 rounded-md border border-border px-2.5 py-2 text-sm">
                    {r.extension === ".pdf" ? <FileText className="size-4 shrink-0 text-muted" aria-hidden /> : <ImageIcon className="size-4 shrink-0 text-muted" aria-hidden />}
                    <div className="min-w-0 flex-1">
                      <p className="truncate font-medium" title={r.original_name}>
                        {r.original_name}
                      </p>
                      <p className="truncate text-xs text-subtle" title={`SHA-256 ${r.sha256}`}>
                        {formatBytes(r.byte_size)} · SHA-256 {r.sha256.slice(0, 12)}…
                      </p>
                    </div>
                    <button type="button" aria-label={`Remover anexo ${r.original_name}`} onClick={() => setConfirm({ kind: "receipt", id: r.id, name: r.original_name })} className="inline-flex size-7 items-center justify-center rounded-md text-muted hover:bg-surface-hover hover:text-danger">
                      <Trash2 className="size-4" aria-hidden />
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </section>
          <section aria-label="Anotações">
            <h3 className="mb-1.5 text-xs font-semibold tracking-wide text-subtle uppercase">Anotações ({e.notes_log.length})</h3>
            <ul className="mb-2 flex flex-col gap-1.5">
              {e.notes_log.map((n) => (
                <li key={n.id} className="group rounded-md bg-surface-2 px-2.5 py-2 text-sm">
                  <div className="flex items-start gap-2">
                    <p className="min-w-0 flex-1 break-words whitespace-pre-wrap">{n.body}</p>
                    <button type="button" aria-label="Excluir anotação" onClick={() => setConfirm({ kind: "note", id: n.id })} className="inline-flex size-6 items-center justify-center rounded text-subtle hover:text-danger">
                      <Trash2 className="size-3.5" aria-hidden />
                    </button>
                  </div>
                  <p className="mt-0.5 text-xs text-subtle tabular">{formatDateTime(n.created_at)}</p>
                </li>
              ))}
            </ul>
            <Field label="Nova anotação">
              {(fid) => <Textarea id={fid} value={note} maxLength={2000} onChange={(ev) => setNote(ev.target.value)} className="min-h-16" />}
            </Field>
            <Button size="sm" className="mt-2" icon={<Plus className="size-4" />} disabled={!note.trim()} onClick={addNote}>
              Adicionar anotação
            </Button>
          </section>
        </div>
      )}
      {confirm && (
        <ConfirmDialog
          open
          onOpenChange={(o) => !o && setConfirm(null)}
          danger
          title={confirm.kind === "expense" ? "Excluir despesa?" : confirm.kind === "receipt" ? "Remover comprovante?" : "Excluir anotação?"}
          description={
            confirm.kind === "expense"
              ? `A despesa nº ${id}, suas anotações e as cópias internas dos comprovantes serão excluídas. Os arquivos originais não são tocados.`
              : confirm.kind === "receipt"
                ? `A cópia interna de “${confirm.name}” será apagada. O arquivo original não é tocado.`
                : "A anotação será excluída."
          }
          confirmLabel={confirm.kind === "receipt" ? "Remover" : "Excluir"}
          onConfirm={async () => {
            try {
              if (confirm.kind === "expense") {
                await call("expense.delete", { id });
                onClose();
                toastOk("Despesa excluída");
              } else if (confirm.kind === "receipt") {
                await call("expense.receipt.remove", { id: confirm.id });
                toastOk("Comprovante removido");
              } else {
                await call("expense.note.delete", { id: confirm.id });
              }
              bump();
            } catch (err) {
              toastError("Não foi possível excluir", err);
            }
          }}
        />
      )}
    </SidePanel>
  );
}
