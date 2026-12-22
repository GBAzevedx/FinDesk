import { describe, expect, it } from "vitest";
import { parseCentsInput } from "@/utils/format";
import {
  activeFilterCount,
  buildFilters,
  comparisonText,
  DEFAULT_HIDDEN,
  EMPTY_FILTERS,
  formatBps,
  parseHiddenColumns,
  rowsToTsv,
  serializeHiddenColumns,
} from "./logic";
import type { TxRow } from "./types";

describe("preferências de colunas", () => {
  it("usa o padrão quando ausente ou corrompido", () => {
    expect(parseHiddenColumns(null)).toEqual(DEFAULT_HIDDEN);
    expect(parseHiddenColumns("{not json")).toEqual(DEFAULT_HIDDEN);
    expect(parseHiddenColumns(JSON.stringify({ hidden: "x" }))).toEqual(DEFAULT_HIDDEN);
  });
  it("descarta colunas desconhecidas e nunca oculta data/valor", () => {
    const raw = JSON.stringify({ hidden: ["merchant", "hack", "date", "amount", "merchant"] });
    expect(parseHiddenColumns(raw)).toEqual(["merchant"]);
  });
  it("ida e volta", () => {
    expect(parseHiddenColumns(serializeHiddenColumns(["category", "source"]))).toEqual(["category", "source"]);
  });
});

describe("filtros", () => {
  it("converte valores BR em centavos inteiros e omite vazios", () => {
    const { filters, errors } = buildFilters({ ...EMPTY_FILTERS, minText: "1.234,56", maxText: "", search: "  loja  " }, -180, parseCentsInput);
    expect(errors).toEqual({});
    expect(filters.min_cents).toBe(123456);
    expect(filters.max_cents).toBeNull();
    expect(filters.search).toBe("loja");
    expect(filters.tz_offset_minutes).toBe(-180);
    expect(filters.categories).toBeNull();
  });
  it("aceita negativos e recusa valores ambíguos sem enviar", () => {
    expect(buildFilters({ ...EMPTY_FILTERS, minText: "-10,00" }, 0, parseCentsInput).filters.min_cents).toBe(-1000);
    const bad = buildFilters({ ...EMPTY_FILTERS, minText: "10,123" }, 0, parseCentsInput);
    expect(bad.errors.min).toBeTruthy();
    expect(bad.filters.min_cents).toBeNull();
  });
  it("faixa invertida e período personalizado incompleto viram erro", () => {
    expect(buildFilters({ ...EMPTY_FILTERS, minText: "10", maxText: "5" }, 0, parseCentsInput).errors.max).toBeTruthy();
    const p = buildFilters({ ...EMPTY_FILTERS, period: "custom", start: "2025-12-10", end: "2025-12-01" }, 0, parseCentsInput);
    expect(p.errors.period).toBeTruthy();
    expect(p.filters.period).toBe("all");
    const ok = buildFilters({ ...EMPTY_FILTERS, period: "custom", start: "2025-12-01", end: "2025-12-31" }, 0, parseCentsInput);
    expect(ok.filters).toMatchObject({ period: "custom", start: "2025-12-01", end: "2025-12-31" });
  });
  it("conta filtros ativos", () => {
    expect(activeFilterCount(EMPTY_FILTERS)).toBe(0);
    expect(activeFilterCount({ ...EMPTY_FILTERS, period: "last_30", categories: ["Pix"], search: "a" })).toBe(3);
  });
});

describe("formatação", () => {
  it("pontos-base", () => {
    expect(formatBps(5000)).toBe("50,00%");
    expect(formatBps(-1234)).toBe("-12,34%");
    expect(formatBps(7, { sign: true })).toBe("+0,07%");
    expect(formatBps(null)).toBe("—");
  });
  it("comparação nunca inventa crescimento", () => {
    expect(comparisonText("no_base", null)).toMatch(/Sem base/);
    expect(comparisonText("partial_base", 9999)).toMatch(/Sem base completa/);
    expect(comparisonText("ok", null)).toMatch(/Sem base/);
    expect(comparisonText("ok", 2500)).toBe("+25,00% vs. período anterior");
  });
  it("TSV para colar no Excel", () => {
    const row = {
      date: "2025-12-01",
      identifier: "A\t1",
      merchant: "Loja",
      category: null,
      status: "Aprovado",
      amount_cents: 10000,
      effective_cents: 9800,
      recon_status_label: "Conciliado",
      source_name: "Pagamentos",
    } as unknown as TxRow;
    const lines = rowsToTsv([row]).split("\n");
    expect(lines).toHaveLength(2);
    expect(lines[1]).toBe("01/12/2025\tA 1\tLoja\t\tAprovado\tR$ 100,00\tR$ 98,00\tConciliado\tPagamentos");
  });
});
