import { AlertTriangle, CircleDashed, Copy, FileWarning, Plus, Receipt, Search, Wallet, X } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { type Column, Pagination, VirtualTable } from "@/components/data/VirtualTable";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { Input, Select } from "@/components/ui/Field";
import { EmptyState, ErrorState, Skeleton } from "@/components/ui/States";
import { useEngineQuery } from "@/hooks/useEngineQuery";
import { call } from "@/services/engine/client";
import { useUi } from "@/stores/ui";
import { cx } from "@/utils/cx";
import { formatCents, formatDate, formatInt } from "@/utils/format";
import { ExpenseForm } from "./ExpenseForm";
import { ExpensePanel } from "./ExpensePanel";
import { EXPENSE_STATUS, EXPENSE_STATUS_ORDER, formatBps, formatMonth, monthRange, REGISTRY_KINDS, REGISTRY_META } from "./logic";
import { KpiInfo, Money, toastError, useDebounced } from "./shared";
import type { Expense, ExpensePage, ExpenseStatus, Overview, Registries, RegistryKind } from "./types";

const PAGE = 500;

export function EntriesTab({ month, registries }: { month: string; registries: Registries | null }) {
  const [allPeriod, setAllPeriod] = useState(false);
  const [searchText, setSearchText] = useState("");
  const search = useDebounced(searchText);
  const [statuses, setStatuses] = useState<ExpenseStatus[]>([]);
  const [refs, setRefs] = useState<Partial<Record<RegistryKind, string>>>({});
  const [onlyMissing, setOnlyMissing] = useState(false);
  const [onlyDup, setOnlyDup] = useState(false);
  const [sort, setSort] = useState({ key: "date", desc: true });
  const [offset, setOffset] = useState(0);
  const [active, setActive] = useState<number | null>(null);
  const [editing, setEditing] = useState<Expense | null | "new">(null);
  const [selected, setSelected] = useState<Set<number>>(new Set());
  const [bulkStatus, setBulkStatus] = useState<ExpenseStatus>("approved");

  const range = monthRange(month);
  const filter = {
    start: allPeriod ? null : range.start,
    end: allPeriod ? null : range.end,
    statuses: statuses.length ? statuses : null,
    search: search || null,
    only_missing_receipt: onlyMissing,
    only_duplicates: onlyDup,
    ...Object.fromEntries(REGISTRY_KINDS.map((k) => [REGISTRY_META[k].field, refs[k] ? Number(refs[k]) : null])),
  };
  const page = useEngineQuery<ExpensePage>("expense.list", { filter, sort: sort.key, descending: sort.desc, offset, limit: PAGE });
  const ov = useEngineQuery<Overview>("expense.overview", { month });

  useEffect(() => {
    setOffset(0);
    setSelected(new Set());
  }, [month, allPeriod, search, statuses, refs, onlyMissing, onlyDup, sort]);

  const rows = page.data?.rows ?? [];
  const o = ov.data;
  const onSort = (key: string) => setSort((cur) => (cur.key === key ? { key, desc: !cur.desc } : { key, desc: key === "amount" || key === "date" }));
  const toggleStatus = (s: ExpenseStatus) => setStatuses((cur) => (cur.includes(s) ? cur.filter((x) => x !== s) : [...cur, s]));
  const allSelected = rows.length > 0 && rows.every((r) => selected.has(r.id));

  const columns: Column<Expense>[] = useMemo(
    () => [
      { key: "id", header: "Nº", width: 64, align: "right", sortable: true, render: (r) => <span className="text-subtle">{r.id}</span> },
      { key: "date", header: "Data", width: 104, sortable: true, render: (r) => <span className="tabular">{formatDate(r.expense_date)}</span> },
      { key: "description", header: "Descrição", width: 260, sortable: true, render: (r) => <span className="truncate font-medium">{r.description}</span>, title: (r) => r.description },
      { key: "supplier", header: "Fornecedor", width: 180, sortable: true, render: (r) => <span className="truncate">{r.supplier || <span className="text-subtle">—</span>}</span>, title: (r) => r.supplier },
      { key: "category", header: "Categoria", width: 150, sortable: true, render: (r) => <span className="truncate">{r.category_name ?? <span className="text-subtle">—</span>}</span> },
      { key: "department", header: "Departamento", width: 150, sortable: true, render: (r) => <span className="truncate">{r.department_name ?? <span className="text-subtle">—</span>}</span> },
      { key: "owner", header: "Responsável", width: 140, sortable: true, render: (r) => <span className="truncate">{r.owner_name ?? <span className="text-subtle">—</span>}</span> },
      { key: "status", header: "Situação", width: 124, sortable: true, render: (r) => <Badge tone={EXPENSE_STATUS[r.status].tone}>{EXPENSE_STATUS[r.status].label}</Badge> },
      {
        key: "flags",
        header: "Alertas",
        width: 96,
        render: (r) => (
          <span className="flex items-center gap-1.5">
            {r.receipt_count === 0 ? <FileWarning className="size-4 text-warning" aria-label="Sem comprovante" /> : <Receipt className="size-4 text-subtle" aria-label={`${r.receipt_count} comprovante(s)`} />}
            {r.duplicate_group && <Copy className="size-4 text-danger" aria-label={`Duplicidade provável, grupo ${r.duplicate_group}`} />}
          </span>
        ),
      },
      { key: "amount", header: "Valor", width: 132, align: "right", sortable: true, render: (r) => <Money cents={r.amount_cents} /> },
    ],
    [],
  );

  async function applyBulk() {
    try {
      await call("expense.status.set", { ids: [...selected], status: bulkStatus });
      setSelected(new Set());
      useUi.getState().bumpData();
    } catch (e) {
      toastError("Não foi possível alterar a situação", e);
    }
  }

  return (
    <>
      <div className="grid grid-cols-2 gap-4 xl:grid-cols-4">
        <KpiInfo
          label={`Total líquido — ${formatMonth(month)}`}
          tone="primary"
          icon={<Wallet />}
          loading={!o}
          value={o ? formatCents(o.net_cents) : ""}
          sub={o ? `${formatInt(o.count)} lançamento(s) · vs. mês anterior: ${formatBps(o.change_bps, { sign: true })}` : undefined}
          methodology="Soma, em centavos, das despesas do mês pela data da despesa, exceto as rejeitadas. Estornos (negativos) reduzem o total. Variação = (atual − anterior) ÷ |anterior|; “sem base” quando o mês anterior não tem despesas."
        />
        <KpiInfo
          label="Sem comprovante"
          tone="warning"
          icon={<FileWarning />}
          loading={!o}
          value={o ? formatInt(o.without_receipt) : ""}
          sub="Lançamentos do mês sem anexo"
          methodology="Despesas não rejeitadas do mês sem nenhum arquivo anexado."
        />
        <KpiInfo
          label="Duplicidades prováveis"
          tone="danger"
          icon={<Copy />}
          loading={!o}
          value={o ? formatInt(o.duplicate_groups) : ""}
          sub="Grupos no mês"
          methodology="Mesmo valor em centavos + mesmo fornecedor (sem acentos, caixa ou pontuação) + datas dentro da janela configurada em Orçamentos e limites. Nunca apenas por valor igual."
        />
        <KpiInfo
          label="Alertas de orçamento e limite"
          tone="warning"
          icon={<AlertTriangle />}
          loading={!o}
          value={o ? formatInt(o.budgets_over + o.limit_violations) : ""}
          sub={o ? `${formatInt(o.budgets_over)} orçamento(s) · ${formatInt(o.limit_violations)} limite(s) · ${formatInt(o.open_count)} em aberto` : undefined}
          methodology="Orçamentos mensais com gasto acima do valor e limites (mensais ou por despesa) ultrapassados no mês. Em aberto = pendentes ou enviadas."
        />
      </div>

      <Card className="overflow-hidden">
        <div className="flex flex-col gap-3 border-b border-border p-3">
          <div className="flex flex-wrap items-center gap-2">
            <div className="relative w-full max-w-xs">
              <Search className="pointer-events-none absolute top-1/2 left-2.5 size-4 -translate-y-1/2 text-subtle" aria-hidden />
              <Input aria-label="Pesquisar descrição, fornecedor, observações ou número" placeholder="Pesquisar…" value={searchText} onChange={(e) => setSearchText(e.target.value)} className="pl-8" />
            </div>
            {REGISTRY_KINDS.map((k) => (
              <div key={k} className="w-44">
                <Select aria-label={`Filtrar por ${REGISTRY_META[k].label.toLowerCase()}`} value={refs[k] ?? ""} onChange={(e) => setRefs((cur) => ({ ...cur, [k]: e.target.value || undefined }))}>
                  <option value="">{REGISTRY_META[k].label}: todos</option>
                  {(registries?.[k] ?? []).map((it) => (
                    <option key={it.id} value={it.id}>
                      {it.name}
                    </option>
                  ))}
                </Select>
              </div>
            ))}
            <label className="inline-flex items-center gap-2 text-sm">
              <input type="checkbox" className="size-4 accent-[var(--primary)]" checked={allPeriod} onChange={(e) => setAllPeriod(e.target.checked)} />
              Todo o período
            </label>
            <div className="ml-auto">
              <Button variant="primary" icon={<Plus className="size-4" />} onClick={() => setEditing("new")}>
                Nova despesa
              </Button>
            </div>
          </div>
          <div className="flex flex-wrap items-center gap-1.5" role="group" aria-label="Filtros rápidos">
            {EXPENSE_STATUS_ORDER.map((s) => {
              const on = statuses.includes(s);
              return (
                <button
                  key={s}
                  type="button"
                  aria-pressed={on}
                  onClick={() => toggleStatus(s)}
                  className={cx("inline-flex h-8 items-center rounded-md border px-2.5 text-sm", on ? "border-primary bg-primary-soft font-medium text-primary" : "border-border text-muted hover:text-text")}
                >
                  {EXPENSE_STATUS[s].label}
                </button>
              );
            })}
            <button type="button" aria-pressed={onlyMissing} onClick={() => setOnlyMissing((v) => !v)} className={cx("inline-flex h-8 items-center gap-1.5 rounded-md border px-2.5 text-sm", onlyMissing ? "border-primary bg-primary-soft font-medium text-primary" : "border-border text-muted hover:text-text")}>
              <FileWarning className="size-3.5" aria-hidden /> Sem comprovante
            </button>
            <button type="button" aria-pressed={onlyDup} onClick={() => setOnlyDup((v) => !v)} className={cx("inline-flex h-8 items-center gap-1.5 rounded-md border px-2.5 text-sm", onlyDup ? "border-primary bg-primary-soft font-medium text-primary" : "border-border text-muted hover:text-text")}>
              <Copy className="size-3.5" aria-hidden /> Duplicidade provável
            </button>
            {(statuses.length > 0 || onlyMissing || onlyDup || Object.values(refs).some(Boolean)) && (
              <button
                type="button"
                onClick={() => {
                  setStatuses([]);
                  setOnlyDup(false);
                  setOnlyMissing(false);
                  setRefs({});
                }}
                className="inline-flex h-8 items-center gap-1 rounded-md px-2 text-sm text-muted hover:text-text"
              >
                <X className="size-3.5" aria-hidden /> Limpar
              </button>
            )}
          </div>
          {page.data && (
            <p className="text-sm text-muted tabular" aria-live="polite">
              {formatInt(page.data.totals.count)} lançamento(s) · líquido {formatCents(page.data.totals.net_cents)} · despesas {formatCents(page.data.totals.positive_cents)} · estornos {formatCents(page.data.totals.negative_cents)} · {formatInt(page.data.totals.without_receipt)} sem comprovante
            </p>
          )}
          {selected.size > 0 && (
            <div className="flex flex-wrap items-center gap-2 rounded-md bg-surface-2 px-3 py-2" role="toolbar" aria-label="Ações para selecionados">
              <span className="text-sm font-medium">{formatInt(selected.size)} selecionado(s)</span>
              <div className="w-44">
                <Select aria-label="Nova situação" value={bulkStatus} onChange={(e) => setBulkStatus(e.target.value as ExpenseStatus)}>
                  {EXPENSE_STATUS_ORDER.map((s) => (
                    <option key={s} value={s}>
                      {EXPENSE_STATUS[s].label}
                    </option>
                  ))}
                </Select>
              </div>
              <Button size="sm" variant="primary" onClick={applyBulk}>
                Alterar situação
              </Button>
              <Button size="sm" variant="ghost" onClick={() => setSelected(new Set())}>
                Limpar seleção
              </Button>
            </div>
          )}
        </div>
        <div className="flex" style={{ height: "calc(100vh - 470px)", minHeight: 360 }}>
          <div className="min-w-0 flex-1">
            {page.error ? (
              <ErrorState error={page.error} onRetry={page.reload} />
            ) : page.initialLoading ? (
              <div className="flex flex-col gap-2 p-4">
                {Array.from({ length: 8 }, (_, i) => (
                  <Skeleton key={i} className="h-9" />
                ))}
              </div>
            ) : (
              <VirtualTable
                ariaLabel="Lançamentos de despesas"
                columns={columns}
                rows={rows}
                rowKey={(r) => r.id}
                height="100%"
                sort={sort}
                onSort={onSort}
                activeKey={active}
                onRowClick={(r) => setActive(r.id)}
                selection={{
                  isSelected: (r) => selected.has(r.id),
                  toggle: (r) =>
                    setSelected((cur) => {
                      const n = new Set(cur);
                      if (n.has(r.id)) n.delete(r.id);
                      else n.add(r.id);
                      return n;
                    }),
                  allSelected,
                  toggleAll: () => setSelected(allSelected ? new Set() : new Set(rows.map((r) => r.id))),
                }}
                empty={
                  <EmptyState
                    icon={<CircleDashed />}
                    title="Nenhuma despesa encontrada"
                    description={allPeriod ? "Cadastre uma despesa ou importe um extrato na aba Importar." : `Nada em ${formatMonth(month)} com estes filtros. Marque “Todo o período” ou ajuste os filtros.`}
                    actions={
                      <Button variant="primary" icon={<Plus className="size-4" />} onClick={() => setEditing("new")}>
                        Nova despesa
                      </Button>
                    }
                  />
                }
              />
            )}
          </div>
          {active !== null && <ExpensePanel id={active} onClose={() => setActive(null)} onEdit={(e) => setEditing(e)} />}
        </div>
        <Pagination offset={offset} limit={PAGE} total={page.data?.total ?? 0} onChange={setOffset} />
      </Card>

      <ExpenseForm
        open={editing !== null}
        onOpenChange={(o) => !o && setEditing(null)}
        expense={editing === "new" ? null : editing}
        registries={registries}
        onSaved={(e) => setActive(e.id)}
      />
    </>
  );
}
