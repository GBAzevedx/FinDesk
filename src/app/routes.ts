import {
  ArrowLeftRight,
  Bot,
  FileBarChart2,
  FileStack,
  GitCompareArrows,
  Gift,
  History,
  LayoutDashboard,
  type LucideIcon,
  Receipt,
  Settings,
  Sheet,
  Workflow,
} from "lucide-react";
import { lazy, type LazyExoticComponent, type ComponentType } from "react";
import type { PageId } from "@/stores/ui";

export interface RouteDef {
  id: PageId;
  label: string;
  icon: LucideIcon;
  description: string;
  component: LazyExoticComponent<ComponentType>;
  group: "main" | "footer";
  /** Seção do menu lateral. */
  section: "principal" | "ferramentas" | "financeiro" | "analise" | "sistema";
  /** Fora do menu e da paleta de comandos até o módulo estar implementado e validado. */
  hidden?: boolean;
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
    section: "principal",
  },
  {
    id: "spreadsheets",
    label: "Planilhas",
    icon: Sheet,
    description: "Importação e conferência de arquivos",
    component: lazy(() => import("@/features/spreadsheets/SpreadsheetsPage")),
    group: "main",
    section: "ferramentas",
  },
  {
    id: "reconciliation",
    label: "Conciliação",
    icon: GitCompareArrows,
    description: "Comparação entre fontes financeiras",
    component: lazy(() => import("@/features/reconciliation/ReconciliationPage")),
    group: "main",
    section: "financeiro",
  },
  {
    id: "reports",
    label: "Relatórios",
    icon: FileBarChart2,
    description: "Exportações em PDF, XLSX e CSV",
    component: lazy(() => import("@/features/reports/ReportsPage")),
    group: "main",
    section: "analise",
  },
  {
    id: "history",
    label: "Histórico",
    icon: History,
    description: "Registro de operações",
    component: lazy(() => import("@/features/history/HistoryPage")),
    group: "main",
    section: "sistema",
  },
  {
    id: "assistant",
    label: "Assistente IA",
    icon: Bot,
    description: "Assistente local (Ollama) — nada sai do computador",
    component: lazy(() => import("@/features/assistant/AssistantPage")),
    group: "main",
    section: "principal",
  },
  {
    id: "documents",
    label: "Documentos",
    icon: FileStack,
    description: "Ferramentas de PDF e organização de arquivos",
    component: lazy(() => import("@/features/documents/DocumentsPage")),
    group: "main",
    section: "ferramentas",
    hidden: false,
  },
  {
    id: "automations",
    label: "Automações",
    icon: Workflow,
    description: "Fluxos de tarefas sem programação",
    component: lazy(() => import("@/features/automations/AutomationsPage")),
    group: "main",
    section: "ferramentas",
    hidden: false,
  },
  {
    id: "transactions",
    label: "Transações",
    icon: ArrowLeftRight,
    description: "Movimentações importadas",
    component: lazy(() => import("@/features/transactions/TransactionsPage")),
    group: "main",
    section: "financeiro",
    hidden: false,
  },
  {
    id: "expenses",
    label: "Despesas",
    icon: Receipt,
    description: "Despesas corporativas e prestação de contas",
    component: lazy(() => import("@/features/expenses/ExpensesPage")),
    group: "main",
    section: "financeiro",
    hidden: false,
  },
  {
    id: "benefits",
    label: "Benefícios",
    icon: Gift,
    description: "Conferência de benefícios",
    component: lazy(() => import("@/features/benefits/BenefitsPage")),
    group: "main",
    section: "financeiro",
    hidden: false,
  },
  {
    id: "settings",
    label: "Configurações",
    icon: Settings,
    description: "Tema, ambiente e demonstração",
    component: lazy(() => import("@/features/settings/SettingsPage")),
    group: "footer",
    section: "sistema",
  },
];

/** Rotas que aparecem no menu e na paleta de comandos. */
export const VISIBLE_ROUTES: RouteDef[] = ROUTES.filter((r) => !r.hidden);

export const ROUTE_BY_ID = Object.fromEntries(ROUTES.map((r) => [r.id, r])) as Record<PageId, RouteDef>;

/** Rota pela id; uma id desconhecida (ex.: de uma versão anterior) cai na Visão geral em vez de derrubar o app. */
export function routeById(page: string): RouteDef {
  return (ROUTE_BY_ID as Record<string, RouteDef | undefined>)[page] ?? ROUTE_BY_ID.dashboard;
}
