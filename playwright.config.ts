import { tmpdir } from "node:os";
import { join } from "node:path";
import { defineConfig, devices } from "@playwright/test";

// Pasta de dados isolada e descartável: os testes nunca tocam dados do usuário.
const dataDir = join(tmpdir(), `findesk-e2e-${Date.now()}`);

export default defineConfig({
  testDir: "tests/e2e",
  timeout: 120_000,
  expect: { timeout: 15_000 },
  fullyParallel: false,
  workers: 1,
  reporter: [["list"]],
  use: {
    baseURL: "http://127.0.0.1:1421",
    ...devices["Desktop Chrome"],
    locale: "pt-BR",
    timezoneId: "America/Sao_Paulo",
    trace: "off",
  },
  webServer: {
    command: "npx vite --port 1421 --strictPort --bypass-lock",
    url: "http://127.0.0.1:1421",
    reuseExistingServer: false,
    timeout: 60_000,
    env: { FINDESK_DEV_DATA_DIR: dataDir },
  },
});
