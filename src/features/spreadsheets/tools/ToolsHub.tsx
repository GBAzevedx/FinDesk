import { ArrowDownUp, BarChart3, Calculator, CalendarCheck, Columns3, Combine, Copy, Eraser, FileDown, FileOutput, Filter, GitCompare, type LucideIcon, Pencil, Search, SearchCheck, Split, SquareDashed, Trash2, Type, Wallet } from "lucide-react";
import { useState } from "react";
import { Card, CardHeader } from "@/components/ui/Card";
import { CATEGORIES, TOOLS, type ToolInfo } from "./catalog";
import { ConvertDialog, ExportDialog } from "./FileTools";
import { ToolWizard } from "./ToolWizard";
import type { OperationId } from "./types";

const ICONS: Record<ToolInfo["id"], LucideIcon> = {
  merge: Combine,
  split: Split,
  dedupe: Copy,
  trim: Eraser,
  std_text: Type,
  std_dates: CalendarCheck,
  std_money: Wallet,
  rename: Pencil,
  drop: Trash2,
  reorder: Columns3,
  find_duplicates: SearchCheck,
  find_empty: SquareDashed,
  filter: Filter,
  sort: ArrowDownUp,
  group: BarChart3,
  conditional: Calculator,
  compare: GitCompare,
  lookup: Search,
  convert: FileOutput,
  export: FileDown,
};

/** Ferramentas agrupadas por categoria; cada cartão abre o assistente passo a passo. */
export function ToolsHub({ datasetId }: { datasetId?: number | null }) {
  const [op, setOp] = useState<OperationId | null>(null);
  const [convertOpen, setConvertOpen] = useState(false);
  const [exportOpen, setExportOpen] = useState(false);

  const openTool = (id: ToolInfo["id"]) => {
    if (id === "convert") setConvertOpen(true);
    else if (id === "export") setExportOpen(true);
    else setOp(id);
  };

  return (
    <Card className="overflow-hidden">
      <CardHeader title="Ferramentas" description="Cada ferramenta mostra uma prévia antes de gravar e gera um conjunto novo — o original nunca é alterado." />
      <div className="flex flex-col gap-5 p-4 pt-0">
        {CATEGORIES.map((cat) => (
          <section key={cat.id} aria-labelledby={`cat-${cat.id}`}>
            <h3 id={`cat-${cat.id}`} className="mb-2 text-sm font-semibold">
              {cat.label} <span className="font-normal text-muted">· {cat.description}</span>
            </h3>
            <ul className="grid gap-2 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4">
              {TOOLS.filter((t) => t.category === cat.id).map((t) => {
                const Icon = ICONS[t.id];
                return (
                  <li key={t.id}>
                    <button
                      type="button"
                      onClick={() => openTool(t.id)}
                      className="flex h-full w-full items-start gap-3 rounded-lg border border-border bg-surface p-3 text-left transition-colors hover:border-border-strong hover:bg-surface-hover focus-visible:ring-2 focus-visible:ring-[color-mix(in_srgb,var(--primary)_35%,transparent)] focus-visible:outline-none"
                    >
                      <span className="flex size-8 shrink-0 items-center justify-center rounded-md bg-primary-soft text-primary">
                        <Icon className="size-4" aria-hidden />
                      </span>
                      <span className="min-w-0">
                        <span className="block text-base font-medium">{t.label}</span>
                        <span className="block text-xs text-muted">{t.description}</span>
                      </span>
                    </button>
                  </li>
                );
              })}
            </ul>
          </section>
        ))}
      </div>
      {op && <ToolWizard op={op} open={op !== null} onOpenChange={(o) => !o && setOp(null)} initialDataset={datasetId ?? null} />}
      <ConvertDialog open={convertOpen} onOpenChange={setConvertOpen} />
      <ExportDialog open={exportOpen} onOpenChange={setExportOpen} initialDataset={datasetId ?? null} />
    </Card>
  );
}
