import type { ReactNode } from "react";
import { cx } from "@/utils/cx";
import { Card } from "./Card";
import { Skeleton } from "./States";

export function Kpi({
  label,
  value,
  sub,
  icon,
  tone = "neutral",
  loading,
  delta,
}: {
  label: string;
  value: ReactNode;
  sub?: ReactNode;
  icon?: ReactNode;
  tone?: "neutral" | "success" | "warning" | "danger" | "primary";
  loading?: boolean;
  /** Variação percentual vs. período anterior; null = sem base de comparação. */
  delta?: { value: number | null; goodWhenUp: boolean } | undefined;
}) {
  const toneCls = { neutral: "text-muted bg-surface-2", success: "text-success bg-success-soft", warning: "text-warning bg-warning-soft", danger: "text-danger bg-danger-soft", primary: "text-primary bg-primary-soft" }[tone];
  return (
    <Card className="@container flex min-w-0 flex-col gap-2 p-4">
      <div className="flex items-center justify-between gap-2">
        <span className="truncate text-sm font-medium text-muted">{label}</span>
        {icon && <span className={cx("flex size-7 shrink-0 items-center justify-center rounded-md [&_svg]:size-4", toneCls)}>{icon}</span>}
      </div>
      {loading ? (
        <Skeleton className="h-7 w-32" />
      ) : (
        // Valores em dinheiro não podem aparecer cortados: a fonte diminui com a largura do cartão (container query).
        <div className="truncate text-base leading-7 font-semibold tracking-tight tabular @[10rem]:text-lg @[13rem]:text-[22px]" title={typeof value === "string" ? value : undefined}>
          {value}
        </div>
      )}
      <div className="flex min-h-4 items-start gap-2 text-xs text-muted">
        {delta && delta.value !== null && !loading && (
          <span
            className={cx(
              "font-medium tabular",
              delta.value === 0 ? "text-muted" : (delta.value > 0) === delta.goodWhenUp ? "text-success" : "text-danger",
            )}
          >
            {delta.value > 0 ? "▲" : delta.value < 0 ? "▼" : "■"} {Math.abs(delta.value).toFixed(0)}%
          </span>
        )}
        {sub && <span className="line-clamp-2 min-w-0">{sub}</span>}
      </div>
    </Card>
  );
}
