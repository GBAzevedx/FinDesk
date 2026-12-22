import { AlertTriangle, ArrowDownToLine, CircleDashed, Hash, Info, ReceiptText, TrendingUp, Undo2, Wallet } from "lucide-react";
import type { ReactNode } from "react";
import { Card } from "@/components/ui/Card";
import { Skeleton } from "@/components/ui/States";
import { Tooltip } from "@/components/ui/Tooltip";
import { cx } from "@/utils/cx";
import { formatCents, formatDate, formatInt } from "@/utils/format";
import { comparisonText, formatBps } from "./logic";
import type { DeltaKey, TxSummary } from "./types";

type Tone = "neutral" | "success" | "warning" | "danger" | "primary";
const TONES: Record<Tone, string> = {
  neutral: "text-muted bg-surface-2",
  success: "text-success bg-success-soft",
  warning: "text-warning bg-warning-soft",
  danger: "text-danger bg-danger-soft",
  primary: "text-primary bg-primary-soft",
};

function TxKpi({
  label,
  value,
  sub,
  icon,
  tone,
  method,
  delta,
  loading,
}: {
  label: string;
  value: string;
  sub?: ReactNode;
  icon: ReactNode;
  tone: Tone;
  method: string;
  delta?: { text: string; pct: number | null; goodWhenUp: boolean } | undefined;
  loading: boolean;
}) {
  return (
    <Card className="@container flex min-w-0 flex-col gap-1.5 p-3.5">
      <div className="flex items-center justify-between gap-2">
        <span className="flex min-w-0 items-center gap-1 text-sm font-medium text-muted">
          <span className="truncate">{label}</span>
          <Tooltip content={method}>
            <button type="button" aria-label={`Como é calculado: ${label}`} className="inline-flex size-5 shrink-0 items-center justify-center rounded text-subtle hover:text-text focus-visible:ring-2 focus-visible:ring-primary focus-visible:outline-none">
              <Info className="size-3.5" aria-hidden />
            </button>
          </Tooltip>
        </span>
        <span className={cx("flex size-7 shrink-0 items-center justify-center rounded-md [&_svg]:size-4", TONES[tone])}>{icon}</span>
      </div>
      {loading ? (
        <Skeleton className="h-7 w-28" />
      ) : (
        <div className="truncate text-base leading-7 font-semibold tracking-tight tabular @[10rem]:text-lg @[12.5rem]:text-[20px]" title={value}>
          {value}
        </div>
      )}
      <div className="flex min-h-4 flex-col gap-0.5 text-xs text-muted">
        {sub && <span className="line-clamp-2">{sub}</span>}
        {delta && !loading && (
          <span
            className={cx(
              "truncate tabular",
              delta.pct === null || delta.pct === 0 ? "text-subtle" : (delta.pct > 0) === delta.goodWhenUp ? "text-success" : "text-danger",
            )}
            title={delta.text}
          >
            {delta.text}
          </span>
        )}
      </div>
    </Card>
  );
}

export function KpiStrip({ summary, loading }: { summary: TxSummary | null; loading: boolean }) {
  const s = summary;
  const c = s?.current;
  const m = s?.methodology ?? {};
  const cmp = s?.comparison.status ?? "not_applicable";
  const delta = (k: DeltaKey, goodWhenUp: boolean) => (s ? { text: comparisonText(cmp, s.deltas[k].pct_bps), pct: cmp === "ok" ? s.deltas[k].pct_bps : null, goodWhenUp } : undefined);
  const busy = loading || !c;
  return (
    <section aria-label="Indicadores" className="flex flex-col gap-2">
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-3 xl:grid-cols-4 min-[1800px]:grid-cols-7">
        <TxKpi label="Volume processado" tone="primary" icon={<TrendingUp />} method={m.volume ?? ""} loading={busy} value={c ? formatCents(c.volume_cents) : ""} sub="lado esperado + gerais, sem estornos" delta={delta("volume_cents", true)} />
        <TxKpi label="Ticket médio" tone="neutral" icon={<ReceiptText />} method={m.ticket ?? ""} loading={busy} value={c && c.ticket_cents !== null ? formatCents(c.ticket_cents) : c ? "—" : ""} delta={delta("ticket_cents", true)} />
        <TxKpi label="Transações" tone="neutral" icon={<Hash />} method={m.count ?? ""} loading={busy} value={c ? formatInt(c.count) : ""} sub={c ? `${formatInt(c.rows)} linhas no filtro` : undefined} delta={delta("count", true)} />
        <TxKpi
          label="Divergências"
          tone="danger"
          icon={<AlertTriangle />}
          method={m.divergence ?? ""}
          loading={busy}
          value={c ? (c.divergence_bps === null ? "—" : formatBps(c.divergence_bps)) : ""}
          sub={c ? (c.linked ? `${formatInt(c.divergent)} de ${formatInt(c.linked)} conciliadas` : "sem conciliação vinculada") : undefined}
          delta={delta("divergence_bps", false)}
        />
        <TxKpi label="Estornos" tone="neutral" icon={<Undo2 />} method={m.reversals ?? ""} loading={busy} value={c ? formatInt(c.reversals) : ""} sub={c ? formatCents(c.reversals_cents) : undefined} delta={delta("reversals", false)} />
        <TxKpi
          label="Valor pendente"
          tone="warning"
          icon={<CircleDashed />}
          method={m.pending ?? ""}
          loading={busy}
          value={c ? (s?.has_expected_source ? formatCents(c.pending_cents) : "—") : ""}
          sub={c ? (s?.has_expected_source ? `${formatInt(c.pending)} sem repasse · ${formatInt(c.unreconciled)} não conciliadas (${formatCents(c.unreconciled_cents)})` : "sem fonte de pagamentos esperados") : undefined}
          delta={delta("pending_cents", false)}
        />
        <TxKpi
          label="Valor recebido"
          tone="success"
          icon={<ArrowDownToLine />}
          method={m.received ?? ""}
          loading={busy}
          value={c ? (s?.has_settlement_source ? formatCents(c.received_cents) : "—") : ""}
          sub={c ? (s?.has_settlement_source ? `${formatInt(c.received_count)} repasse(s)` : "sem fonte de repasses") : undefined}
          delta={delta("received_cents", true)}
        />
      </div>
      {s && (
        <p className="flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-subtle">
          <span className="inline-flex items-center gap-1">
            <Wallet className="size-3.5" aria-hidden />
            Datas das transações (não da importação ou da conciliação).
          </span>
          {s.period && (
            <span className="tabular">
              Período: {formatDate(s.period.start)} – {formatDate(s.period.end)}
              {s.comparison.period && ` · anterior: ${formatDate(s.comparison.period.start)} – ${formatDate(s.comparison.period.end)}`}
            </span>
          )}
          <Tooltip content={m.comparison ?? ""}>
            <button type="button" className="underline decoration-dotted underline-offset-2 hover:text-text">
              Como a comparação é feita
            </button>
          </Tooltip>
        </p>
      )}
      {s?.warnings.map((w) => (
        <div key={w.code + w.run_id} role="alert" className="flex items-start gap-2 rounded-md border border-warning/40 bg-warning-soft px-3 py-2 text-sm text-warning">
          <AlertTriangle className="mt-0.5 size-4 shrink-0" aria-hidden />
          <span className="text-text">{w.message}</span>
        </div>
      ))}
    </section>
  );
}
