import { ArrowLeft, Bot, Download, FileSpreadsheet, GitCompareArrows, Trash2, Upload, Wrench } from "lucide-react";
import { useState } from "react";
import { Pagination, VirtualTable } from "@/components/data/VirtualTable";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Card, CardHeader, PageHeader } from "@/components/ui/Card";
import { Dialog } from "@/components/ui/Dialog";
import { EmptyState, ErrorState, Skeleton } from "@/components/ui/States";
import { useEngineQuery } from "@/hooks/useEngineQuery";
import { call, type EngineError } from "@/services/engine/client";
import type { DatasetRows } from "@/services/engine/types";
import { useUi } from "@/stores/ui";
import { formatDateTime, formatInt } from "@/utils/format";
import { toolLabel } from "./tools/catalog";
import { ExportDialog } from "./tools/FileTools";
import { ToolsHub } from "./tools/ToolsHub";
import type { SheetDataset } from "./tools/types";

const PAGE = 500;
const NUMERIC_TYPES = new Set(["money", "percent", "number", "integer"]);

/** Exclui um conjunto derivado (resultado de ferramenta). Importados não podem ser excluídos aqui. */
function DeleteDerived({ ds, onDone }: { ds: SheetDataset; onDone: () => void }) {
  const toast = useUi((s) => s.toast);
  const bumpData = useUi((s) => s.bumpData);
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const run = async () => {
    setBusy(true);
    try {
      await call("sheets.dataset.delete", { dataset_id: ds.id });
      toast({ tone: "success", title: "Conjunto derivado excluído", description: ds.name });
      setOpen(false);
      bumpData();
      onDone();
    } catch (e) {
      toast({ tone: "error", title: "Não foi possível excluir", description: (e as EngineError).message });
    } finally {
      setBusy(false);
    }
  };
  return (
    <>
      <Button variant="ghost" icon={<Trash2 className="size-4" />} onClick={() => setOpen(true)}>
        Excluir
      </Button>
      <Dialog
        open={open}
        onOpenChange={setOpen}
        dismissible={!busy}
        size="sm"
        title="Excluir conjunto derivado?"
        description={`“${ds.name}” e suas ${formatInt(ds.row_count)} linhas serão removidos do banco local. Esta ação não pode ser desfeita. Os conjuntos de origem e os arquivos originais não são afetados.`}
        footer={
          <>
            <Button variant="ghost" onClick={() => setOpen(false)} disabled={busy}>
              Cancelar
            </Button>
            <Button variant="danger" loading={busy} onClick={() => void run()}>
              Excluir definitivamente
            </Button>
          </>
        }
      />
    </>
  );
}

function DatasetDetail({ id }: { id: number }) {
  const navigate = useUi((s) => s.navigate);
  const openAssistant = useUi((s) => s.openAssistant);
  const [offset, setOffset] = useState(0);
  const [toolsOpen, setToolsOpen] = useState(false);
  const [exportOpen, setExportOpen] = useState(false);
  const meta = useEngineQuery<SheetDataset[]>("dataset.list", {});
  const rows = useEngineQuery<DatasetRows & { column_types?: Record<string, string> }>("dataset.rows", { dataset_id: id, offset, limit: PAGE });
  const ds = meta.data?.find((d) => d.id === id);
  const types = rows.data?.column_types ?? {};
  const parents = ds?.parent_ids?.map((pid) => meta.data?.find((d) => d.id === pid)?.name ?? `nº ${pid}`) ?? [];

  const columns =
    rows.data?.columns.map((c, i) => ({
      key: `c${i}`,
      header: c,
      // Largura pelo conteúdo (cabeçalho + amostra de 200 linhas), limitada a 360 px; o restante vira tooltip.
      width: Math.min(360, Math.max(96, 32 + 7.5 * Math.max(c.length, ...rows.data!.rows.slice(0, 200).map((r) => (r.cells[i] ?? "").length)))),
      align: NUMERIC_TYPES.has(types[c] ?? "") ? ("right" as const) : ("left" as const),
      render: (r: { index: number; cells: string[] }) => (
        <span className={NUMERIC_TYPES.has(types[c] ?? "") || types[c] === "date" ? "truncate whitespace-nowrap tabular" : "truncate"}>{r.cells[i] || <span className="text-subtle">—</span>}</span>
      ),
      title: (r: { index: number; cells: string[] }) => r.cells[i],
    })) ?? [];

  return (
    <div className="flex flex-col gap-5">
      <PageHeader
        title={ds?.name ?? `Conjunto nº ${id}`}
        description={
          ds
            ? ds.origin === "derived"
              ? `Resultado de “${toolLabel(ds.operation ?? "")}” sobre ${parents.join(", ")} · ${formatInt(ds.row_count)} linhas · ${ds.columns.length} colunas · gerado em ${formatDateTime(ds.imported_at)}`
              : `${ds.source_name} · ${formatInt(ds.row_count)} linhas · ${ds.columns.length} colunas · importado em ${formatDateTime(ds.imported_at)}`
            : undefined
        }
        actions={
          <>
            <Button variant="ghost" icon={<ArrowLeft className="size-4" />} onClick={() => navigate("spreadsheets")}>
              Voltar
            </Button>
            {ds?.origin === "derived" && <DeleteDerived ds={ds} onDone={() => navigate("spreadsheets")} />}
            <Button icon={<Download className="size-4" />} onClick={() => setExportOpen(true)}>
              Exportar
            </Button>
            <Button icon={<Wrench className="size-4" />} aria-expanded={toolsOpen} onClick={() => setToolsOpen((v) => !v)}>
              Ferramentas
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
      <ExportDialog open={exportOpen} onOpenChange={setExportOpen} initialDataset={id} />
      {toolsOpen && <ToolsHub datasetId={id} />}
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
  const list = useEngineQuery<SheetDataset[]>("dataset.list", {});

  if (params.dataset) return <DatasetDetail id={Number(params.dataset)} />;

  const data = list.data ?? [];
  return (
    <div className="flex flex-col gap-5">
      <PageHeader
        title="Planilhas"
        description="Importe arquivos CSV, TSV e XLSX e trate-os com as ferramentas abaixo. Os originais nunca são alterados; uma cópia dos dados é guardada no banco local."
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
              {
                key: "origin",
                header: "Origem",
                width: 220,
                render: (d) =>
                  d.origin === "derived" ? (
                    <Badge tone="info" className="truncate">
                      Derivado · {toolLabel(d.operation ?? "")}
                    </Badge>
                  ) : (
                    <span className="text-muted">Importado</span>
                  ),
                title: (d) => (d.origin === "derived" ? `Gerado por ${toolLabel(d.operation ?? "")}` : undefined),
              },
              { key: "rows", header: "Linhas", width: 110, align: "right", render: (d) => formatInt(d.row_count) },
              { key: "cols", header: "Colunas", width: 90, align: "right", render: (d) => d.columns.length },
              { key: "at", header: "Importado em", width: 170, render: (d) => <span className="text-muted tabular">{formatDateTime(d.imported_at)}</span> },
            ]}
          />
        )}
      </Card>
      {data.length > 0 && <ToolsHub />}
    </div>
  );
}
