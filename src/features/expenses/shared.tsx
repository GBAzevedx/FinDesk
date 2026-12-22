/**
 * Componentes genéricos usados pelas telas de Despesas e Benefícios (ficam na pasta do módulo,
 * conforme docs/MODULE_DEVELOPMENT.md). Nada aqui usa diálogos nativos.
 */
import { AlertTriangle, Info, X } from "lucide-react";
import { type KeyboardEvent, type ReactNode, useEffect, useRef, useState } from "react";
import { Button } from "@/components/ui/Button";
import { Dialog } from "@/components/ui/Dialog";
import { Select } from "@/components/ui/Field";
import { Kpi } from "@/components/ui/Kpi";
import { Tooltip } from "@/components/ui/Tooltip";
import { call, type EngineError, getTransport } from "@/services/engine/client";
import { useUi } from "@/stores/ui";
import { cx } from "@/utils/cx";
import { formatBytes, formatCents } from "@/utils/format";
import type { ReportResult } from "./types";

export function useDebounced<T>(value: T, ms = 250): T {
  const [v, setV] = useState(value);
  useEffect(() => {
    const t = setTimeout(() => setV(value), ms);
    return () => clearTimeout(t);
  }, [value, ms]);
  return v;
}

/** Abas acessíveis (setas esquerda/direita, Home/End). */
export function Tabs<T extends string>({ tabs, value, onChange, label }: { tabs: { id: T; label: string; icon?: ReactNode; badge?: ReactNode }[]; value: T; onChange: (id: T) => void; label: string }) {
  const refs = useRef<(HTMLButtonElement | null)[]>([]);
  const onKey = (e: KeyboardEvent<HTMLButtonElement>, i: number) => {
    let next = -1;
    if (e.key === "ArrowRight") next = (i + 1) % tabs.length;
    else if (e.key === "ArrowLeft") next = (i - 1 + tabs.length) % tabs.length;
    else if (e.key === "Home") next = 0;
    else if (e.key === "End") next = tabs.length - 1;
    if (next < 0) return;
    e.preventDefault();
    const t = tabs[next];
    if (!t) return;
    onChange(t.id);
    refs.current[next]?.focus();
  };
  return (
    <div role="tablist" aria-label={label} className="flex flex-wrap gap-1 border-b border-border">
      {tabs.map((t, i) => {
        const on = t.id === value;
        return (
          <button
            key={t.id}
            ref={(el) => {
              refs.current[i] = el;
            }}
            role="tab"
            type="button"
            id={`tab-${t.id}`}
            aria-selected={on}
            aria-controls={`panel-${t.id}`}
            tabIndex={on ? 0 : -1}
            onClick={() => onChange(t.id)}
            onKeyDown={(e) => onKey(e, i)}
            className={cx(
              "-mb-px inline-flex h-10 items-center gap-2 border-b-2 px-3 text-base whitespace-nowrap transition-colors [&_svg]:size-4",
              on ? "border-primary font-medium text-text" : "border-transparent text-muted hover:text-text",
            )}
          >
            {t.icon}
            {t.label}
            {t.badge}
          </button>
        );
      })}
    </div>
  );
}

export function TabPanel({ id, children }: { id: string; children: ReactNode }) {
  return (
    <div role="tabpanel" id={`panel-${id}`} aria-labelledby={`tab-${id}`} className="flex flex-col gap-5">
      {children}
    </div>
  );
}

/** KPI com a origem/metodologia do número em tooltip acessível. */
export function KpiInfo({ methodology, ...props }: Parameters<typeof Kpi>[0] & { methodology: string }) {
  return (
    <div className="relative min-w-0">
      {/* O botão de metodologia fica no canto: o texto de apoio reserva espaço para não passar por baixo dele. */}
      <Kpi {...props} sub={props.sub !== undefined ? <span className="line-clamp-2 block pr-6">{props.sub}</span> : undefined} />
      <Tooltip content={methodology}>
        <button
          type="button"
          aria-label={`Como é calculado: ${props.label}. ${methodology}`}
          className="absolute right-3 bottom-3 inline-flex size-6 items-center justify-center rounded-md text-subtle hover:bg-surface-hover hover:text-text"
        >
          <Info className="size-3.5" aria-hidden />
        </button>
      </Tooltip>
    </div>
  );
}

/** Valor monetário alinhado à direita, com tabular-nums; negativos em destaque. */
export function Money({ cents, sign, muted, className }: { cents: number | null | undefined; sign?: boolean; muted?: boolean; className?: string }) {
  if (cents === null || cents === undefined) return <span className="text-subtle">—</span>;
  return (
    <span className={cx("tabular whitespace-nowrap", cents < 0 && "text-danger", muted && cents === 0 && "text-subtle", className)}>{formatCents(cents, { sign })}</span>
  );
}

/** Confirmação com componente próprio (nada de confirm nativo). */
export function ConfirmDialog({
  open,
  onOpenChange,
  title,
  description,
  confirmLabel,
  danger,
  onConfirm,
  children,
}: {
  open: boolean;
  onOpenChange: (o: boolean) => void;
  title: string;
  description?: ReactNode;
  confirmLabel: string;
  danger?: boolean;
  onConfirm: () => Promise<void> | void;
  children?: ReactNode;
}) {
  const [busy, setBusy] = useState(false);
  return (
    <Dialog
      open={open}
      onOpenChange={(o) => !busy && onOpenChange(o)}
      title={title}
      description={description}
      size="sm"
      dismissible={!busy}
      footer={
        <>
          <Button variant="ghost" disabled={busy} onClick={() => onOpenChange(false)}>
            Cancelar
          </Button>
          <Button
            variant={danger ? "danger" : "primary"}
            loading={busy}
            onClick={async () => {
              setBusy(true);
              try {
                await onConfirm();
                onOpenChange(false);
              } finally {
                setBusy(false);
              }
            }}
          >
            {confirmLabel}
          </Button>
        </>
      }
    >
      {danger && (
        <p className="flex items-start gap-2 text-sm text-muted">
          <AlertTriangle className="mt-0.5 size-4 shrink-0 text-danger" aria-hidden />
          Esta ação não pode ser desfeita.
        </p>
      )}
      {children}
    </Dialog>
  );
}

/** Painel lateral de detalhe (coluna em telas largas, gaveta sobreposta nas estreitas). Esc fecha. */
export function SidePanel({ title, onClose, children, footer }: { title: ReactNode; onClose: () => void; children: ReactNode; footer?: ReactNode }) {
  useEffect(() => {
    const onKey = (e: globalThis.KeyboardEvent) => e.key === "Escape" && !document.querySelector('[role="dialog"]') && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);
  return (
    <div className="fixed inset-y-0 right-0 z-40 w-[min(440px,100vw)] shadow-pop xl:static xl:z-auto xl:w-[420px] xl:shrink-0 xl:shadow-none">
      <aside aria-label="Detalhes" className="flex h-full min-h-0 w-full flex-col border-l border-border bg-surface">
        <div className="flex items-start justify-between gap-3 border-b border-border px-4 py-3">
          <div className="min-w-0 text-md font-semibold">{title}</div>
          <button type="button" aria-label="Fechar detalhes" onClick={onClose} className="inline-flex size-8 shrink-0 items-center justify-center rounded-md text-muted hover:bg-surface-hover hover:text-text">
            <X className="size-4" aria-hidden />
          </button>
        </div>
        <div className="min-h-0 flex-1 overflow-auto px-4 py-3">{children}</div>
        {footer && <div className="flex flex-wrap gap-2 border-t border-border px-4 py-3">{footer}</div>}
      </aside>
    </div>
  );
}

export function DetailRow({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="grid grid-cols-[130px_1fr] gap-2 border-b border-border py-1.5 text-sm last:border-0">
      <dt className="text-muted">{label}</dt>
      <dd className="min-w-0 break-words">{children}</dd>
    </div>
  );
}

/** Seleção do arquivo de saída e chamada ao motor; mostra aviso com resultado validado. */
export async function exportReport(method: string, params: Record<string, unknown>, defaultName: string, kind: "xlsx" | "pdf" | "csv"): Promise<ReportResult | null> {
  const ui = useUi.getState();
  const transport = getTransport();
  const out = await transport.pickOutputFile(`${defaultName}.${kind}`, kind);
  if (!out) return null;
  try {
    const r = await call<ReportResult>(method, { ...params, format: kind, out_file: out.token }, { label: `Gerando ${kind.toUpperCase()}`, timeoutMs: 30 * 60_000 });
    ui.bumpData();
    const url = transport.downloadUrl(out.token);
    ui.toast({
      tone: "success",
      title: `${kind.toUpperCase()} gerado e validado`,
      description: `${r.file_name} · ${formatBytes(r.bytes)} · ${r.rows} linha(s)`,
      action: url
        ? {
            label: "Baixar arquivo",
            onClick: () => {
              const a = document.createElement("a");
              a.href = url;
              a.download = r.file_name;
              a.click();
            },
          }
        : undefined,
    });
    return r;
  } catch (e) {
    ui.toast({ tone: "error", title: "Falha na exportação", description: (e as EngineError).message });
    return null;
  }
}

export function toastError(title: string, e: unknown): void {
  useUi.getState().toast({ tone: "error", title, description: (e as EngineError)?.message ?? String(e) });
}

export function toastOk(title: string, description?: string): void {
  useUi.getState().toast({ tone: "success", title, description });
}

/** Linha de aviso compacta. */
export function Notice({ tone = "info", children }: { tone?: "info" | "warning" | "danger"; children: ReactNode }) {
  const cls = { info: "bg-info-soft text-info", warning: "bg-warning-soft text-warning", danger: "bg-danger-soft text-danger" }[tone];
  return (
    <div role={tone === "danger" ? "alert" : "status"} className={cx("flex items-start gap-2 rounded-md px-3 py-2 text-sm", cls)}>
      {tone === "info" ? <Info className="mt-0.5 size-4 shrink-0" aria-hidden /> : <AlertTriangle className="mt-0.5 size-4 shrink-0" aria-hidden />}
      <div className="min-w-0 text-text">{children}</div>
    </div>
  );
}

export interface SimpleColumn<T> {
  key: string;
  header: ReactNode;
  align?: "left" | "right";
  className?: string;
  render: (row: T) => ReactNode;
}

/** Tabela estática para listas curtas (prévias, cadastros, orçamentos). Listas longas usam VirtualTable. */
export function SimpleTable<T>({ columns, rows, rowKey, caption, empty, maxHeight = 360, onRowClick }: { columns: SimpleColumn<T>[]; rows: T[]; rowKey: (r: T) => string | number; caption: string; empty?: ReactNode; maxHeight?: number; onRowClick?: (r: T) => void }) {
  if (rows.length === 0) return <div className="px-4 py-6 text-center text-sm text-muted">{empty ?? "Nada a exibir."}</div>;
  return (
    <div className="overflow-auto" style={{ maxHeight }}>
      <table className="w-full border-collapse text-sm">
        <caption className="sr-only">{caption}</caption>
        <thead className="sticky top-0 z-[1] bg-surface-2">
          <tr>
            {columns.map((c) => (
              <th key={c.key} scope="col" className={cx("border-b border-border px-3 py-2 text-xs font-semibold whitespace-nowrap text-muted", c.align === "right" ? "text-right" : "text-left")}>
                {c.header}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr key={rowKey(r)} className={cx("border-b border-border last:border-0", onRowClick && "cursor-pointer hover:bg-surface-hover")} onClick={onRowClick ? () => onRowClick(r) : undefined}>
              {columns.map((c) => (
                <td key={c.key} className={cx("px-3 py-1.5 align-top", c.align === "right" && "text-right tabular whitespace-nowrap", c.className)}>
                  {c.render(r)}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

/** Seletor simples de colunas do conjunto para o mapeamento. */
export function ColumnSelect({ id, value, columns, onChange, optional, describedBy }: { id: string; value: string; columns: string[]; onChange: (v: string) => void; optional?: boolean; describedBy?: string }) {
  return (
    <Select id={id} aria-describedby={describedBy} value={value} onChange={(e) => onChange(e.target.value)}>
      <option value="">{optional ? "— não usar —" : "— escolha a coluna —"}</option>
      {columns.map((c) => (
        <option key={c} value={c}>
          {c}
        </option>
      ))}
    </Select>
  );
}
