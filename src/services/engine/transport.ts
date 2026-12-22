/**
 * Transporte entre a interface e o motor local.
 *
 * - `tauri`: aplicativo desktop. Comandos Rust validam e repassam ao sidecar.
 * - `dev-bridge`: somente `vite dev` no navegador (plugin scripts/vite-engine-bridge.ts).
 * - `none`: build web sem motor — a interface exibe estado "motor indisponível".
 *
 * Em todos os casos a interface NUNCA envia caminhos de arquivo: apenas tokens
 * opacos emitidos após uma escolha explícita do usuário (diálogo ou upload).
 */

export type EngineMessage =
  | { v: 1; type: "ready"; version: string; protocol: number }
  | { v: 1; type: "progress"; id: string; stage: string; done: number; total: number }
  | ({ v: 1; type: "stream"; id: string; kind: string } & Record<string, unknown>)
  | { v: 1; type: "result"; id: string | null; ok: true; result: unknown }
  | { v: 1; type: "result"; id: string | null; ok: false; error: { code: string; message: string; details?: Record<string, unknown> } }
  | { type: "bridge"; status: "ready" | "starting" | "crashed" | "unavailable"; reason?: string; code?: number };

export interface PickedFile {
  token: string;
  name: string;
  size: number;
}

export interface PickedOutput {
  token: string;
  name: string;
}

export interface PickedDir {
  token: string;
  name: string;
}

/** Filtros do diálogo de arquivos de origem das ferramentas. */
export type SourceFilter = "sheets" | "pdf" | "images" | "pdf_images" | "any";

export type TransportKind = "tauri" | "dev-bridge" | "none";

export interface Transport {
  kind: TransportKind;
  /** ws: ambiente que a interface está exibindo; o motor recusa a operação se divergir do ativo. */
  send(id: string, method: string, params: Record<string, unknown>, ws?: "personal" | "demo"): void;
  onMessage(cb: (msg: EngineMessage) => void): () => void;
  requestStatus(): void;
  restart(): void;
  pickInputFiles(): Promise<PickedFile[]>;
  /** Documentos para o assistente de IA (PDF, TXT, CSV, XLSX) — tokens só de leitura. */
  pickDocuments(): Promise<PickedFile[]>;
  uploadFiles(files: File[]): Promise<PickedFile[]>;
  pickOutputFile(defaultName: string, kind: "xlsx" | "pdf" | "csv" | "zip"): Promise<PickedOutput | null>;
  downloadUrl(outputToken: string): string | null;
  /**
   * Arquivos de origem das ferramentas (planilhas, PDF, imagens). Somente leitura: os originais
   * nunca são alterados. Enviar ao motor como `file` (um) ou `files` (lista de tokens).
   */
  pickSourceFiles(filter: SourceFilter, multiple?: boolean): Promise<PickedFile[]>;
  /** Mesmo que pickSourceFiles, a partir de arquivos já escolhidos/arrastados no navegador. */
  uploadSourceFiles(files: File[]): Promise<PickedFile[]>;
  /**
   * Pasta para gravar arquivos NOVOS (`output`, enviar como `out_dir`) ou pasta autorizada para
   * leitura (`folder`, enviar como `folder`). `null` = cancelado ou não suportado neste modo.
   */
  pickDirectory(kind: "output" | "folder"): Promise<PickedDir | null>;
  /** Pastas autorizadas para leitura só existem no app desktop. */
  supportsFolders: boolean;
  /** Link para baixar um arquivo que o motor gravou numa pasta de saída (somente no navegador). */
  downloadFromDirUrl(dirToken: string, fileName: string): string | null;
  /** Arquivos arrastados para a janela (somente desktop; o Rust já os converteu em tokens). */
  onFilesDropped(cb: (files: PickedFile[], rejected: number) => void): () => void;
}

const INPUT_ACCEPT = ".csv,.tsv,.txt,.xlsx";
const DOC_ACCEPT = ".pdf,.txt,.csv,.tsv,.xlsx";
const SOURCE_ACCEPT: Record<SourceFilter, string> = {
  sheets: INPUT_ACCEPT,
  pdf: ".pdf",
  images: ".png,.jpg,.jpeg,.tif,.tiff,.bmp",
  pdf_images: ".pdf,.png,.jpg,.jpeg,.tif,.tiff,.bmp",
  any: ".csv,.tsv,.txt,.xlsx,.pdf,.png,.jpg,.jpeg,.tif,.tiff,.bmp",
};

function isTauri(): boolean {
  return typeof window !== "undefined" && "__TAURI_INTERNALS__" in window;
}

// ------------------------------------------------------------------ dev bridge

function createDevBridge(): Transport {
  const listeners = new Set<(m: EngineMessage) => void>();
  const hot = import.meta.hot!;
  hot.on("findesk:event", (data: EngineMessage) => listeners.forEach((l) => l(data)));

  async function upload(files: File[], purpose: "input" | "document" | "source" = "input"): Promise<PickedFile[]> {
    const out: PickedFile[] = [];
    for (const f of files) {
      const res = await fetch("/__findesk/upload", {
        method: "POST",
        headers: { "x-file-name": encodeURIComponent(f.name), "x-purpose": purpose },
        body: f,
      });
      if (res.status === 415) throw Object.assign(new Error("unsupported"), { code: "unsupported_extension", fileName: f.name });
      if (!res.ok) throw new Error("upload_failed");
      out.push((await res.json()) as PickedFile);
    }
    return out;
  }

  return {
    kind: "dev-bridge",
    send: (id, method, params, ws) => hot.send("findesk:call", { id, method, params, ws }),
    onMessage(cb) {
      listeners.add(cb);
      return () => listeners.delete(cb);
    },
    requestStatus: () => hot.send("findesk:status", {}),
    restart: () => hot.send("findesk:call", { id: "restart", method: "$restart" }),
    pickInputFiles() {
      return new Promise((resolve, reject) => {
        const input = document.createElement("input");
        input.type = "file";
        input.multiple = true;
        input.accept = INPUT_ACCEPT;
        input.onchange = () => upload(Array.from(input.files ?? [])).then(resolve, reject);
        input.addEventListener("cancel", () => resolve([]));
        input.click();
      });
    },
    pickDocuments() {
      return new Promise((resolve, reject) => {
        const input = document.createElement("input");
        input.type = "file";
        input.multiple = true;
        input.accept = DOC_ACCEPT;
        input.onchange = () => upload(Array.from(input.files ?? []), "document").then(resolve, reject);
        input.addEventListener("cancel", () => resolve([]));
        input.click();
      });
    },
    uploadFiles: (files) => upload(files),
    uploadSourceFiles: (files) => upload(files, "source"),
    pickSourceFiles(filter, multiple = true) {
      return new Promise((resolve, reject) => {
        const input = document.createElement("input");
        input.type = "file";
        input.multiple = multiple;
        input.accept = SOURCE_ACCEPT[filter];
        input.onchange = () => upload(Array.from(input.files ?? []), "source").then(resolve, reject);
        input.click();
      });
    },
    async pickDirectory(kind) {
      if (kind === "folder") return null;
      const res = await fetch("/__findesk/outdir", { method: "POST" });
      if (!res.ok) throw new Error("outdir_failed");
      return (await res.json()) as PickedDir;
    },
    supportsFolders: false,
    downloadFromDirUrl: (dirToken, fileName) => `/__findesk/download-dir/${dirToken}/${encodeURIComponent(fileName)}`,
    async pickOutputFile(defaultName) {
      const res = await fetch(`/__findesk/output?name=${encodeURIComponent(defaultName)}`);
      if (!res.ok) return null;
      return (await res.json()) as PickedOutput;
    },
    downloadUrl: (token) => `/__findesk/download/${token}`,
    // No navegador, o arraste é tratado pelo próprio componente (uploadFiles).
    onFilesDropped: () => () => undefined,
  };
}

// ----------------------------------------------------------------------- Tauri

function createTauriTransport(): Transport {
  const listeners = new Set<(m: EngineMessage) => void>();
  let unlisten: (() => void) | null = null;
  const ready = (async () => {
    const { listen } = await import("@tauri-apps/api/event");
    unlisten = await listen<EngineMessage>("engine://message", (e) => listeners.forEach((l) => l(e.payload)));
  })();
  const invoke = async <T>(cmd: string, args?: Record<string, unknown>): Promise<T> => {
    const core = await import("@tauri-apps/api/core");
    return core.invoke<T>(cmd, args);
  };

  return {
    kind: "tauri",
    send(id, method, params, ws) {
      void ready.then(() =>
        invoke("engine_call", { id, method, params, ws: ws ?? null }).catch((err: unknown) =>
          listeners.forEach((l) =>
            l({ v: 1, type: "result", id, ok: false, error: { code: "bridge_error", message: String(err) } }),
          ),
        ),
      );
    },
    onMessage(cb) {
      listeners.add(cb);
      return () => {
        listeners.delete(cb);
        if (listeners.size === 0) unlisten?.();
      };
    },
    requestStatus() {
      void ready.then(() => invoke("engine_status"));
    },
    restart() {
      void invoke("engine_restart");
    },
    pickInputFiles: () => invoke<PickedFile[]>("pick_input_files"),
    pickDocuments: () => invoke<PickedFile[]>("pick_documents"),
    async uploadFiles() {
      // No desktop, arquivos arrastados chegam pelo evento nativo de drag-and-drop (Rust).
      return [];
    },
    pickOutputFile: (defaultName, kind) => invoke<PickedOutput | null>("pick_output_file", { defaultName, kind }),
    downloadUrl: () => null,
    pickSourceFiles: (filter, multiple = true) => invoke<PickedFile[]>("pick_source_files", { filter, multiple }),
    async uploadSourceFiles() {
      return [];
    },
    pickDirectory: (kind) => invoke<PickedDir | null>("pick_directory", { kind }),
    supportsFolders: true,
    downloadFromDirUrl: () => null,
    onFilesDropped(cb) {
      let stop: (() => void) | null = null;
      let cancelled = false;
      void import("@tauri-apps/api/event").then(({ listen }) =>
        listen<{ files: PickedFile[]; rejected: number }>("engine://dropped", (e) => cb(e.payload.files, e.payload.rejected)).then((u) => {
          if (cancelled) u();
          else stop = u;
        }),
      );
      return () => {
        cancelled = true;
        stop?.();
      };
    },
  };
}

// ------------------------------------------------------------------------ none

function createNoTransport(): Transport {
  const listeners = new Set<(m: EngineMessage) => void>();
  return {
    kind: "none",
    send(id) {
      queueMicrotask(() =>
        listeners.forEach((l) =>
          l({ v: 1, type: "result", id, ok: false, error: { code: "engine_unavailable", message: "Motor indisponível neste modo." } }),
        ),
      );
    },
    onMessage(cb) {
      listeners.add(cb);
      queueMicrotask(() => cb({ type: "bridge", status: "unavailable", reason: "no_transport" }));
      return () => listeners.delete(cb);
    },
    requestStatus() {
      listeners.forEach((l) => l({ type: "bridge", status: "unavailable", reason: "no_transport" }));
    },
    restart() {},
    pickInputFiles: async () => [],
    pickDocuments: async () => [],
    uploadFiles: async () => [],
    pickOutputFile: async () => null,
    downloadUrl: () => null,
    pickSourceFiles: async () => [],
    uploadSourceFiles: async () => [],
    pickDirectory: async () => null,
    supportsFolders: false,
    downloadFromDirUrl: () => null,
    onFilesDropped: () => () => undefined,
  };
}
export function createTransport(): Transport {
  if (isTauri()) return createTauriTransport();
  if (import.meta.env.DEV && import.meta.hot) return createDevBridge();
  return createNoTransport();
}
