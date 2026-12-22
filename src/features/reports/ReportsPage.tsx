import { FileBarChart2, FileSpreadsheet, FileText, FileType2 } from "lucide-react";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Card, CardHeader, PageHeader } from "@/components/ui/Card";
import { EmptyState, ErrorState, Skeleton } from "@/components/ui/States";
import { ExportMenu } from "@/features/reconciliation/ExportMenu";
import { useEngineQuery } from "@/hooks/useEngineQuery";
import type { ExportRecord, Run } from "@/services/engine/types";
import { useUi } from "@/stores/ui";
import { formatBytes, formatCents, formatDateTime, formatInt } from "@/utils/format";

const KIND_META = {
  xlsx: { label: "Excel (XLSX)", icon: FileSpreadsheet },
  pdf: { label: "PDF", icon: FileText },
  csv: { label: "CSV", icon: FileType2 },
} as const;

function Rows({ n }: { n: number }) {
  return (
    <div className="flex flex-col gap-2 p-4">
      {Array.from({ length: n }, (_, i) => (
        <Skeleton key={i} className="h-10" />
      ))}
    </div>
  );
}

export default function ReportsPage() {
  const navigate = useUi((s) => s.navigate);
  const runs = useEngineQuery<Run[]>("recon.list", {});
  const exports = useEngineQuery<ExportRecord[]>("export.list", {});
  const completed = (runs.data ?? []).filter((r) => r.status === "completed");

  return (
    <div className="flex flex-col gap-5">
      <PageHeader
        title="Relatórios"
        description="Gere relatórios de conciliação em Excel, PDF ou CSV. Cada exportação cria um arquivo novo; depois de gravado, o arquivo é reaberto e as contagens e somas são conferidas com o banco."
      />

      <Card className="overflow-hidden">
        <CardHeader title="Conciliações disponíveis" description="Escolha o formato do relatório para cada execução concluída." />
        {runs.error ? (
          <ErrorState error={runs.error} onRetry={runs.reload} compact />
        ) : runs.initialLoading ? (
          <Rows n={3} />
        ) : completed.length === 0 ? (
          <EmptyState
            icon={<FileBarChart2 />}
            title="Nenhuma conciliação concluída"
            description="Execute uma conciliação para gerar relatórios."
            actions={
              <Button variant="primary" onClick={() => navigate("reconciliation", { view: "new" })}>
                Nova conciliação
              </Button>
            }
          />
        ) : (
          <ul className="divide-y divide-border">
            {completed.map((r) => (
              <li key={r.id} className="flex flex-wrap items-center gap-x-4 gap-y-2 px-4 py-3">
                <div className="min-w-0 flex-1">
                  <button type="button" onClick={() => navigate("reconciliation", { run: String(r.id) })} className="block max-w-full truncate text-left font-medium hover:underline" title={r.name}>
                    {r.name}
                  </button>
                  <div className="text-xs text-muted tabular">
                    nº {r.id} · {formatDateTime(r.created_at)} · {formatInt(r.summary.groups)} grupos · {formatCents(r.summary.reconciled_cents)} conciliados
                  </div>
                </div>
                {r.summary.divergent_groups > 0 && <Badge tone="danger">{formatInt(r.summary.divergent_groups)} divergência(s)</Badge>}
                <ExportMenu runId={r.id} runName={r.name} />
              </li>
            ))}
          </ul>
        )}
      </Card>

      <Card className="overflow-hidden">
        <CardHeader title="Relatórios gerados" description="Registro das exportações deste ambiente. Os arquivos ficam no local escolhido na gravação." />
        {exports.error ? (
          <ErrorState error={exports.error} onRetry={exports.reload} compact />
        ) : exports.initialLoading ? (
          <Rows n={3} />
        ) : (exports.data ?? []).length === 0 ? (
          <p className="px-4 py-8 text-center text-sm text-muted">Nenhum relatório gerado ainda.</p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full min-w-[640px] text-sm">
              <thead className="bg-surface-2 text-xs text-muted">
                <tr>
                  <th className="px-4 py-2 text-left font-medium">Arquivo</th>
                  <th className="px-4 py-2 text-left font-medium">Formato</th>
                  <th className="px-4 py-2 text-left font-medium">Conciliação</th>
                  <th className="px-4 py-2 text-right font-medium">Tamanho</th>
                  <th className="px-4 py-2 text-left font-medium">Gerado em</th>
                </tr>
              </thead>
              <tbody>
                {(exports.data ?? []).map((e) => {
                  const meta = KIND_META[e.kind];
                  return (
                    <tr key={e.id} className="border-t border-border">
                      <td className="max-w-[320px] truncate px-4 py-2 font-medium" title={e.file_name}>
                        {e.file_name}
                      </td>
                      <td className="px-4 py-2">
                        <span className="inline-flex items-center gap-1.5 text-muted">
                          <meta.icon className="size-4" aria-hidden />
                          {meta.label}
                        </span>
                      </td>
                      <td className="max-w-[260px] truncate px-4 py-2 text-muted" title={e.run_name ?? undefined}>
                        {e.run_name ?? "—"}
                      </td>
                      <td className="px-4 py-2 text-right tabular">{formatBytes(e.byte_size)}</td>
                      <td className="px-4 py-2 text-muted tabular">{formatDateTime(e.created_at)}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </Card>
    </div>
  );
}
