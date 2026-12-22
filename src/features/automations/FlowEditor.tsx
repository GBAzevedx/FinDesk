import { FolderInput, FolderOutput, Info } from "lucide-react";
import { useState } from "react";
import { useEngineQuery } from "@/hooks/useEngineQuery";
import { Button } from "@/components/ui/Button";
import { Dialog } from "@/components/ui/Dialog";
import { Field, Input, Select, Textarea } from "@/components/ui/Field";
import { call, EngineError, getTransport } from "@/services/engine/client";
import type { PickedDir } from "@/services/engine/transport";
import type { Run } from "@/services/engine/types";
import { useUi } from "@/stores/ui";
import type { Flow, FlowStep, FlowTrigger, TriggerKind } from "./api";
import { TRIGGER_LABEL } from "./api";

const EXTENSIONS = [".csv", ".tsv", ".xlsx", ".pdf", ".png", ".jpg", ".jpeg"];

export interface EditorSeed {
  flow?: Flow;
  templateId?: string | null;
  name: string;
  description: string;
  trigger: FlowTrigger;
  steps: FlowStep[];
  needsFolder: boolean;
  needsOutDir: boolean;
}

/**
 * Editor de fluxo: nome, gatilho e pastas. Os passos vêm do modelo escolhido e não aceitam
 * caminhos digitados: pastas são escolhidas no diálogo do Windows e guardadas pelo motor.
 */
export function FlowEditor({
  seed,
  flows,
  onClose,
  onSaved,
}: {
  seed: EditorSeed;
  flows: Flow[];
  onClose: () => void;
  onSaved: (f: Flow) => void;
}) {
  const toast = useUi((s) => s.toast);
  const t = getTransport();
  const [name, setName] = useState(seed.name);
  const [description, setDescription] = useState(seed.description);
  const [trigger, setTrigger] = useState<FlowTrigger>(seed.trigger);
  const [folder, setFolder] = useState<PickedDir | null>(null);
  const [outDir, setOutDir] = useState<PickedDir | null>(null);
  const [includeExisting, setIncludeExisting] = useState(false);
  // Passo "Conciliar de novo": a conciliação de referência e o lado que recebe a planilha nova.
  const rerun = seed.steps.find((s) => s.method === "recon.rerun");
  const [baseRun, setBaseRun] = useState<number | null>(
    typeof rerun?.params.run_id === "number" ? rerun.params.run_id : null,
  );
  const [side, setSide] = useState<"left" | "right">(
    rerun?.params.side === "left" ? "left" : "right",
  );
  const runs = useEngineQuery<Run[]>("recon.list", rerun ? {} : null);
  const completed = (runs.data ?? []).filter((r) => r.status === "completed");
  const chosen = completed.find((r) => r.id === baseRun);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const editing = seed.flow;
  const folderLabel = folder?.name ?? editing?.folder ?? null;
  const outLabel = outDir?.name ?? editing?.out_dir ?? null;
  const scheduleMode = trigger.daily_at !== undefined ? "daily" : "every";

  const setKind = (kind: TriggerKind) => {
    if (kind === "schedule") setTrigger({ kind, every_minutes: 60 });
    else if (kind === "folder")
      setTrigger({
        kind,
        extensions: seed.trigger.extensions ?? [".csv", ".xlsx"],
        stable_seconds: 10,
        recursive: false,
      });
    else if (kind === "after")
      setTrigger({
        kind,
        after_flow_id: flows.find((f) => f.id !== editing?.id)?.id ?? null,
      });
    else setTrigger({ kind });
  };

  const pick = async (kind: "folder" | "output") => {
    try {
      const d = await t.pickDirectory(kind);
      if (d) (kind === "folder" ? setFolder : setOutDir)(d);
    } catch (e) {
      toast({
        tone: "error",
        title: "Não foi possível escolher a pasta",
        description: (e as Error).message,
      });
    }
  };

  const save = async () => {
    setSaving(true);
    setError(null);
    try {
      const params: Record<string, unknown> = {
        flow_id: editing?.id ?? null,
        name,
        description,
        template_id: seed.templateId ?? editing?.template_id ?? null,
        trigger,
        steps: seed.steps.map((s) =>
          s.method === "recon.rerun"
            ? { ...s, params: { ...s.params, run_id: baseRun, side } }
            : s,
        ),
        enabled: editing?.enabled ?? true,
        include_existing: includeExisting,
      };
      if (folder) params.folder = folder.token;
      if (outDir) params.out_dir = outDir.token;
      const f = await call<Flow>("automations.save", params);
      toast({
        tone: "success",
        title: editing ? "Fluxo atualizado" : "Fluxo criado",
        description: f.name,
      });
      onSaved(f);
    } catch (e) {
      setError((e as EngineError).message);
    } finally {
      setSaving(false);
    }
  };

  return (
    <Dialog
      open
      onOpenChange={(o) => !o && onClose()}
      size="lg"
      title={editing ? "Editar fluxo" : "Novo fluxo"}
      description="O fluxo roda somente com o FinDesk aberto. Nada é agendado no Windows."
      dismissible={!saving}
      footer={
        <>
          <Button variant="ghost" onClick={onClose} disabled={saving}>
            Cancelar
          </Button>
          <Button
            variant="primary"
            loading={saving}
            disabled={!name.trim()}
            onClick={() => void save()}
          >
            Salvar fluxo
          </Button>
        </>
      }
    >
      <div className="grid gap-4">
        <Field label="Nome">
          {(id) => (
            <Input
              id={id}
              value={name}
              maxLength={120}
              onChange={(e) => setName(e.target.value)}
            />
          )}
        </Field>
        <Field label="Descrição (opcional)">
          {(id) => (
            <Textarea
              id={id}
              rows={2}
              maxLength={500}
              value={description}
              onChange={(e) => setDescription(e.target.value)}
            />
          )}
        </Field>

        <div className="grid gap-4 sm:grid-cols-2">
          <Field label="Quando executar">
            {(id) => (
              <Select
                id={id}
                value={trigger.kind}
                onChange={(e) => setKind(e.target.value as TriggerKind)}
              >
                {(Object.keys(TRIGGER_LABEL) as TriggerKind[]).map((k) => (
                  <option
                    key={k}
                    value={k}
                    disabled={
                      k === "after" && flows.every((f) => f.id === editing?.id)
                    }
                  >
                    {TRIGGER_LABEL[k]}
                  </option>
                ))}
              </Select>
            )}
          </Field>
          {trigger.kind === "schedule" && (
            <div className="grid grid-cols-2 gap-2">
              <Field label="Frequência">
                {(id) => (
                  <Select
                    id={id}
                    value={scheduleMode}
                    onChange={(e) =>
                      setTrigger(
                        e.target.value === "daily"
                          ? { kind: "schedule", daily_at: "18:00" }
                          : { kind: "schedule", every_minutes: 60 },
                      )
                    }
                  >
                    <option value="every">A cada</option>
                    <option value="daily">Todo dia às</option>
                  </Select>
                )}
              </Field>
              {scheduleMode === "daily" ? (
                <Field label="Horário">
                  {(id) => (
                    <Input
                      id={id}
                      type="time"
                      value={trigger.daily_at}
                      onChange={(e) =>
                        setTrigger({
                          kind: "schedule",
                          daily_at: e.target.value,
                        })
                      }
                    />
                  )}
                </Field>
              ) : (
                <Field label="Intervalo">
                  {(id) => (
                    <Select
                      id={id}
                      value={trigger.every_minutes}
                      onChange={(e) =>
                        setTrigger({
                          kind: "schedule",
                          every_minutes: Number(e.target.value),
                        })
                      }
                    >
                      {[15, 30, 60, 120, 240, 720, 1440, 10080].map((m) => (
                        <option key={m} value={m}>
                          {m < 60
                            ? `${m} min`
                            : m < 1440
                              ? `${m / 60} h`
                              : m === 1440
                                ? "1 dia"
                                : "7 dias"}
                        </option>
                      ))}
                    </Select>
                  )}
                </Field>
              )}
            </div>
          )}
          {trigger.kind === "after" && (
            <Field label="Depois de">
              {(id) => (
                <Select
                  id={id}
                  value={trigger.after_flow_id ?? ""}
                  onChange={(e) =>
                    setTrigger({
                      kind: "after",
                      after_flow_id: Number(e.target.value),
                    })
                  }
                >
                  {flows
                    .filter((f) => f.id !== editing?.id)
                    .map((f) => (
                      <option key={f.id} value={f.id}>
                        {f.name}
                      </option>
                    ))}
                </Select>
              )}
            </Field>
          )}
        </div>

        {trigger.kind === "folder" && (
          <fieldset className="grid gap-2 rounded-lg border border-border p-3">
            <legend className="px-1 text-sm font-medium">
              Tipos de arquivo
            </legend>
            <div className="flex flex-wrap gap-3">
              {EXTENSIONS.map((ext) => (
                <label key={ext} className="flex items-center gap-1.5 text-sm">
                  <input
                    type="checkbox"
                    className="accent-[var(--color-primary)]"
                    checked={trigger.extensions?.includes(ext) ?? false}
                    onChange={(e) =>
                      setTrigger({
                        ...trigger,
                        extensions: e.target.checked
                          ? [...(trigger.extensions ?? []), ext]
                          : (trigger.extensions ?? []).filter((x) => x !== ext),
                      })
                    }
                  />
                  {ext}
                </label>
              ))}
            </div>
            <label className="flex items-center gap-1.5 text-sm">
              <input
                type="checkbox"
                className="accent-[var(--color-primary)]"
                checked={trigger.recursive ?? false}
                onChange={(e) =>
                  setTrigger({ ...trigger, recursive: e.target.checked })
                }
              />
              Incluir subpastas (até 3 níveis)
            </label>
            {!editing && (
              <label className="flex items-center gap-1.5 text-sm">
                <input
                  type="checkbox"
                  className="accent-[var(--color-primary)]"
                  checked={includeExisting}
                  onChange={(e) => setIncludeExisting(e.target.checked)}
                />
                Processar também os arquivos que já estão na pasta
              </label>
            )}
            <p className="text-xs text-muted">
              Um arquivo só é processado depois de parar de mudar por{" "}
              {trigger.stable_seconds ?? 10} s (cópias e downloads incompletos
              são ignorados). Cada arquivo é processado uma única vez.
            </p>
          </fieldset>
        )}

        <div className="grid gap-3 sm:grid-cols-2">
          {(seed.needsFolder || trigger.kind === "folder") && (
            <div className="rounded-lg border border-border p-3">
              <div className="flex items-center gap-2 text-sm font-medium">
                <FolderInput className="size-4 text-muted" aria-hidden />
                Pasta de entrada
              </div>
              <div
                className="mt-1 truncate text-sm text-muted"
                title={folderLabel ?? undefined}
              >
                {folderLabel ?? "Nenhuma escolhida"}
              </div>
              {t.supportsFolders ? (
                <Button
                  size="sm"
                  variant="outline"
                  className="mt-2"
                  onClick={() => void pick("folder")}
                >
                  Escolher pasta
                </Button>
              ) : (
                <p className="mt-2 flex gap-1.5 text-xs text-muted">
                  <Info className="mt-0.5 size-3.5 shrink-0" aria-hidden />
                  Pastas de entrada só podem ser escolhidas no aplicativo
                  desktop.
                </p>
              )}
            </div>
          )}
          {seed.needsOutDir && (
            <div className="rounded-lg border border-border p-3">
              <div className="flex items-center gap-2 text-sm font-medium">
                <FolderOutput className="size-4 text-muted" aria-hidden />
                Pasta de saída
              </div>
              <div
                className="mt-1 truncate text-sm text-muted"
                title={outLabel ?? undefined}
              >
                {outLabel ?? "Nenhuma escolhida"}
              </div>
              <Button
                size="sm"
                variant="outline"
                className="mt-2"
                onClick={() => void pick("output")}
              >
                Escolher pasta
              </Button>
              <p className="mt-1 text-xs text-subtle">
                Arquivos novos; nada é sobrescrito. Não pode ficar dentro da
                pasta de entrada.
              </p>
            </div>
          )}
        </div>

        {rerun && (
          <div className="grid gap-3 sm:grid-cols-2">
            <Field
              label="Conciliação de referência"
              hint="A configuração dela é reaproveitada. Ela e as decisões dela não mudam."
            >
              {(id, d) => (
                <Select
                  id={id}
                  aria-describedby={d}
                  value={baseRun ?? ""}
                  onChange={(e) =>
                    setBaseRun(e.target.value ? Number(e.target.value) : null)
                  }
                >
                  <option value="">
                    {runs.loading
                      ? "Carregando…"
                      : completed.length
                        ? "Escolha uma conciliação"
                        : "Nenhuma conciliação concluída"}
                  </option>
                  {completed.map((r) => (
                    <option key={r.id} value={r.id}>
                      #{r.id} · {r.name}
                    </option>
                  ))}
                </Select>
              )}
            </Field>
            <Field
              label="A planilha nova substitui"
              hint="O outro lado continua o mesmo da conciliação de referência."
            >
              {(id, d) => (
                <Select
                  id={id}
                  aria-describedby={d}
                  value={side}
                  onChange={(e) =>
                    setSide(e.target.value === "left" ? "left" : "right")
                  }
                >
                  <option value="left">
                    Fonte de referência
                    {chosen?.left_name ? ` — ${chosen.left_name}` : ""}
                  </option>
                  <option value="right">
                    Fonte de confirmação
                    {chosen?.right_name ? ` — ${chosen.right_name}` : ""}
                  </option>
                </Select>
              )}
            </Field>
          </div>
        )}

        <div>
          <div className="mb-1 text-sm font-medium">Passos</div>
          <ol className="grid gap-1 text-sm">
            {seed.steps.map((s, i) => (
              <li
                key={i}
                className="flex items-center gap-2 rounded-md bg-surface-2/60 px-3 py-1.5"
              >
                <span className="flex size-5 items-center justify-center rounded-full bg-primary/10 text-xs font-medium text-primary tabular-nums">
                  {i + 1}
                </span>
                <span>{s.label ?? s.method}</span>
                {s.for_each_file && (
                  <span className="text-xs text-muted">
                    · para cada arquivo
                  </span>
                )}
              </li>
            ))}
          </ol>
        </div>
        {error && (
          <p
            role="alert"
            className="rounded-md border border-danger/40 bg-danger/5 px-3 py-2 text-sm text-danger"
          >
            {error}
          </p>
        )}
      </div>
    </Dialog>
  );
}
