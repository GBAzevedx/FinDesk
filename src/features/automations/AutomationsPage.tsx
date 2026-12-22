import { CheckCircle2, Clock, FolderOpen, Pause, Pencil, Play, Plus, Trash2, Workflow, XCircle } from "lucide-react";
import { useState } from "react";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Card, CardHeader, PageHeader } from "@/components/ui/Card";
import { Dialog } from "@/components/ui/Dialog";
import { EmptyState, ErrorState, Skeleton } from "@/components/ui/States";
import { Tooltip } from "@/components/ui/Tooltip";
import { useEngineQuery } from "@/hooks/useEngineQuery";
import { call, EngineError } from "@/services/engine/client";
import { useUi } from "@/stores/ui";
import { formatDateTime, formatRelative } from "@/utils/format";
import { type Catalog, describeTrigger, type Flow, type FlowRun, type FlowTemplate, RUN_LABEL } from "./api";
import { type EditorSeed, FlowEditor } from "./FlowEditor";

function seedFromTemplate(t: FlowTemplate): EditorSeed {
  return {
    templateId: t.id,
    name: t.name,
    description: t.description,
    trigger: t.trigger,
    steps: t.steps,
    needsFolder: t.needs.includes("folder"),
    needsOutDir: t.needs.includes("out_dir"),
  };
}

function seedFromFlow(f: Flow, templates: FlowTemplate[]): EditorSeed {
  const t = templates.find((x) => x.id === f.template_id);
  const usesFiles = JSON.stringify(f.steps).includes('"$file');
  const usesOut = JSON.stringify(f.steps).includes('"$out_');
  return {
    flow: f,
    templateId: f.template_id,
    name: f.name,
    description: f.description,
    trigger: f.trigger,
    steps: f.steps,
    needsFolder: t ? t.needs.includes("folder") : usesFiles,
    needsOutDir: t ? t.needs.includes("out_dir") : usesOut,
  };
}

function RunHistory({ flowId }: { flowId: number | null }) {
  const runs = useEngineQuery<FlowRun[]>("automations.history", { flow_id: flowId, limit: 30 });
  const [open, setOpen] = useState<number | null>(null);
  if (runs.initialLoading) return <Skeleton className="h-24" />;
  if (!runs.data?.length) return <p className="px-4 py-6 text-center text-sm text-muted">Nenhuma execução ainda.</p>;
  return (
    <ul className="divide-y divide-border">
      {runs.data.map((r) => {
        const meta = RUN_LABEL[r.status];
        const secs = r.finished_at ? (new Date(r.finished_at).getTime() - new Date(r.started_at).getTime()) / 1000 : null;
        return (
          <li key={r.id} className="px-4 py-2.5">
            <button type="button" className="flex w-full flex-wrap items-center gap-x-3 gap-y-1 text-left" aria-expanded={open === r.id} onClick={() => setOpen(open === r.id ? null : r.id)}>
              <Badge tone={meta.tone}>{meta.label}</Badge>
              <span className="min-w-0 flex-1 truncate text-sm font-medium" title={r.flow_name}>
                {r.flow_name}
              </span>
              <span className="text-xs whitespace-nowrap text-muted tabular-nums">
                {formatDateTime(r.started_at)}
                {secs != null && ` · ${secs.toLocaleString("pt-BR", { maximumFractionDigits: 1 })} s`}
                {r.files_count > 0 && ` · ${r.files_count} arquivo${r.files_count > 1 ? "s" : ""}`}
              </span>
            </button>
            {r.error && <p className="mt-1 text-sm text-danger">{r.error}</p>}
            {open === r.id && (
              <ol className="mt-2 grid gap-1 text-xs text-muted">
                {(r.detail.steps ?? []).map((s) => (
                  <li key={s.step} className="flex flex-wrap gap-x-2">
                    <CheckCircle2 className="size-3.5 text-success" aria-hidden />
                    <span className="text-text">
                      {s.step}. {s.label}
                    </span>
                    <span className="tabular-nums">{s.seconds.toLocaleString("pt-BR")} s</span>
                    <span className="truncate">
                      {Object.entries(s.result)
                        .slice(0, 4)
                        .map(([k, v]) => `${k}: ${String(v)}`)
                        .join(" · ")}
                    </span>
                  </li>
                ))}
                {r.steps_done < r.steps_total && r.status !== "completed" && (
                  <li className="flex gap-2">
                    <XCircle className="size-3.5 text-danger" aria-hidden />
                    Passo {r.steps_done + 1} não concluído
                  </li>
                )}
              </ol>
            )}
          </li>
        );
      })}
    </ul>
  );
}

export default function AutomationsPage() {
  const toast = useUi((s) => s.toast);
  const bumpData = useUi((s) => s.bumpData);
  const flows = useEngineQuery<Flow[]>("automations.list", {});
  const catalog = useEngineQuery<Catalog>("automations.catalog", {});
  const [editor, setEditor] = useState<EditorSeed | null>(null);
  const [gallery, setGallery] = useState(false);
  const [confirmDelete, setConfirmDelete] = useState<Flow | null>(null);
  const [running, setRunning] = useState<number | null>(null);
  const [selected, setSelected] = useState<number | null>(null);
  const templates = catalog.data?.templates ?? [];
  const list = flows.data ?? [];

  const run = async (f: Flow) => {
    setRunning(f.id);
    try {
      const r = await call<{ status: string; error: string | null }>("automations.run", { flow_id: f.id }, { label: `Automação: ${f.name}` });
      toast(r.status === "completed" ? { tone: "success", title: "Fluxo concluído", description: f.name } : { tone: "error", title: "O fluxo falhou", description: r.error ?? f.name });
      bumpData();
    } catch (e) {
      const err = e as EngineError;
      if (err.code !== "cancelled") toast({ tone: "error", title: "Não foi possível executar", description: err.message });
    } finally {
      setRunning(null);
      flows.reload();
    }
  };

  const toggle = async (f: Flow) => {
    try {
      await call("automations.set_enabled", { flow_id: f.id, enabled: !f.enabled });
      flows.reload();
    } catch (e) {
      toast({ tone: "error", title: "Não foi possível alterar", description: (e as EngineError).message });
    }
  };

  const remove = async (f: Flow) => {
    try {
      await call("automations.delete", { flow_id: f.id });
      toast({ tone: "success", title: "Fluxo excluído", description: "O histórico dele também foi removido. Arquivos já gerados continuam onde estão." });
      setConfirmDelete(null);
      if (selected === f.id) setSelected(null);
      flows.reload();
    } catch (e) {
      toast({ tone: "error", title: "Não foi possível excluir", description: (e as EngineError).message });
    }
  };

  return (
    <div className="grid gap-6">
      <PageHeader
        title="Automações"
        description="Fluxos que repetem tarefas sem programação. Rodam só com o FinDesk aberto e nunca alteram os arquivos originais."
        actions={
          <Button variant="primary" icon={<Plus className="size-4" />} onClick={() => setGallery(true)}>
            Novo fluxo
          </Button>
        }
      />

      {flows.error ? (
        <ErrorState error={flows.error} onRetry={flows.reload} />
      ) : flows.initialLoading ? (
        <Skeleton className="h-40" />
      ) : list.length === 0 ? (
        <Card>
          <EmptyState
            icon={<Workflow />}
            title="Nenhum fluxo ainda"
            description="Comece por um modelo pronto, como importar automaticamente as planilhas que chegarem numa pasta."
            actions={
              <Button variant="primary" onClick={() => setGallery(true)}>
                Ver modelos
              </Button>
            }
          />
        </Card>
      ) : (
        <div className="grid gap-6 2xl:grid-cols-[minmax(0,1fr)_28rem]">
          <Card>
            <CardHeader title="Fluxos" description={`${list.length} fluxo${list.length > 1 ? "s" : ""} neste ambiente`} />
            <ul className="divide-y divide-border">
              {list.map((f) => {
                const problem = (f.folder && !f.folder_available) || (f.out_dir && !f.out_dir_available);
                return (
                  <li key={f.id} className={`flex flex-wrap items-center gap-3 px-4 py-3 ${selected === f.id ? "bg-surface-hover/60" : ""}`}>
                    <button type="button" className="min-w-0 flex-1 text-left" onClick={() => setSelected(selected === f.id ? null : f.id)} aria-pressed={selected === f.id}>
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="truncate font-medium" title={f.name}>
                          {f.name}
                        </span>
                        {!f.enabled && <Badge tone="neutral">Pausado</Badge>}
                        {f.last_status && <Badge tone={RUN_LABEL[f.last_status].tone}>{RUN_LABEL[f.last_status].label}</Badge>}
                        {problem && <Badge tone="warning">Pasta indisponível</Badge>}
                      </div>
                      <div className="mt-0.5 flex flex-wrap items-center gap-x-3 text-xs text-muted">
                        <span className="flex items-center gap-1">
                          <Clock className="size-3.5" aria-hidden />
                          {describeTrigger(f.trigger, list)}
                        </span>
                        {f.folder && (
                          <span className="flex items-center gap-1 truncate" title={f.folder}>
                            <FolderOpen className="size-3.5" aria-hidden />
                            {f.folder}
                          </span>
                        )}
                        <span>{f.last_run_at ? `Última: ${formatRelative(f.last_run_at)}` : "Nunca executado"}</span>
                      </div>
                    </button>
                    <div className="flex items-center gap-1">
                      <Tooltip content="Executar agora">
                        <Button size="icon-sm" variant="ghost" aria-label={`Executar ${f.name}`} loading={running === f.id} disabled={running !== null} onClick={() => void run(f)}>
                          <Play className="size-4" />
                        </Button>
                      </Tooltip>
                      <Tooltip content={f.enabled ? "Pausar gatilho" : "Retomar gatilho"}>
                        <Button size="icon-sm" variant="ghost" aria-label={f.enabled ? `Pausar ${f.name}` : `Retomar ${f.name}`} onClick={() => void toggle(f)}>
                          {f.enabled ? <Pause className="size-4" /> : <Play className="size-4 text-success" />}
                        </Button>
                      </Tooltip>
                      <Tooltip content="Editar">
                        <Button size="icon-sm" variant="ghost" aria-label={`Editar ${f.name}`} onClick={() => setEditor(seedFromFlow(f, templates))}>
                          <Pencil className="size-4" />
                        </Button>
                      </Tooltip>
                      <Tooltip content="Excluir">
                        <Button size="icon-sm" variant="ghost" aria-label={`Excluir ${f.name}`} onClick={() => setConfirmDelete(f)}>
                          <Trash2 className="size-4" />
                        </Button>
                      </Tooltip>
                    </div>
                  </li>
                );
              })}
            </ul>
          </Card>
          <Card>
            <CardHeader title="Execuções" description={selected ? list.find((f) => f.id === selected)?.name : "Todos os fluxos"} />
            <RunHistory key={`${selected}-${flows.data?.length}-${running}`} flowId={selected} />
          </Card>
        </div>
      )}

      <Dialog open={gallery} onOpenChange={setGallery} size="lg" title="Escolha um modelo" description="Cada modelo pode ser ajustado antes de salvar.">
        {catalog.initialLoading ? (
          <Skeleton className="h-32" />
        ) : (
          <div className="grid gap-2 sm:grid-cols-2">
            {templates.map((t) => (
              <button
                key={t.id}
                type="button"
                disabled={!t.available}
                onClick={() => {
                  setGallery(false);
                  setEditor(seedFromTemplate(t));
                }}
                className="rounded-lg border border-border p-3 text-left transition-colors hover:bg-surface-hover focus-visible:outline-2 focus-visible:outline-primary disabled:cursor-not-allowed disabled:opacity-60"
              >
                <div className="font-medium">{t.name}</div>
                <div className="mt-0.5 text-xs text-muted">{t.description}</div>
                <div className="mt-1 text-xs text-subtle">
                  {describeTrigger(t.trigger)} · {t.steps.length} passo{t.steps.length > 1 ? "s" : ""}
                  {!t.available && " · indisponível nesta versão"}
                </div>
              </button>
            ))}
          </div>
        )}
      </Dialog>

      {editor && (
        <FlowEditor
          seed={editor}
          flows={list}
          onClose={() => setEditor(null)}
          onSaved={(f) => {
            setEditor(null);
            setSelected(f.id);
            flows.reload();
          }}
        />
      )}

      <Dialog
        open={confirmDelete !== null}
        onOpenChange={(o) => !o && setConfirmDelete(null)}
        size="sm"
        title="Excluir fluxo?"
        description={confirmDelete ? `“${confirmDelete.name}” e o histórico de execuções dele serão removidos. Arquivos já gerados não são apagados.` : undefined}
        footer={
          <>
            <Button variant="ghost" onClick={() => setConfirmDelete(null)}>
              Cancelar
            </Button>
            <Button variant="danger" onClick={() => confirmDelete && void remove(confirmDelete)}>
              Excluir
            </Button>
          </>
        }
      />
    </div>
  );
}
