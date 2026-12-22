import { describe, expect, it } from "vitest";
import {
  centsToInput,
  EXPENSE_FIELD_SYNONYMS,
  EXPENSE_STATUS,
  EXPENSE_STATUS_ORDER,
  formatBps,
  formatMonth,
  guessMapping,
  isValidIsoDate,
  monthRange,
  normalizeHeader,
  parseSignedCents,
  safeFileName,
  shiftMonth,
  validateExpenseForm,
  type ExpenseFormValues,
} from "./logic";

const base: ExpenseFormValues = {
  expense_date: "2026-03-15",
  description: "  Táxi aeroporto ",
  amount: "1.234,56",
  category_id: "3",
  cost_center_id: "",
  department_id: "7",
  owner_id: "",
  supplier: " Cooperativa ",
  payment_method: "Pix",
  status: "pending",
  notes: "",
};

describe("parseSignedCents / centsToInput", () => {
  it("converte texto BR em centavos inteiros, com sinal opcional", () => {
    expect(parseSignedCents("1.234,56")).toBe(123456);
    expect(parseSignedCents("-45,90")).toBe(-4590);
    expect(parseSignedCents("- 0,01")).toBe(-1);
    expect(parseSignedCents("10")).toBe(1000);
  });
  it("rejeita vazio e formatos ambíguos ou inválidos", () => {
    for (const t of ["", "-", "1,234.56", "12,345", "abc", "1.23"]) expect(parseSignedCents(t)).toBeNull();
  });
  it("ida e volta sem perda", () => {
    for (const c of [1, 99, 100, 123456, -4590, 987654321, -1]) expect(parseSignedCents(centsToInput(c))).toBe(c);
  });
});

describe("formatBps", () => {
  it("sem base nunca vira 0% nem crescimento inventado", () => {
    expect(formatBps(null)).toBe("sem base");
    expect(formatBps(undefined)).toBe("sem base");
  });
  it("formata pontos-base com sinal", () => {
    expect(formatBps(1234)).toBe("12,34%");
    expect(formatBps(-5)).toBe("-0,05%");
    expect(formatBps(250, { sign: true })).toBe("+2,50%");
    expect(formatBps(0, { sign: true })).toBe("0,00%");
    expect(formatBps(1234567)).toBe("12.345,67%");
  });
});

describe("meses e datas", () => {
  it("desloca meses atravessando anos", () => {
    expect(shiftMonth("2026-01", -1)).toBe("2025-12");
    expect(shiftMonth("2025-12", 1)).toBe("2026-01");
    expect(shiftMonth("2026-06", -18)).toBe("2024-12");
  });
  it("intervalo do mês considera bissextos", () => {
    expect(monthRange("2024-02")).toEqual({ start: "2024-02-01", end: "2024-02-29" });
    expect(monthRange("2026-02")).toEqual({ start: "2026-02-01", end: "2026-02-28" });
    expect(monthRange("2026-12").end).toBe("2026-12-31");
  });
  it("valida datas ISO reais", () => {
    expect(isValidIsoDate("2026-02-29")).toBe(false);
    expect(isValidIsoDate("2024-02-29")).toBe(true);
    expect(isValidIsoDate("15/03/2026")).toBe(false);
    expect(formatMonth("2026-03")).toBe("março de 2026");
  });
});

describe("validateExpenseForm", () => {
  it("gera payload em centavos com textos aparados e ids numéricos", () => {
    const { payload, errors } = validateExpenseForm(base);
    expect(errors).toEqual({});
    expect(payload).toMatchObject({ amount_cents: 123456, description: "Táxi aeroporto", supplier: "Cooperativa", category_id: 3, department_id: 7, cost_center_id: null, owner_id: null });
  });
  it("aceita estorno negativo e recusa zero", () => {
    expect(validateExpenseForm({ ...base, amount: "-10,00" }).payload?.amount_cents).toBe(-1000);
    expect(validateExpenseForm({ ...base, amount: "0,00" }).errors.amount).toBeDefined();
    expect(validateExpenseForm({ ...base, amount: "" }).errors.amount).toBeDefined();
  });
  it("aponta data e descrição inválidas", () => {
    const r = validateExpenseForm({ ...base, expense_date: "2026-13-01", description: "  " });
    expect(r.payload).toBeNull();
    expect(Object.keys(r.errors).sort()).toEqual(["description", "expense_date"]);
  });
});

describe("mapeamento sugerido", () => {
  it("normaliza cabeçalhos", () => {
    expect(normalizeHeader("  Descrição / Histórico ")).toBe("descricao historico");
  });
  it("sugere colunas sem reutilizar a mesma coluna", () => {
    const m = guessMapping(["Data do gasto", "Valor (R$)", "Histórico", "Estabelecimento", "Centro de Custo", "Setor", "Colaborador"], EXPENSE_FIELD_SYNONYMS);
    expect(m).toMatchObject({ date: "Data do gasto", amount: "Valor (R$)", description: "Histórico", supplier: "Estabelecimento", cost_center: "Centro de Custo", department: "Setor", owner: "Colaborador" });
    expect(new Set(Object.values(m)).size).toBe(Object.values(m).length);
  });
  it("não inventa coluna quando não há sinônimo", () => {
    expect(guessMapping(["A", "B"], EXPENSE_FIELD_SYNONYMS)).toEqual({});
  });
});

describe("constantes", () => {
  it("todas as situações têm rótulo e ordem", () => {
    expect(EXPENSE_STATUS_ORDER.sort()).toEqual(Object.keys(EXPENSE_STATUS).sort());
  });
  it("nome de arquivo seguro", () => {
    expect(safeFileName("Relatório: março/2026")).toBe("Relatorio_marco2026");
    expect(safeFileName("///")).toBe("relatorio");
  });
});
