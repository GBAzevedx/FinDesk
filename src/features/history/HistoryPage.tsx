import { CheckCircle2, CircleSlash, Clock, History, Loader2, XCircle } from "lucide-react";
import { useState } from "react";
import { Pagination } from "@/components/data/VirtualTable";
import { Card, PageHeader } from "@/components/ui/Card";
import { Select } from "@/components/ui/Field";
import { EmptyState, ErrorState, Skeleton } from "@/components/ui/States";
import { useEngineQuery } from "@/hooks/useEngineQuery";
import type { Operation } from "@/services/engine/types";
import { useUi } from "@/stores/ui";
import { formatDateTime } from "@/utils/format";

const PAGE = 50;

const KINDS: { value: string; label: string }[] = [
  { value: "", label: "Todas as operações" },
  { value: "import", label: "Importações" },
  { value: "reconciliation", label: "Conciliações" },
  { value: "decision", label: "Decisões manuais" },
  { value: "export", label: "Exportações" },
  { value: "sheets", label: "Planilhas" },
  { value: "documents", label: "Documentos" },
  { value: "transactions_sync", label: "Transações" },
  { value: "expense_import", label: "Despesas" },
  { value: "benefit_import", label: "Benefícios" },
  { value: "automation", label: "Automações" },
  { value: "backup", label: "Backups" },
  { value: "restore", label: "Restaurações" },
  { value: "demo", label: "Demonstração" },
];

const STATUS = {
  completed: { label: "Concluída", icon: CheckCircle2, cls: "text-success" },
  running: { label: "Em andamento", icon: Loader2, cls: "text-info" },
  failed: { label: "Falhou", icon: XCircle, cls: "text-danger" },
  cancelled: { label: "Cancelada", icon: CircleSlash, cls: "text-muted" },
  interrupted: { label: "Interrompida", icon: Clock, cls: "text-warning" },
} as const;

function duration(op: Operation): string {
  if (!op.finished_at) return "—";
  const ms = new Date(op.finished_at).getTime() - new Date(op.started_at).getTime();
  if (!Number.isFinite(ms) || ms < 0) return "—";
  if (ms < 1000) return "< 1 s";
  if (ms < 60_000) return `${(ms / 1000).toFixed(1).replace(".", ",")} s`;
  return `${Math.floor(ms / 60_000)} min ${Math.round((ms % 60_000) / 1000)} s`;
}

export default function HistoryPage() {
  const [kind, setKind] = useState("");
  const [offset, setOffset] = useState(0);
  const navigate = useUi((s) => s.navigate);
  const q = useEngineQuery<{ total: number; items: Operation[] }>("history.list", { kind: kind || null, offset, limit: PAGE });
  const items = q.data?.items ?? [];

  const open = (op: Operation) => {
    if (op.ref_id === null || op.status !== "completed") return;
    if (op.kind === "reconciliation" || op.kind === "decision" || op.kind === "demo") navigate("reconciliation", { run: String(op.ref_id) });
    else if (op.kind === "import") navigate("spreadsheets", { dataset: String(op.ref_id) });
  };

  return (
    <div className="flex flex-col gap-5">
      <PageHeader
        title="Histórico"
        description="Registro local de importações, conciliações, decisões e exportações deste ambiente."
        actions={
          <Select
            aria-label="Filtrar por tipo de operação"
            value={kind}
            onChange={(e) => {
              setKind(e.target.value);
              setOffset(0);
            }}
            className="w-56"
          >
            {KINDS.map((k) => (
              <option key={k.value} value={k.value}>
                {k.label}
              </option>
            ))}
          </Select>
        }
      />
      <Card className="overflow-hidden">
        {q.error ? (
          <ErrorState error={q.error} onRetry={q.reload} />
        ) : q.initialLoading ? (
          <div className="flex flex-col gap-2 p-4">
            {Array.from({ length: 6 }, (_, i) => (
              <Skeleton key={i} className="h-10" />
            ))}
          </div>
        ) : items.length === 0 ? (
          <EmptyState icon={<History />} title="Nenhuma operação registrada" description="As operações aparecerão aqui conforme você usar o FinDesk." />
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full min-w-[720px] text-sm">
              <thead className="bg-surface-2 text-xs text-muted">
                <tr>
                  <th className="px-4 py-2 text-left font-medium">Operação</th>
                  <th className="px-4 py-2 text-left font-medium">Situação</th>
                  <th className="px-4 py-2 text-left font-medium">Início</th>
                  <th className="px-4 py-2 text-right font-medium">Duração</th>
                </tr>
              </thead>
              <tbody>
                {items.map((op) => {
                  const st = STATUS[op.status];
                  const linkable = op.ref_id !== null && op.status === "completed" && ["reconciliation", "decision", "demo", "import"].includes(op.kind);
                  return (
                    <tr key={op.id} className="border-t border-border">
                      <td className="max-w-[480px] px-4 py-2.5">
                        {linkable ? (
                          <button type="button" onClick={() => open(op)} className="block max-w-full truncate text-left font-medium hover:underline" title={op.title}>
                            {op.title}
                          </button>
                        ) : (
                          <span className="block truncate font-medium" title={op.title}>
                            {op.title}
                          </span>
                        )}
                      </td>
                      <td className="px-4 py-2.5">
                        <span className="inline-flex items-center gap-1.5">
                          <st.icon className={`size-4 ${st.cls}`} aria-hidden />
                          {st.label}
                        </span>
                      </td>
                      <td className="px-4 py-2.5 text-muted tabular">{formatDateTime(op.started_at)}</td>
                      <td className="px-4 py-2.5 text-right text-muted tabular">{duration(op)}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
        <Pagination offset={offset} limit={PAGE} total={q.data?.total ?? 0} onChange={setOffset} />
      </Card>
    </div>
  );
}
