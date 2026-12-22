import { Ban, Bot, CheckCircle2, Eye, FileText, MessageSquarePlus, Undo2, X } from "lucide-react";
import { useState } from "react";
import { useUi } from "@/stores/ui";
import { Button } from "@/components/ui/Button";
import { Field, Textarea } from "@/components/ui/Field";
import { ErrorState, Skeleton } from "@/components/ui/States";
import { useEngineQuery } from "@/hooks/useEngineQuery";
import { call, EngineError } from "@/services/engine/client";
import { cx } from "@/utils/cx";
import { formatCents, formatDate, formatDateTime } from "@/utils/format";
import type { DecisionKind } from "./DecisionDialog";
import { columnRoles, NOTE_MAX, type ReconGroupDetail, type SourceInfo } from "./reconModel";
import { ReconStatusBadge } from "./ReconStatusBadge";

function RowsTable({
  title,
  source,
  columns,
  rows,
  mapping,
  empty,
}: {
  title: string;
  source?: SourceInfo;
  columns: string[];
  rows: { index: number; line?: number; cells: string[] }[];
  mapping?: Record<string, string>;
  empty: string;
}) {
  const roles = columnRoles(mapping);
  return (
    <section className="min-w-0">
      <h4 className="mb-1 text-xs font-semibold tracking-wide text-subtle uppercase">
        {title} <span className="font-normal normal-case">({rows.length})</span>
      </h4>
      {source && (
        <p className="mb-1.5 flex items-center gap-1.5 truncate text-xs text-muted" title={source.source_name ?? source.name}>
          <FileText className="size-3.5 shrink-0" aria-hidden />
          <span className="truncate">{source.source_name ?? source.name}</span>
        </p>
      )}
      {rows.length === 0 ? (
        <p className="rounded-md border border-dashed border-border px-3 py-4 text-center text-sm text-muted">{empty}</p>
      ) : (
        <div className="overflow-auto rounded-md border border-border">
          <table className="w-full border-separate border-spacing-0 text-sm">
            <tbody>
              <tr>
                <th scope="row" className="border-b border-border bg-surface-2 px-2.5 py-1.5 text-left text-xs font-medium text-subtle">
                  Linha no arquivo{source && !source.exact_lines ? " (aprox.)" : ""}
                </th>
                {rows.map((r) => (
                  <td key={r.index} className="border-b border-l border-border px-2.5 py-1.5 text-xs text-subtle tabular">
                    {r.line ?? r.index + 1}
                  </td>
                ))}
              </tr>
              {columns.map((c, ci) => {
                const used = roles.get(c);
                return (
                  <tr key={c}>
                    <th scope="row" className="w-[40%] max-w-[160px] border-b border-border bg-surface-2 px-2.5 py-1.5 text-left text-xs font-medium text-muted" title={c}>
                      <span className="block truncate">{c}</span>
                      {used && <span className="block truncate text-[11px] font-normal text-primary">usada como {used.join(", ").toLowerCase()}</span>}
                    </th>
                    {rows.map((r) => (
                      <td key={r.index} className={cx("max-w-[200px] truncate border-b border-l border-border px-2.5 py-1.5 tabular", used && "font-medium")} title={r.cells[ci]}>
                        {r.cells[ci] || <span className="text-subtle">—</span>}
                      </td>
                    ))}
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
      {source && !source.exact_lines && rows.length > 0 && (
        <p className="mt-1 text-xs text-subtle">Linhas vazias foram ignoradas na importação: o número da linha pode estar deslocado.</p>
      )}
    </section>
  );
}

function NoteForm({ runId, groupNo, onSaved }: { runId: number; groupNo: number; onSaved: () => void }) {
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const toast = useUi((s) => s.toast);
  const submit = async () => {
    const note = text.trim();
    if (!note) {
      setError("Escreva a observação antes de salvar.");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      await call("recon.note.add", { run_id: runId, group_no: groupNo, note });
      setText("");
      toast({ tone: "success", title: "Observação registrada", description: "Observações não podem ser editadas nem apagadas." });
      onSaved();
    } catch (e) {
      setError((e as EngineError).message);
    } finally {
      setBusy(false);
    }
  };
  return (
    <div className="flex flex-col gap-2">
      <Field label="Nova observação" hint={`${text.length}/${NOTE_MAX} · fica registrada com data e hora`} error={error}>
        {(id, d) => <Textarea id={id} aria-describedby={d} rows={3} maxLength={NOTE_MAX} value={text} onChange={(e) => setText(e.target.value)} />}
      </Field>
      <Button size="sm" icon={<MessageSquarePlus className="size-4" />} onClick={submit} loading={busy} disabled={!text.trim()} className="self-start">
        Adicionar observação
      </Button>
    </div>
  );
}

export function GroupPanel({ runId, groupNo, onClose, onDecide }: { runId: number; groupNo: number; onClose: () => void; onDecide: (k: DecisionKind) => void }) {
  const q = useEngineQuery<ReconGroupDetail>("recon.group", { run_id: runId, group_no: groupNo });
  const g = q.data;
  const manual = g && g.status !== g.computed_status;
  const composition: [string, number | null | undefined][] = g
    ? [
        ["Bruto", g.gross_cents],
        ["Desconto", g.discount_cents],
        ["Taxa", g.fee_cents],
        ["Estorno", g.reversal_cents],
      ]
    : [];
  const hasComposition = composition.some(([, v]) => v !== null && v !== undefined);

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
                <ReconStatusBadge status={g.status} />
                {manual && (
                  <span className="text-xs text-muted">
                    calculado: <ReconStatusBadge status={g.computed_status} className="ml-1" />
                  </span>
                )}
              </div>
              <p className="text-sm text-muted">{g.reason_label}</p>
              <p className="text-xs text-subtle">
                {g.rule_label && <>Regra aplicada: {g.rule_label}</>}
                {g.rule_label && g.confidence && " · "}
                {g.confidence && <>Confiança da correspondência: {{ alta: "alta", media: "média", baixa: "baixa" }[g.confidence]}</>}
              </p>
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
              {hasComposition &&
                composition.map(([k, v]) => (
                  <div key={k} className="min-w-0">
                    <dt className="text-xs text-muted">{k}</dt>
                    <dd className="truncate text-sm tabular">{v === null || v === undefined ? "—" : formatCents(v)}</dd>
                  </div>
                ))}
            </dl>
            {hasComposition && <p className="-mt-3 text-xs text-subtle">Esperado = bruto − desconto − taxa − estorno · Diferença = recebido − esperado</p>}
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
            {g.explanation && g.explanation.length > 0 && (
              <section>
                <h4 className="mb-1.5 text-xs font-semibold tracking-wide text-subtle uppercase">Por que esta situação</h4>
                <ul className="flex list-disc flex-col gap-1 rounded-md bg-surface-2 py-2.5 pr-3 pl-7 text-sm">
                  {g.explanation.map((line, i) => (
                    <li key={i}>{line}</li>
                  ))}
                </ul>
              </section>
            )}
            <RowsTable
              title="Fonte de referência"
              source={g.left_source}
              columns={g.left_columns}
              rows={g.left_rows}
              mapping={g.left_mapping}
              empty="Nenhum registro na fonte de referência."
            />
            <RowsTable
              title="Fonte de confirmação"
              source={g.right_source}
              columns={g.right_columns}
              rows={g.right_rows}
              mapping={g.right_mapping}
              empty="Nenhum registro correspondente na fonte de confirmação."
            />
            <section>
              <h4 className="mb-1.5 text-xs font-semibold tracking-wide text-subtle uppercase">Histórico de decisões</h4>
              {g.decisions.length === 0 ? (
                <p className="text-sm text-muted">Nenhuma decisão manual.</p>
              ) : (
                <ol className="flex flex-col gap-2">
                  {g.decisions.map((d, i) => (
                    <li key={i} className="rounded-md border border-border p-2.5 text-sm">
                      <div className="flex flex-wrap items-center gap-1.5">
                        <ReconStatusBadge status={d.previous_status} /> <span className="text-subtle">→</span> <ReconStatusBadge status={d.new_status} />
                      </div>
                      <p className="mt-1.5 break-words">{d.justification}</p>
                      <p className="mt-1 text-xs text-subtle">{formatDateTime(d.decided_at)}</p>
                    </li>
                  ))}
                </ol>
              )}
            </section>
            {g.notes !== undefined && (
              <section className="flex flex-col gap-2">
                <h4 className="text-xs font-semibold tracking-wide text-subtle uppercase">Observações</h4>
                {g.notes.length === 0 ? (
                  <p className="text-sm text-muted">Nenhuma observação.</p>
                ) : (
                  <ol className="flex flex-col gap-2">
                    {g.notes.map((n, i) => (
                      <li key={i} className="rounded-md border border-border p-2.5 text-sm">
                        <p className="break-words whitespace-pre-wrap">{n.note}</p>
                        <p className="mt-1 text-xs text-subtle">{formatDateTime(n.created_at)}</p>
                      </li>
                    ))}
                  </ol>
                )}
                <NoteForm runId={runId} groupNo={groupNo} onSaved={q.reload} />
              </section>
            )}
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
