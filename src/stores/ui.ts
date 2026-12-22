import { create } from "zustand";
import type { Workspace } from "@/services/engine/types";

export type PageId =
  | "dashboard"
  | "spreadsheets"
  | "documents"
  | "automations"
  | "reconciliation"
  | "transactions"
  | "expenses"
  | "benefits"
  | "reports"
  | "history"
  | "assistant"
  | "settings";

/** Contexto com que o assistente é aberto a partir de outra tela ("Analisar com IA"). */
export interface AssistantRequest {
  context: { dataset_id?: number; run_id?: number; group_no?: number; document_ids?: number[] };
  label: string;
  prompt?: string;
  nonce: number;
}

export interface Route {
  page: PageId;
  /** Ex.: { run: "12" } na conciliação, { dataset: "3" } em planilhas. */
  params: Record<string, string>;
}

export type Theme = "light" | "dark" | "system";

export interface Toast {
  id: number;
  tone: "success" | "error" | "info" | "warning";
  title: string;
  description?: string;
  action?: { label: string; onClick: () => void };
}

interface UiState {
  route: Route;
  theme: Theme;
  sidebarCollapsed: boolean;
  workspace: Workspace;
  paletteOpen: boolean;
  importOpen: boolean;
  toasts: Toast[];
  /** Incrementado após operações que alteram dados, para recarregar telas. */
  dataVersion: number;
  assistantRequest: AssistantRequest | null;
  openAssistant: (r: Omit<AssistantRequest, "nonce">) => void;
  clearAssistantRequest: () => void;
  navigate: (page: PageId, params?: Record<string, string>) => void;
  setTheme: (t: Theme) => void;
  toggleSidebar: () => void;
  setWorkspace: (w: Workspace) => void;
  setPaletteOpen: (o: boolean) => void;
  setImportOpen: (o: boolean) => void;
  toast: (t: Omit<Toast, "id">) => void;
  dismissToast: (id: number) => void;
  bumpData: () => void;
}

// Preferências não sensíveis (tema, sidebar) ficam no localStorage. Nenhum dado financeiro.
const PREFS_KEY = "findesk.prefs.v1";

interface Prefs {
  theme: Theme;
  sidebarCollapsed: boolean;
}

function loadPrefs(): Prefs {
  try {
    const raw = localStorage.getItem(PREFS_KEY);
    if (raw) {
      const p = JSON.parse(raw) as Partial<Prefs>;
      return {
        theme: p.theme === "light" || p.theme === "dark" || p.theme === "system" ? p.theme : "system",
        sidebarCollapsed: p.sidebarCollapsed === true,
      };
    }
  } catch {
    /* preferências corrompidas: usa padrão */
  }
  return { theme: "system", sidebarCollapsed: false };
}

function savePrefs(p: Prefs): void {
  try {
    localStorage.setItem(PREFS_KEY, JSON.stringify(p));
  } catch {
    /* armazenamento indisponível: ignora */
  }
}

const prefs = loadPrefs();
let toastSeq = 0;

export const useUi = create<UiState>((set, get) => ({
  route: { page: "dashboard", params: {} },
  theme: prefs.theme,
  sidebarCollapsed: prefs.sidebarCollapsed,
  workspace: "personal",
  paletteOpen: false,
  importOpen: false,
  toasts: [],
  dataVersion: 0,
  assistantRequest: null,
  openAssistant: (r) => set((s) => ({ assistantRequest: { ...r, nonce: (s.assistantRequest?.nonce ?? 0) + 1 }, route: { page: "assistant", params: {} } })),
  clearAssistantRequest: () => set({ assistantRequest: null }),
  navigate: (page, params = {}) => set({ route: { page, params } }),
  setTheme: (theme) => {
    set({ theme });
    savePrefs({ theme, sidebarCollapsed: get().sidebarCollapsed });
  },
  toggleSidebar: () => {
    const sidebarCollapsed = !get().sidebarCollapsed;
    set({ sidebarCollapsed });
    savePrefs({ theme: get().theme, sidebarCollapsed });
  },
  setWorkspace: (workspace) => set({ workspace }),
  setPaletteOpen: (paletteOpen) => set({ paletteOpen }),
  setImportOpen: (importOpen) => set({ importOpen }),
  toast: (t) => {
    toastSeq += 1;
    const id = toastSeq;
    set((s) => ({ toasts: [...s.toasts.slice(-3), { ...t, id }] }));
    setTimeout(() => get().dismissToast(id), t.tone === "error" ? 9000 : 5000);
  },
  dismissToast: (id) => set((s) => ({ toasts: s.toasts.filter((x) => x.id !== id) })),
  bumpData: () => set((s) => ({ dataVersion: s.dataVersion + 1 })),
}));

export function resolvedTheme(theme: Theme): "light" | "dark" {
  if (theme !== "system") return theme;
  return typeof window !== "undefined" && window.matchMedia?.("(prefers-color-scheme: dark)").matches ? "dark" : "light";
}
