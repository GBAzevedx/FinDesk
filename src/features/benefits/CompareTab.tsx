import { AlertTriangle, ArrowLeftRight, CheckCircle2, Coins, Layers, Scale, Search, X } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { type Column, Pagination, VirtualTable } from "@/components/data/VirtualTable";
import { Badge } from "@/components/ui/Badge";
import { Card, CardHeader } from "@/components/ui/Card";
import { Input, Select } from "@/components/ui/Field";
import { EmptyState, ErrorState, Skeleton } from "@/components/ui/States";
import { formatBps, formatMonth } from "@/features/expenses/logic";
import { KpiInfo, Money, SimpleTable, useDebounced } from "@/features/expenses/shared";
import { useEngineQuery } from "@/hooks/useEngineQuery";
import { cx } from "@/utils/cx";
import { formatCents, formatInt } from "@/utils/format";
import { BATCH_DIFF, BENEFIT_STATUS, BENEFIT_STATUS_ORDER, okShareBps } from "./logic";
import type { Batch, BatchCompareResult, BatchCompareRow, BatchDiffStatus, BenefitStatus, CompareResult, CompareRow, GroupTotals } from "./types";

const PAGE = 500;

export function CompareTab({ batches, batchId, onBatch, reveal }: { batches: Batch[] | null; batchId: number | null; onBatch: (id: number | null) => void; reveal: boolean }) {
  if (batches && batches.length === 0)
    return (
      <Card>
        <EmptyState icon={<Layers />} title="Nenhum lote para conferir" description="Crie um lote e importe os valores previstos e os créditos na aba Lotes e créditos." />
      </Card>
    );
  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-center gap-2">
        <label htmlFor="fd-ben-batch" className="text-sm font-medium">
          Lote
        </label>
        <div className="w-80">
          <Select id="fd-ben-batch" value={batchId ?? ""} onChange={(e) => onBatch(e.target.value ? Number(e.target.value) : null)}>
            <option value="">— escolha o lote —</option>
            {(batches ?? []).map((b) => (
              <option key={b.id} value={b.id}>
                {formatMonth(b.competence)} — {b.name}
              </option>
            ))}
          </Select>
        </div>
      </div>
      {batchId === null ? (
        <Card>
          <EmptyState icon={<Scale />} title="Escolha um lote" description="A conferência compara o previsto e o creditado por beneficiário e categoria." />
        </Card>
      ) : (
        <Conference batchId={batchId} reveal={reveal} />
      )}
      {batches && batches.length >= 2 && <BatchVsBatch batches={batches} defaultBatch={batchId} reveal={reveal} />}
    </div>
  );
}

function Conference({ batchId, reveal }: { batchId: number; reveal: boolean }) {
  const [statuses, setStatuses] = useState<BenefitStatus[]>([]);
  const [searchText, setSearchText] = useState("");
  const search = useDebounced(searchText);
  const [dept, setDept] = useState<string | null>(null);
  const [sort, setSort] = useState({ key: "abs_difference_cents", desc: true });
  const [offset, setOffset] = useState(0);
  const q = useEngineQuery<CompareResult>("benefit.compare", { batch_id: batchId, statuses: statuses.length ? statuses : null, search: search || null, department: dept, sort: sort.key, descending: sort.desc, offset, limit: PAGE, reveal });
  useEffect(() => setOffset(0), [batchId, statuses, search, dept, sort]);
  const s = q.data?.summary;

  const columns: Column<CompareRow>[] = useMemo(
    () => [
      { key: "ident", header: "Identificador", width: 140, sortable: true, render: (r) => <span className="tabular">{r.ident}</span> },
      { key: "name", header: "Nome", width: 220, sortable: true, render: (r) => <span className="truncate">{r.name || <span className="text-subtle">—</span>}</span>, title: (r) => r.name },
      { key: "department", header: "Departamento", width: 160, sortable: true, render: (r) => <span className={cx("truncate", !r.registered && "text-danger")}>{r.department}</span> },
      { key: "category", header: "Categoria", width: 150, sortable: true, render: (r) => <span className="truncate">{r.category}</span> },
      { key: "status", header: "Situação", width: 220, sortable: true, render: (r) => <Badge tone={BENEFIT_STATUS[r.status].tone}>{BENEFIT_STATUS[r.status].label}</Badge>, title: (r) => BENEFIT_STATUS[r.status].hint },
      { key: "expected_cents", header: "Previsto", width: 124, align: "right", sortable: true, render: (r) => <span title={`${r.expected_lines} linha(s)`}><Money cents={r.expected_cents} muted /></span> },
      { key: "credited_cents", header: "Creditado", width: 124, align: "right", sortable: true, render: (r) => <span title={`${r.credit_lines} linha(s)`}><Money cents={r.credited_cents} muted /></span> },
      { key: "difference_cents", header: "Diferença", width: 124, align: "right", sortable: true, render: (r) => <Money cents={r.difference_cents} sign muted /> },
    ],
    [],
  );

  if (q.error) return <ErrorState error={q.error} onRetry={q.reload} />;
  const toggle = (st: BenefitStatus) => setStatuses((cur) => (cur.includes(st) ? cur.filter((x) => x !== st) : [...cur, st]));

  return (
    <>
      <div className="grid grid-cols-2 gap-4 xl:grid-cols-4">
        <KpiInfo
          label="Chaves conferidas"
          tone="success"
          icon={<CheckCircle2 />}
          loading={!s}
          value={s ? `${formatInt(s.keys - s.inconsistent)} de ${formatInt(s.keys)}` : ""}
          sub={s ? `${formatBps(okShareBps(s.keys, s.inconsistent))} sem inconsistência` : undefined}
          methodology="Chave = beneficiário (CPF ou matrícula) + categoria. Conferida quando há exatamente uma previsão e um crédito com o mesmo valor em centavos. Sem tolerância."
        />
        <KpiInfo
          label="Inconsistências"
          tone="danger"
          icon={<AlertTriangle />}
          loading={!s}
          value={s ? formatInt(s.inconsistent) : ""}
          sub={s ? `${formatInt(s.registered_without_expected)} cadastrado(s) ativo(s) sem previsão no lote` : undefined}
          methodology="Chaves com situação diferente de Conferido. Cada chave recebe uma única situação, pela precedência: sem cadastro, previsão duplicada, pagamento duplicado, previsto sem crédito, crédito sem previsão, divergente."
        />
        <KpiInfo
          label="Previsto × creditado"
          tone="primary"
          icon={<Coins />}
          loading={!s}
          value={s ? formatCents(s.credited_cents) : ""}
          sub={s ? `previsto ${formatCents(s.expected_cents)} · ${formatInt(s.expected_lines)} × ${formatInt(s.credit_lines)} linha(s)` : undefined}
          methodology="Somas em centavos de todas as linhas do lote: previstos (valores maiores que zero) e créditos (estornos negativos incluídos)."
        />
        <KpiInfo
          label="Diferença líquida"
          tone={s && s.difference_net_cents !== 0 ? "warning" : "success"}
          icon={<Scale />}
          loading={!s}
          value={s ? formatCents(s.difference_net_cents, { sign: true }) : ""}
          sub={s ? `a mais ${formatCents(s.difference_positive_cents)} · a menos ${formatCents(s.difference_negative_cents)}` : undefined}
          methodology="Diferença por chave = creditado − previsto. Mostradas separadamente a soma das diferenças positivas (crédito a mais), negativas (a menos) e o líquido, para que compensações não escondam erros."
        />
      </div>

      <Card className="overflow-hidden">
        <div className="flex flex-col gap-3 border-b border-border p-3">
          <div className="flex flex-wrap items-center gap-1.5" role="group" aria-label="Filtrar por situação">
            {BENEFIT_STATUS_ORDER.map((st) => {
              const on = statuses.includes(st);
              const n = s?.by_status[st]?.count ?? 0;
              return (
                <button
                  key={st}
                  type="button"
                  aria-pressed={on}
                  title={BENEFIT_STATUS[st].hint}
                  onClick={() => toggle(st)}
                  className={cx("inline-flex h-8 items-center gap-1.5 rounded-md border px-2.5 text-sm", on ? "border-primary bg-primary-soft font-medium text-primary" : "border-border text-muted hover:text-text", n === 0 && !on && "opacity-60")}
                >
                  {BENEFIT_STATUS[st].label}
                  <span className="tabular text-xs">{formatInt(n)}</span>
                </button>
              );
            })}
            {statuses.length > 0 && (
              <button type="button" onClick={() => setStatuses([])} className="inline-flex h-8 items-center gap-1 rounded-md px-2 text-sm text-muted hover:text-text">
                <X className="size-3.5" aria-hidden /> Limpar
              </button>
            )}
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <div className="relative w-full max-w-xs">
              <Search className="pointer-events-none absolute top-1/2 left-2.5 size-4 -translate-y-1/2 text-subtle" aria-hidden />
              <Input aria-label="Pesquisar por nome ou identificador" placeholder="Nome, CPF ou matrícula…" value={searchText} onChange={(e) => setSearchText(e.target.value)} className="pl-8" />
            </div>
            <div className="w-56">
              <Select aria-label="Filtrar por departamento" value={dept ?? "\u0000"} onChange={(e) => setDept(e.target.value === "\u0000" ? null : e.target.value)}>
                <option value={"\u0000"}>Departamento: todos</option>
                {(s?.by_department ?? []).map((d) => (
                  <option key={d.name} value={d.name}>
                    {d.name} ({formatInt(d.keys)})
                  </option>
                ))}
              </Select>
            </div>
            <span className="text-sm text-muted tabular" aria-live="polite">
              {formatInt(q.data?.total ?? 0)} chave(s)
            </span>
          </div>
        </div>
        <div style={{ height: "calc(100vh - 480px)", minHeight: 340 }}>
          {q.initialLoading ? (
            <div className="flex flex-col gap-2 p-4">
              {Array.from({ length: 8 }, (_, i) => (
                <Skeleton key={i} className="h-9" />
              ))}
            </div>
          ) : (
            <VirtualTable
              ariaLabel="Resultado da conferência"
              columns={columns}
              rows={q.data?.rows ?? []}
              rowKey={(r) => r.key}
              height="100%"
              sort={sort}
              onSort={(key) => setSort((cur) => (cur.key === key ? { key, desc: !cur.desc } : { key, desc: key.endsWith("cents") }))}
              empty={<EmptyState icon={<Scale />} title="Nada com estes filtros" description={s && s.keys === 0 ? "O lote ainda não tem previstos nem créditos." : "Ajuste os filtros de situação, departamento ou busca."} />}
            />
          )}
        </div>
        <Pagination offset={offset} limit={PAGE} total={q.data?.total ?? 0} onChange={setOffset} />
      </Card>

      {s && (
        <div className="grid gap-4 2xl:grid-cols-2">
          <GroupCard title="Totais por departamento" rows={s.by_department} onPick={(name) => setDept(name)} />
          <GroupCard title="Totais por categoria" rows={s.by_category} />
        </div>
      )}
    </>
  );
}

function GroupCard({ title, rows, onPick }: { title: string; rows: GroupTotals[]; onPick?: (name: string) => void }) {
  return (
    <Card className="min-w-0">
      <CardHeader title={title} description="Diferenças positivas, negativas e líquidas somadas separadamente." />
      <SimpleTable
        caption={title}
        rows={rows}
        rowKey={(r) => r.name}
        onRowClick={onPick ? (r) => onPick(r.name) : undefined}
        columns={[
          { key: "name", header: "Nome", render: (r) => <span className={cx(r.name === "Sem cadastro" && "text-danger")}>{r.name}</span> },
          { key: "keys", header: "Chaves", align: "right", render: (r) => formatInt(r.keys) },
          { key: "inc", header: "Inconsist.", align: "right", render: (r) => <span className={cx(r.inconsistent > 0 && "font-semibold text-danger")}>{formatInt(r.inconsistent)}</span> },
          { key: "exp", header: "Previsto", align: "right", render: (r) => <Money cents={r.expected_cents} /> },
          { key: "cred", header: "Creditado", align: "right", render: (r) => <Money cents={r.credited_cents} /> },
          { key: "pos", header: "A mais", align: "right", render: (r) => <Money cents={r.difference_positive_cents} muted /> },
          { key: "neg", header: "A menos", align: "right", render: (r) => <Money cents={r.difference_negative_cents} muted /> },
          { key: "net", header: "Líquido", align: "right", render: (r) => <Money cents={r.difference_net_cents} sign muted /> },
        ]}
      />
    </Card>
  );
}

function BatchVsBatch({ batches, defaultBatch, reveal }: { batches: Batch[]; defaultBatch: number | null; reveal: boolean }) {
  const [cur, setCur] = useState<number>(defaultBatch ?? batches[0]?.id ?? 0);
  const [base, setBase] = useState<number>(() => batches.find((b) => b.id !== (defaultBatch ?? batches[0]?.id))?.id ?? 0);
  const [basis, setBasis] = useState<"expected" | "credited">("expected");
  const [statuses, setStatuses] = useState<BatchDiffStatus[]>(["new", "removed", "changed"]);
  const [offset, setOffset] = useState(0);
  useEffect(() => {
    if (defaultBatch !== null) setCur(defaultBatch);
  }, [defaultBatch]);
  const valid = base !== cur && base > 0 && cur > 0;
  const q = useEngineQuery<BatchCompareResult>("benefit.batch.compare", valid ? { base_batch_id: base, batch_id: cur, basis, statuses: statuses.length ? statuses : null, offset, limit: PAGE, reveal } : null);
  useEffect(() => setOffset(0), [base, cur, basis, statuses]);
  const d = q.data;

  const columns: Column<BatchCompareRow>[] = useMemo(
    () => [
      { key: "ident", header: "Identificador", width: 140, render: (r) => <span className="tabular">{r.ident}</span> },
      { key: "name", header: "Nome", width: 220, render: (r) => <span className="truncate">{r.name || <span className="text-subtle">—</span>}</span> },
      { key: "dept", header: "Departamento", width: 150, render: (r) => <span className="truncate">{r.department}</span> },
      { key: "cat", header: "Categoria", width: 140, render: (r) => <span className="truncate">{r.category}</span> },
      { key: "st", header: "Situação", width: 140, render: (r) => <Badge tone={BATCH_DIFF[r.status].tone}>{BATCH_DIFF[r.status].label}</Badge> },
      { key: "base", header: "Lote base", width: 120, align: "right", render: (r) => <Money cents={r.base_cents} /> },
      { key: "cur", header: "Lote atual", width: 120, align: "right", render: (r) => <Money cents={r.current_cents} /> },
      { key: "delta", header: "Variação", width: 120, align: "right", render: (r) => <Money cents={r.delta_cents} sign muted /> },
    ],
    [],
  );

  const pick = (id: string, value: number, set: (n: number) => void) => (
    <Select id={id} value={value} onChange={(e) => set(Number(e.target.value))}>
      {batches.map((b) => (
        <option key={b.id} value={b.id}>
          {formatMonth(b.competence)} — {b.name}
        </option>
      ))}
    </Select>
  );

  return (
    <Card className="overflow-hidden">
      <CardHeader title="Lote × lote" description="Compara duas competências por beneficiário e categoria (valores somados por chave)." />
      <div className="flex flex-wrap items-end gap-3 border-b border-border p-3">
        <div className="w-72">
          <label htmlFor="fd-bvb-base" className="mb-1 block text-sm font-medium">
            Lote base
          </label>
          {pick("fd-bvb-base", base, setBase)}
        </div>
        <ArrowLeftRight className="mb-2 size-4 text-subtle" aria-hidden />
        <div className="w-72">
          <label htmlFor="fd-bvb-cur" className="mb-1 block text-sm font-medium">
            Lote atual
          </label>
          {pick("fd-bvb-cur", cur, setCur)}
        </div>
        <div className="w-48">
          <label htmlFor="fd-bvb-basis" className="mb-1 block text-sm font-medium">
            Base de valores
          </label>
          <Select id="fd-bvb-basis" value={basis} onChange={(e) => setBasis(e.target.value as "expected" | "credited")}>
            <option value="expected">Previsto</option>
            <option value="credited">Creditado</option>
          </Select>
        </div>
        <div className="flex flex-wrap gap-1.5" role="group" aria-label="Filtrar variações">
          {(Object.keys(BATCH_DIFF) as BatchDiffStatus[]).map((st) => {
            const on = statuses.includes(st);
            return (
              <button
                key={st}
                type="button"
                aria-pressed={on}
                onClick={() => setStatuses((c) => (on ? c.filter((x) => x !== st) : [...c, st]))}
                className={cx("inline-flex h-8 items-center gap-1.5 rounded-md border px-2.5 text-sm", on ? "border-primary bg-primary-soft font-medium text-primary" : "border-border text-muted hover:text-text")}
              >
                {BATCH_DIFF[st].label}
                {d && <span className="tabular text-xs">{formatInt(d.counts[st])}</span>}
              </button>
            );
          })}
        </div>
      </div>
      {!valid ? (
        <p className="p-4 text-sm text-muted">Escolha dois lotes diferentes.</p>
      ) : q.error ? (
        <ErrorState error={q.error} onRetry={q.reload} compact />
      ) : !d ? (
        <Skeleton className="m-4 h-40" />
      ) : (
        <>
          <p className="border-b border-border px-4 py-2 text-sm tabular">
            Total {formatCents(d.totals.base_cents)} → <strong>{formatCents(d.totals.current_cents)}</strong> ({formatCents(d.totals.delta_cents, { sign: true })}, {formatBps(d.totals.change_bps, { sign: true })}) · aumentos {formatCents(d.totals.increase_cents)} · reduções {formatCents(d.totals.decrease_cents)}
          </p>
          <div style={{ height: 360 }}>
            <VirtualTable ariaLabel="Variações entre lotes" columns={columns} rows={d.rows} rowKey={(r) => r.key} height="100%" empty={<EmptyState icon={<Scale />} title="Sem variações com estes filtros" />} />
          </div>
          <Pagination offset={offset} limit={PAGE} total={d.total} onChange={setOffset} />
          <div className="grid gap-4 border-t border-border p-4 2xl:grid-cols-2">
            {(
              [
                ["Por categoria", d.by_category],
                ["Por departamento", d.by_department],
              ] as const
            ).map(([t, rows]) => (
              <div key={t} className="min-w-0 rounded-md border border-border">
                <p className="border-b border-border px-3 py-2 text-sm font-medium">{t}</p>
                <SimpleTable
                  caption={`Lote × lote ${t.toLowerCase()}`}
                  rows={[...rows]}
                  rowKey={(r) => r.name}
                  maxHeight={280}
                  columns={[
                    { key: "n", header: "Nome", render: (r) => r.name || <span className="text-subtle">—</span> },
                    { key: "b", header: "Base", align: "right", render: (r) => <Money cents={r.base_cents} /> },
                    { key: "c", header: "Atual", align: "right", render: (r) => <Money cents={r.current_cents} /> },
                    { key: "d", header: "Variação", align: "right", render: (r) => <Money cents={r.delta_cents} sign muted /> },
                    { key: "p", header: "%", align: "right", render: (r) => <span className={cx(r.change_bps === null && "text-subtle")}>{formatBps(r.change_bps, { sign: true })}</span> },
                  ]}
                />
              </div>
            ))}
          </div>
        </>
      )}
    </Card>
  );
}
