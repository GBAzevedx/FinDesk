import { FileSpreadsheet, FileText, FileType2, ShieldAlert } from "lucide-react";
import { useState } from "react";
import { Button } from "@/components/ui/Button";
import { Card, CardHeader } from "@/components/ui/Card";
import { Field, Select } from "@/components/ui/Field";
import { formatMonth, safeFileName } from "@/features/expenses/logic";
import { exportReport, Notice } from "@/features/expenses/shared";
import type { ReportResult } from "@/features/expenses/types";
import { formatBytes } from "@/utils/format";
import type { Batch } from "./types";

const FORMATS = [
  { kind: "xlsx", label: "Excel (XLSX)", icon: FileSpreadsheet, hint: "Resumo, inconsistências, totais por departamento e categoria, metodologia." },
  { kind: "pdf", label: "PDF", icon: FileText, hint: "Relatório paginado da conferência." },
  { kind: "csv", label: "CSV", icon: FileType2, hint: "Somente as inconsistências; separador “;” e UTF-8." },
] as const;

export function ReportsTab({ batches, batchId, onBatch }: { batches: Batch[] | null; batchId: number | null; onBatch: (id: number | null) => void }) {
  const [reveal, setReveal] = useState(false);
  const [busy, setBusy] = useState<string | null>(null);
  const [last, setLast] = useState<ReportResult | null>(null);
  const batch = (batches ?? []).find((b) => b.id === batchId) ?? null;

  async function run(kind: "xlsx" | "pdf" | "csv") {
    if (!batch) return;
    setBusy(kind);
    try {
      const r = await exportReport("benefit.report", { batch_id: batch.id, reveal }, safeFileName(`beneficios-${batch.competence}-${batch.name}`), kind);
      if (r) setLast(r);
    } finally {
      setBusy(null);
    }
  }

  return (
    <div className="grid gap-4 xl:grid-cols-[minmax(320px,420px)_1fr]">
      <Card>
        <CardHeader title="Parâmetros" />
        <div className="flex flex-col gap-3 p-4">
          <Field label="Lote">
            {(id) => (
              <Select id={id} value={batchId ?? ""} onChange={(e) => onBatch(e.target.value ? Number(e.target.value) : null)}>
                <option value="">— escolha o lote —</option>
                {(batches ?? []).map((b) => (
                  <option key={b.id} value={b.id}>
                    {formatMonth(b.competence)} — {b.name}
                  </option>
                ))}
              </Select>
            )}
          </Field>
          <label className="inline-flex items-start gap-2 text-sm">
            <input type="checkbox" className="mt-0.5 size-4 accent-[var(--primary)]" checked={reveal} onChange={(e) => setReveal(e.target.checked)} />
            <span>Incluir CPF completo no arquivo</span>
          </label>
          {reveal ? (
            <Notice tone="warning">
              <span className="inline-flex items-center gap-1.5 font-medium">
                <ShieldAlert className="size-4" aria-hidden /> Dado pessoal.
              </span>{" "}
              O arquivo terá CPFs completos. Guarde-o em local protegido e compartilhe apenas com quem precisa.
            </Notice>
          ) : (
            <p className="text-xs text-subtle">Por padrão os CPFs saem mascarados (***.456.789-**).</p>
          )}
        </div>
      </Card>
      <Card>
        <CardHeader title="Exportar inconsistências" description="Arquivo novo, gravado de forma atômica e reaberto para validação (contagem de linhas e soma das diferenças em centavos)." />
        <div className="grid gap-3 p-4 sm:grid-cols-3">
          {FORMATS.map((f) => (
            <div key={f.kind} className="flex flex-col gap-2 rounded-md border border-border p-3">
              <f.icon className="size-5 text-muted" aria-hidden />
              <p className="font-medium">{f.label}</p>
              <p className="flex-1 text-sm text-muted">{f.hint}</p>
              <Button variant="primary" size="sm" disabled={!batch || (busy !== null && busy !== f.kind)} loading={busy === f.kind} onClick={() => run(f.kind)}>
                Exportar {f.kind.toUpperCase()}
              </Button>
            </div>
          ))}
        </div>
        {last && (
          <div className="px-4 pb-4">
            <Notice>
              Último arquivo: <strong>{last.file_name}</strong> · {formatBytes(last.bytes)} · {last.rows} linha(s) · {last.validated ? "validado após reabertura" : "não validado"}.
            </Notice>
          </div>
        )}
      </Card>
    </div>
  );
}
