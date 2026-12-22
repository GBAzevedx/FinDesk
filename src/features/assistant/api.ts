/** Tipos do FinDesk AI — espelham as respostas de `engine/findesk/ai`. */

export type AIProfileId = "rapido" | "equilibrado" | "aprofundado" | "personalizado";

/** Perfis de desempenho (espelham PROFILES de engine/findesk/ai/settings.py). */
export const AI_PROFILES: { id: Exclude<AIProfileId, "personalizado">; label: string; model: string; description: string }[] = [
  { id: "rapido", label: "Rápido", model: "qwen3:1.7b", description: "Respostas curtas em segundos. Análise mais simples." },
  { id: "equilibrado", label: "Equilibrado", model: "qwen3:4b", description: "Padrão. Responde direto, sem raciocínio longo." },
  { id: "aprofundado", label: "Aprofundado", model: "qwen3:4b", description: "Raciocina antes de responder. Mais lento, melhor para divergências." },
];

export interface AISettings {
  enabled: boolean;
  endpoint: string;
  profile: AIProfileId;
  think: boolean;
  model: string;
  num_ctx: number;
  temperature: number;
  max_tokens: number;
  keep_alive_minutes: number;
  save_history: boolean;
  show_thinking: boolean;
  thinking_budget: number;
  history_messages: number;
}

export interface AIModelInfo {
  name: string;
  size: number | null;
  family: string | null;
  parameter_size: string | null;
  quantization: string | null;
  cloud: boolean;
}

export interface AILoadedModel {
  name: string;
  size: number | null;
  size_vram: number | null;
  processor: string;
  context_length: number | null;
  expires_at: string | null;
}

export interface AIStatus {
  enabled: boolean;
  settings: AISettings;
  hardware: {
    cpu: string | null;
    logical_cpus: number | null;
    gpus: { name: string; vram_bytes: number | null; driver: string | null }[];
    ram: { total_bytes: number; available_bytes: number } | null;
    platform: string;
  };
  models_dir: { custom: boolean; display: string; available: boolean; free_bytes: number | null };
  privacy: { endpoint: string; local_only: boolean; cloud_disabled: boolean | null; ollama_host_env: string | null };
  ollama: { reachable: boolean; version: string | null; error: { code: string; message: string } | null };
  models: AIModelInfo[];
  loaded: AILoadedModel[];
  selected_installed: boolean;
  backend_env: string | null;
}

export interface AISource {
  kind: "dataset" | "run" | "document";
  id: number;
  name: string;
  group_no?: number | null;
  included?: number;
  total?: number;
}

export interface AIStats {
  model?: string;
  load_s?: number;
  first_token_s?: number | null;
  first_answer_s?: number | null;
  total_s?: number;
  prompt_tokens?: number | null;
  output_tokens?: number;
  tokens_per_s?: number | null;
  thinking_chars?: number;
  thinking_tokens?: number;
  thinking_budget_hit?: boolean;
  done_reason?: string | null;
  processor?: string;
  num_ctx?: number;
  notices?: string[];
  unverified_amounts?: string[];
  sources?: AISource[];
  stopped?: boolean;
  /** Fatos calculados pelo motor (não pela IA) que embasaram a resposta. */
  facts?: string;
  profile?: AIProfileId;
  think?: boolean;
}

export interface AIMessage {
  id: number | null;
  role: "user" | "assistant";
  content: string;
  status: "complete" | "stopped" | "truncated";
  model: string | null;
  stats: AIStats;
  created_at?: string;
}

export interface AIConversationSummary {
  id: number;
  title: string;
  context: AIContext;
  created_at: string;
  updated_at: string;
  messages: number | null;
}

export interface AIConversation extends AIConversationSummary {
  summary: string | null;
  messages_list?: never;
}

export interface AIConversationFull extends Omit<AIConversationSummary, "messages"> {
  summary: string | null;
  messages: AIMessage[];
}

export interface AIContext {
  dataset_id?: number;
  run_id?: number;
  group_no?: number;
  document_ids?: number[];
}

export interface AIChatResult {
  conversation_id: number | null;
  message: AIMessage;
  user_message_id: number | null;
  saved: boolean;
}

export interface AIDocument {
  id: number;
  name: string;
  kind: string;
  meta: Record<string, unknown>;
  chunks: number;
  chars: number;
  created_at: string;
}

export interface AIPlanAction {
  op: "dataset_summary" | "find_duplicates" | "explain_run" | "new_reconciliation" | "export_run";
  reason: string;
  dataset_id?: number;
  other_dataset_id?: number;
  run_id?: number;
  format?: "xlsx" | "pdf" | "csv";
  writes: boolean;
  requires_confirmation: boolean;
  description: string;
}

export interface AIPlan {
  actions: AIPlanAction[];
  rejected: { op: string | null; why: string }[];
  unsupported: string;
  stats: AIStats;
}

export const AI_ERROR_HINTS: Record<string, string> = {
  ai_disabled: "O assistente está desativado.",
  ai_unavailable: "O Ollama não está em execução neste computador.",
  ai_model_missing: "O modelo selecionado não está instalado.",
  ai_storage_unavailable: "A pasta de modelos não está acessível.",
  ai_out_of_memory: "Memória insuficiente para o modelo.",
  ai_timeout: "O Ollama demorou demais para responder.",
  ai_context_too_large: "O conteúdo não cabe no contexto do modelo.",
  ai_busy: "Há respostas na fila.",
  ai_runner_failed: "O Ollama não conseguiu executar o modelo.",
};

/** Ex.: 9,6 s · 1 min 05 s */
export function formatSeconds(s: number | null | undefined): string {
  if (s === null || s === undefined) return "—";
  if (s < 60) return `${s.toLocaleString("pt-BR", { maximumFractionDigits: 1 })} s`;
  const m = Math.floor(s / 60);
  const r = Math.round(s - m * 60);
  return `${m} min ${String(r).padStart(2, "0")} s`;
}
