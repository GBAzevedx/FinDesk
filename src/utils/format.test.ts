import { describe, expect, it } from "vitest";
import { formatBytes, formatCents, formatDate, formatRelative, parseCentsInput, pctChange } from "./format";

describe("formatCents (centavos inteiros → BRL)", () => {
  it("formata o exemplo obrigatório sem float", () => {
    expect(formatCents(9800)).toBe("R$ 98,00");
    expect(formatCents(-1000)).toBe("-R$ 10,00");
    expect(formatCents(0)).toBe("R$ 0,00");
    expect(formatCents(5)).toBe("R$ 0,05");
  });
  it("agrupa milhares no padrão brasileiro", () => {
    expect(formatCents(10204257)).toBe("R$ 102.042,57");
    expect(formatCents(123456789012)).toBe("R$ 1.234.567.890,12");
  });
  it("sinal explícito só quando pedido", () => {
    expect(formatCents(150, { sign: true })).toBe("+R$ 1,50");
    expect(formatCents(0, { sign: true })).toBe("R$ 0,00");
  });
});

describe("parseCentsInput (entrada do usuário → centavos)", () => {
  it.each([
    ["10", 1000],
    ["10,5", 1050],
    ["10,05", 1005],
    ["1.234,56", 123456],
    ["R$ 2,00", 200],
    ["  0,01 ", 1],
    ["", 0],
  ])("%s → %i", (text, cents) => expect(parseCentsInput(text)).toBe(cents));

  it.each(["10.5", "1,234.56", "1.23,45", "10,123", "abc", "-5", "1e3", "12.34", "1..000"])("rejeita ambíguo/inválido: %s", (text) =>
    expect(parseCentsInput(text)).toBeNull(),
  );

  it("rejeita valores acima do inteiro seguro (sem perda silenciosa)", () => {
    expect(parseCentsInput("99999999999999999")).toBeNull();
  });
});

describe("datas e outros", () => {
  it("formatDate não sofre deslocamento de fuso", () => {
    expect(formatDate("2025-12-01")).toBe("01/12/2025");
    expect(formatDate("2025-12-01T23:59:59+00:00")).toBe("01/12/2025");
    expect(formatDate(null)).toBe("—");
  });
  it("formatRelative", () => {
    const now = Date.parse("2026-12-21T12:00:00Z");
    expect(formatRelative("2026-12-21T11:59:30Z", now)).toBe("agora");
    expect(formatRelative("2026-12-21T11:15:00Z", now)).toBe("há 45 min");
    expect(formatRelative("2026-12-21T09:00:00Z", now)).toBe("há 3 h");
  });
  it("pctChange sem divisão por zero", () => {
    expect(pctChange(150, 100)).toBe(50);
    expect(pctChange(50, 0)).toBeNull();
    expect(pctChange(50, null)).toBeNull();
  });
  it("formatBytes", () => {
    expect(formatBytes(512)).toBe("512 B");
    expect(formatBytes(1536)).toBe("1,5 KB");
    expect(formatBytes(2_497_293_931)).toBe("2,3 GB");
  });
});
