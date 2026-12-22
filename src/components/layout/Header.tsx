import * as Popover from "@radix-ui/react-popover";
import { Bell, ChevronRight, Cpu, Loader2, Moon, Search, Sun, X } from "lucide-react";
import { useMemo } from "react";
import { ROUTE_BY_ID } from "@/app/routes";
import { Kbd, ProgressBar } from "@/components/ui/States";
import { Tooltip } from "@/components/ui/Tooltip";
import { useEngineQuery } from "@/hooks/useEngineQuery";
import { cancel, useEngineStore } from "@/services/engine/client";
import type { Operation } from "@/services/engine/types";
import { resolvedTheme, useUi } from "@/stores/ui";
import { cx } from "@/utils/cx";
import { formatRelative } from "@/utils/format";

function Breadcrumb() {
  const route = useUi((s) => s.route);
  const navigate = useUi((s) => s.navigate);
  const def = ROUTE_BY_ID[route.page];
  const sub = route.params.run ? `Execução nº ${route.params.run}` : route.params.dataset ? `Conjunto nº ${route.params.dataset}` : route.params.view === "new" ? "Nova conciliação" : null;
  return (
    <nav aria-label="Trilha de navegação" className="flex min-w-0 items-center gap-1.5 text-base">
      <span className="text-subtle">FinDesk</span>
      <ChevronRight className="size-3.5 shrink-0 text-subtle" aria-hidden />
      {sub ? (
        <>
          <button type="button" className="truncate text-muted hover:text-text" onClick={() => navigate(route.page)}>
            {def.label}
          </button>
          <ChevronRight className="size-3.5 shrink-0 text-subtle" aria-hidden />
          <span className="truncate font-medium" aria-current="page">
            {sub}
          </span>
        </>
      ) : (
        <span className="truncate font-medium" aria-current="page">
          {def.label}
        </span>
      )}
    </nav>
  );
}

function EngineIndicator() {
  const status = useEngineStore((s) => s.status);
  const version = useEngineStore((s) => s.version);
  const map = {
    ready: { label: "Processamento local ativo", dot: "bg-success" },
    connecting: { label: "Iniciando motor local…", dot: "bg-warning" },
    crashed: { label: "Motor local parou — reinicie em Configurações", dot: "bg-danger" },
    unavailable: { label: "Motor local indisponível", dot: "bg-danger" },
  } as const;
  const m = map[status];
  return (
    <Tooltip content={`${m.label}${version ? ` · v${version}` : ""} · sem conexão com a internet`}>
      <div className="flex h-8 items-center gap-2 rounded-md px-2 text-sm text-muted" role="status" aria-label={m.label}>
        <Cpu className="size-4" aria-hidden />
        <span className={cx("size-2 rounded-full", m.dot)} aria-hidden />
        <span className="hidden xl:inline">Local</span>
      </div>
    </Tooltip>
  );
}

function TasksIndicator() {
  const taskMap = useEngineStore((s) => s.tasks);
  const tasks = useMemo(() => Object.values(taskMap), [taskMap]);
  if (tasks.length === 0) return null;
  return (
    <Popover.Root>
      <Popover.Trigger asChild>
        <button type="button" className="flex h-8 items-center gap-2 rounded-md bg-primary-soft px-2.5 text-sm font-medium text-primary" aria-label={`${tasks.length} tarefa(s) em execução`}>
          <Loader2 className="size-4 animate-spin" aria-hidden />
          {tasks.length} em execução
        </button>
      </Popover.Trigger>
      <Popover.Portal>
        <Popover.Content align="end" sideOffset={6} collisionPadding={8} className="z-50 w-80 rounded-lg border border-border bg-surface p-3 shadow-pop">
          <p className="mb-2 text-sm font-semibold">Tarefas em execução</p>
          <ul className="flex flex-col gap-3">
            {tasks.map((t) => (
              <li key={t.id} className="flex flex-col gap-1.5">
                <div className="flex items-center justify-between gap-2">
                  <span className="truncate text-sm font-medium">{t.label}</span>
                  {t.cancellable && (
                    <button type="button" onClick={() => cancel(t.id)} className="inline-flex items-center gap-1 text-xs text-muted hover:text-danger">
                      <X className="size-3.5" aria-hidden /> Cancelar
                    </button>
                  )}
                </div>
                <ProgressBar done={t.done} total={t.total} label={t.label} />
                <span className="text-xs text-muted">
                  {t.stage}
                  {t.total > 0 ? ` · ${Math.round((t.done / t.total) * 100)}%` : ""}
                </span>
              </li>
            ))}
          </ul>
        </Popover.Content>
      </Popover.Portal>
    </Popover.Root>
  );
}

const OP_TONE: Record<Operation["status"], string> = {
  completed: "bg-success",
  failed: "bg-danger",
  cancelled: "bg-subtle",
  interrupted: "bg-warning",
  running: "bg-info",
};

function Notifications() {
  const { data } = useEngineQuery<{ items: Operation[] }>("history.list", { limit: 8 });
  const navigate = useUi((s) => s.navigate);
  const items = data?.items ?? [];
  const problems = items.filter((i) => i.status === "failed" || i.status === "interrupted").length;
  return (
    <Popover.Root>
      <Tooltip content="Notificações">
        <Popover.Trigger asChild>
          <button type="button" aria-label={`Notificações${problems ? ` (${problems} com problema)` : ""}`} className="relative inline-flex size-8 items-center justify-center rounded-md text-muted hover:bg-surface-hover hover:text-text">
            <Bell className="size-[18px]" aria-hidden />
            {problems > 0 && <span className="absolute top-1.5 right-1.5 size-2 rounded-full bg-danger ring-2 ring-surface" aria-hidden />}
          </button>
        </Popover.Trigger>
      </Tooltip>
      <Popover.Portal>
        <Popover.Content align="end" sideOffset={6} collisionPadding={8} className="z-50 w-[340px] rounded-lg border border-border bg-surface shadow-pop">
          <div className="border-b border-border px-3 py-2.5 text-sm font-semibold">Atividade recente</div>
          {items.length === 0 ? (
            <p className="px-3 py-6 text-center text-sm text-muted">Nenhuma atividade registrada neste ambiente.</p>
          ) : (
            <ul className="max-h-80 overflow-auto py-1">
              {items.map((op) => (
                <li key={op.id} className="flex items-start gap-2.5 px-3 py-2">
                  <span className={cx("mt-1.5 size-2 shrink-0 rounded-full", OP_TONE[op.status])} aria-hidden />
                  <div className="min-w-0">
                    <p className="truncate text-sm">{op.title}</p>
                    <p className="text-xs text-muted">
                      {{ completed: "Concluída", failed: "Falhou", cancelled: "Cancelada", interrupted: "Interrompida", running: "Em andamento" }[op.status]} · {formatRelative(op.started_at)}
                    </p>
                  </div>
                </li>
              ))}
            </ul>
          )}
          <div className="border-t border-border p-1.5">
            <Popover.Close asChild>
              <button type="button" onClick={() => navigate("history")} className="w-full rounded-md px-2 py-1.5 text-left text-sm font-medium text-primary hover:bg-surface-hover">
                Ver histórico completo
              </button>
            </Popover.Close>
          </div>
        </Popover.Content>
      </Popover.Portal>
    </Popover.Root>
  );
}

export function Header() {
  const setPaletteOpen = useUi((s) => s.setPaletteOpen);
  const theme = useUi((s) => s.theme);
  const setTheme = useUi((s) => s.setTheme);
  const dark = resolvedTheme(theme) === "dark";
  return (
    <header className="flex h-14 shrink-0 items-center gap-3 border-b border-border bg-surface px-4">
      <div className="min-w-0 flex-1">
        <Breadcrumb />
      </div>
      <button
        type="button"
        onClick={() => setPaletteOpen(true)}
        className="hidden h-8 w-64 items-center gap-2 rounded-md border border-border bg-bg px-2.5 text-sm text-subtle hover:border-border-strong md:flex lg:w-80"
        aria-label="Pesquisar e executar comandos (Ctrl+K)"
      >
        <Search className="size-4 shrink-0" aria-hidden />
        <span className="flex-1 truncate text-left">Pesquisar ou executar…</span>
        <Kbd>Ctrl</Kbd>
        <Kbd>K</Kbd>
      </button>
      <button type="button" onClick={() => setPaletteOpen(true)} aria-label="Pesquisar (Ctrl+K)" className="inline-flex size-8 items-center justify-center rounded-md text-muted hover:bg-surface-hover md:hidden">
        <Search className="size-[18px]" aria-hidden />
      </button>
      <div className="flex items-center gap-1">
        <TasksIndicator />
        <EngineIndicator />
        <Notifications />
        <Tooltip content={dark ? "Usar tema claro" : "Usar tema escuro"}>
          <button
            type="button"
            onClick={() => setTheme(dark ? "light" : "dark")}
            aria-label={dark ? "Usar tema claro" : "Usar tema escuro"}
            className="inline-flex size-8 items-center justify-center rounded-md text-muted hover:bg-surface-hover hover:text-text"
          >
            {dark ? <Sun className="size-[18px]" aria-hidden /> : <Moon className="size-[18px]" aria-hidden />}
          </button>
        </Tooltip>
      </div>
    </header>
  );
}
