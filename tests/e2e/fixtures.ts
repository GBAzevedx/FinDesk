import { test as base } from "@playwright/test";

export { expect } from "@playwright/test";

/**
 * Reproduz o app desktop: o Tauri roda com `freezePrototype: true` (Object.prototype congelado antes
 * de qualquer script). Sem isto, bibliotecas que escrevem em protótipos passam no navegador e
 * quebram só no WebView2 — foi assim que um gráfico apagou a Visão geral no app empacotado.
 */
export const test = base.extend({
  page: async ({ page }, provide) => {
    await page.addInitScript(() => Object.freeze(Object.prototype));
    await provide(page);
  },
});
