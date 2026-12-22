import { ArrowLeft, Eye, FolderOutput, Play, RotateCcw, ShieldAlert, Square } from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Card, CardHeader } from "@/components/ui/Card";
import { Dialog } from "@/components/ui/Dialog";
import { EmptyState, ErrorState, ProgressBar } from "@/components/ui/States";
import { call, cancel, EngineError, getTransport } from "@/services/engine/client";
import type { PickedDir, PickedFile } from "@/services/engine/transport";
import { useUi } from "@/stores/ui";
import { cx } from "@/utils/cx";
import { formatBytes, formatInt } from "@/utils/format";
import { DropZone, FileRow, FolderSummary } from "./FileSources";
import {
  acceptLabel,
  acceptsFile,
  buildReview,
  buildRun,
  DEFAULT_PARAMS,
  mergeFiles,
  paramsProblem,
  parsePageList,
  sourceParams,
  splitPreview,
  type ToolDef,
  type ToolParams,
} from "./logic";
import { ParamsPanel } from "./ParamsPanel";
import { ResultView } from "./ResultView";
import { DuplicatesView, OcrReview, OrganizePlan, RenamePlan, TablesReview, TextReview, Warnings } from "./Review";
import { SortableList } from "./SortableList";
import type {
  Capabilities,
  DuplicatesResult,
  InspectItem,
  InspectPdf,
  OcrResult,
  OrganizeRow,
  PlanResult,
  RenameRow,
  TablesResult,
  TextResult,
  WriteResult,
} from "./types";

const LONG = 30 * 60_000;
/** Parâmetros que mudam o conteúdo da prévia/revisão (os demais só afetam a gravação). */
const REVIEW_KEYS: (keyof ToolParams)[] = ["pages", "lang", "rule", "orgMode", "dateSource", "granularity", "recursive"];
const NEEDS_INSPECT = new Set(["pdf", "images", "pdf_images"]);

type Review = TextResult | TablesResult | OcrResult | PlanResult<RenameRow> | PlanResult<OrganizeRow> | DuplicatesResult;
type Progress = { stage: string; done: number; total: number };

function Step({ n, title, active, done }: { n: number; title: string; active: boolean; done: boolean }) {
  return (
    <li className={cx("flex items-center gap-2 text-sm", active ? "font-medium text-text" : "text-muted")} aria-current={active ? "step" : undefined}>
      <span
        className={cx(
          "flex size-6 items-center justify-center rounded-full border text-xs tabular",
          done ? "border-primary bg-primary text-primary-fg" : active ? "border-primary text-primary" : "border-border",
        )}
      >
        {n}
      </span>
      {title}
    </li>
  );
}

export function ToolFlow({ tool, caps, onBack }: { tool: ToolDef; caps: Capabilities | null; onBack: () => void }) {
  const toast = useUi((s) => s.toast);
  const bumpData = useUi((s) => s.bumpData);
  const transport = getTransport();

  const [files, setFiles] = useState<PickedFile[]>([]);
  const [folder, setFolder] = useState<PickedDir | null>(null);
  const [inspect, setInspect] = useState<Record<string, InspectItem>>({});
  const [inspectError, setInspectError] = useState<EngineError | null>(null);
  const [p, setP] = useState<ToolParams>(DEFAULT_PARAMS);
  const [outDir, setOutDir] = useState<PickedDir | null>(null);
  const [busy, setBusy] = useState<"picking" | "inspecting" | "reviewing" | "running" | null>(null);
  const [progress, setProgress] = useState<Progress | null>(null);
  const [opId, setOpId] = useState<string | null>(null);
  const [review, setReview] = useState<Review | null>(null);
  const [ocrText, setOcrText] = useState("");
  const [result, setResult] = useState<WriteResult | null>(null);
  const [error, setError] = useState<EngineError | null>(null);
  const [sigDialog, setSigDialog] = useState<string[] | null>(null);
  const inspected = useRef(new Set<string>());

  const ocrUnavailable = tool.id === "ocr" && caps !== null && !caps.ocr.available;
  const running = busy === "reviewing" || busy === "running";

  const resetOutputs = () => {
    setReview(null);
    setResult(null);
    setError(null);
  };

  const setParams = (patch: Partial<ToolParams>) => {
    setP((cur) => ({ ...cur, ...patch }));
    if (REVIEW_KEYS.some((k) => k in patch)) setReview(null);
    setResult(null);
  };

  // ----------------------------------------------------------- seleção de arquivos

  const accept = useCallback(
    (picked: PickedFile[], rejected = 0) => {
      const ok = picked.filter((f) => acceptsFile(tool.filter, f.name));
      const ignored = picked.length - ok.length + rejected;
      if (ignored > 0) toast({ tone: "warning", title: `${ignored} arquivo(s) ignorado(s)`, description: `Esta ferramenta aceita: ${acceptLabel(tool.filter)}.` });
      if (ok.length === 0) return;
      setFolder(null);
      setFiles((cur) => mergeFiles(cur, ok, tool.multiple));
      setReview(null);
      setResult(null);
      setError(null);
    },
    [tool, toast],
  );

  const pick = async () => {
    setBusy("picking");
    try {
      accept(await transport.pickSourceFiles(tool.filter, tool.multiple));
    } catch (e) {
      const code = (e as { code?: string }).code;
      toast({ tone: "error", title: code === "unsupported_extension" ? "Formato não suportado" : "Não foi possível selecionar", description: `Use: ${acceptLabel(tool.filter)}.` });
    } finally {
      setBusy(null);
    }
  };

  const browserDrop = async (dropped: File[]) => {
    const ok = dropped.filter((f) => acceptsFile(tool.filter, f.name));
    if (ok.length === 0) {
      accept([], dropped.length);
      return;
    }
    setBusy("picking");
    try {
      accept(await transport.uploadSourceFiles(ok), dropped.length - ok.length);
    } catch {
      toast({ tone: "error", title: "Não foi possível receber os arquivos", description: `Use: ${acceptLabel(tool.filter)}.` });
    } finally {
      setBusy(null);
    }
  };

  const pickFolder = async () => {
    try {
      const dir = await transport.pickDirectory("folder");
      if (dir) {
        setFolder(dir);
        setFiles([]);
        resetOutputs();
      }
    } catch {
      toast({ tone: "error", title: "Não foi possível autorizar a pasta" });
    }
  };

  // Desktop: arquivos soltos na janela (o Rust já os converteu em tokens de leitura).
  useEffect(
    () =>
      transport.onFilesDropped((dropped, rejected) => {
        if (running) return;
        accept(dropped, rejected);
      }),
    [transport, accept, running],
  );

  // ----------------------------------------------------------- pré-visualização (motor)

  useEffect(() => {
    if (!NEEDS_INSPECT.has(tool.filter)) return;
    const pending = files.filter((f) => !inspected.current.has(f.token));
    if (pending.length === 0) return;
    pending.forEach((f) => inspected.current.add(f.token));
    setBusy((b) => b ?? "inspecting");
    call<{ items: InspectItem[] }>("documents.inspect", { files: pending.map((f) => f.token) }, { timeoutMs: LONG, track: false })
      .then((r) => {
        setInspect((cur) => {
          const next = { ...cur };
          pending.forEach((f, i) => {
            const item = r.items[i];
            if (item) next[f.token] = item;
          });
          return next;
        });
        setInspectError(null);
      })
      .catch((e: unknown) => {
        pending.forEach((f) => inspected.current.delete(f.token));
        setInspectError(e instanceof EngineError ? e : new EngineError("internal_error", String(e)));
      })
      .finally(() => setBusy((b) => (b === "inspecting" ? null : b)));
  }, [files, tool.filter]);

  const firstPdf = useMemo(() => {
    const item = files[0] ? inspect[files[0].token] : undefined;
    return item?.kind === "pdf" ? (item as InspectPdf) : null;
  }, [files, inspect]);
  const totalPages = firstPdf?.pages ?? 0;

  // Reordenar: a lista começa na ordem atual do PDF.
  useEffect(() => {
    if (tool.id !== "reorder") return;
    setP((cur) => (cur.order.length === totalPages ? cur : { ...cur, order: Array.from({ length: totalPages }, (_, i) => i + 1) }));
  }, [tool.id, totalPages]);

  const items = files.map((f) => inspect[f.token]);
  const allInspected = !NEEDS_INSPECT.has(tool.filter) || items.every((i) => i !== undefined);
  const badFiles = files.filter((f) => inspect[f.token]?.error);
  const signedNames = files.filter((f) => {
    const i = inspect[f.token];
    return i?.kind === "pdf" && i.signed;
  }).map((f) => f.name);

  const hasSource = folder !== null || files.length >= tool.minFiles;
  const problem = hasSource && allInspected ? paramsProblem(tool, p, totalPages) : null;
  const src = sourceParams(files, folder?.token ?? null, tool.multiple);

  // ----------------------------------------------------------- execução

  const pickOut = async (resetPlan = true): Promise<PickedDir | null> => {
    try {
      const dir = await transport.pickDirectory("output");
      if (dir) {
        setOutDir(dir);
        // A prévia considera conflitos com a pasta de saída: trocar a pasta pede nova prévia.
        if (resetPlan && tool.kind === "plan") setReview(null);
      }
      return dir;
    } catch {
      toast({ tone: "error", title: "Não foi possível escolher a pasta de saída" });
      return null;
    }
  };

  const handleError = (e: unknown, what: string) => {
    const err = e instanceof EngineError ? e : new EngineError("internal_error", String(e));
    if (err.code === "cancelled") {
      toast({ tone: "info", title: `${what} cancelada`, description: "Nenhum arquivo parcial foi mantido." });
      return;
    }
    if (err.code === "signature_confirmation_required") {
      const names = Array.isArray(err.details.files) ? (err.details.files as string[]) : signedNames;
      setSigDialog(names);
      return;
    }
    setError(err);
  };

  const runReview = async () => {
    const req = buildReview(tool, src, p, outDir?.token ?? null);
    if (!req) return;
    setBusy("reviewing");
    setError(null);
    setProgress({ stage: "Iniciando", done: 0, total: 0 });
    try {
      const r = await call<Review>(req.method, req.params, { timeoutMs: LONG, onProgress: setProgress, onStart: setOpId, track: false });
      setReview(r);
      if (tool.id === "ocr") setOcrText((r as OcrResult).text);
    } catch (e) {
      handleError(e, "Leitura");
    } finally {
      setBusy(null);
      setProgress(null);
      setOpId(null);
    }
  };

  const runWrite = async (confirmSignature: boolean) => {
    let dir = outDir;
    if (!dir) dir = await pickOut(false);
    if (!dir) return;
    if (signedNames.length > 0 && !confirmSignature) {
      setSigDialog(signedNames);
      return;
    }
    const req = buildRun(tool, src, dir.token, p, { confirmSignature, reviewedText: ocrText });
    if (!req) return;
    setBusy("running");
    setError(null);
    setProgress({ stage: "Iniciando", done: 0, total: 0 });
    try {
      const r = await call<WriteResult>(req.method, req.params, { timeoutMs: LONG, onProgress: setProgress, onStart: setOpId, track: false, label: tool.title });
      setResult(r);
      bumpData();
      toast({ tone: "success", title: tool.title, description: `${formatInt(r.files.length)} arquivo(s) criado(s).` });
    } catch (e) {
      handleError(e, "Operação");
    } finally {
      setBusy(null);
      setProgress(null);
      setOpId(null);
    }
  };

  const newOperation = () => {
    setFiles([]);
    setFolder(null);
    setInspect({});
    inspected.current.clear();
    setP(DEFAULT_PARAMS);
    setOcrText("");
    resetOutputs();
  };

  // ----------------------------------------------------------- estados derivados

  const needsReview = tool.kind !== "write";
  const reviewReady = review !== null;
  const tablesNone = tool.id === "tables" && review !== null && ((review as TablesResult).tables.length === 0 || (p.selectedTables !== null && p.selectedTables.length === 0));
  const ocrEmpty = tool.id === "ocr" && review !== null && !ocrText.trim();
  const blocked = !hasSource || !allInspected || badFiles.length > 0 || problem !== null || ocrUnavailable;
  const canReview = needsReview && !blocked && !running;
  const canWrite = tool.kind !== "analyze" && !blocked && !running && (!needsReview || reviewReady) && !tablesNone && !ocrEmpty;
  const step = result || (tool.kind === "analyze" && review) ? 4 : reviewReady || (tool.kind === "write" && hasSource && !blocked) ? 3 : hasSource ? 2 : 1;

  const impact = useMemo(() => impactText(tool, p, items, totalPages), [tool, p, items, totalPages]);
  const pageError = useMemo(() => {
    if (!firstPdf) return null;
    if (tool.id === "split") {
      if (p.splitMode === "ranges" && !p.ranges.trim()) return null;
      const r = splitPreview(p.splitMode, p.ranges, p.every, totalPages);
      return r.ok ? null : r.error;
    }
    if (["extract", "rotate", "text", "tables"].includes(tool.id) && p.pages.trim()) {
      const r = parsePageList(p.pages, totalPages);
      return r.ok ? null : r.error;
    }
    return null;
  }, [firstPdf, tool.id, p.splitMode, p.ranges, p.every, p.pages, totalPages]);

  const reviewLabel = tool.kind === "analyze" ? "Analisar" : tool.kind === "plan" ? "Pré-visualizar" : tool.id === "ocr" ? "Reconhecer texto" : "Extrair para revisão";
  const writeLabel = tool.kind === "review" ? (tool.id === "tables" ? "Exportar tabelas" : "Salvar TXT") : tool.kind === "plan" ? "Criar cópias" : "Executar";

  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-center gap-3">
        <Button variant="ghost" size="sm" icon={<ArrowLeft className="size-4" aria-hidden />} onClick={onBack} disabled={running}>
          Todas as ferramentas
        </Button>
        <h2 className="text-lg font-semibold">{tool.title}</h2>
        {tool.experimental && <Badge tone="info">Experimental</Badge>}
      </div>
      <ol className="flex flex-wrap gap-x-6 gap-y-2" aria-label="Etapas">
        <Step n={1} title="Arquivos" active={step === 1} done={step > 1} />
        <Step n={2} title="Parâmetros" active={step === 2} done={step > 2} />
        <Step n={3} title={needsReview ? "Prévia e revisão" : "Prévia e impacto"} active={step === 3} done={step > 3} />
        <Step n={4} title="Resultado" active={step === 4} done={result !== null} />
      </ol>

      {ocrUnavailable && caps && (
        <Card>
          <EmptyState
            icon={<ShieldAlert />}
            title="OCR não habilitado neste computador"
            description={caps.ocr.how_to_enable}
            actions={<Button onClick={onBack}>Ver outras ferramentas</Button>}
          />
        </Card>
      )}

      {!ocrUnavailable && (
        <>
          <Card>
            <CardHeader
              title="1. Arquivos de origem"
              description={tool.ordered ? "A ordem da lista é a ordem do resultado." : "Somente leitura: nada é alterado nos originais."}
              actions={
                files.length > 0 && tool.multiple ? (
                  <Button size="sm" onClick={pick} disabled={running}>
                    Adicionar arquivos
                  </Button>
                ) : undefined
              }
            />
            <div className="flex flex-col gap-3 p-4">
              {folder ? (
                <FolderSummary folder={folder} onClear={() => setFolder(null)} />
              ) : files.length === 0 || !tool.multiple ? (
                <>
                  {files.length === 0 && (
                    <DropZone tool={tool} onPick={pick} onBrowserDrop={browserDrop} onPickFolder={pickFolder} supportsFolders={transport.supportsFolders} busy={busy === "picking"} />
                  )}
                  {files[0] && (
                    <div className="flex items-center gap-2 rounded-md border border-border px-2 py-1.5">
                      <div className="min-w-0 flex-1">
                        <FileRow file={files[0]} info={inspect[files[0].token]} />
                      </div>
                      <Button size="sm" variant="ghost" onClick={() => { setFiles([]); resetOutputs(); }} disabled={running}>
                        Trocar
                      </Button>
                    </div>
                  )}
                </>
              ) : (
                <SortableList
                  label="Arquivos selecionados"
                  items={files}
                  sortable={tool.ordered && !running}
                  getKey={(f) => f.token}
                  itemLabel={(f) => f.name}
                  onChange={(next) => {
                    setFiles(next);
                    setResult(null);
                    if (tool.kind === "plan") setReview(null);
                  }}
                  onRemove={running ? undefined : (i) => { setFiles((cur) => cur.filter((_, j) => j !== i)); resetOutputs(); }}
                  render={(f) => <FileRow file={f} info={inspect[f.token]} />}
                />
              )}
              {files.length > 0 && tool.multiple && files.length < tool.minFiles && <p className="text-sm text-muted">Selecione ao menos {tool.minFiles} arquivos.</p>}
              {inspectError && <ErrorState error={inspectError} compact />}
              {badFiles.length > 0 && (
                <Warnings
                  items={badFiles.map((f) => {
                    const e = inspect[f.token]?.error;
                    return `${e?.message ?? `“${f.name}” não pode ser usado.`} Remova-o da lista para continuar.`;
                  })}
                />
              )}
              {firstPdf?.note && <Warnings items={[firstPdf.note]} />}
            </div>
          </Card>

          {hasSource && (
            <Card>
              <CardHeader title="2. Parâmetros" />
              <div className="p-4">
                <div className="flex flex-col gap-4">
                  {tool.id === "compress" && (
                    <p className="text-sm text-muted">
                      Compressão sem perdas: recomprime fluxos de conteúdo e remove objetos repetidos. A qualidade das imagens não muda. Se o arquivo não diminuir, nada é gravado.
                    </p>
                  )}
                  {tool.id === "merge" && <p className="text-sm text-muted">Os PDFs são unidos na ordem da lista acima.</p>}
                  {tool.id === "duplicates" && <p className="text-sm text-muted">Compara o conteúdo (sha256) dos arquivos de mesmo tamanho. Somente leitura: nada é apagado.</p>}
                  <ParamsPanel tool={tool} p={p} set={setParams} pdf={firstPdf} ocrStatus={caps?.ocr ?? null} hasFolder={folder !== null} pageError={pageError} />
                </div>
              </div>
            </Card>
          )}

          {hasSource && (
            <Card>
              <CardHeader title={needsReview ? "3. Prévia e revisão" : "3. Prévia e impacto"} description={needsReview ? "Confira o resultado antes de gravar." : undefined} />
              <div className="flex flex-col gap-3 p-4">
                {!needsReview && impact && <p className="text-sm">{impact}</p>}
                {signedNames.length > 0 && (
                  <div className="flex items-start gap-2 rounded-md bg-warning-soft px-3 py-2 text-sm text-warning" role="note">
                    <ShieldAlert className="mt-0.5 size-4 shrink-0" aria-hidden />
                    <span>
                      {signedNames.length === 1 ? `“${signedNames[0]}” tem assinatura digital.` : `${signedNames.length} PDFs têm assinatura digital.`} O arquivo gerado não terá assinatura válida;
                      o original continua assinado e intacto. Você precisará confirmar antes de executar.
                    </span>
                  </div>
                )}
                {problem && !pageError && <p className="text-sm text-muted">{problem}</p>}
                {needsReview && !review && !running && (
                  <div>
                    <Button variant={tool.kind === "analyze" ? "primary" : "secondary"} icon={<Eye className="size-4" aria-hidden />} onClick={runReview} disabled={!canReview}>
                      {reviewLabel}
                    </Button>
                  </div>
                )}
                {review && tool.id === "text" && <TextReview data={review as TextResult} />}
                {review && tool.id === "tables" && (
                  <TablesReview data={review as TablesResult} selected={p.selectedTables} onSelected={(s) => setParams({ selectedTables: s })} />
                )}
                {review && tool.id === "ocr" && <OcrReview data={review as OcrResult} text={ocrText} onText={setOcrText} />}
                {review && tool.id === "rename" && <RenamePlan data={review as PlanResult<RenameRow>} />}
                {review && tool.id === "organize" && <OrganizePlan data={review as PlanResult<OrganizeRow>} />}
                {review && tool.id === "duplicates" && <DuplicatesView data={review as DuplicatesResult} />}
                {review && tool.kind === "review" && (
                  <Button size="sm" variant="ghost" className="self-start" onClick={runReview} disabled={!canReview}>
                    Extrair novamente
                  </Button>
                )}
              </div>
            </Card>
          )}

          {hasSource && tool.kind !== "analyze" && (
            <Card>
              <CardHeader title="4. Gravar" description="Arquivos novos na pasta escolhida. Nomes repetidos recebem número; nada é sobrescrito." />
              <div className="flex flex-wrap items-center gap-3 p-4">
                <Button icon={<FolderOutput className="size-4" aria-hidden />} onClick={() => void pickOut()} disabled={running}>
                  {outDir ? "Trocar pasta de saída" : "Escolher pasta de saída"}
                </Button>
                {outDir && (
                  <span className="min-w-0 truncate text-sm" title={outDir.name}>
                    Pasta: <span className="font-medium">{outDir.name}</span>
                  </span>
                )}
                {transport.kind === "dev-bridge" && !outDir && <span className="text-xs text-muted">No navegador, a pasta é temporária e os arquivos são baixados no fim.</span>}
                <div className="ml-auto flex gap-2">
                  <Button variant="primary" icon={<Play className="size-4" aria-hidden />} onClick={() => void runWrite(false)} disabled={!canWrite}>
                    {writeLabel}
                  </Button>
                </div>
              </div>
            </Card>
          )}

          {running && progress && (
            <Card className="p-4" aria-live="polite">
              <div className="mb-2 flex items-center justify-between gap-3 text-sm">
                <span>
                  {progress.stage}
                  {progress.total > 0 && <span className="text-muted tabular"> · {formatInt(progress.done)} de {formatInt(progress.total)}</span>}
                </span>
                {opId && (
                  <Button size="sm" variant="outline" icon={<Square className="size-3.5" aria-hidden />} onClick={() => cancel(opId)}>
                    Cancelar
                  </Button>
                )}
              </div>
              <ProgressBar done={progress.done} total={progress.total} label={progress.stage} />
            </Card>
          )}

          {error && (
            <Card>
              <ErrorState error={error} compact />
            </Card>
          )}

          {result && outDir && (
            <Card>
              <CardHeader
                title="Resultado"
                actions={
                  <Button size="sm" icon={<RotateCcw className="size-4" aria-hidden />} onClick={newOperation}>
                    Nova operação
                  </Button>
                }
              />
              <div className="p-4">
                <ResultView result={result} outDir={outDir} />
              </div>
            </Card>
          )}

          {tool.kind === "analyze" && review && (
            <div>
              <Button icon={<RotateCcw className="size-4" aria-hidden />} onClick={newOperation}>
                Nova análise
              </Button>
            </div>
          )}
        </>
      )}

      <Dialog
        open={sigDialog !== null}
        onOpenChange={(o) => !o && setSigDialog(null)}
        title="PDF com assinatura digital"
        description="Esta operação cria um PDF novo a partir do assinado."
        footer={
          <>
            <Button onClick={() => setSigDialog(null)}>Cancelar</Button>
            <Button
              variant="primary"
              onClick={() => {
                setSigDialog(null);
                void runWrite(true);
              }}
            >
              Entendi, continuar
            </Button>
          </>
        }
      >
        <div className="flex flex-col gap-2 text-sm">
          <p>O arquivo gerado não terá uma assinatura digital válida (qualquer alteração invalida a assinatura). O original continua assinado e não é alterado.</p>
          {sigDialog && sigDialog.length > 0 && (
            <ul className="list-disc pl-5 text-muted">
              {sigDialog.map((n) => (
                <li key={n}>{n}</li>
              ))}
            </ul>
          )}
        </div>
      </Dialog>
    </div>
  );
}

function impactText(tool: ToolDef, p: ToolParams, items: (InspectItem | undefined)[], totalPages: number): string | null {
  const pdfPages = items.reduce((s, i) => s + (i?.kind === "pdf" ? (i.pages ?? 0) : 0), 0);
  const size = items.reduce((s, i) => s + (i?.size ?? 0), 0);
  switch (tool.id) {
    case "merge":
      return items.length >= 2 ? `Será criado 1 PDF com ${formatInt(pdfPages)} página(s), na ordem da lista.` : null;
    case "split": {
      const r = splitPreview(p.splitMode, p.ranges, p.every, totalPages);
      return r.ok ? `Serão criados ${formatInt(r.sizes.length)} arquivo(s) (${r.sizes.slice(0, 12).join(", ")}${r.sizes.length > 12 ? "…" : ""} página(s)).` : null;
    }
    case "extract": {
      const r = parsePageList(p.pages, totalPages);
      return r.ok ? `Será criado 1 PDF com ${formatInt(r.pages.length)} página(s): ${r.pages.slice(0, 20).join(", ")}${r.pages.length > 20 ? "…" : ""}.` : null;
    }
    case "reorder":
      return totalPages ? `Será criado 1 PDF com as ${formatInt(totalPages)} páginas na nova ordem.` : null;
    case "rotate": {
      if (!totalPages) return null;
      const r = p.pages.trim() ? parsePageList(p.pages, totalPages) : { ok: true as const, pages: Array.from({ length: totalPages }, (_, i) => i + 1) };
      return r.ok ? `Será criado 1 PDF com ${formatInt(r.pages.length)} de ${formatInt(totalPages)} página(s) rotacionadas em ${p.angle}°.` : null;
    }
    case "compress":
      return `${formatInt(items.length)} PDF(s), ${formatBytes(size)} no total. O tamanho antes e depois é informado no resultado.`;
    case "images_to_pdf": {
      const frames = items.reduce((s, i) => s + (i?.kind === "image" ? Math.min(i.frames ?? 1, 50) : 0), 0);
      const page = p.pageSize === "fit" ? "do tamanho de cada imagem" : p.pageSize === "a4" ? "A4" : "carta";
      return `Será criado 1 PDF com ${formatInt(frames)} página(s) ${page}, na ordem da lista.`;
    }
    default:
      return null;
  }
}
