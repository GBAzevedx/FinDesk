import { describe, expect, it } from "vitest";
import { guessMapping } from "@/features/expenses/logic";
import { BENEFIT_FIELD_SYNONYMS, BENEFIT_STATUS, BENEFIT_STATUS_ORDER, buildBenefitMapping, IMPORT_KIND, INCONSISTENT_STATUSES, isValidCompetence, okShareBps, validateBatchForm } from "./logic";

describe("situações da conferência", () => {
  it("cobre as 7 situações do motor, com ok fora das inconsistências", () => {
    expect([...BENEFIT_STATUS_ORDER].sort()).toEqual(Object.keys(BENEFIT_STATUS).sort());
    expect(BENEFIT_STATUS_ORDER).toHaveLength(7);
    expect(INCONSISTENT_STATUSES).not.toContain("ok");
    expect(INCONSISTENT_STATUSES).toHaveLength(6);
  });
});

describe("competência e lote", () => {
  it("valida aaaa-mm", () => {
    expect(isValidCompetence("2026-03")).toBe(true);
    expect(isValidCompetence("2026-13")).toBe(false);
    expect(isValidCompetence("26-03")).toBe(false);
    expect(isValidCompetence("2026-3")).toBe(false);
  });
  it("valida o formulário do lote", () => {
    expect(validateBatchForm("2026-03", "VR")).toEqual({});
    expect(validateBatchForm("2026-00", " ")).toEqual({ competence: expect.any(String), name: expect.any(String) });
    expect(validateBatchForm("2026-03", "x".repeat(121)).name).toBeDefined();
  });
});

describe("buildBenefitMapping", () => {
  it("exige os campos obrigatórios do tipo", () => {
    expect(buildBenefitMapping("expected", { ident: "CPF" })).toBeNull();
    expect(buildBenefitMapping("beneficiaries", {})).toBeNull();
  });
  it("vazio vira null e só envia campos do tipo", () => {
    expect(buildBenefitMapping("expected", { ident: "CPF", amount: "Valor", category: "", name: "Nome" })).toEqual({ ident: "CPF", amount: "Valor", category: null });
    expect(buildBenefitMapping("beneficiaries", { ident: "Matrícula", name: "Nome" })).toEqual({ ident: "Matrícula", name: "Nome", department: null });
    const credits = buildBenefitMapping("credits", { ident: "CPF", amount: "Valor", date: "Data" });
    expect(Object.keys(credits ?? {}).sort()).toEqual(["amount", "category", "date", "ident", "reference"]);
  });
  it("previstos e créditos exigem lote; beneficiários não", () => {
    expect(IMPORT_KIND.beneficiaries.needsBatch).toBe(false);
    expect(IMPORT_KIND.expected.needsBatch).toBe(true);
    expect(IMPORT_KIND.credits.needsBatch).toBe(true);
  });
  it("sugere colunas típicas de arquivo de benefícios", () => {
    expect(guessMapping(["CPF", "Nome do colaborador", "Lotação", "Valor crédito", "Benefício"], BENEFIT_FIELD_SYNONYMS)).toMatchObject({ ident: "CPF", name: "Nome do colaborador", department: "Lotação", amount: "Valor crédito", category: "Benefício" });
  });
});

describe("okShareBps", () => {
  it("percentual inteiro de chaves conferidas", () => {
    expect(okShareBps(758, 37)).toBe(9512);
    expect(okShareBps(10, 0)).toBe(10000);
    expect(okShareBps(0, 0)).toBeNull();
  });
});
