import { Ban, Bot, CheckCircle2, Eye, Undo2, X } from "lucide-react";
import { useUi } from "@/stores/ui";
import { StatusBadge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { ErrorState, Skeleton } from "@/components/ui/States";
import { useEngineQuery } from "@/hooks/useEngineQuery";
import type { GroupDetail } from "@/services/engine/types";
import { cx } from "@/utils/cx";
import { formatCents, formatDate, formatDateTime } from "@/utils/format";
import type { DecisionKind } from "./DecisionDialog";

function RowsTable({ title, columns, rows, empty }: { title: string; columns: string[]; rows: { index: number; cells: string[] }[]; empty: string }) {
  return (
    <section className="min-w-0">
      <h4 className="mb-1.5 text-xs font-semibold tracking-wide text-subtle uppercase">
        {title} <span className="font-normal normal-case">({rows.length})</span>
      </h4>
      {rows.length === 0 ? (
        <p className="rounded-md border border-dashed border-border px-3 py-4 text-center text-sm text-muted">{empty}</p>
      ) : (
        <div className="overflow-auto rounded-md border border-border">
          <table className="w-full border-separate border-spacing-0 text-sm">
            <tbody>
              {columns.map((c, ci) => (
                <tr key={c}>
                  <th scope="row" className="w-[40%] max-w-[160px] truncate border-b border-border bg-surface-2 px-2.5 py-1.5 text-left text-xs font-medium text-muted" title={c}>
                    {c}
                  </th>
                  {rows.map((r) => (
                    <td key={r.index} className="max-w-[200px] truncate border-b border-l border-border px-2.5 py-1.5 tabular" title={r.cells[ci]}>
                      {r.cells[ci] || <span className="text-subtle">—</span>}
                    </td>
                  ))}
                </tr>
              ))}
              <tr>
                <th scope="row" className="bg-surface-2 px-2.5 py-1.5 text-left text-xs font-medium text-subtle">
                  Linha no arquivo
                </th>
                {rows.map((r) => (
                  <td key={r.index} className="border-l border-border px-2.5 py-1.5 text-xs text-subtle tabular">
                    {r.index + 1}
                  </td>
                ))}
              </tr>
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}

export function GroupPanel({ runId, groupNo, onClose, onDecide }: { runId: number; groupNo: number; onClose: () => void; onDecide: (k: DecisionKind) => void }) {
  const q = useEngineQuery<GroupDetail>("recon.group", { run_id: runId, group_no: groupNo });
  const g = q.data;
  const manual = g && g.status !== g.computed_status;

  return (
    <aside aria-label={`Detalhes do registro ${groupNo}`} className="flex h-full min-h-0 w-full flex-col border-l border-border bg-surface">
      <div className="flex items-center justify-between gap-2 border-b border-border px-4 py-3">
        <h3 className="text-md font-semibold">Registro nº {groupNo}</h3>
        <button type="button" onClick={onClose} aria-label="Fechar detalhes" className="inline-flex size-8 items-center justify-center rounded-md text-muted hover:bg-surface-hover hover:text-text">
          <X className="size-4" aria-hidden />
        </button>
      </div>
      <div className="min-h-0 flex-1 overflow-auto p-4" tabIndex={0} role="region" aria-label="Conteúdo do registro">
        {q.error ? (
          <ErrorState error={q.error} compact onRetry={q.reload} />
        ) : !g ? (
          <div className="flex flex-col gap-3">
            <Skeleton className="h-6 w-40" />
            <Skeleton className="h-24" />
            <Skeleton className="h-40" />
          </div>
        ) : (
          <div className="flex flex-col gap-5">
            <div className="flex flex-col gap-2">
              <div className="flex flex-wrap items-center gap-2">
                <StatusBadge status={g.status} />
                {manual && <span className="text-xs text-muted">calculado: {g.computed_status && <StatusBadge status={g.computed_status} className="ml-1" />}</span>}
              </div>
              <p className="text-sm text-muted">{g.reason_label}</p>
              {g.confidence && <p className="text-xs text-subtle">Confiança da correspondência: {{ alta: "alta", media: "média", baixa: "baixa" }[g.confidence]}</p>}
            </div>
            <dl className="grid grid-cols-3 gap-2 rounded-lg border border-border p-3">
              {[
                ["Esperado", formatCents(g.expected_cents), ""],
                ["Recebido", formatCents(g.actual_cents), ""],
                ["Diferença", formatCents(g.difference_cents, { sign: true }), g.difference_cents < 0 ? "text-danger" : g.difference_cents > 0 ? "text-warning" : "text-success"],
              ].map(([k, v, cls]) => (
                <div key={k} className="min-w-0">
                  <dt className="text-xs text-muted">{k}</dt>
                  <dd className={cx("truncate font-semibold tabular", cls)} title={v}>
                    {v}
                  </dd>
                </div>
              ))}
            </dl>
            <div className="flex flex-wrap gap-x-5 gap-y-1 text-sm">
              <span>
                <span className="text-muted">Chave:</span> <span className="font-medium">{g.key ?? "—"}</span>
              </span>
              <span>
                <span className="text-muted">Data ref.:</span> {formatDate(g.left_date)}
              </span>
              <span>
                <span className="text-muted">Data conf.:</span> {formatDate(g.right_date)}
              </span>
            </div>
            <RowsTable title="Fonte de referência" columns={g.left_columns} rows={g.left_rows} empty="Nenhum registro na fonte de referência." />
            <RowsTable title="Fonte de confirmação" columns={g.right_columns} rows={g.right_rows} empty="Nenhum registro correspondente na fonte de confirmação." />
            <section>
              <h4 className="mb-1.5 text-xs font-semibold tracking-wide text-subtle uppercase">Histórico de decisões</h4>
              {g.decisions.length === 0 ? (
                <p className="text-sm text-muted">Nenhuma decisão manual.</p>
              ) : (
                <ol className="flex flex-col gap-2">
                  {g.decisions.map((d, i) => (
                    <li key={i} className="rounded-md border border-border p-2.5 text-sm">
                      <div className="flex flex-wrap items-center gap-1.5">
                        <StatusBadge status={d.previous_status} /> <span className="text-subtle">→</span> <StatusBadge status={d.new_status} />
                      </div>
                      <p className="mt-1.5 break-words">{d.justification}</p>
                      <p className="mt-1 text-xs text-subtle">{formatDateTime(d.decided_at)}</p>
                    </li>
                  ))}
                </ol>
              )}
            </section>
          </div>
        )}
      </div>
      {g && (
        <div className="flex flex-wrap gap-2 border-t border-border p-3">
          {g.status !== "reconciled" && (
            <Button size="sm" variant="primary" icon={<CheckCircle2 className="size-4" />} onClick={() => onDecide("reconciled")}>
              Aceitar
            </Button>
          )}
          {g.status !== "in_review" && (
            <Button size="sm" icon={<Eye className="size-4" />} onClick={() => onDecide("in_review")}>
              Revisar
            </Button>
          )}
          {g.status !== "rejected" && (
            <Button size="sm" icon={<Ban className="size-4" />} onClick={() => onDecide("rejected")}>
              Rejeitar
            </Button>
          )}
          {manual && (
            <Button size="sm" variant="ghost" icon={<Undo2 className="size-4" />} onClick={() => onDecide("revert")}>
              Reverter
            </Button>
          )}
          <Button
            size="sm"
            variant="ghost"
            className="ml-auto"
            icon={<Bot className="size-4" />}
            onClick={() =>
              useUi.getState().openAssistant({
                context: { run_id: runId, group_no: groupNo },
                label: `Conciliação nº ${runId} · grupo ${groupNo}`,
                prompt: "Explique este registro: o que os dados mostram, possíveis causas da situação (como hipóteses) e como investigar. Sugira também uma mensagem profissional para pedir esclarecimento.",
              })
            }
          >
            Explicar com IA
          </Button>
        </div>
      )}
    </aside>
  );
}
