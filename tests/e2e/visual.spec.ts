import { mkdirSync, writeFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import AxeBuilder from "@axe-core/playwright";
import type { Page } from "@playwright/test";
import { expect, test } from "./fixtures";

/**
 * Auditoria visual: 7 resoluções × 2 temas × telas principais, com dados
 * fictícios da demonstração. Para cada captura verifica automaticamente:
 *  - ausência de rolagem horizontal do documento;
 *  - nenhum elemento visível ultrapassando a viewport (fora de áreas roláveis);
 *  - erros de console.
 * O axe-core roda em 1366×768 nos dois temas.
 * Capturas: qa/screenshots/<tema>/<LxA>-<tela>.jpg (fora do Git).
 */

const RESOLUTIONS: [number, number][] = [
  [1024, 768],
  [1280, 720],
  [1366, 768],
  [1440, 900],
  [1536, 864],
  [1920, 1080],
  [2560, 1440],
];
const THEMES = ["light", "dark"] as const;
const OUT = fileURLToPath(new URL("../../qa/", import.meta.url));

interface Finding {
  theme: string;
  size: string;
  screen: string;
  problem: string;
}
const findings: Finding[] = [];
const axeResults: { theme: string; screen: string; violations: { id: string; impact: string | null | undefined; nodes: number; samples: string[] }[] }[] = [];

test.describe.configure({ mode: "serial" });

async function open(page: Page, theme: string) {
  await page.addInitScript((t) => localStorage.setItem("findesk.prefs.v1", JSON.stringify({ theme: t, sidebarCollapsed: false })), theme);
  await page.goto("/");
  await expect(page.getByRole("status", { name: "Processamento local ativo" })).toBeVisible();
  await page.evaluate(async () => {
    const w = await import(String("/src/services/workspace.ts"));
    await w.switchWorkspace("demo");
  });
  await expect(page.getByText("Ambiente de demonstração — dados fictícios")).toBeVisible();
}

async function go(page: Page, pageId: string, params: Record<string, string> = {}) {
  await page.evaluate(
    async ([p, q]) => {
      const u = await import(String("/src/stores/ui.ts"));
      u.useUi.getState().navigate(p as never, q as Record<string, string>);
    },
    [pageId, params] as const,
  );
  await page.waitForTimeout(150);
  await expect(page.locator('[aria-busy="true"]')).toHaveCount(0);
  await page.waitForLoadState("networkidle");
  await page.waitForTimeout(400);
}

async function overflowProblems(page: Page): Promise<string[]> {
  return page.evaluate(() => {
    const out: string[] = [];
    const vw = window.innerWidth;
    if (document.documentElement.scrollWidth > vw + 1) out.push(`rolagem horizontal do documento (${document.documentElement.scrollWidth}px > ${vw}px)`);
    // Valor em dinheiro cortado com reticências (pode ser lido errado).
    for (const el of Array.from(document.querySelectorAll("main *"))) {
      if (el.children.length === 0 && /R\$/.test(el.textContent ?? "") && el.scrollWidth > el.clientWidth + 1) out.push(`valor em R$ cortado: "${(el.textContent ?? "").trim().slice(0, 40)}"`);
    }
    // Conteúdo deslocado dentro de uma área sem barra de rolagem (ex.: scrollIntoView no layout raiz).
    if (window.scrollY > 0) out.push(`documento rolado verticalmente (${window.scrollY}px)`);
    for (const el of Array.from(document.body.querySelectorAll("*"))) {
      const oy = getComputedStyle(el).overflowY;
      if ((oy === "hidden" || oy === "clip") && el.scrollTop > 0) out.push(`área sem rolagem deslocada ${el.scrollTop}px: ${el.tagName.toLowerCase()}.${String(el.className).split(" ").slice(0, 3).join(".")}`);
    }
    const clippedByScroller = (el: Element): boolean => {
      for (let p = el.parentElement; p; p = p.parentElement) {
        const ox = getComputedStyle(p).overflowX;
        if (ox === "auto" || ox === "scroll" || ox === "hidden" || ox === "clip") return true;
      }
      return false;
    };
    for (const el of Array.from(document.body.querySelectorAll("*"))) {
      const r = el.getBoundingClientRect();
      if (r.width === 0 || r.height === 0) continue;
      const cs = getComputedStyle(el);
      if (cs.visibility === "hidden" || cs.position === "fixed") continue;
      if ((r.right > vw + 1 || r.left < -1) && !clippedByScroller(el)) {
        const label = (el.getAttribute("aria-label") ?? el.textContent ?? "").trim().slice(0, 40);
        out.push(`elemento fora da viewport: <${el.tagName.toLowerCase()}> "${label}" (${Math.round(r.left)}–${Math.round(r.right)}px)`);
        if (out.length > 5) break;
      }
    }
    return out;
  });
}

test("carregar demonstração (1.000 pagamentos)", async ({ page }) => {
  await open(page, "light");
  await go(page, "settings", { section: "dados" });
  await page.getByRole("button", { name: "Carregar demonstração" }).click();
  await expect(page.getByText(/Demonstração (carregada|restaurada)|já está carregada/)).toBeVisible({ timeout: 60_000 });
});

for (const theme of THEMES) {
  test(`capturas — tema ${theme}`, async ({ page }) => {
    const errors: string[] = [];
    page.on("console", (m) => m.type() === "error" && errors.push(m.text()));
    page.on("pageerror", (e) => errors.push(e.message));
    await open(page, theme);
    const runId = await page.evaluate(async () => {
      const c = await import(String("/src/services/engine/client.ts"));
      const runs = (await c.call("recon.list")) as { id: number }[];
      return String(runs[0]!.id);
    });
    const datasetId = await page.evaluate(async () => {
      const c = await import(String("/src/services/engine/client.ts"));
      const ds = (await c.call("dataset.list")) as { id: number }[];
      return String(ds[0]!.id);
    });

    const screens: { id: string; page: string; params?: Record<string, string>; after?: (p: Page) => Promise<void> }[] = [
      {
        id: "visao-geral",
        page: "dashboard",
        after: async (p) => {
          // Regressão (fuso): a execução recém-criada precisa aparecer no período de 30 dias.
          await expect(p.getByRole("main")).not.toContainText("Sem conciliações no período");
          // Regressão (app desktop): o gráfico precisa renderizar com Object.prototype congelado.
          await expect(p.getByRole("img", { name: /Gráfico de barras do valor conciliado/ }).locator("svg path").first()).toBeVisible();
        },
      },
      { id: "planilhas", page: "spreadsheets", params: { dataset: datasetId } },
      { id: "conciliacao-lista", page: "reconciliation" },
      {
        id: "conciliacao-resultado",
        page: "reconciliation",
        params: { run: runId },
        after: async (p) => {
          await p.getByRole("table", { name: "Resultados da conciliação" }).getByRole("row").nth(3).click();
          await p.waitForTimeout(400);
        },
      },
      { id: "nova-conciliacao", page: "reconciliation", params: { view: "new" } },
      { id: "relatorios", page: "reports" },
      { id: "historico", page: "history" },
      { id: "configuracoes", page: "settings" },
      { id: "configuracoes-dados", page: "settings", params: { section: "dados" } },
      { id: "configuracoes-ia", page: "settings", params: { section: "ai" } },
      { id: "configuracoes-privacidade", page: "settings", params: { section: "privacidade" } },
      { id: "automacoes", page: "automations" },
      { id: "documentos", page: "documents" },
      { id: "transacoes", page: "transactions" },
      { id: "despesas", page: "expenses" },
      { id: "beneficios", page: "benefits" },
      { id: "configuracoes-backup", page: "settings", params: { section: "backup" } },
    ];

    for (const [w, h] of RESOLUTIONS) {
      await page.setViewportSize({ width: w, height: h });
      for (const s of screens) {
        await go(page, s.page, s.params ?? {});
        if (s.after) await s.after(page);
        const size = `${w}x${h}`;
        for (const problem of await overflowProblems(page)) findings.push({ theme, size, screen: s.id, problem });
        const dir = `${OUT}screenshots/${theme}`;
        mkdirSync(dir, { recursive: true });
        await page.screenshot({ path: `${dir}/${size}-${s.id}.jpg`, type: "jpeg", quality: 72 });
        if (w === 1366) {
          const axe = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21aa"]).analyze();
          axeResults.push({
            theme,
            screen: s.id,
            violations: axe.violations.map((v) => ({
              id: v.id,
              impact: v.impact,
              nodes: v.nodes.length,
              samples: v.nodes.slice(0, 4).map((n) => `${n.target.join(" ")} :: ${(n.any[0]?.message ?? n.failureSummary ?? "").slice(0, 160)}`),
            })),
          });
        }
      }
    }
    for (const e of errors) findings.push({ theme, size: "-", screen: "-", problem: `console: ${e.slice(0, 160)}` });
  });
}

test.afterAll(() => {
  mkdirSync(OUT, { recursive: true });
  writeFileSync(`${OUT}visual-report.json`, JSON.stringify({ generatedAt: new Date().toISOString(), findings, axe: axeResults }, null, 2));
});
