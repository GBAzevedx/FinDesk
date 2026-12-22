import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { fileURLToPath } from "node:url";
import { defineConfig } from "vite";
import { engineBridge } from "./scripts/vite-engine-bridge.ts";

const root = fileURLToPath(new URL(".", import.meta.url));
// Quando executado pelo Tauri (`tauri dev`), o app usa a ponte nativa em Rust.
const insideTauri = Boolean(process.env.TAURI_ENV_PLATFORM);

export default defineConfig({
  plugins: [react(), tailwindcss(), ...(insideTauri ? [] : [engineBridge({ root })])],
  resolve: { alias: { "@": `${root}src` } },
  clearScreen: false,
  server: {
    host: "127.0.0.1",
    port: 1420,
    strictPort: true,
    watch: { ignored: ["**/src-tauri/**", "**/engine/**"] },
  },
  build: {
    target: "es2022",
    sourcemap: false,
    chunkSizeWarningLimit: 700,
  },
});
