import * as RD from "@radix-ui/react-dialog";
import { Command } from "cmdk";
import { ArrowRightLeft, FileUp, GitCompareArrows, Moon, Search, Sheet, SunMoon } from "lucide-react";
import type { ReactNode } from "react";
import { VISIBLE_ROUTES as ROUTES } from "@/app/routes";
import { useEngineQuery } from "@/hooks/useEngineQuery";
import type { Dataset, Run } from "@/services/engine/types";
import { switchWorkspace } from "@/services/workspace";
import { resolvedTheme, useUi } from "@/stores/ui";
import { formatInt } from "@/utils/format";

function Item({ onSelect, icon, children, hint, value }: { onSelect: () => void; icon: ReactNode; children: ReactNode; hint?: string; value: string }) {
  return (
    <Command.Item
      value={value}
      onSelect={onSelect}
      className="flex h-9 cursor-pointer items-center gap-2.5 rounded-md px-2.5 text-base text-text data-[selected=true]:bg-surface-hover [&_svg]:size-4 [&_svg]:shrink-0 [&_svg]:text-muted"
    >
      {icon}
      <span className="min-w-0 flex-1 truncate">{children}</span>
      {hint && <span className="shrink-0 text-xs text-subtle">{hint}</span>}
    </Command.Item>
  );
}

const groupCls = "px-1 [&_[cmdk-group-heading]]:px-2.5 [&_[cmdk-group-heading]]:pt-2 [&_[cmdk-group-heading]]:pb-1 [&_[cmdk-group-heading]]:text-xs [&_[cmdk-group-heading]]:font-medium [&_[cmdk-group-heading]]:text-subtle";

export function CommandPalette() {
  const open = useUi((s) => s.paletteOpen);
  const setOpen = useUi((s) => s.setPaletteOpen);
  const navigate = useUi((s) => s.navigate);
  const setImportOpen = useUi((s) => s.setImportOpen);
  const theme = useUi((s) => s.theme);
  const setTheme = useUi((s) => s.setTheme);
  const workspace = useUi((s) => s.workspace);
  const datasets = useEngineQuery<Dataset[]>("dataset.list", open ? {} : null);
  const runs = useEngineQuery<Run[]>("recon.list", open ? {} : null);

  const run = (fn: () => void) => () => {
    setOpen(false);
    fn();
  };

  return (
    <RD.Root open={open} onOpenChange={setOpen}>
      <RD.Portal>
        <RD.Overlay className="fixed inset-0 z-40 bg-[rgb(9_12_18/0.4)]" />
        <RD.Content
          aria-label="Paleta de comandos"
          className="fixed top-[12vh] left-1/2 z-50 w-[calc(100vw-32px)] max-w-[600px] -translate-x-1/2 overflow-hidden rounded-xl border border-border bg-surface shadow-pop outline-none [animation:pop-in_120ms_ease-out]"
        >
          <RD.Title className="sr-only">Paleta de comandos</RD.Title>
          <RD.Description className="sr-only">Pesquise módulos, arquivos, conciliações e ações.</RD.Description>
          <Command label="Comandos" loop>
            <div className="flex items-center gap-2 border-b border-border px-3">
              <Search className="size-4 text-muted" aria-hidden />
              <Command.Input autoFocus placeholder="Pesquisar módulos, arquivos, conciliações…" className="h-12 flex-1 bg-transparent text-md outline-none placeholder:text-subtle" />
            </div>
            <Command.List className="max-h-[min(420px,60vh)] overflow-auto py-1.5">
              <Command.Empty className="py-8 text-center text-base text-muted">Nenhum resultado.</Command.Empty>
              <Command.Group heading="Ações" className={groupCls}>
                <Item value="importar planilha arquivo csv xlsx" icon={<FileUp />} onSelect={run(() => setImportOpen(true))}>
                  Importar planilha…
                </Item>
                <Item value="nova conciliacao iniciar" icon={<GitCompareArrows />} onSelect={run(() => navigate("reconciliation", { view: "new" }))}>
                  Iniciar nova conciliação
                </Item>
                <Item value="criar relatorio exportar pdf xlsx" icon={<Sheet />} onSelect={run(() => navigate("reports"))}>
                  Criar relatório
                </Item>
                <Item value="alternar tema claro escuro" icon={resolvedTheme(theme) === "dark" ? <SunMoon /> : <Moon />} onSelect={run(() => setTheme(resolvedTheme(theme) === "dark" ? "light" : "dark"))}>
                  Alternar tema claro/escuro
                </Item>
                <Item value="alternar ambiente demonstracao pessoal" icon={<ArrowRightLeft />} onSelect={run(() => void switchWorkspace(workspace === "demo" ? "personal" : "demo"))}>
                  {workspace === "demo" ? "Voltar ao ambiente pessoal" : "Abrir ambiente de demonstração"}
                </Item>
              </Command.Group>
              <Command.Group heading="Navegar" className={groupCls}>
                {ROUTES.map((r) => (
                  <Item key={r.id} value={`ir ${r.label} ${r.description}`} icon={<r.icon />} hint={r.description} onSelect={run(() => navigate(r.id))}>
                    {r.label}
                  </Item>
                ))}
              </Command.Group>
              {(datasets.data?.length ?? 0) > 0 && (
                <Command.Group heading="Arquivos recentes" className={groupCls}>
                  {datasets.data!.slice(0, 6).map((d) => (
                    <Item key={d.id} value={`arquivo ${d.name} ${d.source_name} ${d.id}`} icon={<Sheet />} hint={`${formatInt(d.row_count)} linhas`} onSelect={run(() => navigate("spreadsheets", { dataset: String(d.id) }))}>
                      {d.name}
                    </Item>
                  ))}
                </Command.Group>
              )}
              {(runs.data?.length ?? 0) > 0 && (
                <Command.Group heading="Conciliações" className={groupCls}>
                  {runs.data!.slice(0, 6).map((r) => (
                    <Item key={r.id} value={`conciliacao ${r.name} ${r.id}`} icon={<GitCompareArrows />} hint={`nº ${r.id}`} onSelect={run(() => navigate("reconciliation", { run: String(r.id) }))}>
                      {r.name}
                    </Item>
                  ))}
                </Command.Group>
              )}
            </Command.List>
          </Command>
        </RD.Content>
      </RD.Portal>
    </RD.Root>
  );
}
