import { FileSpreadsheet, FileText, FileType2 } from "lucide-react";
import { useState } from "react";
import { Button } from "@/components/ui/Button";
import { Card, CardHeader } from "@/components/ui/Card";
import { Field, Input, Select } from "@/components/ui/Field";
import { cx } from "@/utils/cx";
import { formatBytes } from "@/utils/format";
import { EXPENSE_STATUS, EXPENSE_STATUS_ORDER, isValidIsoDate, monthRange } from "./logic";
import { exportReport, Notice } from "./shared";
import type { ExpenseStatus, ReportResult } from "./types";

const FORMATS = [
  { kind: "xlsx", label: "Excel (XLSX)", icon: FileSpreadsheet, hint: "Resumo, agrupamento, despesas e metodologia em abas." },
  { kind: "pdf", label: "PDF", icon: FileText, hint: "Relatório paginado para impressão e arquivo." },
  { kind: "csv", label: "CSV", icon: FileType2, hint: "Linhas detalhadas; separador “;” e UTF-8." },
] as const;

export function ReportsTab({ month }: { month: string }) {
  const r = monthRange(month);
  const [start, setStart] = useState(r.start);
  const [end, setEnd] = useState(r.end);
  const [by, setBy] = useState<"category" | "department">("category");
  const [statuses, setStatuses] = useState<ExpenseStatus[]>(["pending", "submitted", "approved", "reimbursed"]);
  const [busy, setBusy] = useState<string | null>(null);
  const [last, setLast] = useState<ReportResult | null>(null);
  const err = !isValidIsoDate(start) || !isValidIsoDate(end) ? "Informe datas válidas." : start > end ? "A data inicial é posterior à final." : statuses.length === 0 ? "Escolha ao menos uma situação." : null;

  async function run(kind: "xlsx" | "pdf" | "csv") {
    if (err) return;
    setBusy(kind);
    try {
      const res = await exportReport("expense.report", { by, start, end, statuses }, `despesas-${by === "category" ? "categoria" : "departamento"}-${start}-a-${end}`, kind);
      if (res) setLast(res);
    } finally {
      setBusy(null);
    }
  }

  return (
    <div className="grid gap-4 xl:grid-cols-[minmax(320px,420px)_1fr]">
      <Card>
        <CardHeader title="Parâmetros" description="O arquivo é novo, gravado de forma atômica e reaberto para validação antes do aviso de sucesso." />
        <div className="flex flex-col gap-3 p-4">
          <div className="grid grid-cols-2 gap-3">
            <Field label="De">{(id) => <Input id={id} type="date" value={start} onChange={(e) => setStart(e.target.value)} />}</Field>
            <Field label="Até">{(id) => <Input id={id} type="date" value={end} onChange={(e) => setEnd(e.target.value)} />}</Field>
          </div>
          <Field label="Agrupar por">
            {(id) => (
              <Select id={id} value={by} onChange={(e) => setBy(e.target.value as "category" | "department")}>
                <option value="category">Categoria</option>
                <option value="department">Departamento</option>
              </Select>
            )}
          </Field>
          <fieldset>
            <legend className="mb-1.5 text-sm font-medium">Situações incluídas</legend>
            <div className="flex flex-wrap gap-1.5">
              {EXPENSE_STATUS_ORDER.map((s) => {
                const on = statuses.includes(s);
                return (
                  <button
                    key={s}
                    type="button"
                    aria-pressed={on}
                    onClick={() => setStatuses((cur) => (on ? cur.filter((x) => x !== s) : [...cur, s]))}
                    className={cx("inline-flex h-8 items-center rounded-md border px-2.5 text-sm", on ? "border-primary bg-primary-soft font-medium text-primary" : "border-border text-muted hover:text-text")}
                  >
                    {EXPENSE_STATUS[s].label}
                  </button>
                );
              })}
            </div>
          </fieldset>
          {err && <Notice tone="warning">{err}</Notice>}
        </div>
      </Card>
      <Card>
        <CardHeader title="Gerar relatório" description="Despesas por categoria ou departamento no período, com totais líquidos, despesas, estornos e itens sem comprovante." />
        <div className="grid gap-3 p-4 sm:grid-cols-3">
          {FORMATS.map((f) => (
            <div key={f.kind} className="flex flex-col gap-2 rounded-md border border-border p-3">
              <f.icon className="size-5 text-muted" aria-hidden />
              <p className="font-medium">{f.label}</p>
              <p className="flex-1 text-sm text-muted">{f.hint}</p>
              <Button variant="primary" size="sm" disabled={!!err || (busy !== null && busy !== f.kind)} loading={busy === f.kind} onClick={() => run(f.kind)}>
                Exportar {f.kind.toUpperCase()}
              </Button>
            </div>
          ))}
        </div>
        {last && (
          <div className="px-4 pb-4">
            <Notice>
              Último arquivo: <strong>{last.file_name}</strong> · {formatBytes(last.bytes)} · {last.rows} linha(s) · SHA-256 {last.sha256.slice(0, 16)}… · {last.validated ? "validado após reabertura" : "não validado"}.
            </Notice>
          </div>
        )}
        <div className="border-t border-border px-4 py-3 text-xs text-subtle">
          Metodologia: soma em centavos das despesas cuja data está no período e cuja situação foi marcada. Estornos (valores negativos) reduzem o total líquido. Textos que começam com =, +, − ou @ são neutralizados nas planilhas.
        </div>
      </Card>
    </div>
  );
}
