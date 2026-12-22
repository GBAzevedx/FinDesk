import { AlertTriangle, Bot, Brain, Calculator, Check, ChevronDown, Copy, FileText, GitCompareArrows, RotateCcw, Sheet, Square, User } from "lucide-react";
import { useState } from "react";
import { Badge } from "@/components/ui/Badge";
import { Markdown } from "@/components/ui/Markdown";
import { Tooltip } from "@/components/ui/Tooltip";
import { cx } from "@/utils/cx";
import { type AIMessage, type AISource, type AIStats, formatSeconds } from "./api";

/**
 * Resultado determinístico do motor (contagens, somas, divergências). Aparece assim que é
 * calculado, antes da interpretação da IA, e fica guardado junto da resposta.
 */
export function EngineFacts({ text, defaultOpen = false }: { text: string; defaultOpen?: boolean }) {
  const [open, setOpen] = useState(defaultOpen);
  return (
    <div className="rounded-lg border border-border bg-surface-2/40">
      <button
        type="button"
        className="flex w-full items-center gap-2 px-3 py-1.5 text-left text-xs font-medium text-muted hover:text-text"
        aria-expanded={open}
        onClick={() => setOpen((o) => !o)}
      >
        <Calculator className="size-3.5 text-primary" aria-hidden />
        Resultado do motor do FinDesk
        <span className="font-normal text-subtle">· calculado sem IA</span>
        <ChevronDown className={cx("ml-auto size-3.5 transition-transform", open && "rotate-180")} aria-hidden />
      </button>
      {open && <div className="max-h-72 overflow-y-auto border-t border-border px-3 py-2 text-xs leading-relaxed whitespace-pre-wrap text-text tabular-nums">{text}</div>}
    </div>
  );
}

function SourceChips({ sources }: { sources: AISource[] | undefined }) {
  if (!sources?.length) return null;
  return (
    <div className="flex flex-wrap gap-1.5">
      {sources.map((s) => {
        const Icon = s.kind === "dataset" ? Sheet : s.kind === "run" ? GitCompareArrows : FileText;
        const extra = s.kind === "document" && s.total ? ` · ${s.included}/${s.total} trechos` : s.group_no ? ` · grupo ${s.group_no}` : "";
        return (
          <Badge key={`${s.kind}-${s.id}`} tone="neutral" icon={<Icon className="size-3" aria-hidden />}>
            {s.name}
            {extra}
          </Badge>
        );
      })}
    </div>
  );
}

export function StatsLine({ stats }: { stats: AIStats }) {
  const parts: string[] = [];
  if (stats.model) parts.push(stats.model);
  if (stats.processor) parts.push(stats.processor);
  if (stats.first_answer_s != null) parts.push(`resposta iniciou em ${formatSeconds(stats.first_answer_s)}`);
  if (stats.tokens_per_s != null) parts.push(`${stats.tokens_per_s.toLocaleString("pt-BR")} tokens/s`);
  if (stats.total_s != null) parts.push(`total ${formatSeconds(stats.total_s)}`);
  if (!parts.length) return null;
  const detail = [
    stats.load_s ? `Carga do modelo: ${formatSeconds(stats.load_s)}` : "Modelo já carregado",
    stats.first_token_s != null ? `Primeiro token (inclui raciocínio): ${formatSeconds(stats.first_token_s)}` : null,
    stats.prompt_tokens != null ? `Tokens de entrada: ${stats.prompt_tokens}` : null,
    stats.output_tokens != null ? `Tokens gerados (raciocínio + resposta): ${stats.output_tokens}` : null,
    stats.thinking_tokens ? `Raciocínio: ${stats.thinking_tokens} tokens${stats.thinking_budget_hit ? " (encerrado pelo orçamento de raciocínio)" : ""}` : null,
    stats.num_ctx ? `Contexto: ${stats.num_ctx} tokens` : null,
  ].filter(Boolean);
  return (
    <Tooltip content={<span className="flex flex-col gap-0.5">{detail.map((d) => <span key={d}>{d}</span>)}</span>}>
      <span className="cursor-default text-xs text-subtle tabular-nums">{parts.join(" · ")} · processado localmente</span>
    </Tooltip>
  );
}

export function MessageView({
  message,
  canRegenerate,
  onRegenerate,
  busy,
}: {
  message: AIMessage;
  canRegenerate: boolean;
  onRegenerate: () => void;
  busy: boolean;
}) {
  const [copied, setCopied] = useState(false);
  if (message.role === "user") {
    return (
      <div className="flex justify-end gap-3">
        <div className="max-w-[min(42rem,85%)] rounded-xl rounded-tr-sm bg-primary-soft px-4 py-2.5 text-base whitespace-pre-wrap break-words">{message.content}</div>
        <span className="mt-1 flex size-7 shrink-0 items-center justify-center rounded-full bg-surface-2 text-muted" aria-hidden>
          <User className="size-4" />
        </span>
      </div>
    );
  }
  const notices = message.stats.notices ?? [];
  return (
    <div className="flex gap-3">
      <span className="mt-1 flex size-7 shrink-0 items-center justify-center rounded-full bg-primary text-primary-fg" aria-hidden>
        <Bot className="size-4" />
      </span>
      <div className="flex min-w-0 flex-1 flex-col gap-2">
        <SourceChips sources={message.stats.sources} />
        {message.stats.facts && <EngineFacts text={message.stats.facts} />}
        <Markdown text={message.content} />
        {message.status === "stopped" && (
          <Badge tone="neutral" icon={<Square className="size-3" aria-hidden />}>
            Resposta interrompida
          </Badge>
        )}
        {notices.map((n) => (
          <div key={n} role="note" className="flex gap-2 rounded-lg border border-warning/40 bg-warning-soft px-3 py-2 text-sm text-text">
            <AlertTriangle className="mt-0.5 size-4 shrink-0 text-warning" aria-hidden />
            <span>{n}</span>
          </div>
        ))}
        <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
          <div className="flex items-center gap-0.5">
            <Tooltip content={copied ? "Copiado" : "Copiar resposta"}>
              <button
                type="button"
                className="rounded-md p-1.5 text-muted hover:bg-surface-hover hover:text-text"
                aria-label="Copiar resposta"
                onClick={() =>
                  void navigator.clipboard?.writeText(message.content).then(() => {
                    setCopied(true);
                    setTimeout(() => setCopied(false), 1500);
                  })
                }
              >
                {copied ? <Check className="size-4" aria-hidden /> : <Copy className="size-4" aria-hidden />}
              </button>
            </Tooltip>
            {canRegenerate && (
              <Tooltip content="Gerar outra resposta">
                <button
                  type="button"
                  disabled={busy}
                  className="rounded-md p-1.5 text-muted hover:bg-surface-hover hover:text-text disabled:opacity-40"
                  aria-label="Regenerar resposta"
                  onClick={onRegenerate}
                >
                  <RotateCcw className="size-4" aria-hidden />
                </button>
              </Tooltip>
            )}
          </div>
          <StatsLine stats={message.stats} />
        </div>
      </div>
    </div>
  );
}

/** Resposta em andamento: etapa atual, tempo decorrido e o texto conforme chega. */
export function StreamingView({
  status,
  elapsed,
  content,
  thinking,
  showThinking,
  queued,
  facts,
  firstToken,
  think,
}: {
  status: string;
  elapsed: number;
  content: string;
  thinking: string;
  showThinking: boolean;
  queued: boolean;
  facts: string | null;
  firstToken: boolean;
  think: boolean;
}) {
  const [open, setOpen] = useState(false);
  const generating = status === "Gerando resposta";
  const label = queued
    ? "Aguardando a resposta anterior terminar"
    : !generating || content
      ? status
      : !firstToken
        ? "Carregando o modelo e lendo os dados"
        : think
          ? "Analisando — o modelo raciocina antes de responder"
          : "Escrevendo a resposta";
  return (
    <div className="flex gap-3" aria-live="polite" aria-busy="true">
      <span className="mt-1 flex size-7 shrink-0 items-center justify-center rounded-full bg-primary text-primary-fg" aria-hidden>
        <Bot className="size-4" />
      </span>
      <div className="flex min-w-0 flex-1 flex-col gap-2">
        {(!content || queued) && (
          <div className="flex items-center gap-2 text-sm text-muted">
            <span className="relative flex size-2">
              <span className="absolute inline-flex size-full animate-ping rounded-full bg-primary opacity-60" />
              <span className="relative inline-flex size-2 rounded-full bg-primary" />
            </span>
            <span>
              {label}
              <span className="tabular-nums"> · {formatSeconds(Math.round(elapsed))}</span>
            </span>
          </div>
        )}
        {facts && <EngineFacts text={facts} defaultOpen />}
        {showThinking && thinking && (
          <div className="rounded-lg border border-border">
            <button
              type="button"
              className="flex w-full items-center gap-2 px-3 py-1.5 text-left text-xs text-muted hover:text-text"
              aria-expanded={open}
              onClick={() => setOpen((o) => !o)}
            >
              <Brain className="size-3.5" aria-hidden />
              Raciocínio do modelo ({thinking.length.toLocaleString("pt-BR")} caracteres)
              <ChevronDown className={cx("ml-auto size-3.5 transition-transform", open && "rotate-180")} aria-hidden />
            </button>
            {open && <div className="max-h-60 overflow-y-auto border-t border-border px-3 py-2 text-xs whitespace-pre-wrap text-muted">{thinking}</div>}
          </div>
        )}
        {content && <Markdown text={content} />}
      </div>
    </div>
  );
}
