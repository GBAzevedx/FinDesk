import { AlertTriangle, ArrowLeft, ArrowRightLeft, Play, Upload } from "lucide-react";
import { type ReactNode, useEffect, useMemo, useState } from "react";
import { Button } from "@/components/ui/Button";
import { Card, CardHeader, PageHeader } from "@/components/ui/Card";
import { Field, Input, Select } from "@/components/ui/Field";
import { EmptyState, ErrorState, ProgressBar, Skeleton } from "@/components/ui/States";
import { useEngineQuery } from "@/hooks/useEngineQuery";
import { call, cancel, EngineError } from "@/services/engine/client";
import type { Dataset, Mapping, ReconConfig, Run, Strategy } from "@/services/engine/types";
import { useUi } from "@/stores/ui";
import { cx } from "@/utils/cx";
import { formatCents, formatInt, parseCentsInput } from "@/utils/format";
import {
  advancedProblems,
  LATE_MAX_DAYS,
  MISSING_MAX_DAYS,
  type ReconConfigV2,
  type ReconField,
  type ReconMapping,
  SPLIT_DEFAULTS,
  SPLIT_LIMITS,
  type SplitOptions,
} from "./reconModel";

interface Suggest {
  columns: string[];
  mapping: { L: Mapping; R: Mapping };
  money_styles: Record<string, "br" | "us" | "ambiguous" | "unknown">;
}

const STRATEGIES: { id: Strategy; title: string; text: string }[] = [
  { id: "id_amount", title: "Identificador + valor", text: "Pareia pela chave (ex.: ID da transação/NSU) e confere o valor esperado." },
  { id: "id_amount_date", title: "Identificador + valor + data", text: "Como o anterior, e também exige datas dentro da tolerância." },
  { id: "amount_date", title: "Valor + janela de datas", text: "Sem identificador. Só concilia pares únicos; ambiguidades vão para revisão." },
];

const FIELDS_L: { f: ReconField; label: string; hint?: string }[] = [
  { f: "key", label: "Chave de correspondência", hint: "ID da transação, NSU, referência" },
  { f: "amount", label: "Valor bruto" },
  { f: "fee", label: "Taxa", hint: "Usada se a regra de taxa for “por coluna”" },
  { f: "discount", label: "Desconto", hint: "Subtraído do bruto antes da taxa" },
  { f: "net", label: "Valor líquido", hint: "Se informado, é o valor esperado" },
  { f: "date", label: "Data" },
  { f: "status", label: "Situação", hint: "Usada para identificar estornos" },
  { f: "counterparty", label: "Estabelecimento / contraparte" },
  { f: "description", label: "Descrição" },
  { f: "currency", label: "Moeda" },
];
const FIELDS_R: { f: ReconField; label: string; hint?: string }[] = [
  { f: "key", label: "Chave de correspondência" },
  { f: "amount", label: "Valor recebido" },
  { f: "date", label: "Data" },
  { f: "counterparty", label: "Contraparte" },
  { f: "description", label: "Descrição" },
  { f: "currency", label: "Moeda" },
];

function Section({ n, title, description, children }: { n: number; title: string; description?: string; children: ReactNode }) {
  return (
    <Card>
      <div className="flex items-start gap-3 border-b border-border px-4 py-3">
        <span className="mt-0.5 flex size-6 shrink-0 items-center justify-center rounded-full bg-primary-soft text-xs font-semibold text-primary">{n}</span>
        <div className="min-w-0">
          <h2 className="text-md font-semibold">{title}</h2>
          {description && <p className="text-sm text-muted">{description}</p>}
        </div>
      </div>
      <div className="p-4">{children}</div>
    </Card>
  );
}

function Check({ checked, onChange, children }: { checked: boolean; onChange: (v: boolean) => void; children: ReactNode }) {
  return (
    <label className="flex items-center gap-2 text-sm">
      <input type="checkbox" checked={checked} onChange={(e) => onChange(e.target.checked)} className="size-4 accent-[var(--primary)]" />
      {children}
    </label>
  );
}

function NumberField({
  label,
  hint,
  value,
  range,
  onChange,
  disabled,
  step = 1,
}: {
  label: string;
  hint?: string;
  value: number;
  range: readonly [number, number];
  onChange: (v: number) => void;
  disabled?: boolean;
  step?: number;
}) {
  return (
    <Field label={label} hint={hint}>
      {(id, d) => (
        <Input
          id={id}
          aria-describedby={d}
          type="number"
          min={range[0]}
          max={range[1]}
          step={step}
          disabled={disabled}
          value={value}
          onChange={(e) => onChange(Math.max(range[0], Math.min(range[1], Math.trunc(Number(e.target.value) || 0))))}
        />
      )}
    </Field>
  );
}

function MappingEditor({
  side,
  datasetId,
  mapping,
  setMapping,
  style,
  setStyle,
  strategy,
}: {
  side: "L" | "R";
  datasetId: number | null;
  mapping: ReconMapping;
  setMapping: (m: ReconMapping) => void;
  style: "br" | "us";
  setStyle: (s: "br" | "us") => void;
  strategy: Strategy;
}) {
  const sug = useEngineQuery<Suggest>("dataset.suggest", datasetId ? { dataset_id: datasetId } : null);
  const fields = side === "L" ? FIELDS_L : FIELDS_R;

  useEffect(() => {
    if (!sug.data) return;
    setMapping(sug.data.mapping[side]);
    const amountCol = sug.data.mapping[side].amount ?? sug.data.mapping[side].net;
    const detected = amountCol ? sug.data.money_styles[amountCol] : undefined;
    if (detected === "br" || detected === "us") setStyle(detected);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [sug.data]);

  if (!datasetId) return <p className="py-6 text-center text-sm text-muted">Selecione o conjunto de dados acima.</p>;
  if (sug.error) return <ErrorState error={sug.error} compact onRetry={sug.reload} />;
  if (!sug.data)
    return (
      <div className="grid gap-3 sm:grid-cols-2">
        {[0, 1, 2, 3].map((i) => (
          <Skeleton key={i} className="h-14" />
        ))}
      </div>
    );

  const amountCol = mapping.amount ?? mapping.net;
  const detected = amountCol ? sug.data.money_styles[amountCol] : undefined;
  const required = (f: ReconField) => f === "amount" || (f === "key" && strategy !== "amount_date") || (f === "date" && strategy !== "id_amount");

  return (
    <div className="flex flex-col gap-4">
      <div className="grid gap-3 sm:grid-cols-2">
        {fields.map(({ f, label, hint }) => {
          const req = required(f) && !(side === "L" && f === "amount" && mapping.net);
          const missing = req && !mapping[f];
          return (
            <Field key={f} label={`${label}${req ? " *" : ""}`} hint={hint} error={missing ? "Obrigatório para a estratégia escolhida" : null}>
              {(id, d) => (
                <Select
                  id={id}
                  aria-describedby={d}
                  aria-invalid={missing || undefined}
                  value={mapping[f] ?? ""}
                  onChange={(e) => setMapping({ ...mapping, [f]: e.target.value || undefined })}
                >
                  <option value="">— não usar —</option>
                  {sug.data!.columns.map((c) => (
                    <option key={c} value={c}>
                      {c}
                    </option>
                  ))}
                </Select>
              )}
            </Field>
          );
        })}
      </div>
      <Field
        label="Padrão dos valores em texto"
        hint={
          detected === "ambiguous"
            ? "Não foi possível identificar o padrão automaticamente: confirme manualmente."
            : detected === "br" || detected === "us"
              ? "Detectado automaticamente a partir das primeiras 2.000 linhas."
              : "Células numéricas do Excel não dependem desta opção."
        }
      >
        {(id, d) => (
          <Select id={id} aria-describedby={d} value={style} onChange={(e) => setStyle(e.target.value as "br" | "us")}>
            <option value="br">Brasileiro — 1.234,56</option>
            <option value="us">Internacional — 1,234.56</option>
          </Select>
        )}
      </Field>
    </div>
  );
}

export function NewReconWizard() {
  const params = useUi((s) => s.route.params);
  const navigate = useUi((s) => s.navigate);
  const toast = useUi((s) => s.toast);
  const bumpData = useUi((s) => s.bumpData);
  const setImportOpen = useUi((s) => s.setImportOpen);
  const datasets = useEngineQuery<Dataset[]>("dataset.list", {});

  const [leftId, setLeftId] = useState<number | null>(params.left ? Number(params.left) : null);
  const [rightId, setRightId] = useState<number | null>(params.right ? Number(params.right) : null);
  const [strategy, setStrategy] = useState<Strategy>("id_amount");
  const [leftMap, setLeftMap] = useState<ReconMapping>({});
  const [rightMap, setRightMap] = useState<Mapping>({});
  const [leftStyle, setLeftStyle] = useState<"br" | "us">("br");
  const [rightStyle, setRightStyle] = useState<"br" | "us">("br");
  const [feeMode, setFeeMode] = useState<ReconConfig["fee"]["mode"]>("none");
  const [feePct, setFeePct] = useState("0");
  const [feeFixed, setFeeFixed] = useState("0,00");
  const [rounding, setRounding] = useState<"half_up" | "half_even">("half_up");
  const [dateTol, setDateTol] = useState(0);
  const [amountTol, setAmountTol] = useState("0,00");
  const [reversal, setReversal] = useState("estorno, estornado, estornada");
  const [caseSensitive, setCaseSensitive] = useState(false);
  const [split, setSplit] = useState<SplitOptions>(SPLIT_DEFAULTS);
  const [negativeIsReversal, setNegativeIsReversal] = useState(false);
  const [lateDays, setLateDays] = useState(0);
  const [missingDays, setMissingDays] = useState(0);
  const [name, setName] = useState("");
  const [running, setRunning] = useState(false);
  const [progress, setProgress] = useState({ stage: "", done: 0, total: 0 });
  const [opId, setOpId] = useState<string | null>(null);
  const [error, setError] = useState<EngineError | null>(null);

  useEffect(() => {
    if (leftMap.fee && feeMode === "none") setFeeMode("column");
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [leftMap.fee]);

  const list = datasets.data ?? [];
  const leftDs = list.find((d) => d.id === leftId);
  const rightDs = list.find((d) => d.id === rightId);

  const pctBps = Math.round(Number(feePct.replace(",", ".")) * 100);
  const fixedCents = parseCentsInput(feeFixed);
  const tolCents = parseCentsInput(amountTol);
  // Na estratégia só por identificador as datas não são comparadas: o atraso fica desligado.
  const effectiveLate = strategy === "id_amount" ? 0 : lateDays;

  const problems = useMemo(() => {
    const p: string[] = [];
    if (!leftId || !rightId) p.push("Selecione as duas fontes de dados.");
    if (leftId && leftId === rightId) p.push("As fontes devem ser conjuntos diferentes.");
    if (!leftMap.amount && !leftMap.net) p.push("Mapeie o valor na fonte de referência.");
    if (!rightMap.amount) p.push("Mapeie o valor na fonte de confirmação.");
    if (strategy !== "amount_date" && (!leftMap.key || !rightMap.key)) p.push("Mapeie a chave de correspondência nas duas fontes.");
    if (strategy !== "id_amount" && (!leftMap.date || !rightMap.date)) p.push("Mapeie a data nas duas fontes.");
    if (feeMode === "column" && !leftMap.fee) p.push("A regra de taxa por coluna exige mapear a coluna de taxa.");
    if (feeMode === "percent" && (!Number.isFinite(pctBps) || pctBps < 0 || pctBps > 10000)) p.push("Percentual de taxa inválido.");
    if (feeMode === "percent" && fixedCents === null) p.push("Tarifa fixa inválida.");
    if (tolCents === null) p.push("Tolerância de valor inválida.");
    if (leftMap.discount && leftMap.net) p.push("Com valor líquido mapeado, o desconto não é usado: remova um dos dois.");
    p.push(...advancedProblems({ split, negativeIsReversal, lateDays: effectiveLate, missingDays }, strategy, dateTol, Boolean(leftMap.date && rightMap.date)));
    return p;
  }, [leftId, rightId, leftMap, rightMap, strategy, feeMode, pctBps, fixedCents, tolCents, split, negativeIsReversal, effectiveLate, missingDays, dateTol]);

  const swap = () => {
    setLeftId(rightId);
    setRightId(leftId);
  };

  const run = async () => {
    if (problems.length || !leftId || !rightId) return;
    const config: ReconConfigV2 = {
      name: name.trim() || `${leftDs?.name ?? "Referência"} × ${rightDs?.name ?? "Confirmação"}`,
      strategy,
      left: { dataset_id: leftId, columns: leftMap, money_style: leftStyle },
      right: { dataset_id: rightId, columns: Object.fromEntries(Object.entries(rightMap).filter(([k]) => k !== "fee" && k !== "net" && k !== "status")), money_style: rightStyle },
      fee: { mode: feeMode, percent_bps: feeMode === "percent" ? pctBps : 0, fixed_cents: feeMode === "percent" ? (fixedCents ?? 0) : 0, rounding },
      date_tolerance_days: dateTol,
      amount_tolerance_cents: tolCents ?? 0,
      reversal_values: reversal
        .split(",")
        .map((s) => s.trim())
        .filter(Boolean),
      case_sensitive_keys: caseSensitive,
      split: split.one_to_many || split.many_to_one ? split : SPLIT_DEFAULTS,
      negative_is_reversal: negativeIsReversal,
      late_settlement_days: effectiveLate,
      missing_after_days: missingDays,
    };
    setRunning(true);
    setError(null);
    try {
      const result = await call<Run>("recon.run", { config }, { label: "Conciliação", onProgress: setProgress, onStart: setOpId });
      bumpData();
      toast(
        result.reused
          ? { tone: "info", title: "Resultado reaproveitado", description: "Mesmos dados e regras de uma execução anterior: nada foi duplicado e as decisões foram preservadas." }
          : { tone: "success", title: "Conciliação concluída", description: `${formatInt(result.summary.groups)} grupos analisados.` },
      );
      navigate("reconciliation", { run: String(result.id) });
    } catch (e) {
      const err = e as EngineError;
      if (err.code === "cancelled") toast({ tone: "info", title: "Conciliação cancelada" });
      else setError(err);
    } finally {
      setRunning(false);
      setOpId(null);
    }
  };

  if (datasets.initialLoading) return <Skeleton className="h-96" />;
  if (datasets.error) return <ErrorState error={datasets.error} onRetry={datasets.reload} />;
  if (list.length < 2)
    return (
      <div className="flex flex-col gap-5">
        <PageHeader title="Nova conciliação" />
        <Card>
          <EmptyState
            icon={<Upload />}
            title="Importe duas planilhas para começar"
            description="A conciliação compara uma fonte de referência (ex.: pagamentos do sistema) com uma fonte de confirmação (ex.: repasses ou extrato)."
            actions={
              <Button variant="primary" icon={<Upload className="size-4" />} onClick={() => setImportOpen(true)}>
                Importar planilhas
              </Button>
            }
          />
        </Card>
      </div>
    );

  const dsOption = (d: Dataset) => (
    <option key={d.id} value={d.id}>
      {d.name} · {formatInt(d.row_count)} linhas
    </option>
  );

  return (
    <div className="flex flex-col gap-5">
      <PageHeader
        title="Nova conciliação"
        description="Configure as fontes, o mapeamento e as regras. Nada é alterado nos arquivos originais."
        actions={
          <Button variant="ghost" icon={<ArrowLeft className="size-4" />} onClick={() => navigate("reconciliation")}>
            Voltar
          </Button>
        }
      />
      <div className="grid items-start gap-5 xl:grid-cols-[minmax(0,1fr)_340px]">
        <div className="flex min-w-0 flex-col gap-5">
          <Section n={1} title="Fontes de dados" description="Referência = o que você espera receber. Confirmação = o que de fato foi recebido.">
            <div className="grid items-end gap-3 md:grid-cols-[1fr_auto_1fr]">
              <Field label="Fonte de referência">
                {(id) => (
                  <Select id={id} value={leftId ?? ""} onChange={(e) => setLeftId(e.target.value ? Number(e.target.value) : null)}>
                    <option value="">Selecione…</option>
                    {list.map(dsOption)}
                  </Select>
                )}
              </Field>
              <Button variant="ghost" size="icon" aria-label="Inverter fontes" onClick={swap} className="mx-auto">
                <ArrowRightLeft className="size-4" />
              </Button>
              <Field label="Fonte de confirmação">
                {(id) => (
                  <Select id={id} value={rightId ?? ""} onChange={(e) => setRightId(e.target.value ? Number(e.target.value) : null)}>
                    <option value="">Selecione…</option>
                    {list.map(dsOption)}
                  </Select>
                )}
              </Field>
            </div>
          </Section>

          <Section n={2} title="Estratégia de comparação">
            <div role="radiogroup" aria-label="Estratégia" className="grid gap-3 md:grid-cols-3">
              {STRATEGIES.map((s) => (
                <button
                  key={s.id}
                  type="button"
                  role="radio"
                  aria-checked={strategy === s.id}
                  onClick={() => setStrategy(s.id)}
                  className={cx(
                    "rounded-lg border p-3 text-left transition-colors",
                    strategy === s.id ? "border-primary bg-primary-soft" : "border-border hover:border-border-strong hover:bg-surface-hover",
                  )}
                >
                  <span className="flex items-center gap-2 font-medium">
                    <span className={cx("flex size-4 items-center justify-center rounded-full border", strategy === s.id ? "border-primary" : "border-border-strong")}>
                      {strategy === s.id && <span className="size-2 rounded-full bg-primary" />}
                    </span>
                    {s.title}
                  </span>
                  <span className="mt-1 block text-sm text-muted">{s.text}</span>
                </button>
              ))}
            </div>
          </Section>

          <Section n={3} title="Mapeamento de colunas" description="Sugestões automáticas pelo nome da coluna — revise antes de executar.">
            <div className="grid gap-6 lg:grid-cols-2">
              <div className="min-w-0">
                <h3 className="mb-3 truncate text-sm font-semibold text-muted">Referência · {leftDs?.name ?? "—"}</h3>
                <MappingEditor key={`L${leftId}`} side="L" datasetId={leftId} mapping={leftMap} setMapping={setLeftMap} style={leftStyle} setStyle={setLeftStyle} strategy={strategy} />
              </div>
              <div className="min-w-0">
                <h3 className="mb-3 truncate text-sm font-semibold text-muted">Confirmação · {rightDs?.name ?? "—"}</h3>
                <MappingEditor key={`R${rightId}`} side="R" datasetId={rightId} mapping={rightMap} setMapping={setRightMap} style={rightStyle} setStyle={setRightStyle} strategy={strategy} />
              </div>
            </div>
          </Section>

          <Section n={4} title="Regras" description="Nenhuma tolerância é aplicada sem configuração explícita.">
            <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
              <Field label="Regra de taxa" hint="Valor esperado = bruto − taxa (quando não há líquido)">
                {(id, d) => (
                  <Select id={id} aria-describedby={d} value={feeMode} onChange={(e) => setFeeMode(e.target.value as ReconConfig["fee"]["mode"])}>
                    <option value="none">Sem taxa</option>
                    <option value="column">Taxa informada em coluna</option>
                    <option value="percent">Percentual + tarifa fixa</option>
                  </Select>
                )}
              </Field>
              {feeMode === "percent" && (
                <>
                  <Field label="Percentual (%)" hint="Ex.: 2,99">
                    {(id, d) => <Input id={id} aria-describedby={d} inputMode="decimal" value={feePct} onChange={(e) => setFeePct(e.target.value)} />}
                  </Field>
                  <Field label="Tarifa fixa (R$)">{(id) => <Input id={id} inputMode="decimal" value={feeFixed} onChange={(e) => setFeeFixed(e.target.value)} />}</Field>
                  <Field label="Arredondamento da taxa">
                    {(id) => (
                      <Select id={id} value={rounding} onChange={(e) => setRounding(e.target.value as "half_up" | "half_even")}>
                        <option value="half_up">Comercial (meio para cima)</option>
                        <option value="half_even">Bancário (meio para o par)</option>
                      </Select>
                    )}
                  </Field>
                </>
              )}
              <Field label="Tolerância de data (dias)" hint={strategy === "id_amount" ? "Não usada nesta estratégia" : "Diferença máxima aceita"}>
                {(id, d) => (
                  <Input
                    id={id}
                    aria-describedby={d}
                    type="number"
                    min={0}
                    max={60}
                    disabled={strategy === "id_amount"}
                    value={dateTol}
                    onChange={(e) => setDateTol(Math.max(0, Math.min(60, Number(e.target.value) || 0)))}
                  />
                )}
              </Field>
              <Field
                label="Tolerância de valor (R$)"
                hint={tolCents ? "Atenção: diferenças até este valor serão marcadas como conciliadas (com motivo explícito)." : "Padrão: zero (exato)"}
                error={tolCents === null ? "Valor inválido" : null}
              >
                {(id, d) => <Input id={id} aria-describedby={d} inputMode="decimal" value={amountTol} onChange={(e) => setAmountTol(e.target.value)} />}
              </Field>
              <Field label="Valores que indicam estorno" hint="Separados por vírgula · coluna “Situação”">
                {(id, d) => <Input id={id} aria-describedby={d} value={reversal} onChange={(e) => setReversal(e.target.value)} />}
              </Field>
              <label className="flex items-center gap-2 self-end pb-2 text-sm">
                <input type="checkbox" checked={caseSensitive} onChange={(e) => setCaseSensitive(e.target.checked)} className="size-4 accent-[var(--primary)]" />
                Diferenciar maiúsculas/minúsculas nas chaves
              </label>
            </div>
          </Section>

          <Section n={5} title="Situações avançadas" description="Tudo desligado por padrão. Combinações ambíguas ou acima do limite vão para revisão manual — nunca são conciliadas por palpite.">
            <div className="flex flex-col gap-5">
              <fieldset className="flex flex-col gap-3">
                <legend className="mb-2 text-sm font-semibold">Liquidações parciais e agrupadas</legend>
                <div className="flex flex-wrap gap-x-6 gap-y-2">
                  <Check checked={split.one_to_many} onChange={(v) => setSplit({ ...split, one_to_many: v })}>
                    Um registro de referência pago em várias partes (1:N)
                  </Check>
                  <Check checked={split.many_to_one} onChange={(v) => setSplit({ ...split, many_to_one: v })}>
                    Vários registros pagos em um único repasse (N:1)
                  </Check>
                </div>
                {(split.one_to_many || split.many_to_one) && (
                  <div className="grid gap-4 md:grid-cols-3">
                    <NumberField
                      label="Registros por grupo (máx.)"
                      hint="Entre 2 e 10"
                      value={split.max_group_size}
                      range={SPLIT_LIMITS.max_group_size}
                      onChange={(v) => setSplit({ ...split, max_group_size: v })}
                    />
                    <NumberField
                      label="Janela de datas (dias)"
                      hint="Todas as partes dentro desta janela (quando há datas mapeadas)"
                      value={split.window_days}
                      range={SPLIT_LIMITS.window_days}
                      onChange={(v) => setSplit({ ...split, window_days: v })}
                    />
                    <NumberField
                      label="Limite de combinações"
                      hint="Atingido o limite, o grupo vai para revisão"
                      value={split.max_combinations}
                      range={SPLIT_LIMITS.max_combinations}
                      step={1000}
                      disabled={strategy !== "amount_date"}
                      onChange={(v) => setSplit({ ...split, max_combinations: v })}
                    />
                  </div>
                )}
              </fieldset>
              <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
                <NumberField
                  label="Liquidação atrasada até (dias)"
                  hint={strategy === "id_amount" ? "Exige estratégia com data" : lateDays ? "Valor certo fora da tolerância de data, dentro deste prazo" : "0 = desligado"}
                  value={lateDays}
                  range={[0, LATE_MAX_DAYS]}
                  disabled={strategy === "id_amount"}
                  onChange={setLateDays}
                />
                <NumberField
                  label="Considerar ausente após (dias)"
                  hint={missingDays ? "Sem pagamento após este prazo ⇒ ausente; antes ⇒ pendente" : "0 = todo não pago é ausente"}
                  value={missingDays}
                  range={[0, MISSING_MAX_DAYS]}
                  onChange={setMissingDays}
                />
                <div className="self-end pb-2">
                  <Check checked={negativeIsReversal} onChange={setNegativeIsReversal}>
                    Valores negativos indicam estorno
                  </Check>
                </div>
              </div>
            </div>
          </Section>
        </div>

        <aside className="flex flex-col gap-4 xl:sticky xl:top-0">
          <Card>
            <CardHeader title="Resumo" />
            <div className="flex flex-col gap-4 p-4">
              <Field label="Nome da conciliação">
                {(id) => <Input id={id} maxLength={120} placeholder={`${leftDs?.name ?? "Referência"} × ${rightDs?.name ?? "Confirmação"}`} value={name} onChange={(e) => setName(e.target.value)} />}
              </Field>
              <dl className="flex flex-col gap-2 text-sm">
                <div className="flex justify-between gap-3">
                  <dt className="text-muted">Referência</dt>
                  <dd className="truncate text-right tabular">{leftDs ? `${formatInt(leftDs.row_count)} linhas` : "—"}</dd>
                </div>
                <div className="flex justify-between gap-3">
                  <dt className="text-muted">Confirmação</dt>
                  <dd className="truncate text-right tabular">{rightDs ? `${formatInt(rightDs.row_count)} linhas` : "—"}</dd>
                </div>
                <div className="flex justify-between gap-3">
                  <dt className="text-muted">Estratégia</dt>
                  <dd className="text-right">{STRATEGIES.find((s) => s.id === strategy)?.title}</dd>
                </div>
                <div className="flex justify-between gap-3">
                  <dt className="text-muted">Parciais / agrupados</dt>
                  <dd className="text-right">
                    {split.one_to_many || split.many_to_one ? [split.one_to_many && "1:N", split.many_to_one && "N:1"].filter(Boolean).join(" e ") : "desligado"}
                  </dd>
                </div>
                <div className="flex justify-between gap-3">
                  <dt className="text-muted">Tolerância de valor</dt>
                  <dd className="text-right tabular">{tolCents === null ? "inválida" : tolCents === 0 ? "nenhuma" : formatCents(tolCents)}</dd>
                </div>
              </dl>
              {problems.length > 0 && (
                <ul className="flex flex-col gap-1.5 rounded-md bg-warning-soft p-3 text-sm text-warning">
                  {problems.map((p) => (
                    <li key={p} className="flex gap-2">
                      <AlertTriangle className="mt-0.5 size-3.5 shrink-0" aria-hidden />
                      <span>{p}</span>
                    </li>
                  ))}
                </ul>
              )}
              {error && (
                <div role="alert" className="rounded-md bg-danger-soft p-3 text-sm text-danger">
                  {error.message}
                </div>
              )}
              {running ? (
                <div className="flex flex-col gap-2" aria-live="polite">
                  <p className="text-sm font-medium">{progress.stage || "Processando"}…</p>
                  <ProgressBar done={progress.done} total={progress.total} label="Progresso da conciliação" />
                  <Button variant="outline" onClick={() => opId && cancel(opId)} disabled={!opId}>
                    Cancelar
                  </Button>
                </div>
              ) : (
                <Button variant="primary" icon={<Play className="size-4" />} onClick={run} disabled={problems.length > 0}>
                  Executar conciliação
                </Button>
              )}
            </div>
          </Card>
        </aside>
      </div>
    </div>
  );
}
