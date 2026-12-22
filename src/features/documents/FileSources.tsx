import { FileImage, FileText, FolderOpen, Info, Loader2, Lock, ShieldAlert, Upload, File as FileIcon } from "lucide-react";
import { useState } from "react";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import type { PickedDir, PickedFile } from "@/services/engine/transport";
import { cx } from "@/utils/cx";
import { formatBytes, formatInt } from "@/utils/format";
import { acceptLabel, type ToolDef } from "./logic";
import type { InspectItem } from "./types";

/** Área de seleção: botão, arrastar e soltar e (no desktop) escolha de pasta. */
export function DropZone({
  tool,
  onPick,
  onBrowserDrop,
  onPickFolder,
  supportsFolders,
  busy,
}: {
  tool: ToolDef;
  onPick: () => void;
  onBrowserDrop: (files: File[]) => void;
  onPickFolder?: () => void;
  supportsFolders: boolean;
  busy: boolean;
}) {
  const [over, setOver] = useState(false);
  return (
    <div
      onDragOver={(e) => {
        if (!e.dataTransfer.types.includes("Files")) return;
        e.preventDefault();
        setOver(true);
      }}
      onDragLeave={() => setOver(false)}
      onDrop={(e) => {
        if (!e.dataTransfer.types.includes("Files")) return;
        e.preventDefault();
        setOver(false);
        onBrowserDrop(Array.from(e.dataTransfer.files));
      }}
      className={cx(
        "flex flex-col items-center justify-center rounded-lg border-2 border-dashed px-6 py-8 text-center transition-colors",
        over ? "border-primary bg-primary-soft" : "border-border-strong",
      )}
    >
      <div className="mb-3 flex size-10 items-center justify-center rounded-lg bg-primary-soft text-primary">
        {busy ? <Loader2 className="size-5 animate-spin" aria-hidden /> : <Upload className="size-5" aria-hidden />}
      </div>
      <p className="text-md font-medium">{tool.multiple ? "Arraste os arquivos para cá" : "Arraste o arquivo para cá"}</p>
      <p className="mt-1 text-sm text-muted">
        {acceptLabel(tool.filter)} · {tool.multiple ? "vários arquivos (até 200)" : "um arquivo"} · os originais nunca são alterados
      </p>
      <div className="mt-4 flex flex-wrap justify-center gap-2">
        <Button variant="primary" icon={<Upload className="size-4" aria-hidden />} onClick={onPick} disabled={busy}>
          {tool.multiple ? "Selecionar arquivos" : "Selecionar arquivo"}
        </Button>
        {tool.folder && onPickFolder && supportsFolders && (
          <Button icon={<FolderOpen className="size-4" aria-hidden />} onClick={onPickFolder} disabled={busy}>
            Escolher pasta
          </Button>
        )}
      </div>
      {tool.folder && !supportsFolders && (
        <p className="mt-3 flex max-w-md items-start gap-1.5 text-left text-xs text-muted">
          <Info className="mt-0.5 size-3.5 shrink-0" aria-hidden />
          Organizar uma pasta inteira só está disponível no aplicativo desktop (o navegador não dá acesso a pastas). Aqui, selecione os arquivos.
        </p>
      )}
    </div>
  );
}

export function FolderSummary({ folder, onClear }: { folder: PickedDir; onClear: () => void }) {
  return (
    <div className="flex items-center gap-3 rounded-md border border-border bg-surface-2 px-3 py-2">
      <FolderOpen className="size-4 shrink-0 text-primary" aria-hidden />
      <div className="min-w-0 flex-1">
        <p className="truncate text-sm font-medium" title={folder.name}>
          {folder.name}
        </p>
        <p className="text-xs text-muted">Pasta autorizada para leitura. Subpastas, links e arquivos ocultos seguem os limites do motor.</p>
      </div>
      <Button size="sm" variant="ghost" onClick={onClear}>
        Trocar
      </Button>
    </div>
  );
}

/** Uma linha da lista de arquivos com as informações da pré-visualização do motor. */
export function FileRow({ file, info }: { file: PickedFile; info: InspectItem | undefined }) {
  const Icon = info?.kind === "image" ? FileImage : info?.kind === "pdf" ? FileText : FileIcon;
  return (
    <div className="flex min-w-0 items-center gap-3">
      {info?.kind === "image" && info.thumbnail ? (
        <img src={info.thumbnail} alt="" className="size-10 shrink-0 rounded border border-border object-contain" />
      ) : (
        <span className="flex size-10 shrink-0 items-center justify-center rounded bg-surface-2 text-muted">
          <Icon className="size-4" aria-hidden />
        </span>
      )}
      <div className="min-w-0 flex-1">
        <p className="truncate text-sm font-medium" title={file.name}>
          {file.name}
        </p>
        <p className="truncate text-xs text-muted tabular">
          {formatBytes(file.size)}
          {info?.kind === "pdf" && info.pages !== undefined && ` · ${formatInt(info.pages)} página(s)`}
          {info?.kind === "pdf" && info.pages !== undefined && (info.has_text ? " · com texto" : " · sem texto selecionável")}
          {info?.kind === "image" && info.width !== undefined && ` · ${info.width}×${info.height} px${info.frames && info.frames > 1 ? ` · ${info.frames} quadros` : ""}`}
          {info?.kind === "image" && info.exif_rotated && " · orientação EXIF aplicada"}
        </p>
      </div>
      <div className="flex shrink-0 flex-wrap justify-end gap-1">
        {info === undefined && <Badge tone="neutral">Lendo…</Badge>}
        {info?.kind === "pdf" && info.signed && (
          <Badge tone="warning" icon={<ShieldAlert className="size-3.5" aria-hidden />}>
            Assinado digitalmente
          </Badge>
        )}
        {info?.error && (
          <Badge tone="danger" icon={info.error.code === "pdf_encrypted" ? <Lock className="size-3.5" aria-hidden /> : undefined}>
            {info.error.code === "pdf_encrypted" ? "Protegido por senha" : "Não pode ser usado"}
          </Badge>
        )}
      </div>
    </div>
  );
}
