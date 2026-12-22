/**
 * Assistente passo a passo das ferramentas de planilha:
 * seleção → parâmetros → prévia (sem gravar nada) → revisão → execução → validação → exportação.
 * O original nunca é alterado: o resultado é sempre um conjunto derivado novo (e/ou um arquivo novo).
 */

import { AlertTriangle, ArrowLeft, ArrowRight, BookmarkPlus, CheckCircle2, Eye, FolderOutput, Play, Trash2, X } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Dialog } from "@/components/ui/Dialog";
import { Field, Input, Select } from "@/components/ui/Field";
import { ErrorState, ProgressBar, Skeleton } from "@/components/ui/States";
import { useEngineQuery } from "@/hooks/useEngineQuery";
import { call, cancel, EngineError, getTransport } from "@/services/engine/client";
import { useUi } from "@/stores/ui";
import { cx } from "@/utils/cx";
import { formatBytes, formatCents, formatInt } from "@/utils/format";
import { toolLabel } from "./catalog";
import { Choice } from "./fields";
import { ParamsForm } from "./forms";
import { type AnyParams, applyTemplate, defaultParams, safeFileName, sourceKind, toPayload, validate } from "./params";
import { ResultTable } from "./ResultTable";
import { type CsvOptions, DEFAULT_CSV, type DatasetProfile, type OperationId, type SheetDataset, type SheetResult, type SheetTemplate } from "./types";

type Step = "select" | "params" | "preview" | "running" | "done";
type ExportChoice = "none" | "xlsx" | "csv" | "pdf";
type UiError = { code: string; message: string };

const LONG = 30 * 60_000;
const STEPS: { id: Step; label: string }[] = [
  { id: "select", label: "Seleção" },
  { id: "params", label: "Parâmetros" },
  { id: "preview", label: "Prévia e revisão" },
  { id: "done", label: "Resultado" },
];

const STAT_LABELS: { key: keyof SheetResult["stats"]; label: string; tone?: "warning" | "danger" }[] = [
  { key: "input_rows", label: "Linhas de origem" },
  { key: "output_rows", label: "Linhas no resultado" },
  { key: "modified_rows", label: "Linhas alteradas" },
  { key: "duplicate_rows", label: "Duplicadas", tone: "warning" },
  { key: "rejected_rows", label: "Rejeitadas", tone: "danger" },
];

function Stepper({ step }: { step: Step }) {
  const idx = STEPS.findIndex((s) => s.id === (step === "running" ? "preview" : step));
  return (
    <ol className="mb-4 flex flex-wrap gap-2 text-sm" aria-label="Etapas">
      {STEPS.map((s, i) => (
        <li key={s.id} aria-current={i === idx ? "step" : undefined} className={cx("flex items-center gap-1.5 rounded-full px-2.5 py-1", i === idx ? "bg-primary-soft font-medium text-primary" : i < idx ? "text-text" : "text-subtle")}>
          <span className="tabular">{i + 1}.</span> {s.label}
        </li>
      ))}
    </ol>
  );
}

function Stats({ r }: { r: SheetResult }) {
  return (
    <dl className="grid grid-cols-2 gap-2 sm:grid-cols-5">
      {STAT_LABELS.map((s) => {
        const v = r.stats[s.key];
        return (
          <div key={s.key} className="rounded-lg border border-border p-2.5">
            <dt className="text-xs text-muted">{s.label}</dt>
            <dd className={cx("text-lg font-semibold tabular", v > 0 && s.tone === "danger" && "text-danger", v > 0 && s.tone === "warning" && "text-warning")}>{formatInt(v)}</dd>
          </div>
        );
      })}
    </dl>
  );
}

function SummaryView({ r }: { r: SheetResult }) {
  const s = r.summary as Record<string, unknown>;
  const lines: string[] = [];
  if (typeof s.duplicate_groups === "number") lines.push(`${formatInt(s.duplicate_groups)} grupo(s) de duplicidade`);
  if (typeof s.count === "number") lines.push(`Contagem (CONT.SES): ${formatInt(s.count)} linha(s)`);
  if (typeof s.criteria === "string") lines.push(`Critério: ${s.criteria}`);
  if (Array.isArray(s.sums))
    for (const x of s.sums as { column: string; cents: number | null; value: string | null }[])
      lines.push(`Soma de ${x.column} (SOMASES): ${x.cents != null ? formatCents(x.cents) : (x.value ?? "").replace(".", ",")}`);
  if (s.totals_cents && typeof s.totals_cents === "object")
    for (const [c, v] of Object.entries(s.totals_cents as Record<string, number>)) lines.push(`Total de ${c} (valores válidos): ${formatCents(v)}`);
  if (Array.isArray(s.per_column))
    lines.push(
      "Vazios por coluna: " +
        (s.per_column as { column: string; empty: number }[])
          .filter((c) => c.empty > 0)
          .map((c) => `${c.column}: ${formatInt(c.empty)}`)
          .join(" · ") || "Vazios por coluna: nenhum",
    );
  if (s.counts && typeof s.counts === "object") {
    const labels: Record<string, string> = {
      only_a: "Só em A",
      only_b: "Só em B",
      equal: "Iguais",
      different: "Diferentes",
      duplicate_key: "Chave repetida",
      found: "Encontrados",
      missing: "Não encontrados",
      empty_key: "Chave vazia",
    };
    lines.push(
      Object.entries(s.counts as Record<string, number>)
        .map(([k, v]) => `${labels[k] ?? k}: ${formatInt(v)}`)
        .join(" · "),
    );
  }
  if (s.styles && typeof s.styles === "object")
    lines.push(
      "Formato usado: " +
        Object.entries(s.styles as Record<string, string>)
          .map(([c, st]) => `${c} = ${st.toUpperCase()}`)
          .join(", "),
    );
  if (lines.length === 0) return null;
  return (
    <ul className="flex flex-col gap-1 rounded-lg border border-border bg-surface-2 p-3 text-sm">
      {lines.map((l, i) => (
        <li key={i} className="tabular">
          {l}
        </li>
      ))}
    </ul>
  );
}

function Warnings({ r }: { r: SheetResult }) {
  if (r.warnings.length === 0) return null;
  return (
    <ul className="flex flex-col gap-1.5 rounded-lg border border-border bg-surface-2 p-3" aria-label="Avisos">
      {r.warnings.map((w, i) => (
        <li key={i} className="flex items-start gap-2 text-sm">
          <AlertTriangle className="mt-0.5 size-4 shrink-0 text-warning" aria-hidden />
          <span>{w.message}</span>
        </li>
      ))}
    </ul>
  );
}

function Templates({ op, params, onApply }: { op: OperationId; params: AnyParams; onApply: (p: AnyParams) => void }) {
  const toast = useUi((s) => s.toast);
  const list = useEngineQuery<SheetTemplate[]>("sheets.template.list", { operation: op });
  const [name, setName] = useState("");
  const [saving, setSaving] = useState(false);
  const [sel, setSel] = useState<number | null>(null);
  const items = list.data ?? [];

  const save = async () => {
    setSaving(true);
    try {
      const existing = items.find((t) => t.name === name.trim());
      await call("sheets.template.save", { name: name.trim(), operation: op, params, id: existing?.id ?? null });
      toast({ tone: "success", title: existing ? "Modelo atualizado" : "Modelo salvo", description: name.trim() });
      setName("");
      list.reload();
    } catch (e) {
      toast({ tone: "error", title: "Não foi possível salvar o modelo", description: (e as EngineError).message });
    } finally {
      setSaving(false);
    }
  };

  const remove = async (id: number) => {
    try {
      await call("sheets.template.delete", { id });
      setSel(null);
      list.reload();
    } catch (e) {
      toast({ tone: "error", title: "Não foi possível excluir o modelo", description: (e as EngineError).message });
    }
  };

  return (
    <div className="flex flex-wrap items-end gap-2 rounded-lg border border-dashed border-border p-3">
      <Field label="Modelos salvos" className="w-60">
        {(id) => (
          <Select
            id={id}
            value={sel ?? ""}
            disabled={items.length === 0}
            onChange={(e) => {
              const t = items.find((x) => x.id === Number(e.target.value));
              setSel(t?.id ?? null);
              if (t) onApply(applyTemplate(op, t.params));
            }}
          >
            <option value="">{items.length ? "Aplicar um modelo…" : "Nenhum modelo salvo"}</option>
            {items.map((t) => (
              <option key={t.id} value={t.id}>
                {t.name}
              </option>
            ))}
          </Select>
        )}
      </Field>
      {sel !== null && <Button size="icon" variant="ghost" aria-label="Excluir modelo selecionado" onClick={() => void remove(sel)} icon={<Trash2 className="size-4" />} />}
      <Field label="Salvar esta configuração como" className="w-60">
        {(id) => <Input id={id} value={name} maxLength={120} placeholder="Nome do modelo" onChange={(e) => setName(e.target.value)} />}
      </Field>
      <Button icon={<BookmarkPlus className="size-4" />} disabled={!name.trim()} loading={saving} onClick={() => void save()}>
        Salvar modelo
      </Button>
      <p className="w-full text-xs text-muted">O modelo guarda só os parâmetros; os conjuntos são escolhidos a cada uso.</p>
    </div>
  );
}

function DatasetPicker({ label, datasets, value, onChange, exclude }: { label: string; datasets: SheetDataset[]; value: number | null; onChange: (id: number | null) => void; exclude?: number | null }) {
  return (
    <Field label={label}>
      {(id) => (
        <Select id={id} value={value ?? ""} onChange={(e) => onChange(e.target.value ? Number(e.target.value) : null)}>
          <option value="">Escolha um conjunto</option>
          {datasets
            .filter((d) => d.id !== exclude)
            .map((d) => (
              <option key={d.id} value={d.id}>
                {d.name} · {formatInt(d.row_count)} linhas{d.origin === "derived" ? " · derivado" : ""}
              </option>
            ))}
        </Select>
      )}
    </Field>
  );
}

export function ToolWizard({ op, open, onOpenChange, initialDataset }: { op: OperationId; open: boolean; onOpenChange: (o: boolean) => void; initialDataset?: number | null }) {
  const toast = useUi((s) => s.toast);
  const bumpData = useUi((s) => s.bumpData);
  const navigate = useUi((s) => s.navigate);
  const list = useEngineQuery<SheetDataset[]>("dataset.list", open ? {} : null);
  const datasets = useMemo(() => list.data ?? [], [list.data]);
  const kind = sourceKind(op);

  const [step, setStep] = useState<Step>("select");
  const [sel, setSel] = useState<number[]>(initialDataset ? [initialDataset] : []);
  const [params, setParams] = useState<AnyParams>(() => defaultParams(op));
  const [preview, setPreview] = useState<SheetResult | null>(null);
  const [result, setResult] = useState<SheetResult | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<UiError | null>(null);
  const [outName, setOutName] = useState("");
  const [exportKind, setExportKind] = useState<ExportChoice>("none");
  const [csv, setCsv] = useState<CsvOptions>(DEFAULT_CSV);
  const [progress, setProgress] = useState({ stage: "", done: 0, total: 0 });
  const [opId, setOpId] = useState<string | null>(null);
  const [outDirToken, setOutDirToken] = useState<string | null>(null);

  useEffect(() => {
    if (!open) return;
    setStep("select");
    setSel(initialDataset ? [initialDataset] : []);
    setParams(defaultParams(op));
    setPreview(null);
    setResult(null);
    setError(null);
    setOutName("");
    setExportKind("none");
    setOutDirToken(null);
  }, [open, op, initialDataset]);

  const dsA = datasets.find((d) => d.id === sel[0]);
  const dsB = datasets.find((d) => d.id === sel[1]);
  const colsA = useMemo(() => dsA?.columns ?? [], [dsA]);
  const colsB = useMemo(() => dsB?.columns ?? [], [dsB]);
  const profile = useEngineQuery<DatasetProfile>("sheets.profile", open && step === "params" && dsA ? { dataset_id: dsA.id } : null);
  const meta = useMemo(
    () =>
      colsA.map((name) => {
        const p = profile.data?.columns.find((c) => c.name === name);
        return { name, typeLabel: p?.type_label, warn: !!p && (p.type.endsWith("_ambiguous") || p.invalid > 0) };
      }),
    [colsA, profile.data],
  );

  const problem = validate(op, params, sel, colsA, colsB);
  const selectionProblem = kind === "one" ? (sel.length ? null : "Escolha o conjunto de dados.") : kind === "two" ? (sel.length === 2 && sel[0] !== sel[1] && sel.every(Boolean) ? null : "Escolha dois conjuntos diferentes.") : sel.length >= 2 ? null : "Escolha ao menos dois conjuntos.";

  const runPreview = async () => {
    setBusy(true);
    setError(null);
    setStep("preview");
    setPreview(null);
    try {
      const r = await call<SheetResult>("sheets.preview", { operation: op, params: toPayload(op, params, sel), sample_rows: 100 }, { label: `Prévia: ${toolLabel(op)}`, timeoutMs: LONG, onProgress: setProgress, onStart: setOpId });
      setPreview(r);
    } catch (e) {
      const err = e as EngineError;
      if (err.code !== "cancelled") setError(err);
      else setStep("params");
    } finally {
      setBusy(false);
      setOpId(null);
    }
  };

  const execute = async () => {
    const transport = getTransport();
    const extra: Record<string, unknown> = {};
    let dirToken: string | null = null;
    let fileToken: string | null = null;
    if (exportKind !== "none") {
      const many = (preview?.outputs_total ?? 1) > 1;
      if (many) {
        const dir = await transport.pickDirectory("output");
        if (!dir) return;
        dirToken = dir.token;
        extra.out_dir = dir.token;
        extra.export_kind = exportKind;
      } else {
        const out = await transport.pickOutputFile(`${safeFileName(outName || preview?.outputs[0]?.name || toolLabel(op))}.${exportKind}`, exportKind);
        if (!out) return;
        fileToken = out.token;
        extra.out_file = out.token;
      }
      if (exportKind === "csv") extra.csv = csv;
    }
    setStep("running");
    setBusy(true);
    setError(null);
    setProgress({ stage: "Iniciando", done: 0, total: 0 });
    try {
      const r = await call<SheetResult>(
        "sheets.run",
        { operation: op, params: toPayload(op, params, sel), output_name: outName.trim() || null, ...extra },
        { label: toolLabel(op), timeoutMs: LONG, onProgress: setProgress, onStart: setOpId },
      );
      setResult(r);
      setOutDirToken(dirToken);
      bumpData();
      setStep("done");
      const f = r.files?.[0];
      const fileName = f?.file_name ?? "";
      const url = f && fileToken ? transport.downloadUrl(fileToken) : null;
      toast({
        tone: "success",
        title: r.validated ? "Concluído e validado" : "Concluído",
        description: f ? `${r.files!.length} arquivo(s) gerado(s) e validado(s)` : `${formatInt(r.stats.output_rows)} linha(s) no resultado`,
        action: url ? { label: "Baixar arquivo", onClick: () => download(url, fileName) } : undefined,
      });
    } catch (e) {
      const err = e as EngineError;
      setStep("preview");
      if (err.code === "cancelled") toast({ tone: "info", title: "Operação cancelada", description: "Nada foi gravado." });
      else setError(err);
    } finally {
      setBusy(false);
      setOpId(null);
    }
  };

  const main = preview?.outputs[0];
  const title = `${toolLabel(op)}`;

  return (
    <Dialog
      open={open}
      onOpenChange={onOpenChange}
      dismissible={!busy}
      size="xl"
      title={title}
      description="O original nunca é alterado: o resultado é um conjunto novo, que pode ser exportado."
      footer={
        <>
          {step === "params" && (
            <span className="mr-auto text-sm text-muted" role={problem ? "status" : undefined}>
              {problem}
            </span>
          )}
          {step === "select" && (
            <>
              <Button variant="ghost" onClick={() => onOpenChange(false)}>
                Cancelar
              </Button>
              <Button variant="primary" icon={<ArrowRight className="size-4" />} disabled={!!selectionProblem} onClick={() => setStep("params")}>
                Continuar
              </Button>
            </>
          )}
          {step === "params" && (
            <>
              <Button variant="ghost" icon={<ArrowLeft className="size-4" />} onClick={() => setStep("select")}>
                Voltar
              </Button>
              <Button variant="primary" icon={<Eye className="size-4" />} disabled={!!problem} onClick={() => void runPreview()}>
                Gerar prévia
              </Button>
            </>
          )}
          {step === "preview" && (
            <>
              {busy ? (
                <Button variant="outline" icon={<X className="size-4" />} onClick={() => opId && cancel(opId)} disabled={!opId}>
                  Cancelar prévia
                </Button>
              ) : (
                <Button variant="ghost" icon={<ArrowLeft className="size-4" />} onClick={() => setStep("params")}>
                  Ajustar parâmetros
                </Button>
              )}
              <Button variant="primary" icon={<Play className="size-4" />} disabled={busy || !preview} onClick={() => void execute()}>
                Executar e validar
              </Button>
            </>
          )}
          {step === "running" && (
            <Button variant="outline" icon={<X className="size-4" />} onClick={() => opId && cancel(opId)} disabled={!opId}>
              Cancelar execução
            </Button>
          )}
          {step === "done" && (
            <>
              <Button variant="ghost" onClick={() => onOpenChange(false)}>
                Fechar
              </Button>
              {result?.outputs[0]?.dataset_id != null && (
                <Button
                  variant="primary"
                  onClick={() => {
                    onOpenChange(false);
                    navigate("spreadsheets", { dataset: String(result.outputs[0]!.dataset_id) });
                  }}
                >
                  Abrir resultado
                </Button>
              )}
            </>
          )}
        </>
      }
    >
      <Stepper step={step} />

      {step === "select" &&
        (list.error ? (
          <ErrorState error={list.error} onRetry={list.reload} compact />
        ) : list.initialLoading ? (
          <Skeleton className="h-24" />
        ) : datasets.length === 0 ? (
          <p className="py-8 text-center text-sm text-muted">Importe uma planilha para usar esta ferramenta.</p>
        ) : kind === "many" ? (
          <fieldset className="flex flex-col gap-2">
            <legend className="mb-1 text-sm font-medium">Conjuntos a unificar (na ordem em que forem marcados)</legend>
            <div className="max-h-[48vh] overflow-auto rounded-md border border-border p-2">
              {datasets.map((d) => (
                <label key={d.id} className="flex items-center gap-2 rounded px-1 py-1 text-sm hover:bg-surface-hover">
                  <input type="checkbox" className="size-4 accent-[var(--primary)]" checked={sel.includes(d.id)} onChange={(e) => setSel((l) => (e.target.checked ? [...l, d.id] : l.filter((x) => x !== d.id)))} />
                  <span className="min-w-0 flex-1 truncate" title={d.name}>
                    {d.name}
                  </span>
                  {d.origin === "derived" && <Badge tone="info">Derivado</Badge>}
                  <span className="text-xs text-muted tabular">
                    {formatInt(d.row_count)} linhas · {d.columns.length} col.
                  </span>
                </label>
              ))}
            </div>
            <p className="text-xs text-muted">{sel.length} selecionado(s).</p>
          </fieldset>
        ) : (
          <div className="grid gap-4 sm:grid-cols-2">
            <DatasetPicker label={kind === "two" ? "Planilha A (base)" : "Conjunto de dados"} datasets={datasets} value={sel[0] ?? null} onChange={(id) => setSel((l) => (id ? [id, ...(l[1] ? [l[1]] : [])] : l.slice(1)))} />
            {kind === "two" && (
              <DatasetPicker label={op === "lookup" ? "Planilha B (onde buscar)" : "Planilha B"} datasets={datasets} value={sel[1] ?? null} exclude={sel[0]} onChange={(id) => setSel((l) => (id ? [l[0] ?? 0, id] : l.slice(0, 1)))} />
            )}
          </div>
        ))}

      {step === "params" && (
        <div className="flex flex-col gap-4">
          <p className="text-sm text-muted">
            {kind === "many" ? `${sel.length} conjuntos selecionados` : kind === "two" ? `A: ${dsA?.name ?? "—"} · B: ${dsB?.name ?? "—"}` : `${dsA?.name ?? "—"} · ${formatInt(dsA?.row_count ?? 0)} linhas`}
          </p>
          {kind === "many" && op !== "merge" ? null : <ParamsForm op={op} params={params} onChange={setParams} colsA={colsA} colsB={colsB} meta={meta} />}
          <Templates op={op} params={params} onApply={setParams} />
        </div>
      )}

      {(step === "preview" || step === "running") && (
        <div className="flex flex-col gap-4">
          {busy && (
            <div className="flex flex-col gap-2 py-2" aria-live="polite">
              <p className="text-base font-medium">{progress.stage || (step === "running" ? "Executando" : "Calculando a prévia")}…</p>
              <ProgressBar done={progress.done} total={progress.total} label="Progresso" />
              <p className="text-sm text-muted">{step === "running" ? "Se cancelar, nada é gravado." : "A prévia processa todas as linhas e não grava nada."}</p>
            </div>
          )}
          {error && !busy && (
            <div className="rounded-lg border border-border">
              <ErrorState error={error} compact onRetry={() => void runPreview()} />
            </div>
          )}
          {preview && !busy && (
            <>
              <Stats r={preview} />
              <SummaryView r={preview} />
              <Warnings r={preview} />
              {main && (
                <section className="flex flex-col gap-2">
                  <h3 className="text-sm font-semibold">
                    Resultado{preview.outputs_total > 1 ? ` — ${preview.outputs_total} partes (amostra da primeira: ${main.name})` : ""} · {formatInt(main.row_count)} linha(s)
                  </h3>
                  <ResultTable ariaLabel="Amostra do resultado" columns={main.columns} rows={main.sample ?? []} types={main.column_types} />
                </section>
              )}
              {preview.outputs_total > 1 && (
                <ul className="flex max-h-28 flex-wrap gap-1.5 overflow-auto text-xs">
                  {preview.outputs.map((o) => (
                    <li key={o.key}>
                      <Badge tone="neutral">
                        {o.name.split(" = ").pop()} · {formatInt(o.row_count)}
                      </Badge>
                    </li>
                  ))}
                </ul>
              )}
              {preview.changes.length > 0 && (
                <details className="rounded-lg border border-border p-3">
                  <summary className="cursor-pointer text-sm font-medium">Exemplos de alterações ({formatInt(preview.stats.modified_cells)} célula(s) no total)</summary>
                  <ResultTable
                    ariaLabel="Exemplos de alterações"
                    columns={["Linha", "Coluna", "Antes", "Depois"]}
                    rows={preview.changes.map((c) => [String(c.row), c.column, c.before, c.after])}
                    height={220}
                  />
                </details>
              )}
              {preview.stats.rejected_rows > 0 && (
                <details open className="rounded-lg border border-danger/40 p-3">
                  <summary className="cursor-pointer text-sm font-medium text-danger">{formatInt(preview.stats.rejected_rows)} linha(s) rejeitada(s) — irão para um conjunto separado, com o motivo</summary>
                  <ResultTable ariaLabel="Linhas rejeitadas" columns={preview.rejected.columns} rows={preview.rejected.rows} height={220} />
                </details>
              )}

              <section className="grid gap-4 rounded-lg border border-border p-3 sm:grid-cols-3" aria-label="Revisão antes de executar">
                <Field label="Nome do resultado" hint="Opcional. O original é mantido como está.">
                  {(id, d) => <Input id={id} aria-describedby={d} maxLength={120} placeholder={main?.name} value={outName} onChange={(e) => setOutName(e.target.value)} />}
                </Field>
                <Choice
                  label={preview.outputs_total > 1 ? "Exportar todas as partes para uma pasta" : "Exportar também para arquivo"}
                  value={exportKind}
                  onChange={setExportKind}
                  options={[
                    { value: "none", label: "Não exportar agora" },
                    { value: "xlsx", label: "Excel (XLSX)" },
                    { value: "csv", label: "CSV" },
                    { value: "pdf", label: "PDF" },
                  ]}
                />
                {exportKind === "csv" && <CsvOptionsFields csv={csv} onChange={setCsv} />}
              </section>
            </>
          )}
        </div>
      )}

      {step === "done" && result && (
        <div className="flex flex-col gap-4">
          <div className="flex items-start gap-3 rounded-lg border border-success/40 bg-success-soft p-3">
            <CheckCircle2 className="mt-0.5 size-5 shrink-0 text-success" aria-hidden />
            <div className="text-sm">
              <p className="font-medium">{result.validated ? "Resultado gravado e validado" : "Resultado gravado"}</p>
              <p className="text-muted">Contagem de linhas conferida no banco após a gravação · {formatInt(result.elapsed_ms)} ms</p>
            </div>
          </div>
          <Stats r={result} />
          <SummaryView r={result} />
          <Warnings r={result} />
          <ul className="flex flex-col gap-1.5">
            {result.outputs.slice(0, 50).map((o) => (
              <li key={o.key} className="flex items-center gap-2 rounded-md border border-border px-3 py-2 text-sm">
                <span className="min-w-0 flex-1 truncate" title={o.name}>
                  {o.name}
                </span>
                <span className="text-muted tabular">{formatInt(o.row_count)} linhas</span>
                {o.dataset_id != null && (
                  <Button
                    size="sm"
                    variant="ghost"
                    onClick={() => {
                      onOpenChange(false);
                      navigate("spreadsheets", { dataset: String(o.dataset_id) });
                    }}
                  >
                    Abrir
                  </Button>
                )}
              </li>
            ))}
            {result.rejected.dataset_id != null && (
              <li className="flex items-center gap-2 rounded-md border border-danger/40 px-3 py-2 text-sm">
                <span className="min-w-0 flex-1">Linhas rejeitadas ({formatInt(result.stats.rejected_rows)})</span>
                <Button
                  size="sm"
                  variant="ghost"
                  onClick={() => {
                    onOpenChange(false);
                    navigate("spreadsheets", { dataset: String(result.rejected.dataset_id) });
                  }}
                >
                  Abrir
                </Button>
              </li>
            )}
          </ul>
          {result.files && result.files.length > 0 && <FileList files={result.files} dirToken={outDirToken} />}
        </div>
      )}
    </Dialog>
  );
}

export function CsvOptionsFields({ csv, onChange }: { csv: CsvOptions; onChange: (c: CsvOptions) => void }) {
  return (
    <>
      <Choice
        label="Codificação do CSV"
        value={csv.encoding}
        onChange={(v) => onChange({ ...csv, encoding: v })}
        hint="UTF-8 com BOM e “;” abre corretamente no Excel em português."
        options={[
          { value: "utf-8-sig", label: "UTF-8 com BOM (Excel BR)" },
          { value: "utf-8", label: "UTF-8" },
          { value: "cp1252", label: "Windows-1252" },
        ]}
      />
      <Choice
        label="Separador"
        value={csv.delimiter}
        onChange={(v) => onChange({ ...csv, delimiter: v })}
        options={[
          { value: ";", label: "Ponto e vírgula (;)" },
          { value: ",", label: "Vírgula (,)" },
          { value: "\t", label: "Tabulação" },
          { value: "|", label: "Barra vertical (|)" },
        ]}
      />
      <Choice
        label="Números"
        value={csv.number_style}
        onChange={(v) => onChange({ ...csv, number_style: v })}
        options={[
          { value: "br", label: "1234,56" },
          { value: "us", label: "1234.56" },
        ]}
      />
    </>
  );
}

function download(url: string, name: string) {
  const a = document.createElement("a");
  a.href = url;
  a.download = name;
  a.click();
}

export function FileList({ files, dirToken }: { files: { file_name: string; bytes: number; rows: number; validated: boolean }[]; dirToken: string | null }) {
  const transport = getTransport();
  return (
    <section className="flex flex-col gap-1.5" aria-label="Arquivos gerados">
      <h3 className="flex items-center gap-1.5 text-sm font-semibold">
        <FolderOutput className="size-4" aria-hidden /> Arquivos gerados (novos — nenhum arquivo existente foi sobrescrito)
      </h3>
      <ul className="flex max-h-48 flex-col gap-1 overflow-auto">
        {files.map((f) => {
          const url = dirToken ? transport.downloadFromDirUrl(dirToken, f.file_name) : null;
          return (
            <li key={f.file_name} className="flex items-center gap-2 rounded-md border border-border px-3 py-1.5 text-sm">
              {f.validated ? <CheckCircle2 className="size-4 shrink-0 text-success" aria-label="Validado" /> : <AlertTriangle className="size-4 shrink-0 text-warning" aria-label="Não validado" />}
              <span className="min-w-0 flex-1 truncate" title={f.file_name}>
                {f.file_name}
              </span>
              <span className="text-xs text-muted tabular">
                {formatInt(f.rows)} linhas · {formatBytes(f.bytes)}
              </span>
              {url && (
                <Button size="sm" variant="ghost" onClick={() => download(url, f.file_name)}>
                  Baixar
                </Button>
              )}
            </li>
          );
        })}
      </ul>
    </section>
  );
}
