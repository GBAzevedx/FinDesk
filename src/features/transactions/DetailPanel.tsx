import { Copy, ExternalLink, FileSpreadsheet, X } from "lucide-react";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { ErrorState, Skeleton } from "@/components/ui/States";
import { useEngineQuery } from "@/hooks/useEngineQuery";
import { useUi } from "@/stores/ui";
import { cx } from "@/utils/cx";
import { formatCents, formatDate, formatDateTime, formatInt } from "@/utils/format";
import { ReconBadge } from "./ReconBadge";
import type { TxDetail } from "./types";

export async function copyText(text: string, what: string): Promise<void> {
  const toast = useUi.getState().toast;
  try {
    await navigator.clipboard.writeText(text);
    toast({ tone: "success", title: `${what} copiado` });
  } catch {
    toast({ tone: "error", title: "Não foi possível copiar", description: "A área de transferência não está disponível." });
  }
}

function Row({ k, v, copy, mono }: { k: string; v: string; copy?: string; mono?: boolean }) {
  return (
    <div className="flex min-w-0 items-center justify-between gap-3 py-1.5">
      <dt className="shrink-0 text-xs text-muted">{k}</dt>
      <dd className={cx("flex min-w-0 items-center gap-1 text-sm", mono && "tabular")}>
        <span className="truncate whitespace-nowrap" title={v}>
          {v}
        </span>
        {copy !== undefined && (
          <button type="button" aria-label={`Copiar ${k.toLowerCase()}`} onClick={() => void copyText(copy, k)} className="inline-flex size-6 shrink-0 items-center justify-center rounded text-subtle hover:bg-surface-hover hover:text-text">
            <Copy className="size-3.5" aria-hidden />
          </button>
        )}
      </dd>
    </div>
  );
}

export function DetailPanel({ txId, onClose }: { txId: number; onClose: () => void }) {
  const q = useEngineQuery<TxDetail>("transactions.get", { tx_id: txId });
  const t = q.data;
  const navigate = useUi((s) => s.navigate);
  return (
    <aside aria-label="Detalhes da transação" className="flex h-full min-h-0 w-full flex-col border-l border-border bg-surface">
      <div className="flex items-center justify-between gap-2 border-b border-border px-4 py-3">
        <h3 className="truncate text-md font-semibold">{t?.identifier ? `Transação ${t.identifier}` : "Transação"}</h3>
        <button type="button" onClick={onClose} aria-label="Fechar detalhes" className="inline-flex size-8 items-center justify-center rounded-md text-muted hover:bg-surface-hover hover:text-text">
          <X className="size-4" aria-hidden />
        </button>
      </div>
      <div className="min-h-0 flex-1 overflow-auto p-4" tabIndex={0} role="region" aria-label="Conteúdo da transação">
        {q.error ? (
          <ErrorState error={q.error} compact onRetry={q.reload} />
        ) : !t ? (
          <div className="flex flex-col gap-3">
            <Skeleton className="h-6 w-40" />
            <Skeleton className="h-24" />
            <Skeleton className="h-48" />
          </div>
        ) : (
          <div className="flex flex-col gap-5">
            <div className="flex flex-wrap items-center gap-2">
              <ReconBadge status={t.recon_status} label={t.recon_status_label} />
              {t.kind === "reversal" && <Badge tone="neutral">Estorno</Badge>}
              {t.fee_mismatch && <Badge tone="warning">Bruto − taxa ≠ líquido</Badge>}
            </div>
            <dl className="grid grid-cols-2 gap-x-4 rounded-lg border border-border p-3">
              {[
                ["Valor bruto", t.amount_cents],
                ["Valor efetivo", t.effective_cents],
                ["Taxa", t.fee_cents],
                ["Líquido informado", t.net_cents],
              ].map(([k, v]) => (
                <div key={k as string} className="min-w-0 py-1">
                  <dt className="text-xs text-muted">{k}</dt>
                  <dd className="flex items-center gap-1">
                    <span className="truncate font-semibold tabular">{v === null ? "—" : formatCents(v as number)}</span>
                    {v !== null && (
                      <button type="button" aria-label={`Copiar ${String(k).toLowerCase()}`} onClick={() => void copyText(formatCents(v as number), String(k))} className="inline-flex size-6 shrink-0 items-center justify-center rounded text-subtle hover:bg-surface-hover hover:text-text">
                        <Copy className="size-3.5" aria-hidden />
                      </button>
                    )}
                  </dd>
                </div>
              ))}
            </dl>
            <dl className="divide-y divide-border">
              <Row k="Data da transação" v={`${formatDate(t.date)}${t.time ? ` ${t.time.slice(0, 5)}` : ""}`} mono />
              <Row k="Identificador" v={t.identifier ?? "—"} copy={t.identifier ?? undefined} mono />
              <Row k="Estabelecimento" v={t.merchant ?? "—"} />
              <Row k="Categoria" v={t.category ?? "—"} />
              <Row k="Status/tipo" v={t.status ?? "—"} />
              {t.description && <Row k="Descrição" v={t.description} />}
            </dl>

            <section>
              <h4 className="mb-1.5 text-xs font-semibold tracking-wide text-subtle uppercase">Origem</h4>
              <div className="rounded-lg border border-border p-3 text-sm">
                <p className="flex items-center gap-1.5 font-medium">
                  <FileSpreadsheet className="size-4 shrink-0 text-muted" aria-hidden />
                  <span className="truncate" title={t.origin.file_name}>
                    {t.origin.file_name}
                  </span>
                </p>
                <dl className="mt-2 divide-y divide-border">
                  <Row k="Fonte" v={t.source_name} />
                  <Row k="Conjunto" v={t.origin.dataset_name} />
                  {t.origin.sheet && <Row k="Aba" v={t.origin.sheet} />}
                  <Row k="Linha de dados" v={`nº ${formatInt(t.origin.data_row_number)}`} mono />
                  <Row
                    k="Linha no arquivo"
                    v={t.origin.file_line !== null ? `${formatInt(t.origin.file_line)} (cabeçalho na linha ${t.origin.header_row})` : "indeterminada (linhas vazias ignoradas)"}
                    mono
                  />
                  <Row k="Importado em" v={formatDateTime(t.origin.imported_at)} mono />
                  <Row k="Normalizado em" v={formatDateTime(t.origin.synced_at)} mono />
                </dl>
              </div>
            </section>

            {t.recon && (
              <section>
                <h4 className="mb-1.5 text-xs font-semibold tracking-wide text-subtle uppercase">Conciliação</h4>
                <div className="rounded-lg border border-border p-3 text-sm">
                  <p className="truncate font-medium" title={t.recon.run_name}>
                    {t.recon.run_name}
                  </p>
                  <p className="text-xs text-subtle">
                    Execução nº {t.recon.run_id} em {formatDateTime(t.recon.run_created_at)} · grupo nº {t.recon.group_no}
                    {t.recon.manual && " · decisão manual"}
                  </p>
                  <dl className="mt-2 grid grid-cols-3 gap-2">
                    {[
                      ["Esperado", t.recon.expected_cents],
                      ["Recebido", t.recon.actual_cents],
                      ["Diferença", t.recon.difference_cents],
                    ].map(([k, v]) => (
                      <div key={k as string} className="min-w-0">
                        <dt className="text-xs text-muted">{k}</dt>
                        <dd className="truncate font-semibold tabular">{formatCents(v as number, { sign: k === "Diferença" })}</dd>
                      </div>
                    ))}
                  </dl>
                  <Button size="sm" variant="ghost" className="mt-2 -ml-2" icon={<ExternalLink className="size-4" />} onClick={() => navigate("reconciliation", { run: String(t.recon!.run_id) })}>
                    Abrir conciliação
                  </Button>
                </div>
              </section>
            )}

            <section>
              <h4 className="mb-1.5 text-xs font-semibold tracking-wide text-subtle uppercase">Linha original ({t.original.length} colunas)</h4>
              <div className="overflow-hidden rounded-md border border-border">
                <table className="w-full table-fixed border-separate border-spacing-0 text-sm">
                  <tbody>
                    {t.original.map((o) => (
                      <tr key={o.column}>
                        <th scope="row" className="w-2/5 truncate border-b border-border bg-surface-2 px-2.5 py-1.5 text-left text-xs font-medium text-muted" title={o.field_label ? `${o.column} → ${o.field_label}` : o.column}>
                          {o.column}
                          {o.field_label && <span className="ml-1 text-subtle">· {o.field_label}</span>}
                        </th>
                        <td className="truncate border-b border-l border-border px-2.5 py-1.5 tabular" title={o.value}>
                          {o.value || <span className="text-subtle">—</span>}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </section>
          </div>
        )}
      </div>
    </aside>
  );
}
