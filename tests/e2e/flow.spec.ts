import { fileURLToPath } from "node:url";
import type { Page } from "@playwright/test";
import { expect, test } from "./fixtures";

/**
 * Fluxo vertical completo contra o motor Python REAL (dev bridge), em uma
 * pasta de dados descartável. Inclui o exemplo obrigatório A–D.
 */

const FIXTURES = fileURLToPath(new URL("../../fixtures/synthetic/", import.meta.url));
const consoleErrors: string[] = [];

test.describe.configure({ mode: "serial" });

async function openApp(page: Page) {
  page.on("console", (m) => {
    if (m.type() === "error") consoleErrors.push(m.text());
  });
  page.on("pageerror", (e) => consoleErrors.push(e.message));
  await page.goto("/");
  await expect(page.getByRole("status", { name: "Processamento local ativo" })).toBeVisible();
}

async function importFile(page: Page, name: string) {
  await page.getByRole("button", { name: "Importar planilha" }).first().click();
  await page.getByTestId("import-file-input").setInputFiles(FIXTURES + name);
  await page.getByRole("button", { name: /^Importar \d+ linhas$/ }).click();
  await expect(page.getByRole("heading", { name: "Importação concluída" })).toBeVisible();
  await page.getByRole("button", { name: "Fechar" }).click();
}

test("ambiente pessoal: importar, conciliar A–D, decidir, exportar e histórico", async ({ page }) => {
  await openApp(page);
  // Primeiro acesso: sem dados fictícios e sem banner de demonstração.
  await expect(page.getByRole("heading", { name: "Comece importando suas planilhas" })).toBeVisible();
  await expect(page.getByText("Ambiente de demonstração — dados fictícios")).toHaveCount(0);

  await importFile(page, "exemplo_pagamentos.csv");
  await importFile(page, "exemplo_repasses.csv");

  await page.getByRole("button", { name: "Nova conciliação" }).first().click();
  await page.getByLabel("Fonte de referência").selectOption({ label: "exemplo_pagamentos · 4 linhas" });
  await page.getByLabel("Fonte de confirmação").selectOption({ label: "exemplo_repasses · 4 linhas" });
  // O mapeamento sugerido precisa vir preenchido (taxa por coluna inclusive).
  await expect(page.getByLabel("Regra de taxa")).toHaveValue("column");
  await page.getByRole("button", { name: "Executar conciliação" }).click();

  const table = page.getByRole("table", { name: "Resultados da conciliação" });
  await expect(table).toBeVisible();
  const row = (key: string) => table.getByRole("row").filter({ has: page.getByRole("cell", { name: key, exact: true }) });
  await expect(row("A")).toContainText("Conciliado");
  await expect(row("A")).toContainText("R$ 98,00");
  await expect(row("B")).toContainText("Divergência de valor");
  await expect(row("B")).toContainText("-R$ 10,00");
  await expect(row("C")).toContainText("Pendente");
  await expect(row("D")).toContainText("Registro duplicado");

  // Decisão manual com justificativa obrigatória (trilha de auditoria).
  await row("B").click();
  const panel = page.getByRole("complementary", { name: /Detalhes do registro/ });
  await expect(panel).toContainText("R$ 240,00");
  await panel.getByRole("button", { name: "Aceitar" }).click();
  const dialog = page.getByRole("dialog", { name: "Aceitar como conciliado" });
  await dialog.getByRole("button", { name: "Aceitar" }).click();
  await expect(dialog).toContainText(/justificativa/i); // vazio é recusado
  await dialog.getByLabel("Justificativa *").fill("Diferença de R$ 10,00 confirmada como tarifa avulsa no extrato fictício.");
  await dialog.getByRole("button", { name: "Aceitar" }).click();
  await expect(dialog).toBeHidden();
  await expect(row("B")).toContainText("Conciliado");
  await expect(panel).toContainText("tarifa avulsa");

  // Exportação XLSX (arquivo novo, validado após a gravação).
  await page.getByRole("button", { name: "Exportar" }).click();
  await page.getByRole("menuitem", { name: /Excel \(XLSX\)/ }).click();
  await expect(page.getByText("XLSX gerado e validado")).toBeVisible();

  await page.getByRole("button", { name: "Histórico", exact: true }).click();
  const history = page.getByRole("main");
  await expect(history).toContainText("Revisão manual de 1 registro(s)");
  await expect(history).toContainText("Relatório XLSX");
  await expect(history).toContainText("Importação de exemplo_pagamentos.csv");
});

test("demonstração isolada: banner, carga fictícia e separação dos dados pessoais", async ({ page }) => {
  await openApp(page);
  await page.getByRole("button", { name: "Configurações" }).click();
  await page.getByRole("button", { name: /Demonstração Dados fictícios/ }).click();
  await expect(page.getByText("Ambiente de demonstração — dados fictícios")).toBeVisible();

  await page.getByRole("navigation", { name: "Seções das configurações" }).getByRole("button", { name: "Dados e demonstração" }).click();
  await page.getByRole("button", { name: "Carregar demonstração" }).click();
  await expect(page.getByText("Demonstração carregada")).toBeVisible({ timeout: 60_000 });

  await page.getByRole("button", { name: "Conciliação", exact: true }).click();
  await expect(page.getByRole("main")).toContainText("Pagamentos × Repasses (demonstração)");
  await expect(page.getByRole("main")).not.toContainText("exemplo_pagamentos × exemplo_repasses");

  // Restaurar pede confirmação em diálogo próprio (sem confirm nativo) e não afeta o pessoal.
  await page.getByRole("button", { name: "Configurações" }).click();
  await page.getByRole("navigation", { name: "Seções das configurações" }).getByRole("button", { name: "Dados e demonstração" }).click();
  await page.getByRole("button", { name: "Restaurar demonstração" }).click();
  await page.getByRole("dialog", { name: "Restaurar demonstração?" }).getByRole("button", { name: "Restaurar" }).click();
  await expect(page.getByText("Demonstração restaurada")).toBeVisible({ timeout: 60_000 });

  await page.getByRole("button", { name: "Voltar ao ambiente pessoal" }).click();
  await expect(page.getByText("Ambiente de demonstração — dados fictícios")).toHaveCount(0);
  await page.getByRole("button", { name: "Conciliação", exact: true }).click();
  await expect(page.getByRole("main")).toContainText("exemplo_pagamentos × exemplo_repasses");
  await expect(page.getByRole("main")).not.toContainText("(demonstração)");
});

test("sem erros de console durante os fluxos", () => {
  const relevant = consoleErrors.filter((e) => !/Download the React DevTools/.test(e));
  expect(relevant).toEqual([]);
});
