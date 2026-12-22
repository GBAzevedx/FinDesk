import * as DM from "@radix-ui/react-dropdown-menu";
import { ChevronDown, Download, FileSpreadsheet, FileText, Sheet } from "lucide-react";
import { useState } from "react";
import { Button } from "@/components/ui/Button";
import { call, EngineError, getTransport } from "@/services/engine/client";
import type { ExportResult } from "@/services/engine/types";
import { useUi } from "@/stores/ui";
import { formatBytes } from "@/utils/format";

const KINDS = [
  { kind: "xlsx", label: "Excel (XLSX)", icon: FileSpreadsheet, hint: "Resumo, resultados, divergências, decisões e metodologia" },
  { kind: "pdf", label: "PDF", icon: FileText, hint: "Relatório executivo para impressão" },
  { kind: "csv", label: "CSV", icon: Sheet, hint: "Todos os grupos, separado por ponto e vírgula" },
] as const;

function safeName(s: string): string {
  return s.normalize("NFKD").replace(/[^\w\s-]/g, "").trim().replace(/\s+/g, "_").slice(0, 60) || "conciliacao";
}

export async function exportRun(runId: number, runName: string, kind: "xlsx" | "pdf" | "csv"): Promise<void> {
  const ui = useUi.getState();
  const transport = getTransport();
  const date = new Date().toISOString().slice(0, 10);
  const out = await transport.pickOutputFile(`${safeName(runName)}_${date}.${kind}`, kind);
  if (!out) return;
  try {
    const r = await call<ExportResult>("export.run", { run_id: runId, kind, file: out.token }, { label: `Exportando ${kind.toUpperCase()}` });
    ui.bumpData();
    const url = transport.downloadUrl(out.token);
    ui.toast({
      tone: "success",
      title: `${kind.toUpperCase()} gerado e validado`,
      description: `${r.file_name} · ${formatBytes(r.bytes)}`,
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
    ui.toast({ tone: "error", title: "Falha na exportação", description: (e as EngineError).message });
  }
}

export function ExportMenu({ runId, runName }: { runId: number; runName: string }) {
  const [busy, setBusy] = useState(false);
  return (
    <DM.Root>
      <DM.Trigger asChild>
        <Button variant="primary" icon={<Download className="size-4" />} loading={busy}>
          Exportar <ChevronDown className="size-4" aria-hidden />
        </Button>
      </DM.Trigger>
      <DM.Portal>
        <DM.Content align="end" sideOffset={6} collisionPadding={8} className="z-50 w-80 rounded-lg border border-border bg-surface p-1 shadow-pop">
          {KINDS.map((k) => (
            <DM.Item
              key={k.kind}
              onSelect={async () => {
                setBusy(true);
                await exportRun(runId, runName, k.kind);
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
