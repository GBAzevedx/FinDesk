// Roda o pytest do motor com o Python do ambiente virtual, sem depender do shell (cmd/bash).
import { spawnSync } from "node:child_process";
import { existsSync } from "node:fs";
import { join } from "node:path";

const engine = join(import.meta.dirname, "..", "engine");
const python = join(engine, ".venv", process.platform === "win32" ? "Scripts/python.exe" : "bin/python");
if (!existsSync(python)) {
  console.error("Ambiente do motor não encontrado. Crie engine/.venv e instale engine/requirements-dev.txt.");
  process.exit(1);
}
const r = spawnSync(python, ["-m", "pytest", ...process.argv.slice(2)], { cwd: engine, stdio: "inherit" });
process.exit(r.status ?? 1);
