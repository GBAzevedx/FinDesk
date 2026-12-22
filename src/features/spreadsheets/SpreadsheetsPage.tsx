import { ArrowLeft, Bot, FileSpreadsheet, GitCompareArrows, Upload } from "lucide-react";
import { useState } from "react";
import { Pagination, VirtualTable } from "@/components/data/VirtualTable";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Card, CardHeader, PageHeader } from "@/components/ui/Card";
import { EmptyState, ErrorState, Skeleton } from "@/components/ui/States";
import { useEngineQuery } from "@/hooks/useEngineQuery";
import type { Dataset, DatasetRows } from "@/services/engine/types";
import { useUi } from "@/stores/ui";
import { formatDateTime, formatInt } from "@/utils/format";

const PAGE = 500;

function DatasetDetail({ id }: { id: number }) {
  const navigate = useUi((s) => s.navigate);
  const openAssistant = useUi((s) => s.openAssistant);
  const [offset, setOffset] = useState(0);
  const meta = useEngineQuery<Dataset[]>("dataset.list", {});
  const rows = useEngineQuery<DatasetRows>("dataset.rows", { dataset_id: id, offset, limit: PAGE });
  const ds = meta.data?.find((d) => d.id === id);

  const columns =
    rows.data?.columns.map((c, i) => ({
      key: `c${i}`,
      header: c,
      // Largura pelo conteúdo (cabeçalho + amostra de 200 linhas), limitada a 360 px; o restante vira tooltip.
      width: Math.min(360, Math.max(96, 32 + 7.5 * Math.max(c.length, ...rows.data!.rows.slice(0, 200).map((r) => (r.cells[i] ?? "").length)))),
      render: (r: { index: number; cells: string[] }) => <span className="truncate">{r.cells[i] || <span className="text-subtle">—</span>}</span>,
      title: (r: { index: number; cells: string[] }) => r.cells[i],
    })) ?? [];

  return (
    <div className="flex flex-col gap-5">
      <PageHeader
        title={ds?.name ?? `Conjunto nº ${id}`}
        description={ds ? `${ds.source_name} · ${formatInt(ds.row_count)} linhas · ${ds.columns.length} colunas · importado em ${formatDateTime(ds.imported_at)}` : undefined}
        actions={
          <>
            <Button variant="ghost" icon={<ArrowLeft className="size-4" />} onClick={() => navigate("spreadsheets")}>
              Voltar
            </Button>
            <Button
              icon={<Bot className="size-4" />}
              onClick={() =>
                openAssistant({
                  context: { dataset_id: id },
                  label: ds?.name ?? `Planilha nº ${id}`,
                  prompt: "Analise esta planilha: totais, médias, duplicidades e campos vazios. Aponte o que merece atenção.",
                })
              }
            >
              Analisar com IA
            </Button>
            <Button variant="primary" icon={<GitCompareArrows className="size-4" />} onClick={() => navigate("reconciliation", { view: "new", left: String(id) })}>
              Usar em conciliação
            </Button>
          </>
        }
      />
      {ds && ds.warnings.filter((w) => w.code !== "xlsx_values_only").length > 0 && (
        <Card className="p-3">
          <ul className="flex flex-col gap-1 text-sm text-muted">
            {ds.warnings
              .filter((w) => w.code !== "xlsx_values_only")
              .map((w, i) => (
                <li key={i}>• {w.message}</li>
              ))}
          </ul>
        </Card>
      )}
      <Card className="overflow-hidden">
        {rows.error ? (
          <ErrorState error={rows.error} onRetry={rows.reload} />
        ) : rows.initialLoading ? (
          <div className="p-4">
            <Skeleton className="h-[60vh]" />
          </div>
        ) : (
          <>
            <VirtualTable
              ariaLabel="Linhas do conjunto de dados"
              columns={[{ key: "idx", header: "#", width: 64, align: "right", render: (r) => <span className="text-subtle">{r.index + 1}</span> }, ...columns]}
              rows={rows.data?.rows ?? []}
              rowKey={(r) => r.index}
              rowHeight={36}
              height="calc(100vh - 290px)"
              empty={<EmptyState title="Sem linhas" description="Este conjunto não possui linhas de dados." />}
            />
            <Pagination offset={offset} limit={PAGE} total={rows.data?.total ?? 0} onChange={setOffset} />
          </>
        )}
      </Card>
    </div>
  );
}

export default function SpreadsheetsPage() {
  const params = useUi((s) => s.route.params);
  const navigate = useUi((s) => s.navigate);
  const setImportOpen = useUi((s) => s.setImportOpen);
  const list = useEngineQuery<Dataset[]>("dataset.list", {});

  if (params.dataset) return <DatasetDetail id={Number(params.dataset)} />;

  const data = list.data ?? [];
  return (
    <div className="flex flex-col gap-5">
      <PageHeader
        title="Planilhas"
        description="Importe arquivos CSV, TSV e XLSX. Os originais nunca são alterados; uma cópia dos dados é guardada no banco local."
        actions={
          <Button variant="primary" icon={<Upload className="size-4" />} onClick={() => setImportOpen(true)}>
            Importar planilha
          </Button>
        }
      />
      <Card className="overflow-hidden">
        <CardHeader title="Conjuntos de dados importados" description={list.data ? `${data.length} conjunto(s) neste ambiente` : undefined} />
        {list.error ? (
          <ErrorState error={list.error} onRetry={list.reload} />
        ) : list.initialLoading ? (
          <div className="flex flex-col gap-2 p-4">
            {[0, 1, 2, 3].map((i) => (
              <Skeleton key={i} className="h-10" />
            ))}
          </div>
        ) : data.length === 0 ? (
          <EmptyState
            icon={<FileSpreadsheet />}
            title="Nenhuma planilha importada"
            description="Comece importando o relatório do seu sistema e o extrato ou arquivo de repasses que deseja conferir."
            actions={
              <Button variant="primary" icon={<Upload className="size-4" />} onClick={() => setImportOpen(true)}>
                Importar planilha
              </Button>
            }
          />
        ) : (
          <VirtualTable
            ariaLabel="Conjuntos de dados"
            rows={data}
            rowKey={(d) => d.id}
            height={Math.min(data.length * 44 + 40, 640)}
            rowHeight={44}
            onRowClick={(d) => navigate("spreadsheets", { dataset: String(d.id) })}
            columns={[
              { key: "id", header: "Nº", width: 64, align: "right", render: (d) => <span className="text-subtle">{d.id}</span> },
              {
                key: "name",
                header: "Nome",
                width: 300,
                render: (d) => <span className="truncate font-medium">{d.name}</span>,
                title: (d) => d.name,
              },
              { key: "src", header: "Arquivo de origem", width: 260, render: (d) => <span className="truncate text-muted">{d.source_name}</span>, title: (d) => d.source_name },
              {
                key: "kind",
                header: "Tipo",
                width: 110,
                render: (d) => <Badge tone={d.source_kind === "demo" ? "warning" : "neutral"}>{d.source_kind === "demo" ? "Fictício" : d.source_kind.toUpperCase()}</Badge>,
              },
              { key: "rows", header: "Linhas", width: 110, align: "right", render: (d) => formatInt(d.row_count) },
              { key: "cols", header: "Colunas", width: 90, align: "right", render: (d) => d.columns.length },
              { key: "at", header: "Importado em", width: 170, render: (d) => <span className="text-muted tabular">{formatDateTime(d.imported_at)}</span> },
            ]}
          />
        )}
      </Card>
    </div>
  );
}
