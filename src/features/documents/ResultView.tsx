import { CheckCircle2, Download, FileCheck2, FolderOpen } from "lucide-react";
import { Badge } from "@/components/ui/Badge";
import { getTransport } from "@/services/engine/client";
import type { PickedDir } from "@/services/engine/transport";
import { formatBytes, formatInt } from "@/utils/format";
import { downloadableName, savedPct } from "./logic";
import { Warnings } from "./Review";
import type { WriteResult } from "./types";

export function ResultView({ result, outDir }: { result: WriteResult; outDir: PickedDir }) {
  const transport = getTransport();
  const notReduced = (result.results ?? []).filter((r) => r.status === "not_reduced");
  return (
    <div className="flex flex-col gap-3">
      <div className="flex items-start gap-3 rounded-md bg-success-soft px-3 py-2.5 text-success">
        <CheckCircle2 className="mt-0.5 size-4 shrink-0" aria-hidden />
        <div className="text-sm">
          <p className="font-medium">
            {result.files.length === 0 ? "Nenhum arquivo novo foi gravado" : `${formatInt(result.files.length)} arquivo(s) criado(s) e validado(s)`}
          </p>
          <p className="flex flex-wrap items-center gap-1">
            <FolderOpen className="size-3.5" aria-hidden /> Pasta de saída: <span className="font-medium">{outDir.name}</span> · os originais não foram alterados.
          </p>
        </div>
      </div>
      <Warnings items={result.warnings} />
      {notReduced.length > 0 && (
        <Warnings
          items={notReduced.map(
            (r) => `“${r.source}” não diminuiu com a compressão sem perdas (${formatBytes(r.before)} → ${formatBytes(r.after)}); nenhum arquivo foi gravado para ele.`,
          )}
        />
      )}
      {result.files.length > 0 && (
        <div className="overflow-x-auto rounded-md border border-border">
          <table className="w-full min-w-[520px] text-sm">
            <thead className="bg-surface-2 text-xs text-muted">
              <tr>
                <th className="px-3 py-2 text-left font-medium">Arquivo criado</th>
                <th className="px-3 py-2 text-right font-medium">Páginas</th>
                <th className="px-3 py-2 text-right font-medium">Tamanho</th>
                <th className="px-3 py-2 text-right font-medium">
                  <span className="sr-only">Ações</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {result.files.map((f, i) => {
                const rel = f.path_in_output ?? f.name;
                const dl = downloadableName(f);
                const url = dl ? transport.downloadFromDirUrl(outDir.token, dl) : null;
                const comp = result.results?.find((r) => r.name === f.name);
                return (
                  <tr key={`${rel}-${i}`} className="border-t border-border">
                    <td className="max-w-[420px] px-3 py-2">
                      <span className="flex items-center gap-2">
                        <FileCheck2 className="size-4 shrink-0 text-success" aria-hidden />
                        <span className="truncate font-medium" title={rel}>
                          {rel}
                        </span>
                      </span>
                      {f.source && <span className="block truncate pl-6 text-xs text-muted">de {f.source}</span>}
                    </td>
                    <td className="px-3 py-2 text-right tabular">{f.pages ?? "—"}</td>
                    <td className="px-3 py-2 text-right whitespace-nowrap tabular">
                      {formatBytes(f.size)}
                      {comp && (
                        <Badge tone="success" className="ml-2">
                          −{savedPct(comp.before, comp.after)}
                        </Badge>
                      )}
                    </td>
                    <td className="px-3 py-2 text-right">
                      {url && (
                        <a href={url} download={dl ?? undefined} className="inline-flex items-center gap-1 text-sm font-medium text-primary hover:underline">
                          <Download className="size-4" aria-hidden /> Baixar
                        </a>
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
      {result.folders && result.folders.length > 0 && (
        <p className="text-sm text-muted">Subpastas: {result.folders.map((f) => `${f.folder} (${f.files})`).join(" · ")}</p>
      )}
      {transport.kind === "dev-bridge" && result.files.some((f) => downloadableName(f) === null) && (
        <p className="text-xs text-muted">No navegador, só os arquivos do primeiro nível da pasta de saída podem ser baixados por aqui.</p>
      )}
    </div>
  );
}
