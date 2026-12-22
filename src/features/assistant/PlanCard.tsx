import { Ban, CheckCircle2, FileDown, GitCompareArrows, Play, ShieldCheck, Workflow } from "lucide-react";
import { useState } from "react";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Dialog } from "@/components/ui/Dialog";
import { exportRun } from "@/features/reconciliation/ExportMenu";
import { call, EngineError } from "@/services/engine/client";
import { useUi } from "@/stores/ui";
import { formatInt } from "@/utils/format";
import type { AIPlan, AIPlanAction } from "./api";

interface ColumnStat {
  name: string;
  kind: string;
  filled: number;
  empty: number;
  sum?: string;
  average?: string;
  key_duplicates?: { values_repeated: number; extra_rows: number; examples: { value: string; times: number }[] };
}

interface ActionResult {
  op: string;
  dataset: { name: string; rows: number; columns: number };
  duplicate_rows: number;
  rows_with_missing_fields?: number;
  columns?: ColumnStat[];
  key_columns?: { name: string; values_repeated: number; extra_rows: number; examples: { value: string; times: number }[] }[];
}

const OP_LABEL: Record<AIPlanAction["op"], string> = {
  dataset_summary: "Resumo estatístico da planilha",
  find_duplicates: "Procurar duplicidades",
  explain_run: "Explicar conciliação",
  new_reconciliation: "Nova conciliação (revisão no assistente)",
  export_run: "Exportar relatório",
};

function ResultView({ r }: { r: ActionResult }) {
  return (
    <div className="mt-2 rounded-lg bg-surface-2 p-3 text-sm">
      <p className="font-medium">
        {r.dataset.name} · {formatInt(r.dataset.rows)} linhas
      </p>
      <p className="text-muted">
        Linhas totalmente duplicadas: {formatInt(r.duplicate_rows)}
        {r.rows_with_missing_fields !== undefined && ` · linhas com campos vazios: ${formatInt(r.rows_with_missing_fields)}`}
      </p>
      {r.key_columns?.map((k) => (
        <p key={k.name} className="text-muted">
          “{k.name}”: {formatInt(k.values_repeated)} identificadores repetidos ({formatInt(k.extra_rows)} linhas extras)
          {k.examples.length > 0 && ` — ex.: ${k.examples.map((e) => `${e.value} ×${e.times}`).join(", ")}`}
        </p>
      ))}
      {r.columns && (
        <div className="mt-2 overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead className="text-muted">
              <tr>
                <th className="py-1 pr-3 font-medium">Coluna</th>
                <th className="py-1 pr-3 font-medium">Tipo</th>
                <th className="py-1 pr-3 font-medium">Vazias</th>
                <th className="py-1 pr-3 font-medium">Soma</th>
                <th className="py-1 font-medium">Média</th>
              </tr>
            </thead>
            <tbody className="tabular-nums">
              {r.columns.map((c) => (
                <tr key={c.name} className="border-t border-border">
                  <td className="py-1 pr-3">{c.name}</td>
                  <td className="py-1 pr-3">{c.kind}</td>
                  <td className="py-1 pr-3">{formatInt(c.empty)}</td>
                  <td className="py-1 pr-3">{c.sum ?? "—"}</td>
                  <td className="py-1">{c.average ?? "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <p className="mt-2 text-xs text-subtle">Calculado pelo motor do FinDesk (não pelo modelo).</p>
    </div>
  );
}

export function PlanCard({ request, plan, onExplainRun }: { request: string; plan: AIPlan; onExplainRun: (runId: number) => void }) {
  const navigate = useUi((s) => s.navigate);
  const toast = useUi((s) => s.toast);
  const [results, setResults] = useState<Record<number, ActionResult>>({});
  const [running, setRunning] = useState<number | null>(null);
  const [confirm, setConfirm] = useState<{ index: number; action: AIPlanAction } | null>(null);

  const execute = async (index: number, a: AIPlanAction) => {
    if (a.op === "dataset_summary" || a.op === "find_duplicates") {
      setRunning(index);
      try {
        const r = await call<ActionResult>("ai.action.run", { op: a.op, dataset_id: a.dataset_id });
        setResults((x) => ({ ...x, [index]: r }));
      } catch (e) {
        toast({ tone: "error", title: "Não foi possível executar", description: (e as EngineError).message });
      } finally {
        setRunning(null);
      }
      return;
    }
    if (a.op === "explain_run" && a.run_id) onExplainRun(a.run_id);
    if (a.op === "new_reconciliation") navigate("reconciliation", { view: "new", left: String(a.dataset_id), right: String(a.other_dataset_id) });
    if (a.op === "export_run" && a.run_id) {
      const runs = await call<{ id: number; name: string }[]>("recon.list");
      const run = runs.find((r) => r.id === a.run_id);
      await exportRun(a.run_id, run?.name ?? `conciliacao_${a.run_id}`, a.format ?? "xlsx");
    }
  };

  return (
    <div className="rounded-xl border border-border bg-surface p-4 shadow-card">
      <div className="mb-1 flex items-center gap-2 text-sm font-semibold">
        <Workflow className="size-4 text-primary" aria-hidden />
        Plano proposto
      </div>
      <p className="mb-3 text-sm text-muted">Pedido: “{request}”. Cada ação foi validada pelo FinDesk; nada foi executado.</p>
      {plan.actions.length === 0 && <p className="text-sm">Nenhuma ação permitida corresponde ao pedido.</p>}
      <ol className="flex flex-col gap-2">
        {plan.actions.map((a, i) => (
          <li key={i} className="rounded-lg border border-border p-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="min-w-0">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="font-medium">
                    {i + 1}. {OP_LABEL[a.op]}
                  </span>
                  {a.writes ? (
                    <Badge tone="warning">Requer confirmação</Badge>
                  ) : (
                    <Badge tone="success" icon={<ShieldCheck className="size-3" aria-hidden />}>
                      Somente leitura
                    </Badge>
                  )}
                </div>
                {a.reason && <p className="mt-0.5 text-sm text-muted">{a.reason}</p>}
              </div>
              <Button
                size="sm"
                variant={a.writes ? "secondary" : "primary"}
                loading={running === i}
                icon={a.op === "export_run" ? <FileDown className="size-4" /> : a.op === "new_reconciliation" ? <GitCompareArrows className="size-4" /> : <Play className="size-4" />}
                onClick={() => (a.writes ? setConfirm({ index: i, action: a }) : void execute(i, a))}
              >
                {a.writes ? "Revisar e executar" : "Executar"}
              </Button>
            </div>
            {results[i] && <ResultView r={results[i]} />}
          </li>
        ))}
      </ol>
      {plan.rejected.length > 0 && (
        <div className="mt-3 rounded-lg bg-surface-2 p-3 text-sm">
          <p className="flex items-center gap-1.5 font-medium">
            <Ban className="size-4 text-muted" aria-hidden /> Recusado pela validação do FinDesk
          </p>
          <ul className="mt-1 list-disc pl-5 text-muted">
            {plan.rejected.map((r, i) => (
              <li key={i}>
                {r.op ?? "ação desconhecida"}: {r.why}
              </li>
            ))}
          </ul>
        </div>
      )}
      {plan.unsupported && <p className="mt-3 text-sm text-muted">Não suportado: {plan.unsupported}</p>}
      <Dialog
        open={confirm !== null}
        onOpenChange={(o) => !o && setConfirm(null)}
        size="sm"
        title="Confirmar ação"
        description={confirm ? OP_LABEL[confirm.action.op] : undefined}
        footer={
          <>
            <Button variant="ghost" onClick={() => setConfirm(null)}>
              Cancelar
            </Button>
            <Button
              variant="primary"
              icon={<CheckCircle2 className="size-4" />}
              onClick={() => {
                const c = confirm;
                setConfirm(null);
                if (c) void execute(c.index, c.action);
              }}
            >
              Continuar
            </Button>
          </>
        }
      >
        <p className="text-base text-muted">
          {confirm?.action.op === "export_run"
            ? "Você escolherá onde salvar. Um arquivo novo será criado; nenhum arquivo existente é alterado."
            : "O assistente de nova conciliação será aberto com as planilhas pré-selecionadas. Revise o mapeamento antes de executar."}
        </p>
      </Dialog>
    </div>
  );
}
