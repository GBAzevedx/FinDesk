import * as DM from "@radix-ui/react-dropdown-menu";
import { ChevronDown, Download, FileSpreadsheet, FileText, Sheet } from "lucide-react";
import { useState } from "react";
import { Button } from "@/components/ui/Button";
import { call, EngineError, getTransport } from "@/services/engine/client";
import { useUi } from "@/stores/ui";
import { formatBytes, formatInt } from "@/utils/format";
import { safeFileName } from "./logic";
import type { TxExportResult, TxFilters, TxSortKey } from "./types";

const KINDS = [
  { kind: "xlsx", label: "Excel (XLSX)", icon: FileSpreadsheet, hint: "Transações, resumo dos indicadores e metodologia" },
  { kind: "csv", label: "CSV", icon: Sheet, hint: "Separado por ponto e vírgula, valores com vírgula decimal" },
  { kind: "pdf", label: "PDF", icon: FileText, hint: "Indicadores, metodologia e até 2.000 linhas" },
] as const;

export async function exportTransactions(opts: { kind: "xlsx" | "pdf" | "csv"; filters: TxFilters; sort: TxSortKey; descending: boolean; ids?: number[] }): Promise<void> {
  const ui = useUi.getState();
  const transport = getTransport();
  const date = new Date().toISOString().slice(0, 10);
  const base = opts.ids ? "transacoes_selecionadas" : "transacoes";
  const out = await transport.pickOutputFile(`${safeFileName(base)}_${date}.${opts.kind}`, opts.kind);
  if (!out) return;
  try {
    const r = await call<TxExportResult>(
      "transactions.export",
      { kind: opts.kind, filters: opts.filters, sort: opts.sort, descending: opts.descending, ids: opts.ids ?? null, out_file: out.token },
      { label: `Exportando transações (${opts.kind.toUpperCase()})`, timeoutMs: 30 * 60_000 },
    );
    ui.bumpData();
    const url = transport.downloadUrl(out.token);
    ui.toast({
      tone: "success",
      title: `${opts.kind.toUpperCase()} gerado e validado`,
      description: `${r.file_name} · ${formatInt(r.rows)} linha(s) · ${formatBytes(r.bytes)}`,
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
  } catch (e) {
    ui.toast({ tone: "error", title: "Falha na exportação", description: e instanceof EngineError ? e.message : "Erro inesperado." });
  }
}

export function TxExportMenu({ filters, sort, descending, disabled, label = "Exportar", ids }: { filters: TxFilters; sort: TxSortKey; descending: boolean; disabled?: boolean; label?: string; ids?: number[] }) {
  const [busy, setBusy] = useState(false);
  return (
    <DM.Root>
      <DM.Trigger asChild>
        <Button variant={ids ? "secondary" : "primary"} size={ids ? "sm" : "md"} icon={<Download className="size-4" />} loading={busy} disabled={disabled}>
          {label} <ChevronDown className="size-4" aria-hidden />
        </Button>
      </DM.Trigger>
      <DM.Portal>
        <DM.Content align="end" sideOffset={6} collisionPadding={8} className="z-50 w-80 rounded-lg border border-border bg-surface p-1 shadow-pop">
          {KINDS.map((k) => (
            <DM.Item
              key={k.kind}
              onSelect={async () => {
                setBusy(true);
                await exportTransactions({ kind: k.kind, filters, sort, descending, ...(ids ? { ids } : {}) });
                setBusy(false);
              }}
              className="flex cursor-pointer items-start gap-2.5 rounded-md px-2.5 py-2 outline-none data-[highlighted]:bg-surface-hover"
            >
              <k.icon className="mt-0.5 size-4 shrink-0 text-muted" aria-hidden />
              <span className="min-w-0">
                <span className="block text-base font-medium">{k.label}</span>
                <span className="block text-xs text-muted">{k.hint}</span>
              </span>
            </DM.Item>
          ))}
        </DM.Content>
      </DM.Portal>
    </DM.Root>
  );
}
