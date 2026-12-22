import { Bot, Cpu, Download, Gauge, HardDrive, MemoryStick, Plug, Power, RefreshCw, RotateCcw, ShieldCheck, Trash2, Upload } from "lucide-react";
import { type ReactNode, useRef, useState } from "react";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Card, CardHeader } from "@/components/ui/Card";
import { Dialog } from "@/components/ui/Dialog";
import { Field, Input, Select } from "@/components/ui/Field";
import { Skeleton } from "@/components/ui/States";
import { AI_PROFILES, type AISettings, type AIStats, type AIStatus, formatSeconds } from "@/features/assistant/api";
import { useEngineQuery } from "@/hooks/useEngineQuery";
import { call, EngineError } from "@/services/engine/client";
import { useUi } from "@/stores/ui";
import { cx } from "@/utils/cx";
import { formatBytes } from "@/utils/format";

/** Versão do driver no formato do fabricante (NVIDIA: 31.0.15.4617 → 546.17). */
function driverLabel(name: string, v: string | null | undefined): string | null {
  if (!v) return null;
  const m = /^\d+\.\d+\.\d*(\d)\.(\d{2})(\d{2})$/.exec(v);
  return /nvidia/i.test(name) && m ? `${m[1]}${m[2]}.${m[3]}` : v;
}

function Row({ icon, label, children }: { icon: ReactNode; label: string; children: ReactNode }) {
  return (
    <div className="flex items-start gap-3 py-2">
      <span className="mt-0.5 shrink-0 text-muted [&_svg]:size-4">{icon}</span>
      <span className="w-32 shrink-0 text-sm text-muted">{label}</span>
      <span className="min-w-0 flex-1 text-sm break-words">{children}</span>
    </div>
  );
}

function Toggle({ checked, onChange, label, description, disabled }: { checked: boolean; onChange: (v: boolean) => void; label: string; description: string; disabled?: boolean }) {
  return (
    <label className={cx("flex items-start justify-between gap-4 py-2", disabled && "opacity-60")}>
      <span className="min-w-0">
        <span className="block text-sm font-medium">{label}</span>
        <span className="block text-sm text-muted">{description}</span>
      </span>
      <button
        type="button"
        role="switch"
        aria-checked={checked}
        aria-label={label}
        disabled={disabled}
        onClick={() => onChange(!checked)}
        className={cx("relative mt-0.5 h-5 w-9 shrink-0 rounded-full transition-colors", checked ? "bg-primary" : "bg-border-strong")}
      >
        <span aria-hidden className={cx("absolute top-0.5 left-0 size-4 rounded-full bg-white shadow transition-transform", checked ? "translate-x-[18px]" : "translate-x-0.5")} />
      </button>
    </label>
  );
}

export function AISection() {
  const toast = useUi((s) => s.toast);
  const status = useEngineQuery<AIStatus>("ai.status", {});
  const [busy, setBusy] = useState<string | null>(null);
  const [bench, setBench] = useState<AIStats | null>(null);
  const [confirmClear, setConfirmClear] = useState(false);
  const [draft, setDraft] = useState<Partial<AISettings>>({});
  const ref = useRef<HTMLDivElement | null>(null);
  const st = status.data;

  const update = async (changes: Partial<AISettings>, ok?: string) => {
    setBusy("settings");
    try {
      await call("ai.settings.update", changes);
      setDraft({});
      status.reload();
      if (ok) toast({ tone: "success", title: ok });
    } catch (e) {
      toast({ tone: "error", title: "Configuração não aplicada", description: (e as EngineError).message });
    } finally {
      setBusy(null);
    }
  };

  const run = async (key: string, fn: () => Promise<void>) => {
    setBusy(key);
    try {
      await fn();
    } catch (e) {
      const err = e as EngineError;
      if (err.code !== "cancelled") toast({ tone: "error", title: "Não foi possível concluir", description: err.message });
    } finally {
      setBusy(null);
      status.reload();
    }
  };

  if (status.initialLoading) return <Skeleton className="h-64" />;
  if (!st) return null;
  const s = { ...st.settings, ...draft };
  const loaded = st.loaded.find((m) => m.name === st.settings.model || m.name === `${st.settings.model}:latest`);
  const gpu = st.hardware.gpus.filter((g) => !/basic|microsoft/i.test(g.name));
  const dirty = Object.keys(draft).length > 0;

  return (
    <div ref={ref} id="ai" className="scroll-mt-6">
      <Card>
        <CardHeader
          title="Inteligência Artificial"
          description="Assistente local com Ollama. Somente 127.0.0.1 — sem internet, sem APIs pagas, sem envio de dados."
          actions={
            <Badge tone={st.enabled ? "success" : "neutral"} icon={<Power className="size-3" aria-hidden />}>
              {st.enabled ? "Ativado" : "Desativado"}
            </Badge>
          }
        />
        <div className="grid gap-x-8 gap-y-0 p-4 xl:grid-cols-2">
          <div className="divide-y divide-border">
            <Row icon={<Plug />} label="Ollama">
              {st.ollama.reachable ? (
                <span>
                  Conectado · versão {st.ollama.version} <span className="text-muted">({st.privacy.endpoint})</span>
                </span>
              ) : (
                <span className="text-danger">{st.ollama.error?.message ?? "Não conectado"}</span>
              )}
            </Row>
            <Row icon={<Bot />} label="Modelo selecionado">
              {st.settings.model}{" "}
              {st.ollama.reachable && !st.selected_installed && <Badge tone="danger">não instalado</Badge>}
            </Row>
            <Row icon={<Gauge />} label="Processamento">
              {loaded ? `${loaded.processor} · ${formatBytes(loaded.size ?? 0)} em memória · contexto ${loaded.context_length ?? "—"}` : "Modelo não carregado (carrega na primeira pergunta)"}
              {st.backend_env && <span className="block text-xs text-muted">Backend de GPU do Ollama: {st.backend_env}</span>}
            </Row>
            <Row icon={<HardDrive />} label="Pasta dos modelos">
              {st.models_dir.display}
              {st.models_dir.available ? (
                st.models_dir.free_bytes != null && <span className="text-muted"> · {formatBytes(st.models_dir.free_bytes)} livres</span>
              ) : (
                <span className="block text-danger">Inacessível — se estiver em um disco externo, conecte-o. Nada será baixado automaticamente.</span>
              )}
            </Row>
            <Row icon={<ShieldCheck />} label="Privacidade">
              Somente local{st.privacy.cloud_disabled ? " · nuvem do Ollama desativada" : st.privacy.cloud_disabled === false ? " · atenção: nuvem do Ollama habilitada" : ""}
              {st.privacy.ollama_host_env && !/^(127\.0\.0\.1|localhost)/.test(st.privacy.ollama_host_env) && (
                <span className="block text-danger">OLLAMA_HOST={st.privacy.ollama_host_env}: o Ollama pode estar exposto na rede.</span>
              )}
            </Row>
          </div>
          <div className="divide-y divide-border">
            <Row icon={<Cpu />} label="Processador">
              {st.hardware.cpu ?? "—"} {st.hardware.logical_cpus && <span className="text-muted">· {st.hardware.logical_cpus} threads</span>}
            </Row>
            <Row icon={<MemoryStick />} label="Memória RAM">
              {st.hardware.ram ? `${formatBytes(st.hardware.ram.total_bytes)} · ${formatBytes(st.hardware.ram.available_bytes)} livres` : "—"}
            </Row>
            <Row icon={<Gauge />} label="Placa de vídeo">
              {gpu.length ? gpu.map((g) => `${g.name}${g.vram_bytes ? ` · ${formatBytes(g.vram_bytes)} VRAM` : ""}${g.driver ? ` · driver ${driverLabel(g.name, g.driver)}` : ""}`).join("; ") : "Nenhuma GPU dedicada detectada"}
            </Row>
            <Row icon={<Bot />} label="Modelos instalados">
              {st.models.length === 0 ? (
                "Nenhum"
              ) : (
                <ul className="flex flex-col gap-0.5">
                  {st.models.map((m) => (
                    <li key={m.name}>
                      {m.name} <span className="text-muted">· {m.size ? formatBytes(m.size) : "—"}{m.parameter_size ? ` · ${m.parameter_size}` : ""}{m.quantization ? ` · ${m.quantization}` : ""}</span>
                      {m.cloud && <Badge tone="warning" className="ml-1">nuvem — não usado</Badge>}
                    </li>
                  ))}
                </ul>
              )}
            </Row>
          </div>
        </div>

        <div className="flex flex-wrap gap-2 border-t border-border px-4 py-3">
          <Button size="sm" icon={<Plug className="size-4" />} loading={busy === "test"} onClick={() => void run("test", async () => { await call("ai.status"); toast({ tone: "success", title: "Status atualizado" }); })}>
            Testar conexão
          </Button>
          <Button size="sm" icon={<RefreshCw className="size-4" />} onClick={status.reload}>
            Atualizar modelos
          </Button>
          <Button
            size="sm"
            icon={<Upload className="size-4" />}
            disabled={!st.enabled || !st.selected_installed}
            loading={busy === "load"}
            onClick={() =>
              void run("load", async () => {
                const r = await call<{ seconds: number; processor: string }>("ai.model.load", {}, { label: "Carregando modelo de IA" });
                toast({ tone: "success", title: "Modelo carregado", description: `${formatSeconds(r.seconds)} · ${r.processor}` });
              })
            }
          >
            Carregar modelo
          </Button>
          <Button
            size="sm"
            icon={<Download className="size-4" />}
            disabled={!st.ollama.reachable || st.loaded.length === 0}
            loading={busy === "unload"}
            onClick={() => void run("unload", async () => { await call("ai.model.unload"); toast({ tone: "success", title: "Memória liberada" }); })}
          >
            Descarregar
          </Button>
          <Button
            size="sm"
            icon={<Gauge className="size-4" />}
            disabled={!st.enabled || !st.selected_installed}
            loading={busy === "bench"}
            onClick={() =>
              void run("bench", async () => {
                setBench(null);
                setBench(await call<AIStats>("ai.benchmark", {}, { label: "Teste de desempenho da IA", timeoutMs: 20 * 60_000 }));
              })
            }
          >
            Teste de desempenho
          </Button>
        </div>
        {busy === "bench" && <p className="px-4 pb-3 text-sm text-muted">Medindo carga, primeiro token e velocidade com uma pergunta fixa. Pode levar alguns minutos neste computador.</p>}
        {bench && (
          <div className="mx-4 mb-3 grid grid-cols-2 gap-2 rounded-lg bg-surface-2 p-3 text-sm sm:grid-cols-4">
            {[
              ["Carga do modelo", formatSeconds(bench.load_s)],
              ["Primeiro token", formatSeconds(bench.first_token_s)],
              ["Início da resposta", formatSeconds(bench.first_answer_s)],
              ["Velocidade", bench.tokens_per_s != null ? `${bench.tokens_per_s.toLocaleString("pt-BR")} tokens/s` : "—"],
              ["Tempo total", formatSeconds(bench.total_s)],
              ["Tokens gerados", String(bench.output_tokens ?? "—")],
              ["CPU/GPU", bench.processor ?? "—"],
              ["Conclusão", bench.done_reason === "length" ? "limite de tokens" : bench.done_reason === "stop" ? "completa" : (bench.done_reason ?? "—")],
            ].map(([k, v]) => (
              <div key={k}>
                <div className="text-xs text-muted">{k}</div>
                <div className="font-medium tabular-nums">{v}</div>
              </div>
            ))}
            <p className="col-span-full text-xs text-subtle">Medido agora neste computador (Ollama local).</p>
          </div>
        )}

        <fieldset className="border-t border-border p-4">
          <legend className="sr-only">Perfil de desempenho</legend>
          <div className="mb-2 text-sm font-medium">Perfil de desempenho</div>
          <div className="grid gap-2 lg:grid-cols-3" role="radiogroup" aria-label="Perfil de desempenho">
            {AI_PROFILES.map((p) => {
              const active = st.settings.profile === p.id;
              const installed = st.models.some((m) => m.name === p.model || m.name === `${p.model}:latest`);
              return (
                <button
                  key={p.id}
                  type="button"
                  role="radio"
                  aria-checked={active}
                  disabled={busy === "settings"}
                  onClick={() => void update({ profile: p.id }, `Perfil ${p.label} aplicado`)}
                  className={cx(
                    "rounded-lg border p-3 text-left transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-primary",
                    active ? "border-primary bg-primary/5" : "border-border hover:bg-surface-hover",
                  )}
                >
                  <div className="flex flex-wrap items-center justify-between gap-x-2 gap-y-1">
                    <span className="font-medium">{p.label}</span>
                    {active && <Badge tone="primary">Ativo</Badge>}
                  </div>
                  <div className="mt-0.5 text-xs text-muted">{p.description}</div>
                  <div className={cx("mt-1 text-xs", installed ? "text-subtle" : "text-warning")}>
                    {p.model}
                    {!installed && " · não instalado"}
                  </div>
                </button>
              );
            })}
          </div>
          {st.settings.profile === "personalizado" && (
            <p className="mt-2 text-xs text-muted">Parâmetros personalizados. Escolha um perfil para voltar aos valores recomendados.</p>
          )}
        </fieldset>

        <div className="grid gap-4 border-t border-border p-4 sm:grid-cols-2 lg:grid-cols-3">
          <Field label="Modelo">
            {(id) => (
              <Select id={id} value={s.model} onChange={(e) => setDraft((d) => ({ ...d, model: e.target.value }))}>
                {!st.models.some((m) => m.name === s.model) && <option value={s.model}>{s.model} (não instalado)</option>}
                {st.models.filter((m) => !m.cloud).map((m) => (
                  <option key={m.name} value={m.name}>
                    {m.name}
                  </option>
                ))}
              </Select>
            )}
          </Field>
          <Field label="Contexto (tokens)" hint="Maior = mais memória e respostas mais lentas.">
            {(id, d) => (
              <Select id={id} aria-describedby={d} value={s.num_ctx} onChange={(e) => setDraft((x) => ({ ...x, num_ctx: Number(e.target.value) }))}>
                {[2048, 4096, 6144, 8192, 12288, 16384].map((v) => (
                  <option key={v} value={v}>
                    {v.toLocaleString("pt-BR")}
                  </option>
                ))}
              </Select>
            )}
          </Field>
          <Field label="Limite de tokens por resposta" hint="Inclui o raciocínio do modelo.">
            {(id, d) => (
              <Select id={id} aria-describedby={d} value={s.max_tokens} onChange={(e) => setDraft((x) => ({ ...x, max_tokens: Number(e.target.value) }))}>
                {[768, 1024, 1536, 2048, 3072, 4096, 6144].map((v) => (
                  <option key={v} value={v}>
                    {v.toLocaleString("pt-BR")}
                  </option>
                ))}
              </Select>
            )}
          </Field>
          <Field
            label="Orçamento de raciocínio (tokens)"
            hint={s.think ? "Ao atingir, o modelo para de raciocinar e responde. Sem limite pode não responder." : "Só vale com “Raciocinar antes de responder” ligado."}
          >
            {(id, d) => (
              <Select id={id} aria-describedby={d} disabled={!s.think} value={s.thinking_budget} onChange={(e) => setDraft((x) => ({ ...x, thinking_budget: Number(e.target.value) }))}>
                {[400, 600, 800, 1200, 1600, 2400, 0].map((v) => (
                  <option key={v} value={v}>
                    {v === 0 ? "Sem limite" : v.toLocaleString("pt-BR")}
                  </option>
                ))}
              </Select>
            )}
          </Field>
          <Field label="Temperatura" hint="0 a 1,5. Menor = respostas mais objetivas.">
            {(id, d) => (
              <Input id={id} aria-describedby={d} type="number" min={0} max={1.5} step={0.1} value={s.temperature} onChange={(e) => setDraft((x) => ({ ...x, temperature: Number(e.target.value) }))} />
            )}
          </Field>
          <Field label="Liberar memória após (minutos)" hint="0 = descarrega logo após cada resposta.">
            {(id, d) => (
              <Input id={id} aria-describedby={d} type="number" min={0} max={120} value={s.keep_alive_minutes} onChange={(e) => setDraft((x) => ({ ...x, keep_alive_minutes: Number(e.target.value) }))} />
            )}
          </Field>
          <Field label="Mensagens anteriores enviadas" hint="O restante da conversa é resumido.">
            {(id, d) => (
              <Input id={id} aria-describedby={d} type="number" min={2} max={40} value={s.history_messages} onChange={(e) => setDraft((x) => ({ ...x, history_messages: Number(e.target.value) }))} />
            )}
          </Field>
          <div className="flex items-end gap-2 sm:col-span-2 lg:col-span-3">
            <Button variant="primary" size="sm" disabled={!dirty} loading={busy === "settings"} onClick={() => void update(draft, "Configurações da IA salvas")}>
              Salvar parâmetros
            </Button>
            {dirty && (
              <Button size="sm" variant="ghost" onClick={() => setDraft({})}>
                Descartar
              </Button>
            )}
          </div>
        </div>

        <div className="divide-y divide-border border-t border-border px-4 py-2">
          <Toggle checked={st.enabled} label="Ativar assistente de IA" description="Desativado, o FinDesk funciona normalmente sem IA." onChange={(v) => void update({ enabled: v }, v ? "Assistente ativado" : "Assistente desativado")} />
          <Toggle checked={st.settings.save_history} label="Salvar histórico de conversas" description="As conversas ficam só neste computador, no banco do ambiente ativo." onChange={(v) => void update({ save_history: v })} />
          <Toggle checked={st.settings.think} label="Raciocinar antes de responder" description="Mais lento; ajuda em análises de divergências. O perfil Aprofundado liga isto." onChange={(v) => void update({ think: v })} />
          <Toggle checked={st.settings.show_thinking} label="Mostrar raciocínio do modelo" description="O qwen3:4b (Thinking 2507) raciocina antes de responder; por padrão isso fica oculto." onChange={(v) => void update({ show_thinking: v })} />
        </div>

        <div className="flex flex-wrap gap-2 border-t border-border px-4 py-3">
          <Button size="sm" variant="outline" icon={<Trash2 className="size-4" />} onClick={() => setConfirmClear(true)}>
            Limpar histórico
          </Button>
          <Button size="sm" variant="ghost" icon={<RotateCcw className="size-4" />} loading={busy === "reset"} onClick={() => void run("reset", async () => { await call("ai.settings.reset"); setDraft({}); toast({ tone: "success", title: "Padrões restaurados" }); })}>
            Restaurar padrões
          </Button>
        </div>
      </Card>

      <Dialog
        open={confirmClear}
        onOpenChange={setConfirmClear}
        size="sm"
        title="Limpar histórico do assistente?"
        description="Todas as conversas do ambiente ativo serão apagadas deste computador."
        footer={
          <>
            <Button variant="ghost" onClick={() => setConfirmClear(false)}>
              Cancelar
            </Button>
            <Button
              variant="danger"
              onClick={() => {
                setConfirmClear(false);
                void run("clear", async () => {
                  const r = await call<{ deleted: number }>("ai.history.clear");
                  toast({ tone: "success", title: "Histórico apagado", description: `${r.deleted} conversa(s) removida(s).` });
                });
              }}
            >
              Apagar conversas
            </Button>
          </>
        }
      >
        <p className="text-base text-muted">A exclusão é definitiva. Planilhas, conciliações, relatórios e documentos anexados não são afetados.</p>
      </Dialog>
    </div>
  );
}
