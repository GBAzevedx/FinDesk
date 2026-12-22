import { MonthInput } from "@/components/ui/MonthInput";
import { BarChart3, ChevronLeft, ChevronRight, FileUp, List, Settings2, Target } from "lucide-react";
import { type ReactNode, useState } from "react";
import { Button } from "@/components/ui/Button";
import { PageHeader } from "@/components/ui/Card";
import { useEngineQuery } from "@/hooks/useEngineQuery";
import { BudgetsTab } from "./BudgetsTab";
import { EntriesTab } from "./EntriesTab";
import { ImportTab } from "./ImportTab";
import { formatMonth, monthOf, shiftMonth } from "./logic";
import { RegistriesTab } from "./RegistriesTab";
import { ReportsTab } from "./ReportsTab";
import { TabPanel, Tabs } from "./shared";
import type { Registries } from "./types";

type Tab = "entries" | "import" | "budgets" | "registries" | "reports";

const TABS: { id: Tab; label: string; icon: ReactNode }[] = [
  { id: "entries", label: "Lançamentos", icon: <List /> },
  { id: "import", label: "Importar", icon: <FileUp /> },
  { id: "budgets", label: "Orçamentos e limites", icon: <Target /> },
  { id: "registries", label: "Cadastros", icon: <Settings2 /> },
  { id: "reports", label: "Relatórios", icon: <BarChart3 /> },
];

/** Despesas corporativas: lançamentos, prestação de contas, comprovantes, orçamentos, limites e relatórios. */
export default function ExpensesPage() {
  const [tab, setTab] = useState<Tab>("entries");
  const [month, setMonth] = useState(() => monthOf());
  const reg = useEngineQuery<Registries>("expense.registries", {});

  return (
    <div className="flex flex-col gap-5">
      <PageHeader
        title="Despesas"
        description="Despesas corporativas com prestação de contas, comprovantes, orçamentos e limites. Nenhum pagamento é feito pelo FinDesk: os valores são apenas registrados e conferidos."
        actions={
          tab !== "registries" && (
            <div className="flex items-center gap-1" role="group" aria-label="Mês de referência">
              <Button size="sm" variant="ghost" aria-label="Mês anterior" icon={<ChevronLeft className="size-4" />} onClick={() => setMonth((m) => shiftMonth(m, -1))} />
              <MonthInput aria-label="Mês de referência" value={month} onChange={setMonth} />
              <Button size="sm" variant="ghost" aria-label="Próximo mês" icon={<ChevronRight className="size-4" />} onClick={() => setMonth((m) => shiftMonth(m, 1))} />
              <span className="sr-only" aria-live="polite">
                {formatMonth(month)}
              </span>
            </div>
          )
        }
      />
      <Tabs label="Seções de Despesas" tabs={TABS} value={tab} onChange={setTab} />
      <TabPanel id={tab}>
        {tab === "entries" && <EntriesTab month={month} registries={reg.data} />}
        {tab === "import" && <ImportTab registries={reg.data} onImported={() => setTab("entries")} />}
        {tab === "budgets" && <BudgetsTab month={month} registries={reg.data} />}
        {tab === "registries" && <RegistriesTab registries={reg.data} error={reg.error} reload={reg.reload} />}
        {tab === "reports" && <ReportsTab month={month} />}
      </TabPanel>
    </div>
  );
}
