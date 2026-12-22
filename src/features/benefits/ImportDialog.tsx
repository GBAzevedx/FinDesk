import { Eye, Upload } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { Button } from "@/components/ui/Button";
import { Dialog } from "@/components/ui/Dialog";
import { Field, Select } from "@/components/ui/Field";
import { ErrorState } from "@/components/ui/States";
import { ColumnSelect, Money, Notice, SimpleTable, toastError, toastOk } from "@/features/expenses/shared";
import { guessMapping } from "@/features/expenses/logic";
import { useEngineQuery } from "@/hooks/useEngineQuery";
import { call, EngineError } from "@/services/engine/client";
import type { Dataset } from "@/services/engine/types";
import { useUi } from "@/stores/ui";
import { formatCents, formatDateTime, formatInt } from "@/utils/format";
import { BENEFIT_FIELD_SYNONYMS, buildBenefitMapping, IMPORT_KIND } from "./logic";
import type { Batch, BenefitCategory, BenefitImportKind, BenefitImportResult, BenefitMapping, BenefitPreview, IdentKind } from "./types";

const LONG = { timeoutMs: 10 * 60_000 };

/** Importação de beneficiários, previstos ou créditos a partir de um conjunto já importado: mapear → prévia → confirmar. */
export function BenefitImportDialog({ kind, batch, categories, onClose }: { kind: BenefitImportKind | null; batch: Batch | null; categories: BenefitCategory[]; onClose: () => void }) {
  const open = kind !== null;
  const meta = IMPORT_KIND[kind ?? "beneficiaries"];
  const datasets = useEngineQuery<Dataset[]>("dataset.list", open ? {} : null);
  const [datasetId, setDatasetId] = useState<number | null>(null);
  const [mapping, setMapping] = useState<Partial<Record<keyof BenefitMapping, string>>>({});
  const [identKind, setIdentKind] = useState<IdentKind>("cpf");
  const [style, setStyle] = useState<"" | "br" | "us">("");
  const [fixedCat, setFixedCat] = useState("");
  const [preview, setPreview] = useState<BenefitPreview | null>(null);
  const [error, setError] = useState<EngineError | null>(null);
  const [busy, setBusy] = useState<"preview" | "commit" | null>(null);
  const [reimport, setReimport] = useState(false);
  const [view, setView] = useState<"valid" | "rejected">("valid");

  useEffect(() => {
    if (open) {
      setDatasetId(null);
      setMapping({});
      setPreview(null);
      setError(null);
      setReimport(false);
      setFixedCat("");
    }
  }, [open, kind]);

  const ds = (datasets.data ?? []).find((d) => d.id === datasetId) ?? null;
  useEffect(() => {
    if (ds && kind) {
      const g = guessMapping(ds.columns, BENEFIT_FIELD_SYNONYMS);
      const allowed = new Set(IMPORT_KIND[kind].fields.map((f) => f.key));
      setMapping(Object.fromEntries(Object.entries(g).filter(([k]) => allowed.has(k as keyof BenefitMapping))));
    }
  }, [ds, kind]);

  const needsMoney = kind !== "beneficiaries";
  const config = useMemo(() => {
    if (!kind || !ds) return null;
    const m = buildBenefitMapping(kind, mapping);
    if (!m) return null;
    if (needsMoney && !style) return null;
    if (needsMoney && !m.category && !fixedCat) return null;
    if (meta.needsBatch && !batch) return null;
    return { kind, dataset_id: ds.id, mapping: m, ident_kind: identKind, batch_id: meta.needsBatch ? (batch?.id ?? null) : null, money_style: style || "br", fixed_category_id: fixedCat ? Number(fixedCat) : null };
  }, [kind, ds, mapping, identKind, style, fixedCat, batch, needsMoney, meta.needsBatch]);

  useEffect(() => setPreview(null), [config]);

  async function runPreview() {
    if (!config) return;
    setBusy("preview");
    setError(null);
    try {
      const p = await call<BenefitPreview>("benefit.import.preview", { config }, { ...LONG, label: "Analisando importação" });
      setPreview(p);
      setView(p.valid_rows ? "valid" : "rejected");
    } catch (e) {
      setError(e instanceof EngineError ? e : new EngineError("internal", "Falha ao gerar a prévia."));
    } finally {
      setBusy(null);
    }
  }

  async function commit() {
    if (!config || !preview) return;
    setBusy("commit");
    try {
      const r = await call<BenefitImportResult>("benefit.import.commit", { config, allow_reimport: reimport }, { ...LONG, label: "Importando" });
      useUi.getState().bumpData();
      toastOk("Importação concluída", `${formatInt(r.imported_rows)} linha(s) gravada(s) · ${formatInt(r.rejected_rows)} rejeitada(s).`);
      onClose();
    } catch (e) {
      toastError("Não foi possível importar", e);
    } finally {
      setBusy(null);
    }
  }

  const already = (preview?.already_imported.length ?? 0) > 0;
  return (
    <Dialog
      open={open}
      onOpenChange={(o) => !o && !busy && onClose()}
      title={`${meta.title}${meta.needsBatch && batch ? ` — ${batch.name}` : ""}`}
      description={meta.description}
      size="lg"
      dismissible={!busy}
      footer={
        <>
          <Button variant="ghost" disabled={!!busy} onClick={onClose}>
            Cancelar
          </Button>
          <Button icon={<Eye className="size-4" />} disabled={!config} loading={busy === "preview"} onClick={runPreview}>
            Gerar prévia
          </Button>
          <Button variant="primary" icon={<Upload className="size-4" />} disabled={!preview || preview.valid_rows === 0 || (already && !reimport)} loading={busy === "commit"} onClick={commit}>
            Importar {preview ? formatInt(preview.valid_rows) : ""} linha(s)
          </Button>
        </>
      }
    >
      <div className="flex flex-col gap-3">
        {datasets.error ? (
          <ErrorState error={datasets.error} onRetry={datasets.reload} compact />
        ) : (datasets.data ?? []).length === 0 && !datasets.loading ? (
          <Notice tone="warning">Nenhum conjunto importado. Importe a planilha ou CSV na tela Planilhas e volte aqui.</Notice>
        ) : (
          <div className="grid gap-3 sm:grid-cols-2">
            <Field label="Conjunto de dados *" className="sm:col-span-2">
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
                <Field label="Tipo de identificador" hint="CPF exige 11 dígitos com dígitos verificadores válidos; é sempre gravado como texto.">
                  {(id, d) => (
                    <Select id={id} aria-describedby={d} value={identKind} onChange={(e) => setIdentKind(e.target.value as IdentKind)}>
                      <option value="cpf">CPF</option>
                      <option value="matricula">Matrícula</option>
                    </Select>
                  )}
                </Field>
                {needsMoney && (
                  <Field label="Formato dos valores *">
                    {(id) => (
                      <Select id={id} value={style} onChange={(e) => setStyle(e.target.value as "" | "br" | "us")}>
                        <option value="">— escolha —</option>
                        <option value="br">Brasileiro (1.234,56)</option>
                        <option value="us">Internacional (1,234.56)</option>
                      </Select>
                    )}
                  </Field>
                )}
                {meta.fields.map((f) => (
                  <Field key={f.key} label={`${f.label}${f.required ? " *" : ""}`}>
                    {(id) => <ColumnSelect id={id} value={mapping[f.key] ?? ""} columns={ds.columns} optional={!f.required} onChange={(v) => setMapping((m) => ({ ...m, [f.key]: v || undefined }))} />}
                  </Field>
                ))}
                {needsMoney && (
                  <Field label={mapping.category ? "Categoria padrão (célula vazia)" : "Categoria do arquivo *"} hint="Usada quando não há coluna de categoria ou a célula está vazia.">
                    {(id, d) => (
                      <Select id={id} aria-describedby={d} value={fixedCat} onChange={(e) => setFixedCat(e.target.value)}>
                        <option value="">— nenhuma —</option>
                        {categories
                          .filter((c) => c.active)
                          .map((c) => (
                            <option key={c.id} value={c.id}>
                              {c.name}
                            </option>
                          ))}
                      </Select>
                    )}
                  </Field>
                )}
              </>
            )}
          </div>
        )}
        {meta.needsBatch && !batch && <Notice tone="warning">Escolha um lote antes de importar.</Notice>}
        {error && <ErrorState error={error} onRetry={runPreview} compact />}
        {preview && (
          <div className="flex flex-col gap-2">
            <p className="text-sm tabular">
              {formatInt(preview.total_rows)} linha(s) lida(s) · <strong>{formatInt(preview.valid_rows)}</strong> válida(s)
              {needsMoney && ` (${formatCents(preview.valid_cents)})`} · {formatInt(preview.rejected_rows)} rejeitada(s)
              {preview.file_duplicates > 0 && ` · ${formatInt(preview.file_duplicates)} repetida(s) no arquivo`}
              {kind === "beneficiaries" && ` · ${formatInt(preview.updates)} atualização(ões)`}
              {kind === "credits" && preview.unregistered > 0 && ` · ${formatInt(preview.unregistered)} sem cadastro`}
            </p>
            {preview.numeric_idents > 0 && <Notice tone="warning">{formatInt(preview.numeric_idents)} identificador(es) vieram como número da planilha. CPFs com menos de 11 dígitos (zeros à esquerda perdidos) foram rejeitados; formate a coluna como texto na origem.</Notice>}
            {already && (
              <>
                <Notice tone="warning">Este conjunto já foi importado para este destino (última vez em {formatDateTime(preview.already_imported.at(-1)?.created_at ?? "")}). Reimportar duplica as linhas.</Notice>
                <label className="inline-flex items-center gap-2 text-sm">
                  <input type="checkbox" className="size-4 accent-[var(--primary)]" checked={reimport} onChange={(e) => setReimport(e.target.checked)} />
                  Reimportar mesmo assim
                </label>
              </>
            )}
            <div className="flex gap-1.5" role="group" aria-label="Linhas da prévia">
              <Button size="sm" variant={view === "valid" ? "primary" : "ghost"} aria-pressed={view === "valid"} onClick={() => setView("valid")}>
                Válidas ({formatInt(preview.valid_rows)})
              </Button>
              <Button size="sm" variant={view === "rejected" ? "primary" : "ghost"} aria-pressed={view === "rejected"} onClick={() => setView("rejected")}>
                Rejeitadas ({formatInt(preview.rejected_rows)})
              </Button>
            </div>
            {view === "valid" ? (
              <SimpleTable
                caption="Linhas válidas"
                rows={preview.valid}
                rowKey={(r) => r.row}
                maxHeight={260}
                columns={[
                  { key: "row", header: "Linha", align: "right", render: (r) => <span className="text-subtle">{r.row}</span> },
                  { key: "ident", header: "Identificador", render: (r) => <span className="tabular">{r.ident}</span> },
                  ...(kind === "beneficiaries"
                    ? [
                        { key: "name", header: "Nome", render: (r: BenefitPreview["valid"][number]) => r.name || <span className="text-subtle">—</span> },
                        { key: "dep", header: "Departamento", render: (r: BenefitPreview["valid"][number]) => r.department || <span className="text-subtle">—</span> },
                      ]
                    : [
                        { key: "cat", header: "Categoria", render: (r: BenefitPreview["valid"][number]) => r.category || <span className="text-subtle">—</span> },
                        { key: "amt", header: "Valor", align: "right" as const, render: (r: BenefitPreview["valid"][number]) => <Money cents={r.amount_cents ?? null} /> },
                      ]),
                ]}
              />
            ) : (
              <SimpleTable
                caption="Linhas rejeitadas"
                rows={preview.rejected}
                rowKey={(r) => r.row}
                maxHeight={260}
                empty="Nenhuma linha rejeitada."
                columns={[
                  { key: "row", header: "Linha", align: "right", render: (r) => <span className="text-subtle">{r.row}</span> },
                  { key: "reason", header: "Motivo", render: (r) => <span className="text-danger">{r.reason}</span> },
                  {
                    key: "raw",
                    header: "Demais colunas",
                    className: "max-w-[320px] truncate text-muted",
                    render: (r) =>
                      Object.entries(r.raw)
                        .map(([k, v]) => `${k}: ${v}`)
                        .join(" · "),
                  },
                ]}
              />
            )}
            {preview.truncated && <p className="text-xs text-subtle">A prévia mostra as primeiras 500 linhas de cada grupo; os totais consideram todas.</p>}
            <p className="text-xs text-subtle">Identificadores aparecem mascarados; nas linhas rejeitadas o identificador não é exibido.</p>
          </div>
        )}
      </div>
    </Dialog>
  );
}
