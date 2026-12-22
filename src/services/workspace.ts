import { call, markWorkspaceSwitch } from "@/services/engine/client";
import type { Workspace } from "@/services/engine/types";
import { useUi } from "@/stores/ui";

export async function switchWorkspace(workspace: Workspace): Promise<void> {
  const ui = useUi.getState();
  markWorkspaceSwitch(true);
  try {
    await call("workspace.set", { workspace });
    ui.setWorkspace(workspace);
    // Permanece na mesma tela; descarta só parâmetros (ids de execução/planilha) do outro ambiente.
    ui.navigate(ui.route.page);
    ui.bumpData();
    ui.toast({
      tone: "info",
      title: workspace === "demo" ? "Ambiente de demonstração ativo" : "Ambiente pessoal ativo",
      description: workspace === "demo" ? "Somente dados fictícios. Seus dados pessoais permanecem separados." : "Somente os dados que você importou.",
    });
  } catch (e) {
    ui.toast({ tone: "error", title: "Não foi possível trocar de ambiente", description: (e as Error).message });
  } finally {
    // Pequena folga para respostas em trânsito da tela anterior chegarem.
    setTimeout(() => markWorkspaceSwitch(false), 500);
  }
}
