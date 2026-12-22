import { AlertTriangle, Loader2 } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Dialog } from "@/components/ui/Dialog";
import { Field, Input, Select } from "@/components/ui/Field";
import { ProgressBar } from "@/components/ui/States";
import { useEngineQuery } from "@/hooks/useEngineQuery";
import { call, cancel, EngineError } from "@/services/engine/client";
import type { Dataset } from "@/services/engine/types";
import { useUi } from "@/stores/ui";
import { formatCents, formatDate, formatInt } from "@/utils/format";
import type { MoneyStyle, PreviewResult, SourceConfig, SuggestResult, TxField, TxRole, TxSource } from "./types";

const ROLES: { key: TxRole; label: string; hint: string }[] = [
  { key: "expected", label: "Pagamentos esperados", hint: "Vendas/pagamentos que devem gerar repasse. Formam o volume processado e o valor pendente." },
  { key: "settlement", label: "Repasses recebidos", hint: "O dinheiro que entrou. Formam o valor recebido e nunca somam no volume (evita contar duas vezes)." },
  { key: "general", label: "Movimentações gerais", hint: "Extratos e outras movimentações. Somam no volume." },
];

const FIELDS: { key: TxField; label: string; required?: boolean }[] = [
  { key: "date", label: "Data", required: true },
  { key: "amount", label: "Valor bruto", required: true },
  { key: "identifier", label: "Identificador" },
  { key: "net", label: "Valor líquido" },
  { key: "fee", label: "Taxa" },
  { key: "merchant", label: "Estabelecimento" },
  { key: "category", label: "Categoria" },
  { key: "status", label: "Status/tipo" },
  { key: "description", label: "Descrição" },
];

/** Adicionar (a partir de um conjunto importado) ou editar uma fonte. Fluxo: escolher → mapear → prévia → gravar. */
export function SourceDialog({ open, onOpenChange, editing }: { open: boolean; onOpenChange: (o: boolean) => void; editing: TxSource | null }) {
  const datasets = useEngineQuery<Dataset[]>("dataset.list", open && !editing ? {} : null);
  const sources = useEngineQuery<TxSource[]>("transactions.sources", open && !editing ? {} : null);
  const [datasetId, setDatasetId] = useState<number | null>(editing?.dataset_id ?? null);
  const [role, setRole] = useState<TxRole>(editing?.role ?? "expected");
  const [name, setName] = useState(editing?.name ?? "");
  const [mapping, setMapping] = useState<Partial<Record<TxField, string>>>(editing?.mapping ?? {});
  const [style, setStyle] = useState<MoneyStyle | "">(editing?.money_style ?? "");
  const [reversals, setReversals] = useState((editing?.reversal_values ?? ["estorno", "estornado", "estornada"]).join(", "));
  const [suggest, setSuggest] = useState<SuggestResult | null>(null);
  const [preview, setPreview] = useState<PreviewResult | null>(null);
  const [previewError, setPreviewError] = useState<string | null>(null);
  const [busy, setBusy] = useState<{ id: string | null; done: number; total: number; stage: string } | null>(null);
  const toast = useUi((s) => s.toast);
  const bumpData = useUi((s) => s.bumpData);

  const registered = useMemo(() => new Set((sources.data ?? []).map((s) => s.dataset_id)), [sources.data]);

  // Sugestão de mapeamento ao escolher o conjunto (sempre revisada pelo usuário).
  useEffect(() => {
    if (!open || datasetId === null) return;
    let alive = true;
    call<SuggestResult>("transactions.source.suggest", { dataset_id: datasetId, role }).then(
      (r) => {
        if (!alive) return;
        setSuggest(r);
        if (!editing) {
          setMapping(r.mapping);
          setStyle(r.suggested_money_style ?? "");
          setName((n) => n || r.dataset_name);
        }
      },
      (e: unknown) => alive && setPreviewError(e instanceof EngineError ? e.message : "Falha ao analisar o conjunto."),
    );
    return () => {
      alive = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, datasetId]);

  const config: SourceConfig | null = useMemo(() => {
    if (!style || !mapping.date || !mapping.amount) return null;
    const clean = Object.fromEntries(Object.entries(mapping).filter(([, v]) => v)) as Partial<Record<TxField, string>>;
    return { mapping: clean, money_style: style, reversal_values: reversals.split(",").map((s) => s.trim()).filter(Boolean).slice(0, 20) };
  }, [mapping, style, reversals]);
  const configKey = JSON.stringify(config);

  // Prévia sobre uma amostra (nada é gravado).
  useEffect(() => {
    if (!open || datasetId === null || !config) {
      setPreview(null);
      return;
    }
    let alive = true;
    const t = setTimeout(() => {
      call<PreviewResult>("transactions.source.preview", { dataset_id: datasetId, config }).then(
        (r) => {
          if (!alive) return;
          setPreview(r);
          setPreviewError(null);
        },
        (e: unknown) => alive && setPreviewError(e instanceof EngineError ? e.message : "Falha na prévia."),
      );
    }, 250);
    return () => {
      alive = false;
      clearTimeout(t);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, datasetId, configKey]);

  const columns = suggest?.columns ?? [];
  const styleInfo = mapping.amount ? suggest?.money_styles[mapping.amount] : undefined;
  const canSave = !!config && datasetId !== null && !preview?.error && !busy;

  const save = async () => {
    if (!config || datasetId === null) return;
    setBusy({ id: null, done: 0, total: 0, stage: "Iniciando" });
    try {
      const opts = { timeoutMs: 30 * 60_000, track: false, onStart: (id: string) => setBusy((b) => (b ? { ...b, id } : b)), onProgress: (p: { stage: string; done: number; total: number }) => setBusy((b) => ({ id: b?.id ?? null, ...p })) };
      const r = editing
        ? await call<TxSource>("transactions.source.update", { source_id: editing.id, name: name.trim() || null, role, config }, opts)
        : await call<TxSource>("transactions.source.add", { dataset_id: datasetId, name: name.trim() || null, role, config }, opts);
      toast({
        tone: "success",
        title: editing ? "Fonte atualizada" : "Fonte adicionada",
        description: r.sync ? `${formatInt(r.sync.accepted)} transação(ões) · ${formatInt(r.sync.rejected)} rejeitada(s) · ${formatInt(r.sync.elapsed_ms)} ms` : "Sem mudança de mapeamento: nada a re-sincronizar.",
      });
      bumpData();
      onOpenChange(false);
    } catch (e) {
      toast({ tone: e instanceof EngineError && e.code === "cancelled" ? "info" : "error", title: e instanceof EngineError && e.code === "cancelled" ? "Sincronização cancelada" : "Não foi possível salvar a fonte", description: e instanceof EngineError ? e.message : undefined });
      bumpData();
    } finally {
      setBusy(null);
    }
  };

  return (
    <Dialog
      open={open}
      onOpenChange={onOpenChange}
      dismissible={!busy}
      size="xl"
      title={editing ? `Editar fonte “${editing.name}”` : "Adicionar fonte de transações"}
      description="O conjunto importado não é alterado. As linhas são normalizadas numa tabela própria; linhas com data ou valor inválido ou ambíguo ficam como rejeitadas, com o motivo."
      footer={
        busy ? (
          <div className="flex w-full items-center gap-3">
            <div className="min-w-0 flex-1">
              <p className="mb-1 text-sm text-muted">
                {busy.stage}
                {busy.total > 0 && ` · ${formatInt(busy.done)} de ${formatInt(busy.total)}`}
              </p>
              <ProgressBar done={busy.done} total={busy.total} label="Sincronização" />
            </div>
            <Button variant="ghost" disabled={!busy.id} onClick={() => busy.id && cancel(busy.id)}>
              Cancelar
            </Button>
          </div>
        ) : (
          <>
            <Button variant="ghost" onClick={() => onOpenChange(false)}>
              Fechar
            </Button>
            <Button variant="primary" disabled={!canSave} onClick={() => void save()}>
              {editing ? "Salvar e re-sincronizar se necessário" : "Adicionar e sincronizar"}
            </Button>
          </>
        )
      }
    >
      <div className="grid grid-cols-1 gap-5 lg:grid-cols-[minmax(0,1fr)_minmax(0,1.2fr)]">
        <div className="flex flex-col gap-4">
          {!editing && (
            <Field label="Conjunto importado" hint="Importe planilhas na tela Planilhas. Cada conjunto pode ser fonte uma única vez.">
              {(id, d) => (
                <Select
                  id={id}
                  aria-describedby={d}
                  value={datasetId ?? ""}
                  onChange={(e) => {
                    setDatasetId(e.target.value ? Number(e.target.value) : null);
                    setSuggest(null);
                    setPreview(null);
                    setName("");
                  }}
                >
                  <option value="">Selecione…</option>
                  {(datasets.data ?? []).map((ds) => (
                    <option key={ds.id} value={ds.id} disabled={registered.has(ds.id)}>
                      {ds.name} · {formatInt(ds.row_count)} linhas{registered.has(ds.id) ? " (já é fonte)" : ""}
                    </option>
                  ))}
                </Select>
              )}
            </Field>
          )}
          <Field label="Nome da fonte">{(id) => <Input id={id} value={name} maxLength={120} onChange={(e) => setName(e.target.value)} />}</Field>
          <fieldset className="flex flex-col gap-2">
            <legend className="mb-1 text-sm font-medium">Papel da fonte</legend>
            {ROLES.map((r) => (
              <label key={r.key} className="flex cursor-pointer items-start gap-2.5 rounded-md border border-border p-2.5 has-[:checked]:border-primary has-[:checked]:bg-primary-soft">
                <input type="radio" name="tx-role" value={r.key} checked={role === r.key} onChange={() => setRole(r.key)} className="mt-1 accent-[var(--primary)]" />
                <span className="min-w-0">
                  <span className="block text-sm font-medium">{r.label}</span>
                  <span className="block text-xs text-muted">{r.hint}</span>
                </span>
              </label>
            ))}
          </fieldset>
        </div>

        <div className="flex min-w-0 flex-col gap-4">
          {datasetId === null ? (
            <p className="rounded-md border border-dashed border-border px-3 py-8 text-center text-sm text-muted">Escolha um conjunto para mapear as colunas.</p>
          ) : !suggest ? (
            <p className="flex items-center gap-2 text-sm text-muted">
              <Loader2 className="size-4 animate-spin" aria-hidden /> Analisando colunas…
            </p>
          ) : (
            <>
              <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                {FIELDS.map((f) => (
                  <Field key={f.key} label={`${f.label}${f.required ? " *" : ""}`}>
                    {(id) => (
                      <Select id={id} value={mapping[f.key] ?? ""} onChange={(e) => setMapping((m) => ({ ...m, [f.key]: e.target.value || undefined }))}>
                        <option value="">{f.required ? "Selecione…" : "— não mapear —"}</option>
                        {columns.map((c) => (
                          <option key={c} value={c}>
                            {c}
                          </option>
                        ))}
                      </Select>
                    )}
                  </Field>
                ))}
              </div>
              <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                <Field
                  label="Separadores dos valores *"
                  hint={styleInfo === "ambiguous" ? "Detecção ambígua nesta coluna: escolha explicitamente." : styleInfo === "br" || styleInfo === "us" ? `Detectado: ${styleInfo === "br" ? "brasileiro" : "americano"}.` : undefined}
                >
                  {(id, d) => (
                    <Select id={id} aria-describedby={d} aria-invalid={!style} value={style} onChange={(e) => setStyle(e.target.value as MoneyStyle | "")}>
                      <option value="">Escolha…</option>
                      <option value="br">Brasileiro (1.234,56)</option>
                      <option value="us">Americano (1,234.56)</option>
                    </Select>
                  )}
                </Field>
                <Field label="Valores de estorno" hint="Separados por vírgula; comparados sem diferença de maiúsculas.">
                  {(id, d) => <Input id={id} aria-describedby={d} value={reversals} maxLength={600} onChange={(e) => setReversals(e.target.value)} />}
                </Field>
              </div>
              <PreviewBox preview={preview} error={previewError} needsConfig={!config} />
            </>
          )}
        </div>
      </div>
    </Dialog>
  );
}

function PreviewBox({ preview, error, needsConfig }: { preview: PreviewResult | null; error: string | null; needsConfig: boolean }) {
  if (needsConfig) return <p className="rounded-md bg-surface-2 px-3 py-2 text-sm text-muted">Mapeie Data, Valor bruto e escolha os separadores para ver a prévia.</p>;
  if (error) return <p role="alert" className="rounded-md bg-danger-soft px-3 py-2 text-sm text-danger">{error}</p>;
  if (!preview) return <p className="text-sm text-muted">Gerando prévia…</p>;
  return (
    <section aria-label="Prévia" className="flex flex-col gap-2">
      {preview.error && (
        <p role="alert" className="flex items-start gap-2 rounded-md bg-danger-soft px-3 py-2 text-sm text-danger">
          <AlertTriangle className="mt-0.5 size-4 shrink-0" aria-hidden /> {preview.error.message}
        </p>
      )}
      <div className="flex flex-wrap gap-2 text-sm">
        <Badge tone="success">{formatInt(preview.accepted)} aceitas</Badge>
        <Badge tone={preview.rejected ? "danger" : "neutral"}>{formatInt(preview.rejected)} rejeitadas</Badge>
        {preview.reversals > 0 && <Badge tone="neutral">{formatInt(preview.reversals)} estornos</Badge>}
        {preview.fee_mismatches > 0 && <Badge tone="warning">{formatInt(preview.fee_mismatches)} com bruto − taxa ≠ líquido</Badge>}
        <span className="text-xs text-subtle">
          amostra de {formatInt(preview.sampled)} de {formatInt(preview.total_rows)} linhas
        </span>
      </div>
      {preview.reasons.length > 0 && (
        <ul className="text-xs text-muted">
          {preview.reasons.map((r) => (
            <li key={r.reason}>
              {r.label} <span className="tabular">({formatInt(r.count)})</span>
            </li>
          ))}
        </ul>
      )}
      <div className="max-h-56 overflow-auto rounded-md border border-border">
        <table className="w-full border-separate border-spacing-0 text-sm">
          <thead className="sticky top-0 bg-surface-2 text-xs text-muted">
            <tr>
              {["Linha", "Data", "Identificador", "Estabelecimento", "Bruto", "Efetivo"].map((h, i) => (
                <th key={h} scope="col" className={`border-b border-border px-2 py-1.5 font-medium ${i >= 4 ? "text-right" : "text-left"}`}>
                  {h}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {preview.accepted_rows.slice(0, 12).map((r) => (
              <tr key={r.row_index}>
                <td className="border-b border-border px-2 py-1 text-subtle tabular">{r.row_index + 1}</td>
                <td className="border-b border-border px-2 py-1 whitespace-nowrap tabular">{formatDate(r.date)}</td>
                <td className="max-w-32 truncate border-b border-border px-2 py-1 whitespace-nowrap" title={r.identifier ?? ""}>
                  {r.identifier ?? "—"}
                </td>
                <td className="max-w-40 truncate border-b border-border px-2 py-1" title={r.merchant ?? ""}>
                  {r.merchant ?? "—"}
                </td>
                <td className="border-b border-border px-2 py-1 text-right whitespace-nowrap tabular">{formatCents(r.amount_cents)}</td>
                <td className="border-b border-border px-2 py-1 text-right whitespace-nowrap tabular">{formatCents(r.effective_cents)}</td>
              </tr>
            ))}
            {preview.rejected_rows.slice(0, 8).map((r) => (
              <tr key={`rej-${r.row_index}`} className="bg-danger-soft/40">
                <td className="border-b border-border px-2 py-1 text-subtle tabular">{r.row_index + 1}</td>
                <td colSpan={5} className="truncate border-b border-border px-2 py-1 text-danger" title={r.cells.join(" · ")}>
                  Rejeitada: {r.reason_label} <span className="text-muted">— {r.cells.join(" · ")}</span>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}
