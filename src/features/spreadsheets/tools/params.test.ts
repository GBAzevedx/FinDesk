import { describe, expect, it } from "vitest";
import { TOOLS } from "./catalog";
import { applyTemplate, defaultParams, newCondition, type ParamsMap, safeFileName, sourceKind, toPayload, validate } from "./params";
import type { OperationId } from "./types";

const OPS: OperationId[] = TOOLS.map((t) => t.id).filter((id): id is OperationId => id !== "convert" && id !== "export");

describe("parâmetros das ferramentas de planilha", () => {
  it("cataloga as 18 operações do motor e mais conversão/exportação", () => {
    expect(OPS).toHaveLength(18);
    expect(new Set(TOOLS.map((t) => t.id)).size).toBe(TOOLS.length);
  });

  it("monta a chamada com os conjuntos certos", () => {
    expect(toPayload("trim", defaultParams("trim"), [7])).toMatchObject({ dataset_id: 7 });
    expect(toPayload("merge", defaultParams("merge"), [1, 2, 3])).toMatchObject({ dataset_ids: [1, 2, 3] });
    expect(toPayload("lookup", defaultParams("lookup"), [4, 5])).toMatchObject({ left_id: 4, right_id: 5 });
    expect(sourceKind("compare")).toBe("two");
  });

  it("não envia renomeações vazias nem iguais ao nome atual", () => {
    const p: ParamsMap["rename"] = { mapping: { a: " Novo ", b: "", c: "c" } };
    expect(toPayload("rename", p, [1])).toEqual({ dataset_id: 1, mapping: { a: " Novo " } });
    expect(validate("rename", p, [1], ["a", "b", "c"])).toBeNull();
    expect(validate("rename", { mapping: { a: "b" } }, [1], ["a", "b"])).toMatch(/repetido/);
  });

  it("valida antes da prévia", () => {
    expect(validate("std_dates", defaultParams("std_dates"), [1], ["d"])).toMatch(/coluna/);
    expect(validate("std_dates", { ...defaultParams("std_dates"), columns: ["d"] }, [1], ["d"])).toBeNull();
    expect(validate("merge", defaultParams("merge"), [1], [])).toMatch(/dois/);
    expect(validate("compare", { ...defaultParams("compare"), key_left: ["id"] }, [1, 1], ["id"], ["id"])).toMatch(/diferentes/);
    expect(validate("compare", { ...defaultParams("compare"), key_left: ["id"] }, [1, 2], ["id"], ["codigo"])).toMatch(/não existe em B/);
    expect(validate("lookup", { ...defaultParams("lookup"), key_left: ["id"] }, [1, 2], ["id"], ["id", "x"])).toMatch(/trazer/);
    expect(validate("drop", { columns: ["a", "b"] }, [1], ["a", "b"])).toMatch(/todas/);
  });

  it("exige tipo para comparações maior/menor e valor quando necessário", () => {
    const base = { ...defaultParams("filter") };
    expect(validate("filter", { ...base, conditions: [{ ...newCondition("v"), op: "gt", value: "10" }] }, [1], ["v"])).toMatch(/tipo/);
    expect(validate("filter", { ...base, conditions: [{ ...newCondition("v"), op: "gt", value: "10", type: "money" }] }, [1], ["v"])).toBeNull();
    expect(validate("filter", { ...base, conditions: [{ ...newCondition("v"), value: "" }] }, [1], ["v"])).toMatch(/valor/);
    expect(validate("filter", { ...base, conditions: [{ ...newCondition("v"), op: "empty", value: "" }] }, [1], ["v"])).toBeNull();
  });

  it("aplica modelos sobre os padrões, ignorando chaves desconhecidas", () => {
    const p = applyTemplate("std_money", { columns: ["Valor"], style: "br", dataset_id: 99, bogus: true });
    expect(p).toEqual({ ...defaultParams("std_money"), columns: ["Valor"], style: "br" });
    expect("dataset_id" in p).toBe(false);
  });

  it("padrões não são compartilhados entre chamadas", () => {
    const a = defaultParams("filter");
    a.conditions.push(newCondition("x"));
    expect(defaultParams("filter").conditions).toHaveLength(1);
  });

  it("gera nomes de arquivo seguros", () => {
    expect(safeFileName("Relatório: março/2025 * final")).toBe("Relatorio_marco_2025_final");
    expect(safeFileName("???")).toBe("planilha");
  });
});
