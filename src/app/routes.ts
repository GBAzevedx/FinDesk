import { Bot, FileBarChart2, GitCompareArrows, History, LayoutDashboard, type LucideIcon, Settings, Sheet } from "lucide-react";
import { lazy, type LazyExoticComponent, type ComponentType } from "react";
import type { PageId } from "@/stores/ui";

export interface RouteDef {
  id: PageId;
  label: string;
  icon: LucideIcon;
  description: string;
  component: LazyExoticComponent<ComponentType>;
  group: "main" | "footer";
}

/**
 * Somente módulos FUNCIONAIS aparecem aqui. Módulos planejados (Despesas,
 * Benefícios…) ficam fora do menu até
 * estarem implementados e testados — ver docs/ROADMAP.md.
 */
export const ROUTES: RouteDef[] = [
  {
    id: "dashboard",
    label: "Visão geral",
    icon: LayoutDashboard,
    description: "Indicadores do ambiente ativo",
    component: lazy(() => import("@/features/dashboard/DashboardPage")),
    group: "main",
  },
  {
    id: "spreadsheets",
    label: "Planilhas",
    icon: Sheet,
    description: "Importação e conferência de arquivos",
    component: lazy(() => import("@/features/spreadsheets/SpreadsheetsPage")),
    group: "main",
  },
  {
    id: "reconciliation",
    label: "Conciliação",
    icon: GitCompareArrows,
    description: "Comparação entre fontes financeiras",
    component: lazy(() => import("@/features/reconciliation/ReconciliationPage")),
    group: "main",
  },
  {
    id: "reports",
    label: "Relatórios",
    icon: FileBarChart2,
    description: "Exportações em PDF, XLSX e CSV",
    component: lazy(() => import("@/features/reports/ReportsPage")),
    group: "main",
  },
  {
    id: "history",
    label: "Histórico",
    icon: History,
    description: "Registro de operações",
    component: lazy(() => import("@/features/history/HistoryPage")),
    group: "main",
  },
  {
    id: "assistant",
    label: "Assistente IA",
    icon: Bot,
    description: "Assistente local (Ollama) — nada sai do computador",
    component: lazy(() => import("@/features/assistant/AssistantPage")),
    group: "main",
  },
  {
    id: "settings",
    label: "Configurações",
    icon: Settings,
    description: "Tema, ambiente e demonstração",
    component: lazy(() => import("@/features/settings/SettingsPage")),
    group: "footer",
  },
];

export const ROUTE_BY_ID = Object.fromEntries(ROUTES.map((r) => [r.id, r])) as Record<PageId, RouteDef>;
