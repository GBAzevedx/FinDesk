import { describe, expect, it } from "vitest";
import { advancedProblems, columnRoles, differenceTotals, type ReconSummaryV2, SPLIT_DEFAULTS } from "./reconModel";
import { RECON_STATUS_ORDER, reconStatusMeta } from "./ReconStatusBadge";

const base = { split: SPLIT_DEFAULTS, negativeIsReversal: false, lateDays: 0, missingDays: 0 };

describe("advancedProblems", () => {
  it("aceita os padrões (tudo desligado)", () => {
    expect(advancedProblems(base, "id_amount", 0, false)).toEqual([]);
  });
  it("exige atraso maior que a tolerância de data e estratégia com data", () => {
    expect(advancedProblems({ ...base, lateDays: 2 }, "id_amount_date", 2, true)).toHaveLength(1);
    expect(advancedProblems({ ...base, lateDays: 5 }, "id_amount", 0, true)).toHaveLength(1);
    expect(advancedProblems({ ...base, lateDays: 5 }, "amount_date", 2, true)).toEqual([]);
  });
  it("prazo de ausência exige datas", () => {
    expect(advancedProblems({ ...base, missingDays: 10 }, "id_amount", 0, false)).toHaveLength(1);
    expect(advancedProblems({ ...base, missingDays: 10 }, "id_amount", 0, true)).toEqual([]);
  });
  it("valida os limites da busca de combinações só quando ligada", () => {
    const bad = { ...SPLIT_DEFAULTS, max_group_size: 11, max_combinations: 50 };
    expect(advancedProblems({ ...base, split: bad }, "amount_date", 0, true)).toEqual([]);
    expect(advancedProblems({ ...base, split: { ...bad, one_to_many: true } }, "amount_date", 0, true)).toHaveLength(2);
  });
});

describe("differenceTotals", () => {
  it("retorna null para execuções antigas", () => {
    expect(differenceTotals(undefined)).toBeNull();
    expect(differenceTotals({ divergence_abs_cents: 10 } as ReconSummaryV2)).toBeNull();
  });
  it("mantém positivas e negativas separadas", () => {
    const s = { positive_difference_cents: 500, negative_difference_cents: -1000, net_difference_cents: -500, abs_difference_cents: 1500 } as ReconSummaryV2;
    expect(differenceTotals(s)).toEqual({ positive: 500, negative: -1000, net: -500, abs: 1500 });
  });
});

describe("situações", () => {
  it("inclui liquidação atrasada logo após divergência de data e trata códigos desconhecidos", () => {
    const i = RECON_STATUS_ORDER.indexOf("late_settlement");
    expect(RECON_STATUS_ORDER[i - 1]).toBe("date_mismatch");
    expect(reconStatusMeta("late_settlement").label).toBe("Liquidação atrasada");
    expect(reconStatusMeta("xyz").label).toBe("xyz");
  });
  it("mapeia colunas para os campos usados", () => {
    const roles = columnRoles({ amount: "Valor", net: "Valor", key: "ID" });
    expect(roles.get("Valor")).toEqual(["Valor", "Líquido"]);
    expect(roles.get("ID")).toEqual(["Chave"]);
  });
});
