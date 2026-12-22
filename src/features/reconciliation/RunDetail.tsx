import {
  AlertTriangle,
  ArrowLeft,
  Ban,
  Bot,
  CheckCircle2,
  CircleDashed,
  Eye,
  Layers,
  Scale,
  Search,
  X,
} from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import {
  type Column,
  Pagination,
  VirtualTable,
} from "@/components/data/VirtualTable";
import { Button } from "@/components/ui/Button";
import { Card, PageHeader } from "@/components/ui/Card";
import { Input } from "@/components/ui/Field";
import { Kpi } from "@/components/ui/Kpi";
import { EmptyState, ErrorState, Skeleton } from "@/components/ui/States";
import { useEngineQuery } from "@/hooks/useEngineQuery";
import type { Run } from "@/services/engine/types";
import { useUi } from "@/stores/ui";
import { cx } from "@/utils/cx";
import {
  formatCents,
  formatDate,
  formatDateTime,
  formatInt,
} from "@/utils/format";
import { DecisionDialog, type DecisionKind } from "./DecisionDialog";
import { ExportMenu } from "./ExportMenu";
import { GroupPanel } from "./GroupPanel";
import {
  differenceTotals,
  type ReconGroup,
  type ReconStatus,
  type ReconSummaryV2,
} from "./reconModel";
import {
  RECON_STATUS_ORDER,
  ReconStatusBadge,
  reconStatusMeta,
} from "./ReconStatusBadge";

const PAGE = 500;

interface ReconGroupsPage {
  groups: ReconGroup[];
  total: number;
}

function useDebounced<T>(value: T, ms = 250): T {
  const [v, setV] = useState(value);
  useEffect(() => {
    const t = setTimeout(() => setV(value), ms);
    return () => clearTimeout(t);
  }, [value, ms]);
  return v;
}

export function RunDetail({ runId }: { runId: number }) {
  const navigate = useUi((s) => s.navigate);
  const run = useEngineQuery<Run>("recon.get", { run_id: runId });
  const [statuses, setStatuses] = useState<ReconStatus[]>([]);
  const [searchText, setSearchText] = useState("");
  const search = useDebounced(searchText);
  const [sort, setSort] = useState<{ key: string; desc: boolean }>({
    key: "group_no",
    desc: false,
  });
  const [offset, setOffset] = useState(0);
  const [selected, setSelected] = useState<Set<number>>(new Set());
  const [active, setActive] = useState<number | null>(null);
  const [decision, setDecision] = useState<{
    kind: DecisionKind;
    nos: number[];
  } | null>(null);

  const groups = useEngineQuery<ReconGroupsPage>("recon.groups", {
    run_id: runId,
    statuses: statuses.length ? statuses : null,
    search: search || null,
    sort: sort.key,
    descending: sort.desc,
    offset,
    limit: PAGE,
  });

  useEffect(() => {
    if (active === null) return;
    const onKey = (e: KeyboardEvent) =>
      e.key === "Escape" &&
      !document.querySelector('[role="dialog"]') &&
      setActive(null);
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [active]);

  useEffect(() => {
    setOffset(0);
    setSelected(new Set());
  }, [statuses, search, sort]);

  const rows = groups.data?.groups ?? [];
  const s = run.data?.summary as ReconSummaryV2 | undefined;
  const diffs = differenceTotals(s);
  const tol = s?.tolerance;
  const byStatus = s?.by_status ?? {};

  const toggleStatus = (st: ReconStatus) =>
    setStatuses((cur) =>
      cur.includes(st) ? cur.filter((x) => x !== st) : [...cur, st],
    );
  const onSort = (key: string) =>
    setSort((cur) =>
      cur.key === key
        ? { key, desc: !cur.desc }
        : { key, desc: key === "abs_difference" || key === "difference" },
    );

  const columns: Column<ReconGroup>[] = useMemo(
    () => [
      {
        key: "group_no",
        header: "Nº",
        width: 72,
        align: "right",
        sortable: true,
        render: (g) => <span className="text-subtle">{g.group_no}</span>,
      },
      {
        key: "status",
        header: "Situação",
        width: 196,
        sortable: true,
        render: (g) => <ReconStatusBadge status={g.status} />,
      },
      {
        key: "key",
        header: "Chave",
        width: 170,
        sortable: true,
        render: (g) => (
          <span className="truncate font-medium">{g.key ?? "—"}</span>
        ),
        title: (g) => g.key ?? undefined,
      },
      {
        key: "date",
        header: "Data",
        width: 108,
        sortable: true,
        render: (g) => (
          <span className="tabular">
            {formatDate(g.left_date ?? g.right_date)}
          </span>
        ),
      },
      {
        key: "counterparty",
        header: "Contraparte",
        width: 230,
        sortable: true,
        render: (g) => (
          <span className="truncate">
            {g.counterparty ?? <span className="text-subtle">—</span>}
          </span>
        ),
        title: (g) => g.counterparty ?? undefined,
      },
      {
        key: "expected",
        header: "Esperado",
        width: 132,
        align: "right",
        sortable: true,
        render: (g) => formatCents(g.expected_cents),
      },
      {
        key: "actual",
        header: "Recebido",
        width: 132,
        align: "right",
        sortable: true,
        render: (g) => formatCents(g.actual_cents),
      },
      {
        key: "abs_difference",
        header: "Diferença",
        width: 132,
        align: "right",
        sortable: true,
        render: (g) => (
          <span
            className={cx(
              g.difference_cents < 0 && "text-danger",
              g.difference_cents > 0 && "text-warning",
              g.difference_cents === 0 && "text-subtle",
            )}
          >
            {formatCents(g.difference_cents, { sign: true })}
          </span>
        ),
      },
      {
        key: "reason",
        header: "Motivo",
        width: 330,
        render: (g) => (
          <span className="truncate text-muted">{g.reason_label}</span>
        ),
        title: (g) => g.reason_label,
      },
      {
        key: "rule",
        header: "Regra",
        width: 200,
        sortable: true,
        render: (g) => (
          <span className="truncate text-muted">{g.rule_label ?? "—"}</span>
        ),
        title: (g) => g.rule_label ?? undefined,
      },
    ],
    [],
  );

  if (run.error) return <ErrorState error={run.error} onRetry={run.reload} />;

  const allSelected =
    rows.length > 0 && rows.every((r) => selected.has(r.group_no));

  return (
    <div className="flex flex-col gap-5">
      <PageHeader
        title={run.data?.name ?? <Skeleton className="h-8 w-80" />}
        description={
          run.data ? (
            <>
              {run.data.left_name} × {run.data.right_name} · execução nº{" "}
              {run.data.id} em {formatDateTime(run.data.created_at)}
            </>
          ) : undefined
        }
        actions={
          <>
            <Button
              variant="ghost"
              icon={<ArrowLeft className="size-4" />}
              onClick={() => navigate("reconciliation")}
            >
              Voltar
            </Button>
            {run.data && (
              <Button
                icon={<Bot className="size-4" />}
                onClick={() =>
                  useUi.getState().openAssistant({
                    context: { run_id: runId },
                    label: run.data?.name ?? `Conciliação nº ${runId}`,
                    prompt:
                      "Explique esta conciliação: resultado geral, principais divergências (fatos e possíveis causas), pendências e próximos passos de investigação.",
                  })
                }
              >
                Explicar com IA
              </Button>
            )}
            {run.data && <ExportMenu runId={runId} runName={run.data.name} />}
          </>
        }
      />

      <div className="grid grid-cols-2 gap-4 xl:grid-cols-4">
        <Kpi
          label="Conciliado"
          tone="success"
          icon={<CheckCircle2 />}
          loading={!s}
          value={s ? formatCents(s.reconciled_cents) : ""}
          sub={
            s
              ? `${formatInt(s.reconciled_groups)} de ${formatInt(s.groups)} grupos`
              : undefined
          }
        />
        <Kpi
          label="Divergências"
          tone="danger"
          icon={<AlertTriangle />}
          loading={!s}
          value={s ? formatInt(s.divergent_groups) : ""}
          sub={
            s
              ? `Diferença absoluta nas divergências ${formatCents(s.divergence_abs_cents)}`
              : undefined
          }
        />
        <Kpi
          label="Pendentes e em revisão"
          tone="warning"
          icon={<CircleDashed />}
          loading={!s}
          value={s ? formatInt(s.open_groups) : ""}
          sub="Exigem acompanhamento"
        />
        <Kpi
          label="Registros analisados"
          icon={<Layers />}
          loading={!s}
          value={s ? formatInt(s.left_records + s.right_records) : ""}
          sub={
            s
              ? `${formatInt(s.left_records)} ref. · ${formatInt(s.right_records)} conf.`
              : undefined
          }
        />
      </div>

      {s && (
        <Card>
          <div className="grid grid-cols-2 gap-x-6 gap-y-3 p-4 md:grid-cols-4">
            <div className="flex items-start gap-2 md:col-span-4">
              <Scale
                className="mt-0.5 size-4 shrink-0 text-muted"
                aria-hidden
              />
              <p className="text-sm text-muted">
                Diferença = recebido − esperado, somada separadamente por sinal:
                uma diferença positiva nunca compensa uma negativa.
                {tol && (
                  <>
                    {" "}
                    Tolerância de valor:{" "}
                    <span className="font-medium text-text">
                      {tol.amount_tolerance_cents === 0
                        ? "nenhuma (exato)"
                        : formatCents(tol.amount_tolerance_cents)}
                    </span>
                    {tol.applied_groups > 0 &&
                      ` · aplicada em ${formatInt(tol.applied_groups)} grupo(s), total ${formatCents(tol.applied_abs_cents)}`}
                    {" · "}tolerância de data:{" "}
                    {formatInt(tol.date_tolerance_days)} dia(s)
                    {tol.late_settlement_days > 0 &&
                      ` · liquidação atrasada até ${formatInt(tol.late_settlement_days)} dia(s)`}
                    .
                  </>
                )}
              </p>
            </div>
            {diffs ? (
              <dl className="contents" aria-label="Totais de diferença">
                {[
                  [
                    "Diferenças positivas",
                    formatCents(diffs.positive, { sign: true }),
                    "text-warning",
                  ],
                  [
                    "Diferenças negativas",
                    formatCents(diffs.negative, { sign: true }),
                    "text-danger",
                  ],
                  [
                    "Diferença líquida",
                    formatCents(diffs.net, { sign: true }),
                    "",
                  ],
                  ["Diferença absoluta", formatCents(diffs.abs), ""],
                ].map(([k, v, cls]) => (
                  <div key={k} className="min-w-0">
                    <dt className="text-xs text-muted">{k}</dt>
                    <dd
                      className={cx(
                        "truncate text-lg font-semibold tabular",
                        cls,
                      )}
                      title={v}
                    >
                      {v}
                    </dd>
                  </div>
                ))}
              </dl>
            ) : (
              <p className="text-sm text-subtle md:col-span-4">
                Execução anterior à revisão do motor: refaça a conciliação para
                ver os totais separados por sinal.
              </p>
            )}
          </div>
        </Card>
      )}

      <Card className="overflow-hidden">
        <div className="flex flex-col gap-3 border-b border-border p-3">
          <div className="flex flex-wrap items-center gap-2">
            <div className="relative w-full max-w-xs">
              <Search
                className="pointer-events-none absolute top-1/2 left-2.5 size-4 -translate-y-1/2 text-subtle"
                aria-hidden
              />
              <Input
                aria-label="Pesquisar por chave, contraparte ou descrição"
                placeholder="Pesquisar chave, contraparte…"
                value={searchText}
                onChange={(e) => setSearchText(e.target.value)}
                className="pl-8"
              />
            </div>
            <div
              className="flex flex-wrap gap-1.5"
              role="group"
              aria-label="Filtrar por situação"
            >
              {RECON_STATUS_ORDER.filter(
                (st) => (byStatus[st]?.groups ?? 0) > 0,
              ).map((st) => {
                const on = statuses.includes(st);
                const meta = reconStatusMeta(st);
                return (
                  <button
                    key={st}
                    type="button"
                    aria-pressed={on}
                    onClick={() => toggleStatus(st)}
                    className={cx(
                      "inline-flex h-8 items-center gap-1.5 rounded-md border px-2.5 text-sm transition-colors",
                      on
                        ? "border-primary bg-primary-soft font-medium text-primary"
                        : "border-border text-muted hover:border-border-strong hover:text-text",
                    )}
                  >
                    <meta.icon className="size-3.5" aria-hidden />
                    {meta.label}
                    <span className="tabular">
                      {formatInt(byStatus[st]?.groups ?? 0)}
                    </span>
                  </button>
                );
              })}
              {statuses.length > 0 && (
                <button
                  type="button"
                  onClick={() => setStatuses([])}
                  className="inline-flex h-8 items-center gap-1 rounded-md px-2 text-sm text-muted hover:text-text"
                >
                  <X className="size-3.5" aria-hidden /> Limpar
                </button>
              )}
            </div>
          </div>
          {selected.size > 0 && (
            <div
              className="flex flex-wrap items-center gap-2 rounded-md bg-surface-2 px-3 py-2"
              role="toolbar"
              aria-label="Ações para selecionados"
            >
              <span className="mr-2 text-sm font-medium">
                {formatInt(selected.size)} selecionado(s)
              </span>
              <Button
                size="sm"
                variant="primary"
                icon={<CheckCircle2 className="size-4" />}
                onClick={() =>
                  setDecision({ kind: "reconciled", nos: [...selected] })
                }
              >
                Aceitar como conciliado
              </Button>
              <Button
                size="sm"
                icon={<Eye className="size-4" />}
                onClick={() =>
                  setDecision({ kind: "in_review", nos: [...selected] })
                }
              >
                Marcar em revisão
              </Button>
              <Button
                size="sm"
                icon={<Ban className="size-4" />}
                onClick={() =>
                  setDecision({ kind: "rejected", nos: [...selected] })
                }
              >
                Rejeitar
              </Button>
              <Button
                size="sm"
                variant="ghost"
                onClick={() => setSelected(new Set())}
              >
                Limpar seleção
              </Button>
            </div>
          )}
        </div>
        <div
          className="flex"
          style={{ height: "calc(100vh - 420px)", minHeight: 360 }}
        >
          <div className="min-w-0 flex-1">
            {groups.error ? (
              <ErrorState error={groups.error} onRetry={groups.reload} />
            ) : groups.initialLoading ? (
              <div className="flex flex-col gap-2 p-4">
                {Array.from({ length: 8 }, (_, i) => (
                  <Skeleton key={i} className="h-9" />
                ))}
              </div>
            ) : (
              <VirtualTable
                ariaLabel="Resultados da conciliação"
                columns={columns}
                rows={rows}
                rowKey={(g) => g.group_no}
                height="100%"
                sort={sort}
                onSort={onSort}
                activeKey={active}
                onRowClick={(g) => setActive(g.group_no)}
                selection={{
                  isSelected: (g) => selected.has(g.group_no),
                  toggle: (g) =>
                    setSelected((cur) => {
                      const n = new Set(cur);
                      if (n.has(g.group_no)) n.delete(g.group_no);
                      else n.add(g.group_no);
                      return n;
                    }),
                  allSelected,
                  toggleAll: () =>
                    setSelected(
                      allSelected
                        ? new Set()
                        : new Set(rows.map((r) => r.group_no)),
                    ),
                }}
                empty={
                  <EmptyState
                    title="Nenhum registro encontrado"
                    description="Ajuste os filtros ou a pesquisa."
                  />
                }
              />
            )}
          </div>
          {active !== null && (
            // ≥1280 px: coluna ao lado da tabela; abaixo disso, gaveta sobreposta para não espremer a tabela.
            <div className="fixed inset-y-0 right-0 z-40 w-[min(440px,100vw)] shadow-pop xl:static xl:z-auto xl:w-[440px] xl:shrink-0 xl:shadow-none">
              <GroupPanel
                runId={runId}
                groupNo={active}
                onClose={() => setActive(null)}
                onDecide={(kind) => setDecision({ kind, nos: [active] })}
              />
            </div>
          )}
        </div>
        <Pagination
          offset={offset}
          limit={PAGE}
          total={groups.data?.total ?? 0}
          onChange={setOffset}
        />
      </Card>

      {decision && (
        <DecisionDialog
          open
          onOpenChange={(o) => !o && setDecision(null)}
          runId={runId}
          groupNos={decision.nos}
          kind={decision.kind}
          onDone={() => {
            setSelected(new Set());
            run.reload();
          }}
        />
      )}
    </div>
  );
}
