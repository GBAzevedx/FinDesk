import { useEffect, useRef } from "react";
import { call, useEngineStore } from "@/services/engine/client";
import { useUi } from "@/stores/ui";

const TICK_MS = 30_000;

interface TickResult {
  ran: { flow_id: number; status: string; error?: string | null }[];
}

/**
 * Gatilhos de agenda e de pasta: enquanto o app está aberto, pede ao motor que verifique os
 * fluxos a cada 30 s. Com o app fechado nada roda (nenhuma tarefa é registrada no Windows).
 */
export function useAutomationTicker() {
  const status = useEngineStore((s) => s.status);
  const workspace = useUi((s) => s.workspace);
  const busy = useRef(false);
  useEffect(() => {
    if (status !== "ready") return;
    const tick = async () => {
      if (busy.current) return;
      busy.current = true;
      try {
        const r = await call<TickResult>("automations.tick", {}, { track: false, timeoutMs: 30 * 60_000 });
        const done = r.ran.filter((x) => x.status === "completed").length;
        const failed = r.ran.filter((x) => x.status === "failed").length;
        if (done || failed) {
          useUi.getState().bumpData();
          useUi.getState().toast(
            failed
              ? { tone: "error", title: "Automação com falha", description: `${failed} fluxo(s) falharam. Veja Automações › Execuções.` }
              : { tone: "success", title: "Automação concluída", description: `${done} fluxo(s) executados.` },
          );
        }
      } catch {
        // Silencioso: o próximo ciclo tenta de novo; falhas de fluxo ficam no histórico.
      } finally {
        busy.current = false;
      }
    };
    const first = setTimeout(() => void tick(), 5_000);
    const t = setInterval(() => void tick(), TICK_MS);
    return () => {
      clearTimeout(first);
      clearInterval(t);
    };
  }, [status, workspace]);
}
