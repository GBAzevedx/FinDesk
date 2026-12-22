import reactHooks from "eslint-plugin-react-hooks";
import tseslint from "typescript-eslint";

export default tseslint.config(
  { ignores: ["dist", "node_modules", "engine", "src-tauri", "test-results", "playwright-report", "docs"] },
  {
    files: ["**/*.{ts,tsx}"],
    extends: [...tseslint.configs.recommended],
    plugins: { "react-hooks": reactHooks },
    rules: {
      "react-hooks/rules-of-hooks": "error",
      "react-hooks/exhaustive-deps": "warn",
      "@typescript-eslint/no-unused-vars": ["error", { argsIgnorePattern: "^_" }],
      // Segurança: nada de eval/Function dinâmicos no frontend.
      "no-eval": "error",
      "no-implied-eval": "error",
      "no-new-func": "error",
      // Proíbe diálogos nativos (a UI usa componentes próprios e acessíveis).
      "no-restricted-globals": [
        "error",
        { name: "alert", message: "Use o Toaster/Dialog do FinDesk." },
        { name: "confirm", message: "Use o Dialog do FinDesk." },
        { name: "prompt", message: "Use o Dialog do FinDesk." },
      ],
      "no-restricted-properties": [
        "error",
        { object: "window", property: "alert", message: "Use o Toaster/Dialog do FinDesk." },
        { object: "window", property: "confirm", message: "Use o Dialog do FinDesk." },
        { object: "window", property: "prompt", message: "Use o Dialog do FinDesk." },
      ],
    },
  },
);
