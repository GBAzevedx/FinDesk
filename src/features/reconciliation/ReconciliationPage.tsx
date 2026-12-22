import { GitCompareArrows, Plus } from "lucide-react";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Card, CardHeader, PageHeader } from "@/components/ui/Card";
import { EmptyState, ErrorState, Skeleton } from "@/components/ui/States";
import { useEngineQuery } from "@/hooks/useEngineQuery";
import type { Run } from "@/services/engine/types";
import { useUi } from "@/stores/ui";
import { formatCents, formatDateTime, formatInt } from "@/utils/format";
import { NewReconWizard } from "./NewReconWizard";
import { RunDetail } from "./RunDetail";

const RUN_STATUS = {
  completed: { label: "Concluída", tone: "success" },
  running: { label: "Em andamento", tone: "info" },
  interrupted: { label: "Interrompida", tone: "warning" },
  failed: { label: "Falhou", tone: "danger" },
} as const;

export default function ReconciliationPage() {
  const params = useUi((s) => s.route.params);
  const navigate = useUi((s) => s.navigate);
  const runs = useEngineQuery<Run[]>("recon.list", params.view || params.run ? null : {});

  if (params.view === "new") return <NewReconWizard />;
  if (params.run) return <RunDetail key={params.run} runId={Number(params.run)} />;

  const data = runs.data ?? [];
  return (
    <div className="flex flex-col gap-5">
      <PageHeader
        title="Conciliação"
        description="Compare uma fonte de referência com uma fonte de confirmação e identifique divergências, pendências e duplicidades."
        actions={
          <Button variant="primary" icon={<Plus className="size-4" />} onClick={() => navigate("reconciliation", { view: "new" })}>
            Nova conciliação
          </Button>
        }
      />
      <Card className="overflow-hidden">
        <CardHeader title="Execuções" description={runs.data ? `${data.length} execução(ões) neste ambiente` : undefined} />
        {runs.error ? (
          <ErrorState error={runs.error} onRetry={runs.reload} />
        ) : runs.initialLoading ? (
          <div className="flex flex-col gap-2 p-4">
            {[0, 1, 2].map((i) => (
              <Skeleton key={i} className="h-11" />
            ))}
          </div>
        ) : data.length === 0 ? (
          <EmptyState
            icon={<GitCompareArrows />}
            title="Nenhuma conciliação executada"
            description="Importe duas planilhas e configure quais colunas representam a chave, a data e o valor."
            actions={
              <Button variant="primary" icon={<Plus className="size-4" />} onClick={() => navigate("reconciliation", { view: "new" })}>
                Nova conciliação
              </Button>
            }
          />
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-sm" aria-label="Execuções de conciliação">
              <thead className="bg-surface-2 text-xs text-muted">
                <tr>
                  <th className="w-12 px-4 py-2 text-right font-medium">Nº</th>
                  <th className="px-4 py-2 text-left font-medium">Nome</th>
                  <th className="px-4 py-2 text-left font-medium">Situação</th>
                  <th className="hidden px-4 py-2 text-right font-medium xl:table-cell">Grupos</th>
                  <th className="px-4 py-2 text-right font-medium">Conciliado</th>
                  <th className="px-4 py-2 text-right font-medium">Divergências</th>
                  <th className="hidden px-4 py-2 text-right font-medium xl:table-cell">Pendências</th>
                  <th className="px-4 py-2 text-left font-medium">Executada em</th>
                </tr>
              </thead>
              <tbody>
                {data.map((r) => (
                  <tr key={r.id} className="border-t border-border hover:bg-surface-hover">
                    <td className="px-4 py-2.5 text-right text-subtle tabular">{r.id}</td>
                    <td className="max-w-0 px-4 py-2.5">
                      <button
                        type="button"
                        onClick={() => navigate("reconciliation", { run: String(r.id) })}
                        className="block max-w-full truncate text-left font-medium hover:underline"
                        title={r.name}
                      >
                        {r.name}
                      </button>
                    </td>
                    <td className="px-4 py-2.5 whitespace-nowrap">
                      <Badge tone={RUN_STATUS[r.status].tone}>{RUN_STATUS[r.status].label}</Badge>
                    </td>
                    <td className="hidden px-4 py-2.5 text-right tabular xl:table-cell">{formatInt(r.summary.groups ?? 0)}</td>
                    <td className="px-4 py-2.5 text-right whitespace-nowrap tabular">{formatCents(r.summary.reconciled_cents ?? 0)}</td>
                    <td className={`px-4 py-2.5 text-right tabular ${r.summary.divergent_groups ? "text-danger" : ""}`}>{formatInt(r.summary.divergent_groups ?? 0)}</td>
                    <td className="hidden px-4 py-2.5 text-right tabular xl:table-cell">{formatInt(r.summary.open_groups ?? 0)}</td>
                    <td className="px-4 py-2.5 whitespace-nowrap text-muted tabular">{formatDateTime(r.created_at)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>
    </div>
  );
}
