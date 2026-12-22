import { AlertTriangle, Database, FileWarning, Pencil, Plus, RefreshCw, Trash2 } from "lucide-react";
import { useState } from "react";
import { Pagination } from "@/components/data/VirtualTable";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { Dialog } from "@/components/ui/Dialog";
import { EmptyState, ErrorState, ProgressBar, Skeleton } from "@/components/ui/States";
import { useEngineQuery } from "@/hooks/useEngineQuery";
import { call, cancel, EngineError } from "@/services/engine/client";
import { useUi } from "@/stores/ui";
import { formatDateTime, formatInt } from "@/utils/format";
import { SourceDialog } from "./SourceDialog";
import type { TxRole, TxSource } from "./types";

const ROLE_TONE: Record<TxRole, "primary" | "success" | "neutral"> = { expected: "primary", settlement: "success", general: "neutral" };

function statusBadge(s: TxSource) {
  if (s.status === "failed") return <Badge tone="danger">Falhou</Badge>;
  if (s.status === "syncing") return <Badge tone="info">Sincronizando</Badge>;
  if (s.status === "pending") return <Badge tone="neutral">Aguardando</Badge>;
  if (s.stale) return <Badge tone="warning">Mapeamento alterado — sincronize</Badge>;
  return <Badge tone="success">Atualizada</Badge>;
}

interface RejectionsPage {
  columns: string[];
  total: number;
  rows: { row_index: number; reason: string; reason_label: string; field: string | null; field_label: string; cells: string[] }[];
}

const REJ_PAGE = 100;

function RejectionsDialog({ source, onOpenChange }: { source: TxSource; onOpenChange: (o: boolean) => void }) {
  const [offset, setOffset] = useState(0);
  const q = useEngineQuery<RejectionsPage>("transactions.source.rejections", { source_id: source.id, offset, limit: REJ_PAGE });
  return (
    <Dialog
      open
      onOpenChange={onOpenChange}
      size="xl"
      title={`Linhas rejeitadas — ${source.name}`}
      description="Linhas que não viraram transação porque algum valor obrigatório é inválido ou ambíguo. Nada é convertido por suposição: corrija o arquivo original e importe de novo, ou ajuste o mapeamento."
    >
      {q.error ? (
        <ErrorState error={q.error} compact onRetry={q.reload} />
      ) : !q.data ? (
        <Skeleton className="h-48" />
      ) : q.data.total === 0 ? (
        <EmptyState title="Nenhuma linha rejeitada" />
      ) : (
        <div className="flex flex-col">
          <div className="max-h-[55vh] overflow-auto rounded-md border border-border" tabIndex={0} role="region" aria-label="Linhas rejeitadas">
            <table className="w-full text-sm">
              <thead className="sticky top-0 bg-surface-2 text-xs text-muted">
                <tr>
                  <th scope="col" className="px-3 py-2 text-right font-medium whitespace-nowrap">Linha de dados</th>
                  <th scope="col" className="px-3 py-2 text-left font-medium whitespace-nowrap">Motivo</th>
                  <th scope="col" className="px-3 py-2 text-left font-medium whitespace-nowrap">Campo</th>
                  {q.data.columns.map((c, i) => (
                    <th key={i} scope="col" className="max-w-48 truncate px-3 py-2 text-left font-medium whitespace-nowrap" title={c}>
                      {c}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {q.data.rows.map((r) => (
                  <tr key={r.row_index} className="border-t border-border">
                    <td className="px-3 py-1.5 text-right whitespace-nowrap tabular">{formatInt(r.row_index + 1)}</td>
                    <td className="px-3 py-1.5 whitespace-nowrap text-danger">{r.reason_label}</td>
                    <td className="px-3 py-1.5 whitespace-nowrap">{r.field_label}</td>
                    {q.data!.columns.map((_, i) => (
                      <td key={i} className="max-w-48 truncate px-3 py-1.5 whitespace-nowrap" title={r.cells[i] ?? ""}>
                        {r.cells[i] ?? ""}
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <Pagination offset={offset} limit={REJ_PAGE} total={q.data.total} onChange={setOffset} />
        </div>
      )}
    </Dialog>
  );
}

function SourceCard({ s, onEdit, onRemove, onRejections }: { s: TxSource; onEdit: () => void; onRemove: () => void; onRejections: () => void }) {
  const toast = useUi((st) => st.toast);
  const bumpData = useUi((st) => st.bumpData);
  const [busy, setBusy] = useState<{ id: string | null; stage: string; done: number; total: number } | null>(null);

  async function sync() {
    setBusy({ id: null, stage: "Iniciando", done: 0, total: 0 });
    try {
      const r = await call<TxSource>(
        "transactions.source.sync",
        { source_id: s.id },
        {
          timeoutMs: 30 * 60_000,
          track: false,
          onStart: (id) => setBusy((b) => (b ? { ...b, id } : b)),
          onProgress: (p) => setBusy((b) => ({ id: b?.id ?? null, ...p })),
        },
      );
      toast({
        tone: r.rejected_count > 0 ? "warning" : "success",
        title: "Fonte sincronizada",
        description: `${formatInt(r.row_count)} transações${r.rejected_count > 0 ? ` · ${formatInt(r.rejected_count)} linhas rejeitadas` : ""}`,
      });
    } catch (e) {
      const err = e instanceof EngineError ? e : new EngineError("internal_error", String(e));
      if (err.code === "cancelled") toast({ tone: "info", title: "Sincronização cancelada", description: "As transações anteriores foram mantidas." });
      else toast({ tone: "error", title: "Não foi possível sincronizar", description: err.message });
    } finally {
      setBusy(null);
      bumpData();
    }
  }

  return (
    <Card className="flex flex-col gap-3 p-4">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-2">
            <h3 className="truncate text-md font-semibold" title={s.name}>
              {s.name}
            </h3>
            <Badge tone={ROLE_TONE[s.role]}>{s.role_label}</Badge>
            {statusBadge(s)}
          </div>
          <p className="mt-1 truncate text-sm text-muted" title={`${s.dataset_name} · ${s.file_name}`}>
            Conjunto “{s.dataset_name}” · arquivo {s.file_name} · importado em {formatDateTime(s.imported_at)}
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-1.5">
          <Button size="sm" variant="secondary" icon={<RefreshCw className="size-4" />} onClick={() => void sync()} disabled={busy !== null} loading={busy !== null}>
            Sincronizar
          </Button>
          <Button size="sm" variant="ghost" icon={<Pencil className="size-4" />} onClick={onEdit} disabled={busy !== null}>
            Editar mapeamento
          </Button>
          <Button size="sm" variant="ghost" icon={<Trash2 className="size-4" />} onClick={onRemove} disabled={busy !== null}>
            Remover
          </Button>
        </div>
      </div>
      {busy && (
        <div className="flex items-center gap-3">
          <div className="min-w-0 flex-1">
            <ProgressBar done={busy.done} total={busy.total} label={busy.stage} />
          </div>
          <Button size="sm" variant="ghost" disabled={!busy.id} onClick={() => busy.id && cancel(busy.id)}>
            Cancelar
          </Button>
        </div>
      )}
      {s.last_error && (
        <div className="flex items-start gap-2 rounded-md bg-danger-soft px-3 py-2 text-sm text-danger" role="alert">
          <AlertTriangle className="mt-0.5 size-4 shrink-0" aria-hidden />
          <span>{s.last_error.message}</span>
        </div>
      )}
      <dl className="grid grid-cols-2 gap-x-6 gap-y-2 text-sm md:grid-cols-3 xl:grid-cols-6">
        <div>
          <dt className="text-xs text-muted">Transações</dt>
          <dd className="tabular">{formatInt(s.row_count)}</dd>
        </div>
        <div>
          <dt className="text-xs text-muted">Linhas no conjunto</dt>
          <dd className="tabular">{formatInt(s.dataset_rows)}</dd>
        </div>
        <div>
          <dt className="text-xs text-muted">Rejeitadas</dt>
          <dd className="flex items-center gap-1 tabular">
            {formatInt(s.rejected_count)}
            {s.rejected_count > 0 && (
              <button type="button" onClick={onRejections} className="ml-1 inline-flex items-center gap-1 text-primary hover:underline">
                <FileWarning className="size-3.5" aria-hidden /> Ver
              </button>
            )}
          </dd>
        </div>
        <div>
          <dt className="text-xs text-muted">Normalizada em</dt>
          <dd className="whitespace-nowrap">{s.synced_at ? formatDateTime(s.synced_at) : "—"}</dd>
        </div>
        <div>
          <dt className="text-xs text-muted">Conciliação vinculada</dt>
          <dd className="truncate" title={s.recon_run_name ?? undefined}>
            {s.recon_run_name ?? "Nenhuma"}
          </dd>
        </div>
        <div>
          <dt className="text-xs text-muted">Tempo de sincronização</dt>
          <dd className="tabular">{s.sync_ms === null ? "—" : `${(s.sync_ms / 1000).toLocaleString("pt-BR", { maximumFractionDigits: 1 })} s`}</dd>
        </div>
      </dl>
    </Card>
  );
}

export function SourcesView({ addOpen, onAddOpenChange }: { addOpen: boolean; onAddOpenChange: (o: boolean) => void }) {
  const q = useEngineQuery<TxSource[]>("transactions.sources", {});
  const toast = useUi((s) => s.toast);
  const bumpData = useUi((s) => s.bumpData);
  const [editing, setEditing] = useState<TxSource | null>(null);
  const [removing, setRemoving] = useState<TxSource | null>(null);
  const [removeBusy, setRemoveBusy] = useState(false);
  const [rejections, setRejections] = useState<TxSource | null>(null);

  async function confirmRemove() {
    if (!removing) return;
    setRemoveBusy(true);
    try {
      const r = await call<{ removed_rows: number }>("transactions.source.remove", { source_id: removing.id });
      toast({ tone: "success", title: "Fonte removida", description: `${formatInt(r.removed_rows)} transações normalizadas apagadas. O conjunto importado foi mantido.` });
      setRemoving(null);
      bumpData();
    } catch (e) {
      toast({ tone: "error", title: "Não foi possível remover", description: e instanceof EngineError ? e.message : String(e) });
    } finally {
      setRemoveBusy(false);
    }
  }

  const sources = q.data ?? [];
  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <p className="max-w-3xl text-sm text-muted">
          Cada fonte é um conjunto já importado em Planilhas, com o mapeamento das colunas e o papel no cálculo dos indicadores. Os dados originais nunca são alterados: a
          fonte guarda uma cópia normalizada (valores em centavos, datas ISO) que pode ser refeita a qualquer momento.
        </p>
        <Button variant="primary" icon={<Plus className="size-4" />} onClick={() => onAddOpenChange(true)}>
          Adicionar fonte
        </Button>
      </div>
      {q.error ? (
        <ErrorState error={q.error} onRetry={q.reload} />
      ) : q.initialLoading ? (
        <div className="flex flex-col gap-3">
          <Skeleton className="h-36" />
          <Skeleton className="h-36" />
        </div>
      ) : sources.length === 0 ? (
        <Card>
          <EmptyState
            icon={<Database />}
            title="Nenhuma fonte de transações"
            description="Adicione um conjunto importado (por exemplo, o relatório de vendas da adquirente ou o extrato de repasses) e indique quais colunas são data, valor, identificador e estabelecimento."
            actions={
              <Button variant="primary" icon={<Plus className="size-4" />} onClick={() => onAddOpenChange(true)}>
                Adicionar fonte
              </Button>
            }
          />
        </Card>
      ) : (
        sources.map((s) => <SourceCard key={s.id} s={s} onEdit={() => setEditing(s)} onRemove={() => setRemoving(s)} onRejections={() => setRejections(s)} />)
      )}

      {(addOpen || editing) && (
        <SourceDialog
          open
          editing={editing}
          onOpenChange={(o) => {
            if (!o) {
              setEditing(null);
              onAddOpenChange(false);
            }
          }}
        />
      )}
      {rejections && <RejectionsDialog source={rejections} onOpenChange={(o) => !o && setRejections(null)} />}
      {removing && (
        <Dialog
          open
          onOpenChange={(o) => !o && !removeBusy && setRemoving(null)}
          size="sm"
          title="Remover fonte de transações?"
          description={`As ${formatInt(removing.row_count)} transações normalizadas de “${removing.name}” serão apagadas desta tela. O conjunto importado “${removing.dataset_name}”, o arquivo original e as conciliações continuam intactos; a fonte pode ser adicionada de novo depois.`}
          footer={
            <>
              <Button variant="ghost" onClick={() => setRemoving(null)} disabled={removeBusy}>
                Cancelar
              </Button>
              <Button variant="danger" icon={<Trash2 className="size-4" />} loading={removeBusy} onClick={() => void confirmRemove()}>
                Remover fonte
              </Button>
            </>
          }
        />
      )}
    </div>
  );
}
