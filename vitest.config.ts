import { fileURLToPath } from "node:url";
import { defineConfig } from "vitest/config";

// Configuração própria: os testes unitários não carregam a ponte do motor (que inicia o Python).
const root = fileURLToPath(new URL(".", import.meta.url));

export default defineConfig({
  resolve: { alias: { "@": `${root}src` } },
  test: {
    include: ["src/**/*.test.ts", "src/**/*.test.tsx"],
    environment: "node",
    env: { TZ: "America/Sao_Paulo" },
  },
});
