import { useCallback, useEffect, useRef, useState } from "react";
import { call, EngineError, useEngineStore } from "@/services/engine/client";
import { useUi } from "@/stores/ui";

export interface QueryState<T> {
  data: T | null;
  error: EngineError | null;
  loading: boolean;
  /** true somente no primeiro carregamento (para skeletons sem "pular" conteúdo depois). */
  initialLoading: boolean;
  reload: () => void;
}

/**
 * Consulta ao motor com recarga automática quando dados mudam (dataVersion)
 * ou quando o ambiente ativo muda. Ignora respostas obsoletas.
 */
export function useEngineQuery<T>(method: string, params: Record<string, unknown> | null, deps: unknown[] = []): QueryState<T> {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<EngineError | null>(null);
  const [loading, setLoading] = useState(params !== null);
  const [tick, setTick] = useState(0);
  const dataVersion = useUi((s) => s.dataVersion);
  const workspace = useUi((s) => s.workspace);
  const status = useEngineStore((s) => s.status);
  const seq = useRef(0);
  const key = JSON.stringify(params);

  useEffect(() => {
    if (params === null) return;
    if (status !== "ready") {
      if (status === "unavailable" || status === "crashed") {
        setLoading(false);
        setError(new EngineError("engine_unavailable", "O motor de processamento local não está disponível."));
      }
      return;
    }
    const current = ++seq.current;
    setLoading(true);
    call<T>(method, params).then(
      (r) => {
        if (current !== seq.current) return;
        setData(r);
        setError(null);
        setLoading(false);
      },
      (e: unknown) => {
        if (current !== seq.current) return;
        setError(e instanceof EngineError ? e : new EngineError("internal_error", String(e)));
        setLoading(false);
      },
    );
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [method, key, tick, dataVersion, workspace, status, ...deps]);

  const reload = useCallback(() => setTick((t) => t + 1), []);
  return { data, error, loading, initialLoading: loading && data === null, reload };
}
