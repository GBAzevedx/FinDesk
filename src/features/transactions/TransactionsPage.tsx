import { Copy, Database, Info, List, Plus, X } from "lucide-react";
import { useCallback, useEffect, useMemo, useState } from "react";
import { type Column, Pagination, VirtualTable } from "@/components/data/VirtualTable";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Card, PageHeader } from "@/components/ui/Card";
import { EmptyState, ErrorState, Skeleton } from "@/components/ui/States";
import { useEngineQuery } from "@/hooks/useEngineQuery";
import { cx } from "@/utils/cx";
import { formatCents, formatDate, formatInt, parseCentsInput } from "@/utils/format";
import { copyText, DetailPanel } from "./DetailPanel";
import { FiltersBar } from "./FiltersBar";
import { KpiStrip } from "./KpiStrip";
import { ALL_COLUMNS, buildFilters, COLUMN_LABELS, type ColumnId, EMPTY_FILTERS, type FilterState, loadHiddenColumns, rowsToTsv, saveHiddenColumns } from "./logic";
import { MultiSelect } from "./MultiSelect";
import { ReconBadge } from "./ReconBadge";
import { SourcesView } from "./SourcesView";
import { TxExportMenu } from "./TxExportMenu";
import type { TxFacets, TxPage, TxRow, TxSortKey, TxSummary } from "./types";

const PAGE = 200;
const MAX_SELECTION = 10_000;

function useDebounced<T>(value: T, ms = 300): T {
  const [v, setV] = useState(value);
  useEffect(() => {
    const t = setTimeout(() => setV(value), ms);
    return () => clearTimeout(t);
  }, [value, ms]);
  return v;
}

const SORT_OF: Partial<Record<ColumnId, TxSortKey>> = {
  date: "date",
  identifier: "identifier",
  merchant: "merchant",
  category: "category",
  status: "status",
  recon_status: "recon_status",
  amount: "amount",
  net: "net",
  source: "source",
  row: "row",
};

function money(cents: number | null, reversal: boolean) {
  if (cents === null) return <span className="text-subtle">—</span>;
  return <span className={cx(reversal && "text-muted line-through decoration-1")}>{formatCents(cents)}</span>;
}

function text(v: string | null) {
  return v ? <span className="truncate">{v}</span> : <span className="text-subtle">—</span>;
}

const COLUMN_DEFS: Record<ColumnId, Column<TxRow>> = {
  date: { key: "date", header: COLUMN_LABELS.date, width: 112, sortable: true, render: (r) => <span className="tabular">{formatDate(r.date)}</span>, title: (r) => (r.time ? `${formatDate(r.date)} ${r.time}` : undefined) },
  identifier: { key: "identifier", header: COLUMN_LABELS.identifier, width: 170, sortable: true, render: (r) => text(r.identifier), title: (r) => r.identifier ?? undefined },
  merchant: { key: "merchant", header: COLUMN_LABELS.merchant, width: 220, sortable: true, render: (r) => text(r.merchant), title: (r) => r.merchant ?? undefined },
  category: { key: "category", header: COLUMN_LABELS.category, width: 150, sortable: true, render: (r) => text(r.category), title: (r) => r.category ?? undefined },
  status: {
    key: "status",
    header: COLUMN_LABELS.status,
    width: 150,
    sortable: true,
    render: (r) => (
      <span className="flex min-w-0 items-center gap-1.5">
        {text(r.status)}
        {r.kind === "reversal" && <Badge tone="neutral">Estorno</Badge>}
      </span>
    ),
    title: (r) => r.status ?? undefined,
  },
  recon_status: { key: "recon_status", header: COLUMN_LABELS.recon_status, width: 170, sortable: true, render: (r) => <ReconBadge status={r.recon_status} label={r.recon_status_label} /> },
  amount: { key: "amount", header: COLUMN_LABELS.amount, width: 140, align: "right", sortable: true, render: (r) => money(r.amount_cents, r.kind === "reversal") },
  fee: { key: "fee", header: COLUMN_LABELS.fee, width: 120, align: "right", render: (r) => money(r.fee_cents, false) },
  net: { key: "net", header: COLUMN_LABELS.net, width: 140, align: "right", sortable: true, render: (r) => money(r.effective_cents, r.kind === "reversal"), title: (r) => (r.fee_mismatch ? "Bruto − taxa difere do líquido informado; prevalece o líquido." : undefined) },
  source: { key: "source", header: COLUMN_LABELS.source, width: 170, sortable: true, render: (r) => text(r.source_name), title: (r) => r.source_name },
  row: { key: "row", header: COLUMN_LABELS.row, width: 90, align: "right", sortable: true, render: (r) => <span className="tabular">{formatInt(r.row_index + 1)}</span> },
};

type Tab = "transactions" | "sources";

export default function TransactionsPage() {
  const [tab, setTab] = useState<Tab>("transactions");
  const [addOpen, setAddOpen] = useState(false);
  const [fs, setFs] = useState<FilterState>(EMPTY_FILTERS);
  const search = useDebounced(fs.search);
  const [sort, setSort] = useState<{ key: string; desc: boolean }>({ key: "date", desc: true });
  const [offset, setOffset] = useState(0);
  const [selected, setSelected] = useState<Map<number, TxRow>>(new Map());
  const [active, setActive] = useState<number | null>(null);
  const [hidden, setHidden] = useState<ColumnId[]>(() => loadHiddenColumns());

  const tz = -new Date().getTimezoneOffset();
  // A pesquisa entra no filtro com atraso (digitação); o resto, imediatamente.
  const { filters, errors } = useMemo(() => buildFilters({ ...fs, search }, tz, parseCentsInput), [fs, search, tz]);
  const filtersKey = JSON.stringify(filters);
  const sortKey = (SORT_OF[sort.key as ColumnId] ?? "date") as TxSortKey;

  const onTransactions = tab === "transactions";
  const facets = useEngineQuery<TxFacets>("transactions.facets", onTransactions ? { filters: { period: "all", tz_offset_minutes: tz } } : null);
  const summary = useEngineQuery<TxSummary>("transactions.summary", onTransactions ? { filters } : null);
  const page = useEngineQuery<TxPage>("transactions.query", onTransactions ? { filters, sort: sortKey, descending: sort.desc, offset, limit: PAGE } : null);

  // Filtro ou ordenação mudou: volta à primeira página e limpa a seleção (ela pertencia a outro resultado).
  useEffect(() => {
    setOffset(0);
    setSelected(new Map());
  }, [filtersKey, sortKey, sort.desc]);

  useEffect(() => {
    if (active === null) return;
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && !document.querySelector('[role="dialog"]') && setActive(null);
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [active]);

  const setHiddenCols = useCallback((h: ColumnId[]) => {
    setHidden(h);
    saveHiddenColumns(h);
  }, []);

  const columns = useMemo(() => ALL_COLUMNS.filter((c) => !hidden.includes(c)).map((c) => COLUMN_DEFS[c]), [hidden]);
  const rows = page.data?.rows ?? [];
  const allSelected = rows.length > 0 && rows.every((r) => selected.has(r.id));

  const onSort = (key: string) => setSort((s) => (s.key === key ? { key, desc: !s.desc } : { key, desc: key === "date" || key === "amount" || key === "net" }));

  const toggle = (r: TxRow) =>
    setSelected((cur) => {
      const n = new Map(cur);
      if (n.has(r.id)) n.delete(r.id);
      else if (n.size < MAX_SELECTION) n.set(r.id, r);
      return n;
    });
  const toggleAll = () =>
    setSelected((cur) => {
      const n = new Map(cur);
      if (allSelected) rows.forEach((r) => n.delete(r.id));
      else rows.forEach((r) => n.size < MAX_SELECTION && n.set(r.id, r));
      return n;
    });

  const noSources = summary.data !== null && !summary.data.has_sources;
  const periodLabel = page.data?.period ? `${formatDate(page.data.period.start)} a ${formatDate(page.data.period.end)}` : "todo o período";
  const selectedRows = [...selected.values()];

  const openAddSource = () => {
    setTab("sources");
    setAddOpen(true);
  };

  return (
    <div className="flex flex-col gap-5">
      <PageHeader
        title="Transações"
        description="Consulta central das movimentações importadas, com indicadores calculados pelo motor local."
        actions={
          onTransactions && !noSources ? (
            <TxExportMenu filters={filters} sort={sortKey} descending={sort.desc} disabled={!page.data || page.data.total === 0} label="Exportar resultado" />
          ) : undefined
        }
      />

      <div role="tablist" aria-label="Seções de transações" className="flex gap-1 border-b border-border">
        {(
          [
            ["transactions", "Transações", <List key="i" className="size-4" aria-hidden />],
            ["sources", "Fontes", <Database key="i" className="size-4" aria-hidden />],
          ] as const
        ).map(([key, label, icon]) => (
          <button
            key={key}
            type="button"
            role="tab"
            aria-selected={tab === key}
            onClick={() => setTab(key)}
            className={cx(
              "-mb-px inline-flex items-center gap-1.5 border-b-2 px-3 py-2 text-sm transition-colors",
              tab === key ? "border-primary font-medium text-text" : "border-transparent text-muted hover:text-text",
            )}
          >
            {icon}
            {label}
          </button>
        ))}
      </div>

      {tab === "sources" ? (
        <SourcesView addOpen={addOpen} onAddOpenChange={setAddOpen} />
      ) : summary.error && !summary.data ? (
        <ErrorState error={summary.error} onRetry={summary.reload} />
      ) : noSources ? (
        <Card>
          <EmptyState
            icon={<Database />}
            title="Nenhuma fonte de transações cadastrada"
            description="Importe a planilha em Planilhas e depois cadastre-a aqui como fonte: pagamentos esperados (vendas), repasses recebidos ou movimentações gerais."
            actions={
              <Button variant="primary" icon={<Plus className="size-4" />} onClick={openAddSource}>
                Adicionar fonte
              </Button>
            }
          />
        </Card>
      ) : (
        <>
          <KpiStrip summary={summary.data} loading={summary.loading && !summary.data} />

          <Card className="overflow-hidden">
            <div className="flex flex-col gap-2 border-b border-border p-3">
              <div className="flex items-start gap-2">
                <div className="min-w-0 flex-1">
                  <FiltersBar state={fs} onChange={setFs} facets={facets.data} errors={errors} />
                </div>
                <MultiSelect<ColumnId>
                  label="Colunas"
                  width={112}
                  options={ALL_COLUMNS.filter((c) => c !== "date" && c !== "amount").map((c) => ({ value: c, label: COLUMN_LABELS[c] }))}
                  selected={ALL_COLUMNS.filter((c) => c !== "date" && c !== "amount" && !hidden.includes(c))}
                  onChange={(visible) => setHiddenCols(ALL_COLUMNS.filter((c) => c !== "date" && c !== "amount" && !visible.includes(c)))}
                />
              </div>
              <p className="flex items-center gap-1.5 text-xs text-muted">
                <Info className="size-3.5 shrink-0" aria-hidden />
                <span>
                  Período {periodLabel} — pela <strong className="font-medium">data da transação</strong>, não pela data de importação ou de conciliação.
                  {page.data && ` ${formatInt(page.data.total)} transação(ões) no filtro.`}
                </span>
              </p>
              {selected.size > 0 && (
                <div className="flex flex-wrap items-center gap-2 rounded-md bg-surface-2 px-3 py-2" role="toolbar" aria-label="Ações para selecionadas">
                  <span className="mr-2 text-sm font-medium">
                    {formatInt(selected.size)} selecionada(s){selected.size >= MAX_SELECTION ? " (limite)" : ""}
                  </span>
                  <Button size="sm" icon={<Copy className="size-4" />} onClick={() => void copyText(rowsToTsv(selectedRows), "Seleção")}>
                    Copiar
                  </Button>
                  <TxExportMenu filters={filters} sort={sortKey} descending={sort.desc} ids={[...selected.keys()]} label="Exportar seleção" />
                  <Button size="sm" variant="ghost" icon={<X className="size-4" />} onClick={() => setSelected(new Map())}>
                    Limpar seleção
                  </Button>
                </div>
              )}
            </div>
            <div className="flex" style={{ height: "calc(100vh - 470px)", minHeight: 380 }}>
              <div className="min-w-0 flex-1">
                {page.error ? (
                  <ErrorState error={page.error} onRetry={page.reload} />
                ) : page.initialLoading ? (
                  <div className="flex flex-col gap-2 p-4" aria-busy="true">
                    {Array.from({ length: 8 }, (_, i) => (
                      <Skeleton key={i} className="h-9" />
                    ))}
                  </div>
                ) : (
                  <VirtualTable
                    ariaLabel="Transações"
                    columns={columns}
                    rows={rows}
                    rowKey={(r) => r.id}
                    height="100%"
                    sort={sort}
                    onSort={onSort}
                    activeKey={active}
                    onRowClick={(r) => setActive(r.id)}
                    selection={{ isSelected: (r) => selected.has(r.id), toggle, allSelected, toggleAll }}
                    empty={
                      <EmptyState
                        title="Nenhuma transação encontrada"
                        description="Ajuste os filtros, a pesquisa ou o período."
                        actions={
                          <Button variant="secondary" onClick={() => setFs(EMPTY_FILTERS)}>
                            Limpar filtros
                          </Button>
                        }
                      />
                    }
                  />
                )}
              </div>
              {active !== null && (
                // ≥1440 px: coluna fixa à direita; abaixo disso, gaveta sobreposta para não espremer a tabela.
                <div className="fixed inset-y-0 right-0 z-40 w-[min(460px,100vw)] shadow-pop min-[1440px]:static min-[1440px]:z-auto min-[1440px]:w-[460px] min-[1440px]:shrink-0 min-[1440px]:shadow-none">
                  <DetailPanel txId={active} onClose={() => setActive(null)} />
                </div>
              )}
            </div>
            <Pagination offset={offset} limit={PAGE} total={page.data?.total ?? 0} onChange={setOffset} />
          </Card>
        </>
      )}
    </div>
  );
}
