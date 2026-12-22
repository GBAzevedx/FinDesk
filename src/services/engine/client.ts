import { create } from "zustand";
import { useUi } from "@/stores/ui";
import { createTransport, type EngineMessage, type Transport } from "./transport";

export class EngineError extends Error {
  readonly code: string;
  readonly details: Record<string, unknown>;
  constructor(code: string, message: string, details: Record<string, unknown> = {}) {
    super(message);
    this.code = code;
    this.details = details;
  }
}

export type EngineStatus = "connecting" | "ready" | "crashed" | "unavailable";

export interface Task {
  id: string;
  method: string;
  label: string;
  stage: string;
  done: number;
  total: number;
  startedAt: number;
  cancellable: boolean;
}

interface EngineState {
  status: EngineStatus;
  version: string | null;
  tasks: Record<string, Task>;
}

export const useEngineStore = create<EngineState>(() => ({ status: "connecting", version: null, tasks: {} }));

interface Pending {
  resolve: (v: unknown) => void;
  reject: (e: EngineError) => void;
  onProgress: ((p: { stage: string; done: number; total: number }) => void) | undefined;
  onStream: ((e: StreamEvent) => void) | undefined;
  timer: ReturnType<typeof setTimeout> | undefined;
}

const DEFAULT_TIMEOUT_MS = 60_000;
const LONG_TIMEOUT_MS = 30 * 60_000;
const LONG_METHODS = new Set([
  "dataset.inspect",
  "dataset.import",
  "recon.run",
  "export.run",
  "demo.load",
  "ai.chat",
  "ai.plan",
  "ai.benchmark",
  "ai.model.load",
  "ai.document.add",
  "automations.run",
  "automations.tick",
  "backup.create",
  "backup.verify",
  "backup.restore",
  "transactions.source.add",
  "transactions.source.update",
  "transactions.source.sync",
  "transactions.export",
  "recon.export",
  "recon.rerun",
  "sheets.import",
  "sheets.run",
  "sheets.export",
  "sheets.export_many",
  "sheets.convert",
  "documents.pdf.merge",
  "documents.pdf.split",
  "documents.pdf.extract",
  "documents.pdf.reorder",
  "documents.pdf.rotate",
  "documents.pdf.compress",
  "documents.images.to_pdf",
  "documents.text.export",
  "documents.tables.export",
  "documents.ocr.export",
  "documents.files.rename",
  "documents.files.organize",
  "expense.import.commit",
  "expense.report",
  "benefit.import.commit",
  "benefit.report",
]);

/** Evento incremental do motor (ex.: trechos da resposta do assistente). */
export type StreamEvent = { kind: string } & Record<string, unknown>;

let transport: Transport | null = null;
const pending = new Map<string, Pending>();
let seq = 0;

function nextId(): string {
  seq += 1;
  return `op-${Date.now().toString(36)}-${seq}`;
}

/** O motor é a fonte da verdade sobre o ambiente ativo: a interface se alinha a ele. */
let switchingWorkspace = 0;
/** Falso até a sincronização inicial (App) terminar; volta a falso se o motor cair ou reiniciar. */
let workspaceSynced = false;

export function markWorkspaceSynced(): void {
  workspaceSynced = true;
}

/** Durante uma troca intencional de ambiente, recusas por divergência são esperadas e silenciosas. */
export function markWorkspaceSwitch(active: boolean): void {
  switchingWorkspace = Math.max(0, switchingWorkspace + (active ? 1 : -1));
}

function resyncWorkspace(details: Record<string, unknown> | undefined): void {
  // Antes da sincronização inicial e durante trocas intencionais, a recusa é esperada:
  // o App alinha os dois lados e recarrega os dados (bumpData), sem aviso ao usuário.
  if (!workspaceSynced || switchingWorkspace > 0) return;
  const active = details?.active;
  if (active !== "personal" && active !== "demo") return;
  const ui = useUi.getState();
  if (ui.workspace === active) return;
  ui.setWorkspace(active);
  ui.navigate("dashboard");
  ui.bumpData();
  ui.toast({ tone: "warning", title: "Ambiente ressincronizado", description: active === "demo" ? "O ambiente de demonstração está ativo." : "O ambiente pessoal está ativo." });
}

function handle(msg: EngineMessage): void {
  if (msg.type === "bridge") {
    const status: EngineStatus =
      msg.status === "ready" ? "ready" : msg.status === "starting" ? "connecting" : msg.status === "crashed" ? "crashed" : "unavailable";
    useEngineStore.setState({ status });
    if (status !== "ready") workspaceSynced = false;
    // Versão só é pedida com o motor pronto (no Tauri ele ainda está iniciando quando a interface carrega).
    if (status === "ready" && !useEngineStore.getState().version) {
      void call<{ version: string }>("engine.info").then(
        (info) => useEngineStore.setState({ version: info.version }),
        () => undefined,
      );
    }
    if (status === "crashed") {
      // Falha do motor: todas as operações pendentes falham de forma explícita.
      for (const [id, p] of pending) {
        p.reject(new EngineError("engine_crashed", "O motor de processamento foi encerrado inesperadamente."));
        clearTimeout(p.timer);
        pending.delete(id);
      }
      useEngineStore.setState({ tasks: {} });
    }
    return;
  }
  if (msg.type === "ready") {
    useEngineStore.setState({ status: "ready", version: msg.version });
    return;
  }
  if (msg.type === "progress") {
    const p = pending.get(msg.id);
    p?.onProgress?.({ stage: msg.stage, done: msg.done, total: msg.total });
    useEngineStore.setState((s) => {
      const t = s.tasks[msg.id];
      if (!t) return s;
      return { tasks: { ...s.tasks, [msg.id]: { ...t, stage: msg.stage, done: msg.done, total: msg.total } } };
    });
    return;
  }
  if (msg.type === "stream") {
    const event: Record<string, unknown> = { ...msg };
    delete event.v;
    delete event.type;
    delete event.id;
    pending.get(msg.id)?.onStream?.(event as StreamEvent);
    return;
  }
  if (msg.type === "result" && msg.id) {
    const p = pending.get(msg.id);
    if (!p) return;
    pending.delete(msg.id);
    clearTimeout(p.timer);
    useEngineStore.setState((s) => {
      const tasks = { ...s.tasks };
      delete tasks[msg.id as string];
      return { tasks };
    });
    if (msg.ok) p.resolve(msg.result);
    else {
      if (msg.error.code === "workspace_mismatch") resyncWorkspace(msg.error.details);
      p.reject(new EngineError(msg.error.code, msg.error.message, msg.error.details ?? {}));
    }
  }
}

export function getTransport(): Transport {
  if (!transport) {
    transport = createTransport();
    transport.onMessage(handle);
    transport.requestStatus();
  }
  return transport;
}

export interface CallOptions {
  label?: string;
  onProgress?: (p: { stage: string; done: number; total: number }) => void;
  timeoutMs?: number;
  /** Recebe o id da operação, permitindo cancelamento. */
  onStart?: (id: string) => void;
  onStream?: (e: StreamEvent) => void;
  /** false: não aparece na lista global de tarefas (a própria tela mostra o andamento). */
  track?: boolean;
}

export function call<T = unknown>(method: string, params: Record<string, unknown> = {}, opts: CallOptions = {}): Promise<T> {
  const t = getTransport();
  const id = nextId();
  const long = LONG_METHODS.has(method);
  return new Promise<T>((resolve, reject) => {
    const timeout = opts.timeoutMs ?? (long ? LONG_TIMEOUT_MS : DEFAULT_TIMEOUT_MS);
    const timer = setTimeout(() => {
      if (!pending.has(id)) return;
      pending.delete(id);
      t.send(nextId(), "$cancel", { target: id });
      useEngineStore.setState((s) => {
        const tasks = { ...s.tasks };
        delete tasks[id];
        return { tasks };
      });
      reject(new EngineError("timeout", "A operação excedeu o tempo limite e foi cancelada."));
    }, timeout);
    pending.set(id, { resolve: resolve as (v: unknown) => void, reject, onProgress: opts.onProgress, onStream: opts.onStream, timer });
    if (long && opts.track !== false) {
      useEngineStore.setState((s) => ({
        tasks: {
          ...s.tasks,
          [id]: { id, method, label: opts.label ?? method, stage: "Iniciando", done: 0, total: 0, startedAt: Date.now(), cancellable: true },
        },
      }));
    }
    opts.onStart?.(id);
    t.send(id, method, params, useUi.getState().workspace);
  });
}

export function cancel(id: string): void {
  getTransport().send(nextId(), "$cancel", { target: id });
}

export function restartEngine(): void {
  useEngineStore.setState({ status: "connecting" });
  getTransport().restart();
}
