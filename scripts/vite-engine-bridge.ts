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
import { createReadStream, existsSync, mkdirSync, readFileSync, readdirSync, statSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { basename, dirname, extname, isAbsolute, join, resolve } from "node:path";
import { createInterface } from "node:readline";
import type { Plugin, ViteDevServer } from "vite";

/**
 * Allowlist lida dos próprios arquivos do protocolo (methods.py e m_<modulo>.py), do mesmo jeito
 * que o teste do Rust confere `src-tauri/src/allow`. Assim as três listas nunca divergem.
 */
function loadAllowedMethods(root: string): Set<string> {
  const dir = join(root, "engine", "findesk", "protocol");
  const files = ["methods.py", ...readdirSync(dir).filter((f) => /^m_[a-z_]+\.py$/.test(f))];
  const out = new Set<string>();
  for (const f of files) {
    const src = readFileSync(join(dir, f), "utf-8");
    const start = src.indexOf("METHODS: dict[str, Method] = {");
    if (start < 0) continue;
    const block = src.slice(start, src.indexOf("\n}", start));
    for (const m of block.matchAll(/^ {4}"([a-z0-9_.]+)"/gm)) out.add(m[1]);
  }
  return out;
}
const DOC_EXT = new Set([".pdf", ".txt", ".csv", ".tsv", ".xlsx"]);
const INPUT_EXT = new Set([".csv", ".tsv", ".txt", ".xlsx"]);
const OUTPUT_EXT = new Set([".xlsx", ".pdf", ".csv", ".zip"]);
const SOURCE_EXT = new Set([".csv", ".tsv", ".txt", ".xlsx", ".pdf", ".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp"]);
const RESERVED_PATH_KEYS = ["path", "paths", "out_path", "out_dir_path", "folder_path"];
const MAX_FILES_PER_CALL = 200;
type TokenKind = "input" | "output" | "document" | "source" | "outdir";
const MAX_UPLOAD = 200 * 1024 * 1024;

export function engineBridge(options: { root: string }): Plugin {
  const root = options.root;
  // Testes E2E usam uma pasta própria e descartável (FINDESK_DEV_DATA_DIR, caminho absoluto).
  const override = process.env.FINDESK_DEV_DATA_DIR;
  const base = override && isAbsolute(override) ? override : join(tmpdir(), "findesk-dev");
  const dataDir = join(base, "data");
  const uploads = join(base, "uploads");
  const exportsDir = join(base, "exports");
  const tokens = new Map<string, { path: string; kind: TokenKind }>();
  const ALLOWED_METHODS = loadAllowedMethods(root);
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
    if (RESERVED_PATH_KEYS.some((k) => k in out)) throw new Error("invalid_params");
    const get = (tok: unknown, kinds: TokenKind[]) => {
      const t = typeof tok === "string" ? tokens.get(tok) : undefined;
      if (!t || !kinds.includes(t.kind)) throw new Error("invalid_token");
      return t.path;
    };
    if ("file" in out) {
      const kinds: TokenKind[] = method === "export.run" ? ["output"] : method === "ai.document.add" ? ["document"] : ["input", "source"];
      out.path = get(out.file, kinds);
      delete out.file;
    }
    if ("files" in out) {
      const list = out.files;
      if (!Array.isArray(list) || list.length === 0 || list.length > MAX_FILES_PER_CALL) throw new Error("invalid_token");
      out.paths = list.map((t) => get(t, ["input", "source"]));
      delete out.files;
    }
    if ("out_file" in out) {
      out.out_path = get(out.out_file, ["output"]);
      delete out.out_file;
    }
    if ("out_dir" in out) {
      out.out_dir_path = get(out.out_dir, ["outdir"]);
      delete out.out_dir;
    }
    // Pastas autorizadas para leitura só existem no app desktop (diálogo nativo).
    if ("folder" in out) throw new Error("invalid_token");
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
        } catch (e) {
          const bad = e instanceof Error && e.message === "invalid_params";
          broadcast({
            v: 1,
            type: "result",
            id: data.id,
            ok: false,
            error: bad
              ? { code: "invalid_params", message: "Caminhos de arquivo não são aceitos da interface." }
              : { code: "invalid_token", message: "Arquivo não autorizado. Selecione-o novamente." },
          });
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
        const h = req.headers["x-purpose"];
        const purpose: TokenKind = h === "document" ? "document" : h === "source" ? "source" : "input";
        const allowed = purpose === "document" ? DOC_EXT : purpose === "source" ? SOURCE_EXT : INPUT_EXT;
        if (!allowed.has(extname(name).toLowerCase())) return void res.writeHead(415).end();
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
      // Pasta de saída (equivalente ao diálogo "escolher pasta" do Tauri): uma pasta nova em exports/.
      s.middlewares.use("/__findesk/outdir", (_req, res) => {
        const dir = join(exportsDir, randomUUID());
        mkdirSync(dir);
        const token = randomUUID();
        tokens.set(token, { path: dir, kind: "outdir" });
        res.setHeader("content-type", "application/json");
        res.end(JSON.stringify({ token, name: "Downloads" }));
      });
      // Arquivo gravado pelo motor dentro de uma pasta de saída: somente filhos diretos da pasta.
      s.middlewares.use("/__findesk/download-dir", (req, res) => {
        const [token, rawName] = (req.url ?? "").replace(/^\//, "").split("/");
        const t = token ? tokens.get(token) : undefined;
        const name = basename(decodeURIComponent(rawName ?? ""));
        const file = t ? join(t.path, name) : "";
        if (!t || t.kind !== "outdir" || !name || dirname(resolve(file)) !== resolve(t.path) || !existsSync(file) || !statSync(file).isFile()) {
          return void res.writeHead(404).end();
        }
        res.setHeader("content-disposition", `attachment; filename*=UTF-8''${encodeURIComponent(name)}`);
        res.setHeader("content-length", String(statSync(file).size));
        createReadStream(file).pipe(res);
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
