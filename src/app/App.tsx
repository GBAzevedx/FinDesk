import { FlaskConical } from "lucide-react";
import { Suspense, useEffect } from "react";
import { CommandPalette } from "@/components/layout/CommandPalette";
import { Header } from "@/components/layout/Header";
import { Sidebar } from "@/components/layout/Sidebar";
import { ErrorBoundary } from "@/components/ui/ErrorBoundary";
import { Skeleton } from "@/components/ui/States";
import { Toaster } from "@/components/ui/Toaster";
import { TooltipProvider } from "@/components/ui/Tooltip";
import { useAutomationTicker } from "@/features/automations/useAutomationTicker";
import { ImportDialog } from "@/features/spreadsheets/ImportDialog";
import { call, getTransport, markWorkspaceSwitch, markWorkspaceSynced, useEngineStore } from "@/services/engine/client";
import type { EngineInfo } from "@/services/engine/types";
import { switchWorkspace } from "@/services/workspace";
import { resolvedTheme, useUi } from "@/stores/ui";
import { routeById } from "./routes";

function useThemeClass() {
  const theme = useUi((s) => s.theme);
  useEffect(() => {
    const apply = () => document.documentElement.classList.toggle("dark", resolvedTheme(theme) === "dark");
    apply();
    if (theme !== "system") return;
    const mq = window.matchMedia("(prefers-color-scheme: dark)");
    mq.addEventListener("change", apply);
    return () => mq.removeEventListener("change", apply);
  }, [theme]);
}

function useGlobalShortcuts() {
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const ui = useUi.getState();
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        ui.setPaletteOpen(!ui.paletteOpen);
      } else if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "i") {
        e.preventDefault();
        ui.setImportOpen(true);
      } else if ((e.ctrlKey || e.metaKey) && e.key === "\\") {
        e.preventDefault();
        ui.toggleSidebar();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);
}

function DemoBanner() {
  const workspace = useUi((s) => s.workspace);
  if (workspace !== "demo") return null;
  return (
    <div role="status" className="flex h-8 shrink-0 items-center justify-center gap-2 border-b border-border bg-demo-soft px-4 text-sm font-medium text-demo">
      <FlaskConical className="size-4" aria-hidden />
      <span className="truncate">Ambiente de demonstração — dados fictícios</span>
      <button type="button" onClick={() => void switchWorkspace("personal")} className="ml-2 shrink-0 underline underline-offset-2 hover:no-underline">
        Voltar ao ambiente pessoal
      </button>
    </div>
  );
}

function PageFallback() {
  return (
    <div className="flex flex-col gap-4" aria-busy="true" aria-label="Carregando">
      <Skeleton className="h-8 w-64" />
      <Skeleton className="h-4 w-96" />
      <div className="grid grid-cols-2 gap-4 lg:grid-cols-4">
        {[0, 1, 2, 3].map((i) => (
          <Skeleton key={i} className="h-24" />
        ))}
      </div>
      <Skeleton className="h-72" />
    </div>
  );
}

export function App() {
  useThemeClass();
  useGlobalShortcuts();
  useAutomationTicker();
  const page = useUi((s) => s.route.page);
  const Page = routeById(page).component;

  useEffect(() => {
    getTransport();
  }, []);

  // Ao (re)iniciar, o motor abre no ambiente pessoal. Reaplica o ambiente
  // escolhido na interface para que tela e banco ativo nunca divirjam.
  const engineStatus = useEngineStore((s) => s.status);
  useEffect(() => {
    if (engineStatus !== "ready") return;
    void call<EngineInfo>("engine.info").then(
      (info) => {
        const wanted = useUi.getState().workspace;
        if (info.workspace === wanted) {
          markWorkspaceSynced();
          return;
        }
        markWorkspaceSwitch(true);
        void call("workspace.set", { workspace: wanted })
          .then(
            () => useUi.getState().bumpData(),
            () => useUi.getState().setWorkspace(info.workspace),
          )
          .finally(() =>
            setTimeout(() => {
              markWorkspaceSwitch(false);
              markWorkspaceSynced();
            }, 500),
          );
      },
      // Sem informação do motor: libera a ressincronização normal (o motor continua sendo a fonte da verdade).
      () => markWorkspaceSynced(),
    );
  }, [engineStatus]);

  return (
    <TooltipProvider>
      <div className="flex h-full w-full overflow-hidden">
        <a href="#main" className="sr-only focus:not-sr-only focus:absolute focus:top-2 focus:left-2 focus:z-[80] focus:rounded-md focus:bg-surface focus:px-3 focus:py-2">
          Pular para o conteúdo
        </a>
        <Sidebar />
        <div className="flex min-w-0 flex-1 flex-col">
          <DemoBanner />
          <Header />
          <main id="main" className="min-h-0 flex-1 overflow-auto" tabIndex={-1}>
            {/* O assistente ocupa a área inteira e controla a própria rolagem. */}
            <div className={page === "assistant" ? "h-full" : "mx-auto w-full max-w-[1600px] px-6 py-6 xl:px-8"}>
              <ErrorBoundary resetKey={page}>
                <Suspense fallback={<PageFallback />}>
                  <Page />
                </Suspense>
              </ErrorBoundary>
            </div>
          </main>
        </div>
      </div>
      <CommandPalette />
      <ImportDialog />
      <Toaster />
    </TooltipProvider>
  );
}
