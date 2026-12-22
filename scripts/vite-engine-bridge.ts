/**
 * Ponte de DESENVOLVIMENTO entre o frontend no navegador e o motor Python real.
 *
 * - Ativa somente em `vite dev` (apply: "serve"); nunca entra no build nem no app Tauri.
 * - Usa o WebSocket de HMR que o Vite já mantém (sem abrir portas adicionais).
 * - Reproduz o modelo de segurança do Tauri: o frontend nunca envia caminhos,
 *   apenas tokens opacos emitidos aqui após upload explícito pelo usuário.
 * - Métodos são filtrados por uma allowlist idêntica à da camada Rust.
 */
import { type ChildProcessWithoutNullStreams, spawn } from "node:child_process";
import { randomUUID } from "node:crypto";
import { createReadStream, existsSync, mkdirSync, statSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { basename, extname, isAbsolute, join, resolve } from "node:path";
import { createInterface } from "node:readline";
import type { Plugin, ViteDevServer } from "vite";

const ALLOWED_METHODS = new Set([
  "engine.info",
  "workspace.set",
  "dataset.inspect",
  "dataset.import",
  "dataset.list",
  "dataset.rows",
  "dataset.suggest",
  "recon.run",
  "recon.list",
  "recon.get",
  "recon.groups",
  "recon.group",
  "recon.decide",
  "export.run",
  "export.list",
  "dashboard.summary",
  "history.list",
  "demo.load",
  "demo.reset",
  "ai.status",
  "ai.settings.update",
  "ai.settings.reset",
  "ai.model.load",
  "ai.model.unload",
  "ai.benchmark",
  "ai.chat",
  "ai.plan",
  "ai.action.run",
  "ai.dataset.insights",
  "ai.conversation.list",
  "ai.conversation.get",
  "ai.conversation.rename",
  "ai.conversation.delete",
  "ai.history.clear",
  "ai.document.add",
  "ai.document.list",
  "ai.document.remove",
]);
const DOC_EXT = new Set([".pdf", ".txt", ".csv", ".tsv", ".xlsx"]);
const INPUT_EXT = new Set([".csv", ".tsv", ".txt", ".xlsx"]);
const OUTPUT_EXT = new Set([".xlsx", ".pdf", ".csv"]);
const MAX_UPLOAD = 200 * 1024 * 1024;

export function engineBridge(options: { root: string }): Plugin {
  const root = options.root;
  // Testes E2E usam uma pasta própria e descartável (FINDESK_DEV_DATA_DIR, caminho absoluto).
  const override = process.env.FINDESK_DEV_DATA_DIR;
  const base = override && isAbsolute(override) ? override : join(tmpdir(), "findesk-dev");
  const dataDir = join(base, "data");
  const uploads = join(base, "uploads");
  const exportsDir = join(base, "exports");
  const tokens = new Map<string, { path: string; kind: "input" | "output" | "document" }>();
  let child: ChildProcessWithoutNullStreams | null = null;
  let ready = false;
  let server: ViteDevServer | null = null;

  const broadcast = (payload: unknown) => server?.ws.send({ type: "custom", event: "findesk:event", data: payload });

  function start() {
    mkdirSync(dataDir, { recursive: true });
    const python = join(root, "engine", ".venv", process.platform === "win32" ? "Scripts/python.exe" : "bin/python");
    if (!existsSync(python)) {
      broadcast({ type: "bridge", status: "unavailable", reason: "python_venv_missing" });
      return;
    }
    child = spawn(python, ["-m", "findesk", "--data-dir", dataDir], {
      cwd: join(root, "engine"),
      shell: false,
      windowsHide: true,
      env: { ...process.env, PYTHONIOENCODING: "utf-8", PYTHONUTF8: "1" },
    });
    const rl = createInterface({ input: child.stdout });
    rl.on("line", (line) => {
      try {
        const msg = JSON.parse(line) as { type?: string };
        if (msg.type === "ready") {
          ready = true;
          broadcast({ type: "bridge", status: "ready" });
        }
        broadcast(msg);
      } catch {
        /* linha inválida do motor: ignorada */
      }
    });
    child.stderr.on("data", (d: Buffer) => server?.config.logger.warn(`[engine] ${d.toString().trim()}`));
    child.on("exit", (code) => {
      ready = false;
      child = null;
      broadcast({ type: "bridge", status: "crashed", code });
    });
  }

  function rewrite(method: string, params: Record<string, unknown>): Record<string, unknown> {
    const out = { ...params };
    if ("file" in out) {
      const t = tokens.get(String(out.file));
      const expected = method === "export.run" ? "output" : method === "ai.document.add" ? "document" : "input";
      if (!t || t.kind !== expected) throw new Error("invalid_token");
      out.path = t.path;
      delete out.file;
    }
    return out;
  }

  return {
    name: "findesk-engine-bridge",
    apply: "serve",
    configureServer(s) {
      server = s;
      mkdirSync(uploads, { recursive: true });
      mkdirSync(exportsDir, { recursive: true });
      start();

      s.ws.on("findesk:call", (data: { id: string; method: string; params?: Record<string, unknown>; ws?: unknown }) => {
        if (data.method === "$restart") {
          if (!child) start();
          return;
        }
        if (data.method !== "$cancel" && !ALLOWED_METHODS.has(data.method)) {
          broadcast({ v: 1, type: "result", id: data.id, ok: false, error: { code: "unknown_method", message: "Operação não permitida." } });
          return;
        }
        if (!child || !ready) {
          broadcast({ v: 1, type: "result", id: data.id, ok: false, error: { code: "engine_unavailable", message: "O motor de processamento não está disponível." } });
          return;
        }
        let params: Record<string, unknown>;
        try {
          params = rewrite(data.method, data.params ?? {});
        } catch {
          broadcast({ v: 1, type: "result", id: data.id, ok: false, error: { code: "invalid_token", message: "Arquivo não autorizado. Selecione-o novamente." } });
          return;
        }
        const envelope: Record<string, unknown> = { v: 1, id: data.id, method: data.method, params };
        if (data.ws === "personal" || data.ws === "demo") envelope.ws = data.ws;
        child.stdin.write(JSON.stringify(envelope) + "\n");
      });
      s.ws.on("findesk:status", () => broadcast({ type: "bridge", status: ready ? "ready" : child ? "starting" : "crashed" }));

      // Upload explícito (equivalente ao diálogo nativo do Tauri)
      s.middlewares.use("/__findesk/upload", (req, res) => {
        if (req.method !== "POST") return void res.writeHead(405).end();
        const name = basename(decodeURIComponent(String(req.headers["x-file-name"] ?? "arquivo")));
        const purpose = req.headers["x-purpose"] === "document" ? "document" : "input";
        if (!(purpose === "document" ? DOC_EXT : INPUT_EXT).has(extname(name).toLowerCase())) return void res.writeHead(415).end();
        const chunks: Buffer[] = [];
        let size = 0;
        req.on("data", (c: Buffer) => {
          size += c.length;
          if (size > MAX_UPLOAD) req.destroy();
          else chunks.push(c);
        });
        req.on("end", () => {
          const dir = join(uploads, randomUUID());
          mkdirSync(dir);
          const path = join(dir, name);
          writeFileSync(path, Buffer.concat(chunks));
          const token = randomUUID();
          tokens.set(token, { path, kind: purpose });
          res.setHeader("content-type", "application/json");
          res.end(JSON.stringify({ token, name, size }));
        });
      });
      s.middlewares.use("/__findesk/output", (req, res) => {
        const url = new URL(req.url ?? "", "http://x");
        const name = basename(url.searchParams.get("name") ?? "relatorio.xlsx");
        if (!OUTPUT_EXT.has(extname(name).toLowerCase())) return void res.writeHead(415).end();
        const dir = join(exportsDir, randomUUID());
        mkdirSync(dir);
        const token = randomUUID();
        tokens.set(token, { path: join(dir, name), kind: "output" });
        res.setHeader("content-type", "application/json");
        res.end(JSON.stringify({ token, name }));
      });
      s.middlewares.use("/__findesk/download", (req, res) => {
        const token = (req.url ?? "").replace(/^\//, "");
        const t = tokens.get(token);
        if (!t || t.kind !== "output" || !existsSync(t.path) || !resolve(t.path).startsWith(resolve(exportsDir))) {
          return void res.writeHead(404).end();
        }
        res.setHeader("content-disposition", `attachment; filename*=UTF-8''${encodeURIComponent(basename(t.path))}`);
        res.setHeader("content-length", String(statSync(t.path).size));
        createReadStream(t.path).pipe(res);
      });
    },
    closeBundle() {
      child?.kill();
    },
  };
}
