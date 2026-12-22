import { AlertOctagon, ChevronDown, RefreshCw } from "lucide-react";
import { type ReactNode, useState } from "react";
import { restartEngine } from "@/services/engine/client";
import { cx } from "@/utils/cx";
import { Button } from "./Button";

export function Skeleton({ className }: { className?: string }) {
  return <div aria-hidden className={cx("rounded-md bg-surface-2 [animation:skeleton_1.4s_ease-in-out_infinite]", className)} />;
}

export function EmptyState({
  icon,
  title,
  description,
  actions,
  className,
}: {
  icon?: ReactNode;
  title: string;
  description?: ReactNode;
  actions?: ReactNode;
  className?: string;
}) {
  return (
    <div className={cx("flex flex-col items-center justify-center px-6 py-12 text-center", className)}>
      {icon && <div className="mb-3 flex size-10 items-center justify-center rounded-lg bg-surface-2 text-muted [&_svg]:size-5">{icon}</div>}
      <h3 className="text-md font-semibold">{title}</h3>
      {description && <p className="mt-1 max-w-md text-base text-muted">{description}</p>}
      {actions && <div className="mt-4 flex flex-wrap justify-center gap-2">{actions}</div>}
    </div>
  );
}

const FRIENDLY: Record<string, string> = {
  engine_unavailable: "O motor de processamento local não está disponível.",
  engine_crashed: "O motor de processamento foi encerrado inesperadamente.",
  timeout: "A operação demorou mais do que o esperado e foi cancelada.",
};

export function ErrorState({
  error,
  onRetry,
  compact,
}: {
  error: { code: string; message: string; details?: Record<string, unknown> };
  onRetry?: () => void;
  compact?: boolean;
}) {
  const [open, setOpen] = useState(false);
  const engineDown = error.code === "engine_unavailable" || error.code === "engine_crashed";
  return (
    <div role="alert" className={cx("flex flex-col items-center text-center", compact ? "py-6" : "py-12", "px-6")}>
      <div className="mb-3 flex size-10 items-center justify-center rounded-lg bg-danger-soft text-danger">
        <AlertOctagon className="size-5" aria-hidden />
      </div>
      <h3 className="text-md font-semibold">Não foi possível concluir</h3>
      <p className="mt-1 max-w-lg text-base text-muted">{FRIENDLY[error.code] ?? error.message}</p>
      <div className="mt-4 flex gap-2">
        {engineDown && (
          <Button variant="primary" icon={<RefreshCw className="size-4" />} onClick={restartEngine}>
            Reiniciar motor
          </Button>
        )}
        {onRetry && (
          <Button icon={<RefreshCw className="size-4" />} onClick={onRetry}>
            Tentar novamente
          </Button>
        )}
      </div>
      <button
        type="button"
        onClick={() => setOpen((o) => !o)}
        aria-expanded={open}
        className="mt-4 inline-flex items-center gap-1 text-xs text-subtle hover:text-text"
      >
        Detalhes técnicos <ChevronDown className={cx("size-3.5 transition-transform", open && "rotate-180")} aria-hidden />
      </button>
      {open && (
        <pre className="mt-2 max-w-lg overflow-auto rounded-md bg-surface-2 px-3 py-2 text-left text-xs whitespace-pre-wrap text-muted">
          {`código: ${error.code}${error.details && Object.keys(error.details).length ? `\n${JSON.stringify(error.details, null, 2)}` : ""}`}
        </pre>
      )}
    </div>
  );
}

export function ProgressBar({ done, total, label }: { done: number; total: number; label?: string }) {
  const determinate = total > 0;
  const pct = determinate ? Math.min(100, Math.round((done / total) * 100)) : 0;
  return (
    <div className="w-full">
      <div
        role="progressbar"
        aria-label={label}
        aria-valuemin={0}
        aria-valuemax={determinate ? 100 : undefined}
        aria-valuenow={determinate ? pct : undefined}
        className="relative h-1.5 w-full overflow-hidden rounded-full bg-surface-2"
      >
        {determinate ? (
          <div className="h-full rounded-full bg-primary transition-[width] duration-200" style={{ width: `${pct}%` }} />
        ) : (
          <div className="absolute inset-y-0 w-2/5 rounded-full bg-primary [animation:indeterminate_1.2s_ease-in-out_infinite]" />
        )}
      </div>
    </div>
  );
}

export function Kbd({ children }: { children: ReactNode }) {
  return (
    <kbd className="inline-flex h-5 min-w-5 items-center justify-center rounded border border-border bg-surface-2 px-1 font-sans text-[11px] font-medium text-muted">
      {children}
    </kbd>
  );
}
