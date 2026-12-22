import {
  BookOpen,
  Bot,
  Calculator,
  FileSearch,
  FileSpreadsheet,
  FileText,
  GitCompareArrows,
  Mail,
  PanelLeftClose,
  PanelLeftOpen,
  Plus,
  Power,
  Receipt,
  RefreshCw,
  Settings,
  ShieldCheck,
} from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { EmptyState, ErrorState, Skeleton } from "@/components/ui/States";
import { Tooltip } from "@/components/ui/Tooltip";
import { useEngineQuery } from "@/hooks/useEngineQuery";
import { call, cancel, EngineError, getTransport, type StreamEvent } from "@/services/engine/client";
import { useUi } from "@/stores/ui";
import { cx } from "@/utils/cx";
import {
  AI_ERROR_HINTS,
  type AIChatResult,
  type AIContext,
  type AIConversationFull,
  type AIConversationSummary,
  type AIDocument,
  type AIMessage,
  type AIPlan,
  type AISource,
  type AIStatus,
} from "./api";
import { Composer, type ContextItem } from "./Composer";
import { HistoryPanel } from "./HistoryPanel";
import { MessageView, StreamingView } from "./MessageView";
import { PlanCard } from "./PlanCard";

type Item = { type: "message"; key: string; m: AIMessage } | { type: "plan"; key: string; request: string; plan: AIPlan } | { type: "error"; key: string; code: string; message: string };

interface Draft {
  opId: string | null;
  status: string;
  content: string;
  thinking: string;
  startedAt: number;
  queued: boolean;
  /** Resultado do motor, recebido antes da resposta da IA. */
  facts: string | null;
  firstToken: boolean;
}

const SUGGESTIONS: { icon: typeof Bot; title: string; prompt: string; need?: "dataset" | "run" | "document" }[] = [
  { icon: FileSpreadsheet, title: "Analisar uma planilha", prompt: "Analise esta planilha: totais, médias, duplicidades e campos vazios. Aponte o que merece atenção.", need: "dataset" },
  { icon: GitCompareArrows, title: "Explicar uma divergência", prompt: "Explique as principais divergências desta conciliação, separando fatos de possíveis causas, e sugira os próximos passos de investigação.", need: "run" },
  { icon: FileText, title: "Criar um relatório", prompt: "Crie um relatório executivo desta conciliação com resumo, números principais, pendências e recomendações.", need: "run" },
  { icon: Calculator, title: "Gerar fórmula de Excel", prompt: "Gere uma fórmula de Excel para " },
  { icon: FileSearch, title: "Resumir um documento", prompt: "Resuma o documento anexado em tópicos, citando a página ou linha de cada informação.", need: "document" },
  { icon: Receipt, title: "Analisar despesas", prompt: "Analise as despesas desta planilha: maiores valores, concentração e valores atípicos.", need: "dataset" },
  { icon: Mail, title: "Escrever um e-mail", prompt: "Escreva um e-mail profissional para " },
  { icon: BookOpen, title: "Explicar um conceito financeiro", prompt: "Explique de forma simples o conceito de " },
];

function contextFromItems(items: ContextItem[], groupNo?: number): AIContext {
  const c: AIContext = {};
  for (const it of items) {
    if (it.kind === "dataset") c.dataset_id = it.id;
    if (it.kind === "run") c.run_id = it.id;
    if (it.kind === "document") c.document_ids = [...(c.document_ids ?? []), it.id];
  }
  if (groupNo !== undefined && c.run_id) c.group_no = groupNo;
  return c;
}

function itemsFromSources(sources: AISource[] | undefined, ctx: AIContext): ContextItem[] {
  const out: ContextItem[] = [];
  const byKey = new Map((sources ?? []).map((s) => [`${s.kind}-${s.id}`, s.name]));
  if (ctx.dataset_id) out.push({ kind: "dataset", id: ctx.dataset_id, label: byKey.get(`dataset-${ctx.dataset_id}`) ?? `Planilha nº ${ctx.dataset_id}` });
  if (ctx.run_id) {
    const name = byKey.get(`run-${ctx.run_id}`) ?? `Conciliação nº ${ctx.run_id}`;
    out.push({ kind: "run", id: ctx.run_id, label: ctx.group_no ? `${name} · grupo ${ctx.group_no}` : name });
  }
  for (const d of ctx.document_ids ?? []) out.push({ kind: "document", id: d, label: byKey.get(`document-${d}`) ?? `Documento nº ${d}` });
  return out;
}

type Activity = "idle" | "preparing" | "generating";

function modelBadge(st: AIStatus, activity: Activity): { tone: "info" | "neutral" | "warning" | "primary"; text: string; tip: string } {
  const loaded = st.loaded.find((m) => m.name === st.settings.model || m.name === `${st.settings.model}:latest`);
  if (!st.selected_installed) return { tone: "warning", text: "Modelo não instalado", tip: `Instale o ${st.settings.model} no Ollama ou escolha outro perfil em Configurações.` };
  if (activity === "generating") return { tone: "primary", text: `Respondendo${loaded ? ` · ${loaded.processor}` : ""}`, tip: "O modelo está gerando a resposta." };
  if (activity === "preparing")
    return loaded
      ? { tone: "info", text: "Preparando a resposta", tip: `Modelo na memória (${loaded.processor}).` }
      : { tone: "info", text: "Carregando o modelo", tip: "O primeiro uso após o tempo de inatividade leva alguns segundos." };
  return loaded
    ? { tone: "info", text: `Carregado · ${loaded.processor}`, tip: `Na memória: ${loaded.processor}. É liberado após ${st.settings.keep_alive_minutes} min sem uso.` }
    : { tone: "neutral", text: "Modelo não carregado", tip: "O modelo é carregado na primeira pergunta (alguns segundos) e liberado após o tempo de inatividade configurado." };
}

const PROFILE_LABEL: Record<string, string> = { rapido: "Rápido", equilibrado: "Equilibrado", aprofundado: "Aprofundado", personalizado: "Personalizado" };

function StatusBar({ st, onReload, activity }: { st: AIStatus; onReload: () => void; activity: Activity }) {
  const badge = modelBadge(st, activity);
  return (
    <div className="flex flex-wrap items-center gap-1.5">
      <Tooltip content="Perfil de desempenho · altere em Configurações › Assistente de IA">
        <span>
          <Badge tone="primary" icon={<Bot className="size-3" aria-hidden />}>
            {PROFILE_LABEL[st.settings.profile] ?? st.settings.profile} · {st.settings.model}
          </Badge>
        </span>
      </Tooltip>
      <Tooltip content={`Somente ${st.privacy.endpoint}. Nenhum dado sai do computador${st.privacy.cloud_disabled ? "; recursos de nuvem do Ollama desativados" : ""}.`}>
        <span>
          <Badge tone="success" icon={<ShieldCheck className="size-3" aria-hidden />}>
            Processamento local
          </Badge>
        </span>
      </Tooltip>
      <Tooltip content={badge.tip}>
        <span role="status">
          <Badge tone={badge.tone}>{badge.text}</Badge>
        </span>
      </Tooltip>
      <Tooltip content="Atualizar status do Ollama">
        <button type="button" onClick={onReload} className="rounded-md p-1 text-muted hover:bg-surface-hover hover:text-text" aria-label="Atualizar status do Ollama">
          <RefreshCw className="size-3.5" aria-hidden />
        </button>
      </Tooltip>
    </div>
  );
}

export default function AssistantPage() {
  const navigate = useUi((s) => s.navigate);
  const toast = useUi((s) => s.toast);
  const workspace = useUi((s) => s.workspace);
  const request = useUi((s) => s.assistantRequest);
  const clearRequest = useUi((s) => s.clearAssistantRequest);
  const status = useEngineQuery<AIStatus>("ai.status", {});
  const [search, setSearch] = useState("");
  const conversations = useEngineQuery<AIConversationSummary[]>("ai.conversation.list", { search: search || null });
  const [historyOpen, setHistoryOpen] = useState(true);
  const [convId, setConvId] = useState<number | null>(null);
  const [items, setItems] = useState<Item[]>([]);
  const [input, setInput] = useState("");
  const [context, setContext] = useState<ContextItem[]>([]);
  const [groupNo, setGroupNo] = useState<number | undefined>(undefined);
  const [draft, setDraft] = useState<Draft | null>(null);
  const draftRef = useRef<Draft | null>(null);
  const [elapsed, setElapsed] = useState(0);
  const [attaching, setAttaching] = useState(false);
  const [planMode, setPlanMode] = useState(false);
  const [pickerOpen, setPickerOpen] = useState(false);
  const [pickerTab, setPickerTab] = useState<"dataset" | "run">("dataset");
  const [enabling, setEnabling] = useState(false);
  const scrollRef = useRef<HTMLDivElement | null>(null);
  const stick = useRef(true);
  const inputRef = useRef<HTMLTextAreaElement | null>(null);
  const st = status.data;
  const saving = st?.settings.save_history ?? true;

  // Ambiente trocado: começa do zero (o histórico é por ambiente).
  useEffect(() => {
    setConvId(null);
    setItems([]);
    setContext([]);
  }, [workspace]);

  useEffect(() => {
    draftRef.current = draft;
  }, [draft]);

  // Indicador do modelo: atualiza quando a geração começa e, ocioso, a cada 30 s (o Ollama
  // libera a memória após o tempo de inatividade configurado).
  const generating = Boolean(draft?.firstToken);
  const reloadStatus = status.reload;
  useEffect(() => {
    if (generating) reloadStatus();
  }, [generating, reloadStatus]);
  useEffect(() => {
    if (draft) return;
    const t = setInterval(() => {
      if (document.visibilityState === "visible") reloadStatus();
    }, 30_000);
    return () => clearInterval(t);
  }, [draft, reloadStatus]);

  useEffect(() => {
    if (!draft) return;
    const t = setInterval(() => setElapsed((Date.now() - draft.startedAt) / 1000), 500);
    return () => clearInterval(t);
  }, [draft]);

  useEffect(() => {
    const el = scrollRef.current;
    if (el && stick.current) el.scrollTop = el.scrollHeight;
  }, [items, draft?.content, draft?.status]);

  // "Analisar com IA" vindo de outra tela.
  useEffect(() => {
    if (!request) return;
    setConvId(null);
    setItems([]);
    const ctxItems: ContextItem[] = [];
    if (request.context.dataset_id) ctxItems.push({ kind: "dataset", id: request.context.dataset_id, label: request.label });
    if (request.context.run_id) ctxItems.push({ kind: "run", id: request.context.run_id, label: request.label });
    setContext(ctxItems);
    setGroupNo(request.context.group_no);
    setInput(request.prompt ?? "");
    clearRequest();
    setTimeout(() => inputRef.current?.focus(), 50);
  }, [request, clearRequest]);

  const loadConversation = useCallback(
    async (id: number) => {
      if (draft) return;
      try {
        const c = await call<AIConversationFull>("ai.conversation.get", { conversation_id: id });
        setConvId(c.id);
        setItems(c.messages.map((m) => ({ type: "message", key: `m${m.id}`, m })));
        const lastSources = [...c.messages].reverse().find((m) => m.role === "assistant")?.stats.sources;
        setContext(itemsFromSources(lastSources, c.context));
        setGroupNo(c.context.group_no);
        setPlanMode(false);
      } catch (e) {
        toast({ tone: "error", title: "Não foi possível abrir a conversa", description: (e as EngineError).message });
      }
    },
    [draft, toast],
  );

  const newConversation = () => {
    if (draft) return;
    setConvId(null);
    setItems([]);
    setContext([]);
    setGroupNo(undefined);
    setInput("");
    setPlanMode(false);
    inputRef.current?.focus();
  };

  const onStream = (e: StreamEvent) => {
    setDraft((d) => {
      if (!d) return d;
      switch (e.kind) {
        case "queued":
          return { ...d, queued: true };
        case "status":
          return { ...d, status: String(e.text ?? d.status), queued: false };
        case "content":
          return { ...d, content: d.content + String(e.delta ?? ""), queued: false };
        case "thinking":
          return { ...d, thinking: d.thinking + String(e.delta ?? "") };
        case "facts":
          return { ...d, facts: String(e.text ?? "") || null };
        case "first_token":
          return { ...d, firstToken: true };
        case "start":
          if (typeof e.conversation_id === "number") setConvId(e.conversation_id);
          return d;
        default:
          return d;
      }
    });
  };

  const send = async (opts: { regenerate?: boolean; text?: string; ctxOverride?: AIContext } = {}) => {
    const text = (opts.text ?? input).trim();
    if (draft || (!text && !opts.regenerate)) return;
    const ctx = opts.ctxOverride ?? contextFromItems(context, groupNo);
    if (planMode && !opts.regenerate) {
      setInput("");
      setDraft({ opId: null, status: "Planejando com as funções permitidas", content: "", thinking: "", startedAt: Date.now(), queued: false, facts: null, firstToken: false });
      setElapsed(0);
      try {
        const plan = await call<AIPlan>("ai.plan", { request: text }, { track: false, onStart: (id) => setDraft((d) => (d ? { ...d, opId: id } : d)), onStream });
        setItems((xs) => [...xs, { type: "plan", key: `p${Date.now()}`, request: text, plan }]);
      } catch (e) {
        const err = e as EngineError;
        if (err.code !== "cancelled") setItems((xs) => [...xs, { type: "error", key: `e${Date.now()}`, code: err.code, message: err.message }]);
      } finally {
        setDraft(null);
      }
      return;
    }
    const history = !saving
      ? items
          .filter((x): x is Extract<Item, { type: "message" }> => x.type === "message")
          .map((x) => ({ role: x.m.role, content: x.m.content }))
          .slice(-20)
      : undefined;
    if (opts.regenerate) {
      // Remove a última resposta (e a pergunta é reenviada pelo motor).
      setItems((xs) => {
        const copy = [...xs];
        while (copy.length && copy[copy.length - 1]?.type !== "message") copy.pop();
        if (copy[copy.length - 1]?.type === "message" && (copy[copy.length - 1] as Extract<Item, { type: "message" }>).m.role === "assistant") copy.pop();
        return copy;
      });
    } else {
      setItems((xs) => [...xs, { type: "message", key: `u${Date.now()}`, m: { id: null, role: "user", content: text, status: "complete", model: null, stats: {} } }]);
      setInput("");
    }
    setDraft({ opId: null, status: "Enviando", content: "", thinking: "", startedAt: Date.now(), queued: false, facts: null, firstToken: false });
    setElapsed(0);
    stick.current = true;
    const regenText = opts.regenerate ? [...items].reverse().find((x) => x.type === "message" && x.m.role === "user") : undefined;
    try {
      const params: Record<string, unknown> = {
        conversation_id: saving ? convId : null,
        message: opts.regenerate ? (saving ? "" : regenText && regenText.type === "message" ? regenText.m.content : "") : text,
        context: ctx,
        regenerate: Boolean(opts.regenerate && saving),
      };
      if (history) params.history = opts.regenerate ? history.slice(0, -2) : history;
      const r = await call<AIChatResult>("ai.chat", params, {
        track: false,
        timeoutMs: 20 * 60_000,
        onStart: (id) => setDraft((d) => (d ? { ...d, opId: id } : d)),
        onStream,
      });
      if (r.conversation_id) setConvId(r.conversation_id);
      setItems((xs) => [...xs, { type: "message", key: `a${r.message.id ?? Date.now()}`, m: r.message }]);
      conversations.reload();
      status.reload();
    } catch (e) {
      const err = e instanceof EngineError ? e : new EngineError("internal_error", String(e));
      if (err.code === "cancelled") {
        // Lê o rascunho pela ref: chamar setItems dentro de um atualizador de estado o executa
        // duas vezes no modo estrito do React e duplicava a mensagem interrompida.
        const partial = draftRef.current;
        if (partial?.content) {
          const stats = partial.facts ? { facts: partial.facts, stopped: true } : { stopped: true };
          setItems((xs) => [...xs, { type: "message", key: `s${Date.now()}`, m: { id: null, role: "assistant", content: partial.content, status: "stopped", model: st?.settings.model ?? null, stats } }]);
        }
        conversations.reload();
      } else {
        setItems((xs) => [...xs, { type: "error", key: `e${Date.now()}`, code: err.code, message: err.message }]);
      }
    } finally {
      setDraft(null);
    }
  };

  const stop = () => {
    if (draft?.opId) cancel(draft.opId);
  };

  const attach = async () => {
    setAttaching(true);
    try {
      const files = await getTransport().pickDocuments();
      for (const f of files) {
        const doc = await call<AIDocument>("ai.document.add", { file: f.token }, { label: `Lendo ${f.name}` });
        setContext((c) => [...c, { kind: "document", id: doc.id, label: doc.name }]);
        const note = typeof doc.meta.note === "string" ? doc.meta.note : null;
        toast({ tone: note ? "warning" : "success", title: `Documento anexado: ${doc.name}`, description: note ?? `${doc.chunks} trechos indexados localmente.` });
      }
    } catch (e) {
      const err = e as EngineError & { code?: string };
      toast({ tone: "error", title: "Não foi possível anexar", description: err.code === "unsupported_extension" ? "Use PDF, TXT, CSV ou XLSX." : err.message });
    } finally {
      setAttaching(false);
    }
  };

  const addContext = (c: ContextItem) =>
    setContext((xs) => {
      const rest = xs.filter((x) => (c.kind === "document" ? !(x.kind === "document" && x.id === c.id) : x.kind !== c.kind));
      return [...rest, c];
    });

  const applySuggestion = (s: (typeof SUGGESTIONS)[number]) => {
    setInput(s.prompt);
    setPlanMode(false);
    // Falta o vínculo: abre o seletor (sem levar o foco ao texto, o que o fecharia).
    if (s.need === "dataset" && !context.some((c) => c.kind === "dataset")) {
      setPickerTab("dataset");
      setTimeout(() => setPickerOpen(true), 0);
    } else if (s.need === "run" && !context.some((c) => c.kind === "run")) {
      setPickerTab("run");
      setTimeout(() => setPickerOpen(true), 0);
    } else if (s.need === "document" && !context.some((c) => c.kind === "document")) {
      void attach();
    } else {
      setTimeout(() => inputRef.current?.focus(), 30);
    }
  };

  const enable = async () => {
    setEnabling(true);
    try {
      await call("ai.settings.update", { enabled: true });
      status.reload();
    } finally {
      setEnabling(false);
    }
  };

  const lastAssistantKey = useMemo(() => {
    for (let i = items.length - 1; i >= 0; i--) {
      const it = items[i];
      if (it?.type === "message") return it.m.role === "assistant" ? it.key : null;
    }
    return null;
  }, [items]);

  // ---------------------------------------------------------------- estados
  if (status.initialLoading) return <Skeleton className="m-6 h-[calc(100%-48px)]" />;
  if (status.error) return <ErrorState error={status.error} onRetry={status.reload} />;
  if (!st) return null;

  const gate = !st.enabled ? (
    <EmptyState
      icon={<Power />}
      title="O assistente está desativado"
      description="O FinDesk AI usa o Ollama instalado neste computador. Nada é enviado para a internet. Ative para começar."
      actions={
        <>
          <Button variant="primary" loading={enabling} icon={<Power className="size-4" />} onClick={() => void enable()}>
            Ativar assistente
          </Button>
          <Button icon={<Settings className="size-4" />} onClick={() => navigate("settings", { section: "ai" })}>
            Configurações
          </Button>
        </>
      }
    />
  ) : !st.ollama.reachable ? (
    <EmptyState
      icon={<Bot />}
      title="Ollama não encontrado"
      description={`${st.ollama.error?.message ?? AI_ERROR_HINTS.ai_unavailable} O restante do FinDesk continua funcionando normalmente.`}
      actions={
        <>
          <Button variant="primary" icon={<RefreshCw className="size-4" />} onClick={status.reload}>
            Tentar novamente
          </Button>
          <Button icon={<Settings className="size-4" />} onClick={() => navigate("settings", { section: "ai" })}>
            Configurações
          </Button>
        </>
      }
    />
  ) : !st.selected_installed ? (
    <EmptyState
      icon={<Bot />}
      title="Modelo não instalado"
      description={`O modelo “${st.settings.model}” não está no Ollama. Instale-o com “ollama pull ${st.settings.model}” ou escolha outro modelo instalado em Configurações.`}
      actions={
        <Button icon={<Settings className="size-4" />} onClick={() => navigate("settings", { section: "ai" })}>
          Escolher modelo
        </Button>
      }
    />
  ) : null;

  return (
    <div className="flex h-full min-h-0 overflow-hidden">
      {historyOpen && !gate && (
        <HistoryPanel
          items={conversations.data ?? []}
          loading={conversations.loading}
          activeId={convId}
          search={search}
          onSearch={setSearch}
          onSelect={(id) => void loadConversation(id)}
          onNew={newConversation}
          saving={saving}
          onRename={async (id, title) => {
            await call("ai.conversation.rename", { conversation_id: id, title });
            conversations.reload();
          }}
          onDelete={async (id) => {
            await call("ai.conversation.delete", { conversation_id: id });
            if (id === convId) newConversation();
            conversations.reload();
            toast({ tone: "success", title: "Conversa excluída" });
          }}
        />
      )}
      <section className="flex min-w-0 flex-1 flex-col">
        <header className="flex flex-wrap items-center justify-between gap-2 border-b border-border px-4 py-2.5">
          <div className="flex min-w-0 items-center gap-2">
            {!gate && (
              <Tooltip content={historyOpen ? "Ocultar histórico" : "Mostrar histórico"}>
                <button type="button" onClick={() => setHistoryOpen((o) => !o)} className="rounded-md p-1.5 text-muted hover:bg-surface-hover hover:text-text" aria-label={historyOpen ? "Ocultar histórico" : "Mostrar histórico"}>
                  {historyOpen ? <PanelLeftClose className="size-4" aria-hidden /> : <PanelLeftOpen className="size-4" aria-hidden />}
                </button>
              </Tooltip>
            )}
            <h1 className="truncate text-md font-semibold">Assistente IA</h1>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            {st.ollama.reachable && st.enabled && <StatusBar st={st} onReload={status.reload} activity={draft ? (draft.firstToken ? "generating" : "preparing") : "idle"} />}
            {!gate && (
              <Button size="sm" variant="ghost" icon={<Plus className="size-4" />} onClick={newConversation} disabled={draft !== null}>
                Nova
              </Button>
            )}
          </div>
        </header>

        {gate ? (
          <div className="flex flex-1 items-center justify-center p-6">{gate}</div>
        ) : (
          <>
            <div
              ref={scrollRef}
              className="min-h-0 flex-1 overflow-y-auto"
              onScroll={(e) => {
                const el = e.currentTarget;
                stick.current = el.scrollHeight - el.scrollTop - el.clientHeight < 80;
              }}
            >
              <div className="mx-auto flex w-full max-w-3xl flex-col gap-6 px-4 py-6">
                {items.length === 0 && !draft ? (
                  <div className="flex flex-col items-center pt-[6vh] text-center">
                    <span className="mb-4 flex size-12 items-center justify-center rounded-xl bg-primary-soft text-primary">
                      <Bot className="size-6" aria-hidden />
                    </span>
                    <h2 className="text-xl font-semibold tracking-tight">Como posso ajudar com suas operações financeiras?</h2>
                    <p className="mt-1 max-w-lg text-sm text-muted">
                      Respostas geradas localmente pelo {st.settings.model}. Os números vêm sempre dos cálculos do FinDesk; confira antes de tomar decisões.
                    </p>
                    <div className="mt-6 grid w-full grid-cols-1 gap-2 sm:grid-cols-2">
                      {SUGGESTIONS.map((s) => (
                        <button
                          key={s.title}
                          type="button"
                          onClick={() => applySuggestion(s)}
                          className="flex items-center gap-3 rounded-lg border border-border bg-surface px-3 py-2.5 text-left text-sm transition-colors hover:border-border-strong hover:bg-surface-hover"
                        >
                          <s.icon className="size-4 shrink-0 text-primary" aria-hidden />
                          <span className="font-medium">{s.title}</span>
                        </button>
                      ))}
                    </div>
                  </div>
                ) : (
                  items.map((it) =>
                    it.type === "message" ? (
                      <MessageView key={it.key} message={it.m} busy={draft !== null} canRegenerate={it.key === lastAssistantKey} onRegenerate={() => void send({ regenerate: true })} />
                    ) : it.type === "plan" ? (
                      <PlanCard
                        key={it.key}
                        request={it.request}
                        plan={it.plan}
                        onExplainRun={(runId) => {
                          setPlanMode(false);
                          const ctxItems = [{ kind: "run" as const, id: runId, label: `Conciliação nº ${runId}` }];
                          setContext(ctxItems);
                          void send({ text: "Explique esta conciliação: resultado geral, divergências principais e próximos passos.", ctxOverride: { run_id: runId } });
                        }}
                      />
                    ) : (
                      <div key={it.key} role="alert" className="rounded-lg border border-danger/40 bg-danger-soft px-4 py-3 text-sm">
                        <p className="font-medium text-danger">{AI_ERROR_HINTS[it.code] ?? "Não foi possível responder"}</p>
                        <p className="mt-0.5 text-text">{it.message}</p>
                        {(it.code === "ai_unavailable" || it.code === "ai_model_missing") && (
                          <Button size="sm" className="mt-2" icon={<RefreshCw className="size-4" />} onClick={status.reload}>
                            Verificar novamente
                          </Button>
                        )}
                      </div>
                    ),
                  )
                )}
                {draft && (
                  <StreamingView
                    status={draft.status}
                    elapsed={elapsed}
                    content={draft.content}
                    thinking={draft.thinking}
                    showThinking={st.settings.show_thinking}
                    queued={draft.queued}
                    facts={draft.facts}
                    firstToken={draft.firstToken}
                    think={st.settings.think}
                  />
                )}
              </div>
            </div>
            <div className={cx("mx-auto w-full max-w-3xl px-4 pb-4")}>
              <Composer
                value={input}
                onChange={setInput}
                onSend={() => void send()}
                onStop={stop}
                busy={draft !== null}
                disabled={false}
                context={context}
                onRemoveContext={(c) => setContext((xs) => xs.filter((x) => !(x.kind === c.kind && x.id === c.id)))}
                onAddContext={(c) => {
                  addContext(c);
                  setTimeout(() => inputRef.current?.focus(), 30);
                }}
                onAttach={() => void attach()}
                attaching={attaching}
                planMode={planMode}
                onPlanMode={setPlanMode}
                pickerOpen={pickerOpen}
                onPickerOpen={setPickerOpen}
                pickerTab={pickerTab}
                onPickerTab={setPickerTab}
                inputRef={inputRef}
              />
              <p className="mt-2 text-center text-xs text-subtle">
                O assistente pode errar. Ele não altera dados, não confirma conciliações e não movimenta dinheiro.{!saving && " Histórico desligado: esta conversa não será salva."}
              </p>
            </div>
          </>
        )}
      </section>
    </div>
  );
}
