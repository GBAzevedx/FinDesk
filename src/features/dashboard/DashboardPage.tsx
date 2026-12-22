import { AlertTriangle, CheckCircle2, CircleDashed, FileSpreadsheet, FlaskConical, GitCompareArrows, Plus, Sheet, Upload } from "lucide-react";
import { lazy, Suspense, useState } from "react";
import { STATUS_META, STATUS_ORDER } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Card, CardHeader, PageHeader } from "@/components/ui/Card";
import { Kpi } from "@/components/ui/Kpi";
import { EmptyState, ErrorState, Skeleton } from "@/components/ui/States";
import { useEngineQuery } from "@/hooks/useEngineQuery";
import type { DashboardSummary, Period } from "@/services/engine/types";
import { switchWorkspace } from "@/services/workspace";
import { useUi } from "@/stores/ui";
import { cx } from "@/utils/cx";
import { formatCents, formatDate, formatInt, formatRelative, pctChange } from "@/utils/format";

const DailyChart = lazy(() => import("./DailyChart"));

const PERIODS: { key: Period; label: string }[] = [
  { key: "today", label: "Hoje" },
  { key: "7d", label: "7 dias" },
  { key: "30d", label: "30 dias" },
  { key: "month", label: "Este mês" },
  { key: "prev_month", label: "Mês anterior" },
  { key: "all", label: "Tudo" },
];

const OP_STATUS: Record<string, string> = {
  running: "em andamento",
  completed: "concluída",
  failed: "falhou",
  cancelled: "cancelada",
  interrupted: "interrompida",
};

export default function DashboardPage() {
  const [period, setPeriod] = useState<Period>("30d");
  const navigate = useUi((s) => s.navigate);
  const setImportOpen = useUi((s) => s.setImportOpen);
  const workspace = useUi((s) => s.workspace);
  // Períodos em dias locais: o motor grava em UTC e converte com o deslocamento do fuso.
  const q = useEngineQuery<DashboardSummary>("dashboard.summary", { period, tz_offset_minutes: -new Date().getTimezoneOffset() });
  const d = q.data;

  const header = (
    <PageHeader
      title="Visão geral"
      description={workspace === "demo" ? "Indicadores calculados sobre os dados fictícios da demonstração." : "Indicadores calculados somente sobre os dados que você importou."}
      actions={
        <>
          <Button icon={<Upload className="size-4" />} onClick={() => setImportOpen(true)}>
            Importar planilha
          </Button>
          <Button variant="primary" icon={<Plus className="size-4" />} onClick={() => navigate("reconciliation", { view: "new" })}>
            Nova conciliação
          </Button>
        </>
      }
    />
  );

  if (q.error) {
    return (
      <div className="flex flex-col gap-5">
        {header}
        <Card>
          <ErrorState error={q.error} onRetry={q.reload} />
        </Card>
      </div>
    );
  }

  if (d && !d.has_any_data) {
    return (
      <div className="flex flex-col gap-5">
        {header}
        <Card>
          <EmptyState
            icon={<Sheet />}
            title={workspace === "demo" ? "A demonstração ainda não foi carregada" : "Comece importando suas planilhas"}
            description={
              workspace === "demo"
                ? "Carregue um conjunto de dados fictícios em Configurações para explorar o FinDesk sem usar dados reais."
                : "Importe um arquivo CSV ou XLSX de pagamentos e outro de repasses para executar sua primeira conciliação. Os arquivos originais nunca são alterados."
            }
            actions={
              workspace === "demo" ? (
                <Button variant="primary" icon={<FlaskConical className="size-4" />} onClick={() => navigate("settings", { section: "dados" })}>
                  Ir para a demonstração
                </Button>
              ) : (
                <>
                  <Button variant="primary" icon={<Upload className="size-4" />} onClick={() => setImportOpen(true)}>
                    Importar planilha
                  </Button>
                  <Button icon={<FlaskConical className="size-4" />} onClick={() => void switchWorkspace("demo")}>
                    Explorar a demonstração
                  </Button>
                </>
              )
            }
          />
        </Card>
      </div>
    );
  }

  const cur = d?.current;
  const prev = d?.previous;
  const dist = d?.distribution ?? {};
  const distTotal = Object.values(dist).reduce((s, n) => s + (n ?? 0), 0);
  const distMax = Math.max(1, ...Object.values(dist).map((n) => n ?? 0));

  return (
    <div className="flex flex-col gap-5">
      {header}
      <div className="flex flex-wrap items-center gap-1.5" role="group" aria-label="Período">
        {PERIODS.map((p) => (
          <button
            key={p.key}
            type="button"
            aria-pressed={period === p.key}
            onClick={() => setPeriod(p.key)}
            className={cx(
              "h-8 rounded-md border px-3 text-sm transition-colors",
              period === p.key ? "border-primary bg-primary-soft font-medium text-primary" : "border-border text-muted hover:border-border-strong hover:text-text",
            )}
          >
            {p.label}
          </button>
        ))}
        {d && d.period.key !== "all" && (
          <span className="ml-2 text-sm text-subtle tabular">
            {formatDate(d.period.start)} – {formatDate(d.period.end)}
          </span>
        )}
      </div>

      <div className="grid grid-cols-2 gap-4 xl:grid-cols-4">
        <Kpi
          label="Valor conciliado"
          tone="success"
          icon={<CheckCircle2 />}
          loading={!cur}
          value={cur ? formatCents(cur.reconciled_cents) : ""}
          delta={prev && cur ? { value: pctChange(cur.reconciled_cents, prev.reconciled_cents), goodWhenUp: true } : undefined}
          sub={prev ? "vs. período anterior" : "no período"}
        />
        <Kpi
          label="Divergências"
          tone="danger"
          icon={<AlertTriangle />}
          loading={!cur}
          value={cur ? formatInt(cur.divergent_groups) : ""}
          delta={prev && cur ? { value: pctChange(cur.divergent_groups, prev.divergent_groups), goodWhenUp: false } : undefined}
          sub="grupos com diferença"
        />
        <Kpi
          label="Pendências"
          tone="warning"
          icon={<CircleDashed />}
          loading={!cur}
          value={cur ? formatInt(cur.open_groups) : ""}
          delta={prev && cur ? { value: pctChange(cur.open_groups, prev.open_groups), goodWhenUp: false } : undefined}
          sub="pendentes ou em revisão"
        />
        <Kpi
          label="Conciliações"
          tone="primary"
          icon={<GitCompareArrows />}
          loading={!cur}
          value={cur ? formatInt(cur.runs) : ""}
          sub={cur ? `${formatInt(cur.files)} arquivo(s) · ${formatInt(cur.records)} registros` : undefined}
        />
      </div>

      <div className="grid grid-cols-1 gap-4 xl:grid-cols-3">
        <Card className="xl:col-span-2">
          <CardHeader title="Valor conciliado por dia" description="Soma dos grupos conciliados nas execuções do período" />
          <div className="p-4">
            {!d ? (
              <Skeleton className="h-64" />
            ) : d.series.length === 0 ? (
              <EmptyState title="Sem conciliações no período" description="Escolha outro período ou execute uma nova conciliação." className="h-64 py-0" />
            ) : (
              <Suspense fallback={<Skeleton className="h-64" />}>
                <DailyChart series={d.series} />
              </Suspense>
            )}
          </div>
        </Card>

        <Card>
          <CardHeader title="Distribuição por situação" description={d ? `${formatInt(distTotal)} grupos no período` : undefined} />
          <div className="flex flex-col gap-2.5 p-4">
            {!d ? (
              [0, 1, 2, 3, 4].map((i) => <Skeleton key={i} className="h-6" />)
            ) : distTotal === 0 ? (
              <p className="py-8 text-center text-sm text-muted">Nenhum grupo no período.</p>
            ) : (
              <ul className="flex flex-col gap-2.5" aria-label="Grupos por situação">
                {STATUS_ORDER.filter((s) => (dist[s] ?? 0) > 0).map((s) => {
                  const meta = STATUS_META[s];
                  const n = dist[s] ?? 0;
                  return (
                    <li key={s} className="grid grid-cols-[minmax(0,9.5rem)_1fr_auto] items-center gap-3 text-sm">
                      <span className="flex min-w-0 items-center gap-1.5">
                        <meta.icon className="size-3.5 shrink-0 text-muted" aria-hidden />
                        <span className="truncate">{meta.label}</span>
                      </span>
                      <span className="h-2 overflow-hidden rounded-full bg-surface-2" aria-hidden>
                        <span className="block h-full rounded-full bg-primary" style={{ width: `${Math.max(2, (n / distMax) * 100)}%` }} />
                      </span>
                      <span className="text-right tabular">
                        {formatInt(n)} <span className="text-subtle">({((n / distTotal) * 100).toFixed(1).replace(".", ",")}%)</span>
                      </span>
                    </li>
                  );
                })}
              </ul>
            )}
          </div>
        </Card>
      </div>

      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        <Card>
          <CardHeader
            title="Operações recentes"
            actions={
              <Button size="sm" variant="ghost" onClick={() => navigate("history")}>
                Ver histórico
              </Button>
            }
          />
          <ul className="divide-y divide-border">
            {!d
              ? [0, 1, 2].map((i) => (
                  <li key={i} className="px-4 py-3">
                    <Skeleton className="h-5" />
                  </li>
                ))
              : d.recent_operations.length === 0
                ? <li className="px-4 py-6 text-center text-sm text-muted">Nenhuma operação registrada.</li>
                : d.recent_operations.map((op) => (
                    <li key={op.id} className="flex items-center justify-between gap-3 px-4 py-2.5 text-sm">
                      <span className="min-w-0 truncate" title={op.title}>
                        {op.title}
                      </span>
                      <span className={cx("shrink-0 text-xs", op.status === "failed" ? "text-danger" : "text-subtle")}>
                        {OP_STATUS[op.status] ?? op.status} · {formatRelative(op.started_at)}
                      </span>
                    </li>
                  ))}
          </ul>
        </Card>
        <Card>
          <CardHeader
            title="Arquivos recentes"
            actions={
              <Button size="sm" variant="ghost" onClick={() => navigate("spreadsheets")}>
                Ver planilhas
              </Button>
            }
          />
          <ul className="divide-y divide-border">
            {!d
              ? [0, 1, 2].map((i) => (
                  <li key={i} className="px-4 py-3">
                    <Skeleton className="h-5" />
                  </li>
                ))
              : d.recent_files.length === 0
                ? <li className="px-4 py-6 text-center text-sm text-muted">Nenhum arquivo importado.</li>
                : d.recent_files.map((f) => (
                    <li key={f.id}>
                      <button
                        type="button"
                        onClick={() => navigate("spreadsheets", { dataset: String(f.id) })}
                        className="flex w-full items-center gap-3 px-4 py-2.5 text-left text-sm hover:bg-surface-hover"
                      >
                        <FileSpreadsheet className="size-4 shrink-0 text-muted" aria-hidden />
                        <span className="min-w-0 flex-1 truncate" title={f.source_name}>
                          {f.name}
                        </span>
                        <span className="shrink-0 text-xs text-subtle tabular">
                          {formatInt(f.row_count)} linhas · {formatRelative(f.imported_at)}
                        </span>
                      </button>
                    </li>
                  ))}
          </ul>
        </Card>
      </div>
    </div>
  );
}
