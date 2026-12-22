import { CheckCircle2, Eye, FileUp, Upload } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Card, CardHeader } from "@/components/ui/Card";
import { Field, Select } from "@/components/ui/Field";
import { EmptyState, ErrorState, Skeleton } from "@/components/ui/States";
import { useEngineQuery } from "@/hooks/useEngineQuery";
import { call, EngineError } from "@/services/engine/client";
import type { Dataset } from "@/services/engine/types";
import { useUi } from "@/stores/ui";
import { formatCents, formatDate, formatDateTime, formatInt } from "@/utils/format";
import { EXPENSE_FIELD_SYNONYMS, guessMapping, REGISTRY_KINDS, REGISTRY_META } from "./logic";
import { ColumnSelect, ConfirmDialog, Money, Notice, SimpleTable, toastError, toastOk } from "./shared";
import type { ImportMapping, ImportPreview, ImportPreviewRow, ImportResult, Registries, RegistryKind } from "./types";

type MapField = keyof ImportMapping;
const FIELDS: { key: MapField; label: string; required?: boolean }[] = [
  { key: "date", label: "Data", required: true },
  { key: "description", label: "Descrição", required: true },
  { key: "amount", label: "Valor", required: true },
  { key: "supplier", label: "Fornecedor" },
  { key: "category", label: "Categoria" },
  { key: "cost_center", label: "Centro de custo" },
  { key: "department", label: "Departamento" },
  { key: "owner", label: "Responsável" },
  { key: "payment_method", label: "Forma de pagamento" },
  { key: "notes", label: "Observações" },
];

const LONG = { timeoutMs: 10 * 60_000 };

export function ImportTab({ registries, onImported }: { registries: Registries | null; onImported: () => void }) {
  const datasets = useEngineQuery<Dataset[]>("dataset.list", {});
  const [datasetId, setDatasetId] = useState<number | null>(null);
  const [mapping, setMapping] = useState<Partial<Record<MapField, string>>>({});
  const [style, setStyle] = useState<"" | "br" | "us">("");
  const [invert, setInvert] = useState(false);
  const [createMissing, setCreateMissing] = useState(false);
  const [defaults, setDefaults] = useState<Partial<Record<RegistryKind, string>>>({});
  const [preview, setPreview] = useState<ImportPreview | null>(null);
  const [previewError, setPreviewError] = useState<EngineError | null>(null);
  const [busy, setBusy] = useState<"preview" | "commit" | null>(null);
  const [includeDup, setIncludeDup] = useState(false);
  const [confirm, setConfirm] = useState(false);
  const [view, setView] = useState<"valid" | "rejected" | "duplicates">("valid");

  const ds = (datasets.data ?? []).find((d) => d.id === datasetId) ?? null;

  useEffect(() => {
    if (!ds) return;
    setMapping(guessMapping(ds.columns, EXPENSE_FIELD_SYNONYMS));
    setPreview(null);
    setPreviewError(null);
  }, [ds]);

  const config = useMemo(() => {
    if (!ds || !style || !mapping.date || !mapping.description || !mapping.amount) return null;
    const m = Object.fromEntries(FIELDS.map((f) => [f.key, mapping[f.key] || null]));
    return {
      dataset_id: ds.id,
      mapping: m,
      money_style: style,
      invert_sign: invert,
      create_missing_registries: createMissing,
      ...Object.fromEntries(REGISTRY_KINDS.map((k) => [`default_${REGISTRY_META[k].field}`, defaults[k] ? Number(defaults[k]) : null])),
    };
  }, [ds, style, mapping, invert, createMissing, defaults]);

  // Qualquer mudança na configuração invalida a prévia: nunca se grava algo diferente do que foi visto.
  useEffect(() => setPreview(null), [config]);

  async function runPreview() {
    if (!config) return;
    setBusy("preview");
    setPreviewError(null);
    try {
      const p = await call<ImportPreview>("expense.import.preview", { config }, { ...LONG, label: "Analisando importação" });
      setPreview(p);
      setView(p.valid_rows - p.duplicate_rows ? "valid" : p.duplicate_rows ? "duplicates" : "rejected");
    } catch (e) {
      setPreviewError(e instanceof EngineError ? e : new EngineError("internal", "Falha ao gerar a prévia."));
    } finally {
      setBusy(null);
    }
  }

  async function commit() {
    if (!config) return;
    setBusy("commit");
    try {
      const r = await call<ImportResult>("expense.import.commit", { config, include_duplicates: includeDup }, { ...LONG, label: "Importando despesas" });
      useUi.getState().bumpData();
      const created = Object.values(r.created_registries).reduce((n, l) => n + (l?.length ?? 0), 0);
      toastOk("Importação concluída", `${formatInt(r.imported_rows)} despesa(s) gravada(s) · ${formatInt(r.rejected_rows)} rejeitada(s) · ${formatInt(r.skipped_duplicates)} duplicidade(s) ignorada(s)${created ? ` · ${formatInt(created)} cadastro(s) criado(s)` : ""}.`);
      setPreview(null);
      onImported();
    } catch (e) {
      toastError("Não foi possível importar", e);
    } finally {
      setBusy(null);
    }
  }

  const rowCols = [
    { key: "row", header: "Linha", align: "right" as const, render: (r: ImportPreviewRow) => <span className="text-subtle">{r.row}</span> },
    { key: "date", header: "Data", render: (r: ImportPreviewRow) => <span className="tabular">{formatDate(r.expense_date)}</span> },
    { key: "desc", header: "Descrição", className: "max-w-[280px] truncate", render: (r: ImportPreviewRow) => r.description },
    { key: "sup", header: "Fornecedor", render: (r: ImportPreviewRow) => r.supplier || <span className="text-subtle">—</span> },
    { key: "cat", header: "Categoria", render: (r: ImportPreviewRow) => r.category || <span className="text-subtle">—</span> },
    { key: "dep", header: "Departamento", render: (r: ImportPreviewRow) => r.department || <span className="text-subtle">—</span> },
    { key: "amt", header: "Valor", align: "right" as const, render: (r: ImportPreviewRow) => <Money cents={r.amount_cents} /> },
  ];

  if (datasets.error) return <ErrorState error={datasets.error} onRetry={datasets.reload} />;
  if (datasets.initialLoading) return <Skeleton className="h-64" />;
  if ((datasets.data ?? []).length === 0)
    return (
      <Card>
        <EmptyState icon={<FileUp />} title="Nenhum conjunto importado" description="Importe a planilha ou CSV de despesas na tela Planilhas; depois volte aqui para mapear as colunas. O arquivo original nunca é alterado." />
      </Card>
    );

  return (
    <div className="grid gap-4 xl:grid-cols-[minmax(340px,420px)_1fr]">
      <Card>
        <CardHeader title="1. Origem e mapeamento" description="Escolha um conjunto já importado e indique cada coluna." />
        <div className="flex flex-col gap-3 p-4">
          <Field label="Conjunto de dados *">
            {(id) => (
              <Select id={id} value={datasetId ?? ""} onChange={(e) => setDatasetId(e.target.value ? Number(e.target.value) : null)}>
                <option value="">— escolha —</option>
                {(datasets.data ?? []).map((d) => (
                  <option key={d.id} value={d.id}>
                    {d.name} ({formatInt(d.row_count)} linhas)
                  </option>
                ))}
              </Select>
            )}
          </Field>
          {ds && (
            <>
              <Field label="Formato dos valores *" hint="Obrigatório: valores como 1.234 são ambíguos e não são convertidos sem esta escolha.">
                {(id, d) => (
                  <Select id={id} aria-describedby={d} value={style} onChange={(e) => setStyle(e.target.value as "" | "br" | "us")}>
                    <option value="">— escolha —</option>
                    <option value="br">Brasileiro (1.234,56)</option>
                    <option value="us">Internacional (1,234.56)</option>
                  </Select>
                )}
              </Field>
              <div className="grid grid-cols-2 gap-3">
                {FIELDS.map((f) => (
                  <Field key={f.key} label={`${f.label}${f.required ? " *" : ""}`}>
                    {(id) => <ColumnSelect id={id} value={mapping[f.key] ?? ""} columns={ds.columns} optional={!f.required} onChange={(v) => setMapping((m) => ({ ...m, [f.key]: v || undefined }))} />}
                  </Field>
                ))}
              </div>
              <p className="text-xs text-subtle">Datas aceitas: dd/mm/aaaa ou aaaa-mm-dd. Ano com 2 dígitos e o formato mês/dia são rejeitados.</p>
              <label className="inline-flex items-start gap-2 text-sm">
                <input type="checkbox" className="mt-0.5 size-4 accent-[var(--primary)]" checked={invert} onChange={(e) => setInvert(e.target.checked)} />
                <span>Inverter sinal (extratos em que despesas aparecem negativas)</span>
              </label>
              <label className="inline-flex items-start gap-2 text-sm">
                <input type="checkbox" className="mt-0.5 size-4 accent-[var(--primary)]" checked={createMissing} onChange={(e) => setCreateMissing(e.target.checked)} />
                <span>Criar cadastros que não existem (categorias, departamentos…). Desmarcado, linhas com nomes desconhecidos são rejeitadas.</span>
              </label>
              <fieldset className="flex flex-col gap-2">
                <legend className="mb-1 text-sm font-medium">Valores padrão (quando a coluna está vazia ou não mapeada)</legend>
                <div className="grid grid-cols-2 gap-3">
                  {REGISTRY_KINDS.map((k) => (
                    <Field key={k} label={REGISTRY_META[k].label}>
                      {(id) => (
                        <Select id={id} value={defaults[k] ?? ""} onChange={(e) => setDefaults((d) => ({ ...d, [k]: e.target.value || undefined }))}>
                          <option value="">— nenhum —</option>
                          {(registries?.[k] ?? [])
                            .filter((it) => it.active)
                            .map((it) => (
                              <option key={it.id} value={it.id}>
                                {it.name}
                              </option>
                            ))}
                        </Select>
                      )}
                    </Field>
                  ))}
                </div>
              </fieldset>
              <Button variant="primary" icon={<Eye className="size-4" />} disabled={!config} loading={busy === "preview"} onClick={runPreview}>
                Gerar prévia
              </Button>
              {!config && <p className="text-xs text-subtle">Preencha o formato dos valores e as colunas obrigatórias (*).</p>}
            </>
          )}
        </div>
      </Card>

      <Card className="min-w-0">
        <CardHeader
          title="2. Prévia e confirmação"
          description="Nada é gravado antes da confirmação."
          actions={
            preview && (
              <Button variant="primary" icon={<Upload className="size-4" />} disabled={preview.valid_rows - (includeDup ? 0 : preview.duplicate_rows) === 0} loading={busy === "commit"} onClick={() => setConfirm(true)}>
                Importar
              </Button>
            )
          }
        />
        <div className="flex flex-col gap-3 p-4">
          {previewError ? (
            <ErrorState error={previewError} onRetry={runPreview} compact />
          ) : !preview ? (
            <EmptyState icon={<Eye />} title="Sem prévia" description="Configure o mapeamento e clique em Gerar prévia para ver linhas válidas, rejeitadas e duplicidades prováveis." />
          ) : (
            <>
              <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
                <Stat label="Linhas lidas" value={formatInt(preview.total_rows)} />
                <Stat label="Válidas e únicas" value={formatInt(preview.valid_rows - preview.duplicate_rows)} sub={formatCents(preview.valid_cents)} tone="success" />
                <Stat label="Rejeitadas" value={formatInt(preview.rejected_rows)} tone={preview.rejected_rows ? "danger" : undefined} />
                <Stat label="Duplicidades prováveis" value={formatInt(preview.duplicate_rows)} sub={formatCents(preview.duplicate_cents)} tone={preview.duplicate_rows ? "warning" : undefined} />
              </div>
              {preview.already_imported.length > 0 && (
                <Notice tone="warning">
                  Este conjunto já foi importado {preview.already_imported.length} vez(es) (última em {formatDateTime(preview.already_imported.at(-1)?.created_at ?? "")}). As linhas iguais às já gravadas aparecem como duplicidades.
                </Notice>
              )}
              {Object.entries(preview.to_create).some(([, l]) => l && l.length) && (
                <Notice>
                  Serão criados:{" "}
                  {Object.entries(preview.to_create)
                    .filter(([, l]) => l && l.length)
                    .map(([k, l]) => `${REGISTRY_META[k as RegistryKind].plural.toLowerCase()} (${(l ?? []).slice(0, 6).join(", ")}${(l ?? []).length > 6 ? "…" : ""})`)
                    .join("; ")}
                  .
                </Notice>
              )}
              {preview.duplicate_rows > 0 && (
                <label className="inline-flex items-start gap-2 text-sm">
                  <input type="checkbox" className="mt-0.5 size-4 accent-[var(--primary)]" checked={includeDup} onChange={(e) => setIncludeDup(e.target.checked)} />
                  <span>Importar também as duplicidades prováveis (por padrão elas são ignoradas)</span>
                </label>
              )}
              <div className="flex gap-1.5" role="group" aria-label="Linhas da prévia">
                {(
                  [
                    ["valid", `Válidas (${formatInt(preview.valid_rows - preview.duplicate_rows)})`],
                    ["rejected", `Rejeitadas (${formatInt(preview.rejected_rows)})`],
                    ["duplicates", `Duplicidades (${formatInt(preview.duplicate_rows)})`],
                  ] as const
                ).map(([k, label]) => (
                  <Button key={k} size="sm" variant={view === k ? "primary" : "ghost"} aria-pressed={view === k} onClick={() => setView(k)}>
                    {label}
                  </Button>
                ))}
              </div>
              {view === "valid" && <SimpleTable caption="Linhas válidas" columns={rowCols} rows={preview.valid} rowKey={(r) => r.row} empty="Nenhuma linha válida." />}
              {view === "duplicates" && (
                <SimpleTable
                  caption="Duplicidades prováveis"
                  columns={[...rowCols, { key: "reason", header: "Motivo", render: (r: ImportPreviewRow) => <span className="text-warning">{r.reason}</span> }]}
                  rows={preview.duplicates}
                  rowKey={(r) => r.row}
                  empty="Nenhuma duplicidade provável."
                />
              )}
              {view === "rejected" && (
                <SimpleTable
                  caption="Linhas rejeitadas"
                  columns={[
                    { key: "row", header: "Linha", align: "right", render: (r) => <span className="text-subtle">{r.row}</span> },
                    { key: "reason", header: "Motivo", render: (r) => <span className="text-danger">{r.reason}</span> },
                    {
                      key: "raw",
                      header: "Conteúdo mapeado",
                      className: "max-w-[420px] truncate text-muted",
                      render: (r) =>
                        Object.entries(r.raw)
                          .map(([k, v]) => `${k}: ${v}`)
                          .join(" · "),
                    },
                  ]}
                  rows={preview.rejected}
                  rowKey={(r) => r.row}
                  empty="Nenhuma linha rejeitada."
                />
              )}
              {preview.truncated && <p className="text-xs text-subtle">A prévia mostra as primeiras linhas de cada grupo; os totais acima consideram todas.</p>}
            </>
          )}
        </div>
      </Card>

      {preview && (
        <ConfirmDialog
          open={confirm}
          onOpenChange={setConfirm}
          title="Confirmar importação?"
          confirmLabel="Importar"
          onConfirm={commit}
          description={
            <>
              Serão gravadas <strong>{formatInt(preview.valid_rows - (includeDup ? 0 : preview.duplicate_rows))}</strong> despesa(s) de “{preview.dataset.name}”.{" "}
              {preview.rejected_rows > 0 && `${formatInt(preview.rejected_rows)} linha(s) rejeitada(s) não serão gravadas. `}
              {!includeDup && preview.duplicate_rows > 0 && `${formatInt(preview.duplicate_rows)} duplicidade(s) provável(is) serão ignoradas.`}
            </>
          }
        >
          <p className="flex items-center gap-2 text-sm text-muted">
            <CheckCircle2 className="size-4 text-success" aria-hidden /> A importação fica registrada no Histórico e pode ser conferida linha a linha (coluna de origem).
          </p>
        </ConfirmDialog>
      )}
    </div>
  );
}

function Stat({ label, value, sub, tone }: { label: string; value: string; sub?: string; tone?: "success" | "warning" | "danger" }) {
  return (
    <div className="rounded-md border border-border px-3 py-2">
      <p className="text-xs text-muted">{label}</p>
      <p className="text-lg font-semibold tabular">
        {value} {tone && <Badge tone={tone} className="ml-1 align-middle">{tone === "success" ? "ok" : tone === "warning" ? "atenção" : "erro"}</Badge>}
      </p>
      {sub && <p className="text-xs text-subtle tabular">{sub}</p>}
    </div>
  );
}
