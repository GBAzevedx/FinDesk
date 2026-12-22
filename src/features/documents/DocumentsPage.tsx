import {
  ArrowDownUp,
  Combine,
  Copy,
  FileDigit,
  FileOutput,
  FileText,
  FolderTree,
  ImageDown,
  type LucideIcon,
  PenLine,
  RotateCw,
  ScanText,
  Scissors,
  ShieldCheck,
  Table2,
} from "lucide-react";
import { Badge } from "@/components/ui/Badge";
import { Card, PageHeader } from "@/components/ui/Card";
import { useEngineQuery } from "@/hooks/useEngineQuery";
import { useUi } from "@/stores/ui";
import { GROUPS, type ToolDef, type ToolId, TOOLS, toolById } from "./logic";
import { ToolFlow } from "./ToolFlow";
import type { Capabilities } from "./types";

const ICONS: Record<ToolId, LucideIcon> = {
  merge: Combine,
  split: Scissors,
  extract: FileOutput,
  reorder: ArrowDownUp,
  rotate: RotateCw,
  compress: FileDigit,
  images_to_pdf: ImageDown,
  ocr: ScanText,
  text: FileText,
  tables: Table2,
  rename: PenLine,
  organize: FolderTree,
  duplicates: Copy,
};

function ToolCard({ tool, onOpen, ocrAvailable }: { tool: ToolDef; onOpen: () => void; ocrAvailable: boolean | null }) {
  const Icon = ICONS[tool.id];
  return (
    <button
      type="button"
      onClick={onOpen}
      className="group flex h-full items-start gap-3 rounded-lg border border-border bg-surface p-4 text-left shadow-card transition-colors hover:border-border-strong hover:bg-surface-hover focus-visible:ring-2 focus-visible:ring-[color-mix(in_srgb,var(--primary)_35%,transparent)] focus-visible:outline-none"
    >
      <span className="flex size-9 shrink-0 items-center justify-center rounded-md bg-primary-soft text-primary">
        <Icon className="size-4.5" aria-hidden />
      </span>
      <span className="min-w-0">
        <span className="flex flex-wrap items-center gap-1.5">
          <span className="font-medium">{tool.title}</span>
          {tool.experimental && <Badge tone="info">Experimental</Badge>}
          {tool.id === "ocr" && ocrAvailable === false && <Badge tone="neutral">Não habilitado</Badge>}
        </span>
        <span className="mt-0.5 block text-sm text-muted">{tool.description}</span>
      </span>
    </button>
  );
}

export default function DocumentsPage() {
  const route = useUi((s) => s.route);
  const navigate = useUi((s) => s.navigate);
  const caps = useEngineQuery<Capabilities>("documents.capabilities", {});
  const selected = toolById(route.params.tool);

  const open = (id: ToolId | null) => navigate("documents", id ? { tool: id } : {});

  if (selected) {
    return (
      <div className="flex flex-col gap-5">
        <PageHeader title="Documentos" description={selected.description} />
        <ToolFlow key={selected.id} tool={selected} caps={caps.data} onBack={() => open(null)} />
      </div>
    );
  }

  const ocrAvailable = caps.data ? caps.data.ocr.available : null;
  return (
    <div className="flex flex-col gap-6">
      <PageHeader
        title="Documentos"
        description="Ferramentas locais para PDFs, imagens e arquivos. Tudo roda neste computador, sem internet; os originais nunca são alterados e cada resultado é um arquivo novo, validado após a gravação."
      />
      <Card className="flex items-start gap-3 p-4">
        <ShieldCheck className="mt-0.5 size-5 shrink-0 text-primary" aria-hidden />
        <div className="text-sm">
          <p className="font-medium">Segurança</p>
          <p className="text-muted">
            PDFs protegidos por senha são recusados (o FinDesk não remove proteções). PDFs com assinatura digital pedem confirmação, porque o arquivo gerado não mantém a
            assinatura. Não há miniatura de páginas de PDF; a prévia mostra páginas, dimensões, rotação e um trecho do texto.
          </p>
        </div>
      </Card>
      {GROUPS.map((g) => (
        <section key={g.id} aria-labelledby={`grupo-${g.id}`} className="flex flex-col gap-3">
          <div>
            <h2 id={`grupo-${g.id}`} className="text-md font-semibold">
              {g.title}
            </h2>
            <p className="text-sm text-muted">{g.description}</p>
          </div>
          <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
            {TOOLS.filter((t) => t.group === g.id).map((t) => (
              <ToolCard key={t.id} tool={t} ocrAvailable={ocrAvailable} onOpen={() => open(t.id)} />
            ))}
          </div>
          {g.id === "images" && ocrAvailable === false && caps.data && <p className="text-xs text-muted">OCR: {caps.data.ocr.how_to_enable}</p>}
        </section>
      ))}
    </div>
  );
}
