import { AlertTriangle, CheckCircle2, FileSpreadsheet, Info, Upload, X } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Dialog } from "@/components/ui/Dialog";
import { Field, Input, Select } from "@/components/ui/Field";
import { ErrorState, ProgressBar, Skeleton } from "@/components/ui/States";
import { call, cancel, EngineError, getTransport } from "@/services/engine/client";
import type { Dataset, InspectResult, ReadOptions } from "@/services/engine/types";
import type { PickedFile } from "@/services/engine/transport";
import { useUi } from "@/stores/ui";
import { cx } from "@/utils/cx";
import { formatBytes, formatInt } from "@/utils/format";

type Step = "select" | "review" | "importing" | "done";

const DEFAULT_OPTIONS: ReadOptions = { encoding: "auto", delimiter: "auto", sheet: null, header_row: 1 };
const DELIMS: { value: ReadOptions["delimiter"]; label: string }[] = [
  { value: "auto", label: "Detectar automaticamente" },
  { value: ";", label: "Ponto e vírgula (;)" },
  { value: ",", label: "Vírgula (,)" },
  { value: "\t", label: "Tabulação" },
  { value: "|", label: "Barra vertical (|)" },
];
const ENCODINGS: { value: ReadOptions["encoding"]; label: string }[] = [
  { value: "auto", label: "Detectar automaticamente" },
  { value: "utf-8", label: "UTF-8" },
  { value: "utf-8-sig", label: "UTF-8 com BOM" },
  { value: "cp1252", label: "Windows-1252 (Excel BR)" },
  { value: "utf-16", label: "UTF-16" },
];
const STYLE_LABEL = { br: "Valores BR (1.234,56)", us: "Valores US (1,234.56)", ambiguous: null, unknown: null } as const;

function delimiterLabel(d: string | null): string {
  return DELIMS.find((x) => x.value === d)?.label ?? "—";
}

export function ImportDialog() {
  const open = useUi((s) => s.importOpen);
  const setOpen = useUi((s) => s.setImportOpen);
  const toast = useUi((s) => s.toast);
  const bumpData = useUi((s) => s.bumpData);
  const navigate = useUi((s) => s.navigate);

  const [step, setStep] = useState<Step>("select");
  const [queue, setQueue] = useState<PickedFile[]>([]);
  const [file, setFile] = useState<PickedFile | null>(null);
  const [options, setOptions] = useState<ReadOptions>(DEFAULT_OPTIONS);
  const [name, setName] = useState("");
  const [inspect, setInspect] = useState<InspectResult | null>(null);
  const [inspecting, setInspecting] = useState(false);
  const [error, setError] = useState<EngineError | null>(null);
  const [progress, setProgress] = useState({ stage: "", done: 0, total: 0 });
  const [opId, setOpId] = useState<string | null>(null);
  const [imported, setImported] = useState<Dataset[]>([]);
  const [dragOver, setDragOver] = useState(false);
  const inspectSeq = useRef(0);

  const reset = useCallback(() => {
    setStep("select");
    setQueue([]);
    setFile(null);
    setOptions(DEFAULT_OPTIONS);
    setInspect(null);
    setError(null);
    setImported([]);
    setName("");
  }, []);

  useEffect(() => {
    if (!open) reset();
  }, [open, reset]);

  const runInspect = useCallback(async (f: PickedFile, opts: ReadOptions) => {
    const seq = ++inspectSeq.current;
    setInspecting(true);
    setError(null);
    try {
      const r = await call<InspectResult>("dataset.inspect", { file: f.token, options: opts }, { label: `Analisando ${f.name}` });
      if (seq !== inspectSeq.current) return;
      setInspect(r);
      if (opts.sheet === null && r.sheet) setOptions((o) => ({ ...o, sheet: r.sheet }));
    } catch (e) {
      if (seq !== inspectSeq.current) return;
      setError(e as EngineError);
      setInspect(null);
    } finally {
      if (seq === inspectSeq.current) setInspecting(false);
    }
  }, []);

  const startFile = useCallback(
    (f: PickedFile) => {
      setFile(f);
      setOptions(DEFAULT_OPTIONS);
      setName(f.name.replace(/\.[^.]+$/, ""));
      setInspect(null);
      setStep("review");
      void runInspect(f, DEFAULT_OPTIONS);
    },
    [runInspect],
  );

  const accept = useCallback(
    (files: PickedFile[]) => {
      if (files.length === 0) return;
      const [first, ...rest] = files;
      setQueue(rest);
      startFile(first!);
    },
    [startFile],
  );

  // Desktop: arquivos soltos em qualquer ponto da janela abrem a importação.
  useEffect(
    () =>
      getTransport().onFilesDropped((files, rejected) => {
        if (rejected > 0) toast({ tone: "error", title: "Formato não suportado", description: "Use arquivos CSV, TSV, TXT ou XLSX." });
        if (files.length > 0) {
          setOpen(true);
          accept(files);
        }
      }),
    [accept, setOpen, toast],
  );

  const pick = async () => {
    try {
      accept(await getTransport().pickInputFiles());
    } catch (e) {
      const code = (e as { code?: string }).code;
      toast({ tone: "error", title: code === "unsupported_extension" ? "Formato não suportado" : "Não foi possível selecionar o arquivo", description: code === "unsupported_extension" ? "Use arquivos CSV, TSV, TXT ou XLSX." : undefined });
    }
  };

  const onDrop = async (e: React.DragEvent) => {
    e.preventDefault();
    setDragOver(false);
    const files = Array.from(e.dataTransfer.files);
    if (files.length === 0) return;
    try {
      accept(await getTransport().uploadFiles(files));
    } catch {
      toast({ tone: "error", title: "Formato não suportado", description: "Use arquivos CSV, TSV, TXT ou XLSX." });
    }
  };

  const updateOption = <K extends keyof ReadOptions>(k: K, v: ReadOptions[K]) => {
    const next = { ...options, [k]: v };
    setOptions(next);
    if (file) void runInspect(file, next);
  };

  const doImport = async () => {
    if (!file) return;
    setStep("importing");
    setProgress({ stage: "Iniciando", done: 0, total: 0 });
    try {
      const ds = await call<Dataset>(
        "dataset.import",
        { file: file.token, options, name: name.trim() || null },
        { label: `Importando ${file.name}`, onProgress: setProgress, onStart: setOpId },
      );
      setImported((l) => [...l, ds]);
      bumpData();
      if (queue.length > 0) {
        const [next, ...rest] = queue;
        setQueue(rest);
        toast({ tone: "success", title: `${ds.name} importado`, description: `${formatInt(ds.row_count)} linhas` });
        startFile(next!);
      } else {
        setStep("done");
      }
    } catch (e) {
      const err = e as EngineError;
      if (err.code === "cancelled") {
        toast({ tone: "info", title: "Importação cancelada", description: "Nenhum dado parcial foi gravado." });
        setStep("review");
      } else {
        setError(err);
        setStep("review");
      }
    } finally {
      setOpId(null);
    }
  };

  const title = step === "done" ? "Importação concluída" : file ? `Importar ${file.name}` : "Importar planilha";
  const busy = step === "importing";

  return (
    <Dialog
      open={open}
      onOpenChange={setOpen}
      dismissible={!busy}
      size={step === "review" ? "xl" : "md"}
      title={title}
      description={step === "select" ? "O arquivo original é aberto somente para leitura e nunca é modificado." : undefined}
      footer={
        step === "review" ? (
          <>
            {queue.length > 0 && <span className="mr-auto text-sm text-muted">+{queue.length} arquivo(s) na fila</span>}
            <Button variant="ghost" onClick={() => setOpen(false)}>
              Cancelar
            </Button>
            <Button variant="primary" onClick={doImport} disabled={!inspect || inspecting || inspect.columns.length === 0} icon={<Upload className="size-4" />}>
              Importar {inspect ? `${formatInt(inspect.total_rows)} linhas` : ""}
            </Button>
          </>
        ) : step === "importing" ? (
          <Button variant="outline" icon={<X className="size-4" />} onClick={() => opId && cancel(opId)} disabled={!opId}>
            Cancelar importação
          </Button>
        ) : step === "done" ? (
          <>
            <Button variant="ghost" onClick={reset}>
              Importar outro
            </Button>
            {imported.length >= 2 ? (
              <Button
                variant="primary"
                onClick={() => {
                  setOpen(false);
                  navigate("reconciliation", { view: "new", left: String(imported[0]!.id), right: String(imported[1]!.id) });
                }}
              >
                Conciliar estes arquivos
              </Button>
            ) : (
              <Button
                variant="primary"
                onClick={() => {
                  setOpen(false);
                  navigate("spreadsheets", { dataset: String(imported[0]!.id) });
                }}
              >
                Ver dados importados
              </Button>
            )}
          </>
        ) : undefined
      }
    >
      {step === "select" && (
        <div
          onDragOver={(e) => {
            e.preventDefault();
            setDragOver(true);
          }}
          onDragLeave={() => setDragOver(false)}
          onDrop={onDrop}
          className={cx(
            "flex flex-col items-center justify-center rounded-lg border-2 border-dashed px-6 py-10 text-center transition-colors",
            dragOver ? "border-primary bg-primary-soft" : "border-border-strong",
          )}
        >
          <div className="mb-3 flex size-11 items-center justify-center rounded-lg bg-primary-soft text-primary">
            <FileSpreadsheet className="size-5" aria-hidden />
          </div>
          <p className="text-md font-medium">Arraste arquivos para cá</p>
          <p className="mt-1 text-sm text-muted">CSV, TSV, TXT ou XLSX · até 200 MB · vários arquivos permitidos</p>
          <Button className="mt-4" variant="primary" icon={<Upload className="size-4" />} onClick={pick}>
            Selecionar arquivos
          </Button>
          {getTransport().kind === "dev-bridge" && (
            // Modo navegador (desenvolvimento/testes): entrada de arquivo real, oculta, para automação.
            // No aplicativo desktop a seleção usa o diálogo nativo do Windows.
            <input
              type="file"
              multiple
              accept=".csv,.tsv,.txt,.xlsx"
              data-testid="import-file-input"
              aria-hidden
              tabIndex={-1}
              className="sr-only"
              onChange={(e) => {
                const files = Array.from(e.currentTarget.files ?? []);
                e.currentTarget.value = "";
                if (files.length) void getTransport().uploadFiles(files).then(accept, () => toast({ tone: "error", title: "Formato não suportado", description: "Use arquivos CSV, TSV, TXT ou XLSX." }));
              }}
            />
          )}
          <p className="mt-4 max-w-sm text-xs text-subtle">Arquivos com macros são recusados. Fórmulas não são executadas: apenas os valores das células são lidos.</p>
        </div>
      )}

      {step === "review" && file && (
        <div className="flex flex-col gap-5">
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
            <Field label="Nome do conjunto">{(id) => <Input id={id} value={name} maxLength={120} onChange={(e) => setName(e.target.value)} />}</Field>
            {inspect?.kind === "xlsx" ? (
              <Field label="Aba">
                {(id) => (
                  <Select id={id} value={options.sheet ?? ""} onChange={(e) => updateOption("sheet", e.target.value)}>
                    {inspect.sheets.map((s) => (
                      <option key={s} value={s}>
                        {s}
                      </option>
                    ))}
                  </Select>
                )}
              </Field>
            ) : (
              <Field label="Separador" hint={inspect && options.delimiter === "auto" ? `Detectado: ${delimiterLabel(inspect.delimiter)}` : undefined}>
                {(id, d) => (
                  <Select id={id} aria-describedby={d} value={options.delimiter} onChange={(e) => updateOption("delimiter", e.target.value as ReadOptions["delimiter"])}>
                    {DELIMS.map((x) => (
                      <option key={x.label} value={x.value}>
                        {x.label}
                      </option>
                    ))}
                  </Select>
                )}
              </Field>
            )}
            {inspect?.kind !== "xlsx" && (
              <Field label="Codificação" hint={inspect && options.encoding === "auto" ? `Detectada: ${inspect.encoding_label}` : undefined}>
                {(id, d) => (
                  <Select id={id} aria-describedby={d} value={options.encoding} onChange={(e) => updateOption("encoding", e.target.value as ReadOptions["encoding"])}>
                    {ENCODINGS.map((x) => (
                      <option key={x.value} value={x.value}>
                        {x.label}
                      </option>
                    ))}
                  </Select>
                )}
              </Field>
            )}
            <Field label="Linha do cabeçalho" hint="0 = arquivo sem cabeçalho">
              {(id, d) => (
                <Input
                  id={id}
                  aria-describedby={d}
                  type="number"
                  min={0}
                  max={1000}
                  value={options.header_row}
                  onChange={(e) => {
                    const v = Math.max(0, Math.min(1000, Number(e.target.value) || 0));
                    updateOption("header_row", v);
                  }}
                />
              )}
            </Field>
          </div>

          {error && !inspecting ? (
            <div className="rounded-lg border border-border">
              <ErrorState error={error} compact onRetry={() => void runInspect(file, options)} />
            </div>
          ) : !inspect || inspecting ? (
            <div className="flex flex-col gap-2" aria-busy="true" aria-label="Analisando arquivo">
              <Skeleton className="h-5 w-72" />
              <Skeleton className="h-56" />
            </div>
          ) : (
            <>
              <div className="flex flex-wrap items-center gap-x-5 gap-y-1 text-sm text-muted">
                <span>
                  <strong className="font-semibold text-text tabular">{formatInt(inspect.total_rows)}</strong> linhas de dados
                </span>
                <span>
                  <strong className="font-semibold text-text tabular">{inspect.columns.length}</strong> colunas
                </span>
                <span>{formatBytes(inspect.size_bytes)}</span>
                {inspect.encoding_label && <span>{inspect.encoding_label}</span>}
                <span className="ml-auto text-xs">Pré-visualização das primeiras {Math.min(100, inspect.preview.length)} linhas</span>
              </div>

              {inspect.warnings.length > 0 && (
                <ul className="flex flex-col gap-1.5 rounded-lg border border-border bg-surface-2 p-3">
                  {inspect.warnings.map((w, i) => (
                    <li key={i} className="flex items-start gap-2 text-sm">
                      {w.code === "xlsx_values_only" || w.code === "detection" ? (
                        <Info className="mt-0.5 size-4 shrink-0 text-info" aria-hidden />
                      ) : (
                        <AlertTriangle className="mt-0.5 size-4 shrink-0 text-warning" aria-hidden />
                      )}
                      <span>{w.message}</span>
                    </li>
                  ))}
                </ul>
              )}

              <div className="max-h-[42vh] overflow-auto rounded-lg border border-border">
                <table className="w-max min-w-full border-separate border-spacing-0 text-sm">
                  <thead className="sticky top-0 z-10 bg-surface-2">
                    <tr>
                      <th scope="col" className="sticky left-0 z-10 border-b border-border bg-surface-2 px-2 py-2 text-right text-xs font-medium text-subtle">
                        #
                      </th>
                      {inspect.columns.map((c, i) => {
                        const p = inspect.column_profiles[i];
                        const style = p ? STYLE_LABEL[p.money_style] : null;
                        return (
                          <th key={c} scope="col" className="max-w-[260px] border-b border-border px-3 py-2 text-left align-top font-semibold">
                            <div className="truncate" title={c}>
                              {c}
                            </div>
                            <div className="mt-1 flex flex-wrap gap-1">
                              {style && p!.money_style !== "unknown" && <Badge tone="primary">{style}</Badge>}
                              {p?.leading_zeros && <Badge tone="info">Zeros à esquerda</Badge>}
                              {p && p.empty > 0 && <Badge tone="neutral">{p.empty} vazio(s)</Badge>}
                            </div>
                          </th>
                        );
                      })}
                    </tr>
                  </thead>
                  <tbody>
                    {inspect.preview.map((row, r) => (
                      <tr key={r} className="hover:bg-surface-hover">
                        <td className="sticky left-0 border-b border-border bg-surface px-2 py-1.5 text-right text-xs text-subtle tabular">{r + 1}</td>
                        {row.map((cell, c) => (
                          <td key={c} className="max-w-[260px] truncate border-b border-border px-3 py-1.5 whitespace-nowrap tabular" title={cell}>
                            {cell === "" ? <span className="text-subtle">—</span> : cell}
                          </td>
                        ))}
                      </tr>
                    ))}
                  </tbody>
                </table>
                {inspect.preview.length === 0 && <p className="px-4 py-8 text-center text-sm text-muted">Nenhuma linha de dados abaixo do cabeçalho.</p>}
              </div>
            </>
          )}
        </div>
      )}

      {step === "importing" && (
        <div className="flex flex-col gap-3 py-4" aria-live="polite">
          <p className="text-base font-medium">{progress.stage || "Importando"}…</p>
          <ProgressBar done={progress.done} total={progress.total} label="Progresso da importação" />
          <p className="text-sm text-muted">
            {progress.total > 0 ? `${formatInt(progress.done)} de ${formatInt(progress.total)} registros` : "Lendo o arquivo…"} · Se cancelar, nenhum dado parcial será gravado.
          </p>
        </div>
      )}

      {step === "done" && (
        <div className="flex flex-col gap-3">
          {imported.map((d) => (
            <div key={d.id} className="flex items-center gap-3 rounded-lg border border-border p-3">
              <CheckCircle2 className="size-5 shrink-0 text-success" aria-hidden />
              <div className="min-w-0 flex-1">
                <p className="truncate font-medium">{d.name}</p>
                <p className="text-sm text-muted">
                  {formatInt(d.row_count)} linhas · {d.columns.length} colunas · {d.warnings.filter((w) => w.code !== "xlsx_values_only" && w.code !== "detection").length} aviso(s)
                </p>
              </div>
            </div>
          ))}
          <p className="text-sm text-muted">Os dados foram copiados para o banco local. O arquivo original não foi alterado.</p>
        </div>
      )}
    </Dialog>
  );
}
