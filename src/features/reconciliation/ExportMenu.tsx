import * as DM from "@radix-ui/react-dropdown-menu";
import { ChevronDown, Download, FileSpreadsheet, FileText, Sheet } from "lucide-react";
import { useState } from "react";
import { Button } from "@/components/ui/Button";
import { Dialog } from "@/components/ui/Dialog";
import { Field, Select } from "@/components/ui/Field";
import { call, EngineError, getTransport } from "@/services/engine/client";
import type { ExportResult } from "@/services/engine/types";
import { useUi } from "@/stores/ui";
import { formatBytes } from "@/utils/format";
import { CSV_DELIMITERS, CSV_ENCODINGS, type CsvDelimiter, type CsvEncoding } from "./reconModel";

const KINDS = [
  { kind: "xlsx", label: "Excel (XLSX)", icon: FileSpreadsheet, hint: "Resumo executivo, resultados, divergências, pendências, estornos, decisões, registros de origem e metodologia" },
  { kind: "pdf", label: "PDF", icon: FileText, hint: "Relatório executivo com indicadores, gráfico, metodologia e limitações" },
  { kind: "csv", label: "CSV…", icon: Sheet, hint: "Todos os grupos · escolha codificação e separador" },
] as const;

export interface CsvOptions {
  encoding: CsvEncoding;
  delimiter: CsvDelimiter;
}

/** Tempo máximo de uma exportação grande (relatório completo de 100 mil grupos). */
const EXPORT_TIMEOUT_MS = 30 * 60_000;

function safeName(s: string): string {
  return s.normalize("NFKD").replace(/[^\w\s-]/g, "").trim().replace(/\s+/g, "_").slice(0, 60) || "conciliacao";
}

export async function exportRun(runId: number, runName: string, kind: "xlsx" | "pdf" | "csv", csv?: CsvOptions): Promise<void> {
  const ui = useUi.getState();
  const transport = getTransport();
  const date = new Date().toISOString().slice(0, 10);
  const out = await transport.pickOutputFile(`${safeName(runName)}_${date}.${kind}`, kind);
  if (!out) return;
  try {
    const params: Record<string, unknown> = { run_id: runId, kind, out_file: out.token };
    if (kind === "csv") {
      params.csv_encoding = csv?.encoding ?? "utf-8-sig";
      params.csv_delimiter = csv?.delimiter ?? ";";
    }
    const r = await call<ExportResult>("recon.export", params, { label: `Exportando ${kind.toUpperCase()}`, timeoutMs: EXPORT_TIMEOUT_MS });
    ui.bumpData();
    const url = transport.downloadUrl(out.token);
    ui.toast({
      tone: "success",
      title: `${kind.toUpperCase()} gerado e validado`,
      description: `${r.file_name} · ${formatBytes(r.bytes)} · reaberto e conferido (contagens e somas)`,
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

function CsvDialog({ open, onOpenChange, onConfirm }: { open: boolean; onOpenChange: (o: boolean) => void; onConfirm: (o: CsvOptions) => void }) {
  const [encoding, setEncoding] = useState<CsvEncoding>("utf-8-sig");
  const [delimiter, setDelimiter] = useState<CsvDelimiter>(";");
  return (
    <Dialog
      open={open}
      onOpenChange={onOpenChange}
      size="sm"
      title="Exportar CSV"
      description="Valores em reais com duas casas; células que começam com =, +, - ou @ são protegidas contra fórmulas."
      footer={
        <>
          <Button variant="ghost" onClick={() => onOpenChange(false)}>
            Cancelar
          </Button>
          <Button
            variant="primary"
            onClick={() => {
              onOpenChange(false);
              onConfirm({ encoding, delimiter });
            }}
          >
            Escolher destino
          </Button>
        </>
      }
    >
      <div className="flex flex-col gap-4">
        <Field label="Codificação" hint="UTF-8 com BOM abre corretamente no Excel em português.">
          {(id, d) => (
            <Select id={id} aria-describedby={d} value={encoding} onChange={(e) => setEncoding(e.target.value as CsvEncoding)}>
              {CSV_ENCODINGS.map((o) => (
                <option key={o.id} value={o.id}>
                  {o.label}
                </option>
              ))}
            </Select>
          )}
        </Field>
        <Field label="Separador" hint={delimiter === "," ? "Com vírgula como separador, o decimal usa ponto (1234.56)." : "O decimal usa vírgula (1234,56)."}>
          {(id, d) => (
            <Select id={id} aria-describedby={d} value={delimiter} onChange={(e) => setDelimiter(e.target.value as CsvDelimiter)}>
              {CSV_DELIMITERS.map((o) => (
                <option key={o.id} value={o.id}>
                  {o.label}
                </option>
              ))}
            </Select>
          )}
        </Field>
      </div>
    </Dialog>
  );
}

export function ExportMenu({ runId, runName }: { runId: number; runName: string }) {
  const [busy, setBusy] = useState(false);
  const [csvOpen, setCsvOpen] = useState(false);
  const runExport = async (kind: "xlsx" | "pdf" | "csv", csv?: CsvOptions) => {
    setBusy(true);
    try {
      await exportRun(runId, runName, kind, csv);
    } finally {
      setBusy(false);
    }
  };
  return (
    <>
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
                onSelect={() => (k.kind === "csv" ? setCsvOpen(true) : void runExport(k.kind))}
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
      <CsvDialog open={csvOpen} onOpenChange={setCsvOpen} onConfirm={(o) => void runExport("csv", o)} />
    </>
  );
}
