/** Converter arquivos (CSV/TSV ↔ XLSX) e exportar conjuntos (XLSX, CSV, PDF). Sempre arquivos novos. */

import { FileSpreadsheet, Upload } from "lucide-react";
import { useEffect, useState } from "react";
import { Button } from "@/components/ui/Button";
import { Dialog } from "@/components/ui/Dialog";
import { Field, Select } from "@/components/ui/Field";
import { ProgressBar } from "@/components/ui/States";
import { useEngineQuery } from "@/hooks/useEngineQuery";
import { call, type EngineError, getTransport } from "@/services/engine/client";
import type { PickedFile } from "@/services/engine/transport";
import { useUi } from "@/stores/ui";
import { formatBytes, formatInt } from "@/utils/format";
import { Check, Choice } from "./fields";
import { safeFileName } from "./params";
import { CsvOptionsFields, FileList } from "./ToolWizard";
import { type CsvOptions, DEFAULT_CSV, type SheetDataset, type SheetFile } from "./types";

const LONG = 30 * 60_000;

interface ConvertResult {
  files: SheetFile[];
  failed: { file_name: string; sheet?: string | null; code: string; message: string }[];
}

export function ConvertDialog({ open, onOpenChange }: { open: boolean; onOpenChange: (o: boolean) => void }) {
  const toast = useUi((s) => s.toast);
  const [files, setFiles] = useState<PickedFile[]>([]);
  const [target, setTarget] = useState<"xlsx" | "csv">("xlsx");
  const [csv, setCsv] = useState<CsvOptions>(DEFAULT_CSV);
  const [allSheets, setAllSheets] = useState(false);
  const [busy, setBusy] = useState(false);
  const [progress, setProgress] = useState({ stage: "", done: 0, total: 0 });
  const [result, setResult] = useState<ConvertResult | null>(null);
  const [dirToken, setDirToken] = useState<string | null>(null);

  useEffect(() => {
    if (open) return;
    setFiles([]);
    setResult(null);
    setDirToken(null);
  }, [open]);

  const pick = async () => {
    try {
      setFiles(await getTransport().pickSourceFiles("sheets", true));
    } catch {
      toast({ tone: "error", title: "Formato não suportado", description: "Use arquivos CSV, TSV, TXT ou XLSX." });
    }
  };

  const run = async () => {
    const dir = await getTransport().pickDirectory("output");
    if (!dir) return;
    setBusy(true);
    setResult(null);
    try {
      const r = await call<ConvertResult>(
        "sheets.convert",
        { files: files.map((f) => f.token), out_dir: dir.token, target, csv, all_sheets: allSheets },
        { label: "Convertendo arquivos", timeoutMs: LONG, onProgress: setProgress },
      );
      setResult(r);
      setDirToken(dir.token);
      toast({
        tone: r.failed.length ? "warning" : "success",
        title: `${r.files.length} arquivo(s) convertido(s) e validado(s)`,
        description: r.failed.length ? `${r.failed.length} não convertido(s)` : undefined,
      });
    } catch (e) {
      toast({ tone: "error", title: "Falha na conversão", description: (e as EngineError).message });
    } finally {
      setBusy(false);
    }
  };

  return (
    <Dialog
      open={open}
      onOpenChange={onOpenChange}
      dismissible={!busy}
      size="lg"
      title="Converter arquivos"
      description="Os originais são abertos somente para leitura. Os convertidos são arquivos novos, gravados de forma segura e conferidos ao final."
      footer={
        <>
          <Button variant="ghost" onClick={() => onOpenChange(false)}>
            Fechar
          </Button>
          <Button variant="primary" disabled={files.length === 0 || busy} loading={busy} onClick={() => void run()}>
            Converter {files.length > 0 ? `${files.length} arquivo(s)` : ""}
          </Button>
        </>
      }
    >
      <div className="flex flex-col gap-4">
        <div className="flex flex-wrap items-center gap-3">
          <Button icon={<Upload className="size-4" />} onClick={() => void pick()}>
            Selecionar arquivos
          </Button>
          <span className="text-sm text-muted">{files.length ? `${files.length} arquivo(s) · ${formatBytes(files.reduce((s, f) => s + f.size, 0))}` : "Nenhum arquivo selecionado"}</span>
        </div>
        {files.length > 0 && (
          <ul className="flex max-h-32 flex-col gap-1 overflow-auto text-sm">
            {files.map((f) => (
              <li key={f.token} className="flex items-center gap-2">
                <FileSpreadsheet className="size-4 shrink-0 text-muted" aria-hidden />
                <span className="truncate">{f.name}</span>
              </li>
            ))}
          </ul>
        )}
        <div className="grid gap-3 sm:grid-cols-3">
          <Choice
            label="Converter para"
            value={target}
            onChange={setTarget}
            options={[
              { value: "xlsx", label: "Excel (XLSX)" },
              { value: "csv", label: "CSV" },
            ]}
          />
          {target === "csv" && <CsvOptionsFields csv={csv} onChange={setCsv} />}
        </div>
        {target === "csv" && <Check label="Converter todas as abas (um CSV por aba)" checked={allSheets} onChange={setAllSheets} hint="Sem esta opção, só a primeira aba de cada XLSX é convertida." />}
        <p className="text-xs text-muted">Os valores são copiados como texto, exatamente como no original: nenhum valor ou data é reinterpretado na conversão.</p>
        {busy && <ProgressBar done={progress.done} total={progress.total} label="Progresso da conversão" />}
        {result && (
          <>
            <FileList files={result.files} dirToken={dirToken} />
            {result.failed.length > 0 && (
              <ul role="alert" className="flex flex-col gap-1 text-sm text-danger">
                {result.failed.map((f, i) => (
                  <li key={i}>
                    {f.file_name}
                    {f.sheet ? ` · ${f.sheet}` : ""}: {f.message}
                  </li>
                ))}
              </ul>
            )}
          </>
        )}
      </div>
    </Dialog>
  );
}

export function ExportDialog({ open, onOpenChange, initialDataset }: { open: boolean; onOpenChange: (o: boolean) => void; initialDataset?: number | null }) {
  const toast = useUi((s) => s.toast);
  const bumpData = useUi((s) => s.bumpData);
  const list = useEngineQuery<SheetDataset[]>("dataset.list", open ? {} : null);
  const [datasetId, setDatasetId] = useState<number | null>(initialDataset ?? null);
  const [kind, setKind] = useState<"xlsx" | "csv" | "pdf">("xlsx");
  const [csv, setCsv] = useState<CsvOptions>(DEFAULT_CSV);
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState<{ file: SheetFile; token: string } | null>(null);

  useEffect(() => {
    if (!open) return;
    setDatasetId(initialDataset ?? null);
    setDone(null);
  }, [open, initialDataset]);

  const ds = list.data?.find((d) => d.id === datasetId);

  const run = async () => {
    if (!ds) return;
    const out = await getTransport().pickOutputFile(`${safeFileName(ds.name)}.${kind}`, kind);
    if (!out) return;
    setBusy(true);
    try {
      const f = await call<SheetFile>("sheets.export", { dataset_id: ds.id, kind, out_file: out.token, csv }, { label: `Exportando ${kind.toUpperCase()}`, timeoutMs: LONG });
      setDone({ file: f, token: out.token });
      bumpData();
      toast({ tone: "success", title: `${kind.toUpperCase()} gerado e validado`, description: `${f.file_name} · ${formatBytes(f.bytes)}` });
    } catch (e) {
      toast({ tone: "error", title: "Falha na exportação", description: (e as EngineError).message });
    } finally {
      setBusy(false);
    }
  };

  const url = done ? getTransport().downloadUrl(done.token) : null;
  return (
    <Dialog
      open={open}
      onOpenChange={onOpenChange}
      dismissible={!busy}
      title="Exportar conjunto"
      description="Arquivo novo, com fórmulas neutralizadas, gravado de forma segura e reaberto para conferência."
      footer={
        <>
          <Button variant="ghost" onClick={() => onOpenChange(false)}>
            Fechar
          </Button>
          {url && done && (
            <Button
              onClick={() => {
                const a = document.createElement("a");
                a.href = url;
                a.download = done.file.file_name;
                a.click();
              }}
            >
              Baixar arquivo
            </Button>
          )}
          <Button variant="primary" disabled={!ds || busy} loading={busy} onClick={() => void run()}>
            Exportar
          </Button>
        </>
      }
    >
      <div className="flex flex-col gap-4">
        <Field label="Conjunto de dados">
          {(id) => (
            <Select id={id} value={datasetId ?? ""} onChange={(e) => setDatasetId(e.target.value ? Number(e.target.value) : null)}>
              <option value="">Escolha um conjunto</option>
              {(list.data ?? []).map((d) => (
                <option key={d.id} value={d.id}>
                  {d.name} · {formatInt(d.row_count)} linhas
                </option>
              ))}
            </Select>
          )}
        </Field>
        <div className="grid gap-3 sm:grid-cols-2">
          <Choice
            label="Formato"
            value={kind}
            onChange={setKind}
            hint={kind === "pdf" ? "PDF: até 20 colunas e 20.000 linhas, cabeçalho repetido, paginação e data de geração." : undefined}
            options={[
              { value: "xlsx", label: "Excel (XLSX)" },
              { value: "csv", label: "CSV" },
              { value: "pdf", label: "PDF" },
            ]}
          />
          {kind === "csv" && <CsvOptionsFields csv={csv} onChange={setCsv} />}
        </div>
        {done && <FileList files={[done.file]} dirToken={null} />}
      </div>
    </Dialog>
  );
}
