import { BarChart3, Eye, EyeOff, Layers, Scale, Users } from "lucide-react";
import { type ReactNode, useEffect, useState } from "react";
import { Button } from "@/components/ui/Button";
import { PageHeader } from "@/components/ui/Card";
import { TabPanel, Tabs } from "@/features/expenses/shared";
import { useEngineQuery } from "@/hooks/useEngineQuery";
import { BatchesTab } from "./BatchesTab";
import { BeneficiariesTab } from "./BeneficiariesTab";
import { CompareTab } from "./CompareTab";
import { BenefitImportDialog } from "./ImportDialog";
import { ReportsTab } from "./ReportsTab";
import type { Batch, BenefitCategory, BenefitImportKind } from "./types";

type Tab = "beneficiaries" | "batches" | "compare" | "reports";

const TABS: { id: Tab; label: string; icon: ReactNode }[] = [
  { id: "beneficiaries", label: "Beneficiários", icon: <Users /> },
  { id: "batches", label: "Lotes e créditos", icon: <Layers /> },
  { id: "compare", label: "Conferência", icon: <Scale /> },
  { id: "reports", label: "Relatórios", icon: <BarChart3 /> },
];

/** Benefícios empresariais: cadastro, lotes por competência, previsto × creditado e lote × lote. */
export default function BenefitsPage() {
  const [tab, setTab] = useState<Tab>("beneficiaries");
  const [reveal, setReveal] = useState(false);
  const [batchId, setBatchId] = useState<number | null>(null);
  const [importing, setImporting] = useState<{ kind: BenefitImportKind; batch: Batch | null } | null>(null);
  const batches = useEngineQuery<Batch[]>("benefit.batch.list", {});
  const categories = useEngineQuery<BenefitCategory[]>("benefit.category.list", {});

  // Seleciona o lote mais recente na primeira carga (ou quando o escolhido foi excluído).
  useEffect(() => {
    const list = batches.data;
    if (!list) return;
    if (batchId === null || !list.some((b) => b.id === batchId)) setBatchId(list[0]?.id ?? null);
  }, [batches.data, batchId]);

  return (
    <div className="flex flex-col gap-5">
      <PageHeader
        title="Benefícios"
        description="Conferência de benefícios empresariais: valores previstos × créditos realizados por beneficiário e categoria. O FinDesk não faz pagamentos nem acessa fornecedores ou bancos."
        actions={
          <Button variant={reveal ? "secondary" : "ghost"} aria-pressed={reveal} icon={reveal ? <EyeOff className="size-4" /> : <Eye className="size-4" />} onClick={() => setReveal((v) => !v)}>
            {reveal ? "Mascarar CPF" : "Mostrar CPF completo"}
          </Button>
        }
      />
      <Tabs label="Seções de Benefícios" tabs={TABS} value={tab} onChange={setTab} />
      <TabPanel id={tab}>
        {tab === "beneficiaries" && <BeneficiariesTab reveal={reveal} onImport={() => setImporting({ kind: "beneficiaries", batch: null })} />}
        {tab === "batches" && (
          <BatchesTab
            batches={batches.data}
            batchesError={batches.error}
            reloadBatches={batches.reload}
            categories={categories.data}
            onImport={(kind, batch) => setImporting({ kind, batch })}
            onCompare={(b) => {
              setBatchId(b.id);
              setTab("compare");
            }}
          />
        )}
        {tab === "compare" && <CompareTab batches={batches.data} batchId={batchId} onBatch={setBatchId} reveal={reveal} />}
        {tab === "reports" && <ReportsTab batches={batches.data} batchId={batchId} onBatch={setBatchId} />}
      </TabPanel>
      <BenefitImportDialog kind={importing?.kind ?? null} batch={importing?.batch ?? null} categories={categories.data ?? []} onClose={() => setImporting(null)} />
    </div>
  );
}
