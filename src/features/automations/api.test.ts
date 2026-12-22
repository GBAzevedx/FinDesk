import { describe, expect, it } from "vitest";
import { describeTrigger, type Flow, formatMinutes } from "./api";

describe("formatMinutes", () => {
  it("usa a maior unidade exata", () => {
    expect(formatMinutes(15)).toBe("15 min");
    expect(formatMinutes(60)).toBe("1 hora");
    expect(formatMinutes(120)).toBe("2 horas");
    expect(formatMinutes(90)).toBe("90 min");
    expect(formatMinutes(1440)).toBe("1 dia");
    expect(formatMinutes(10080)).toBe("7 dias");
  });
});

describe("describeTrigger", () => {
  it("descreve cada gatilho em português", () => {
    expect(describeTrigger({ kind: "manual" })).toBe("Manual");
    expect(describeTrigger({ kind: "schedule", every_minutes: 60 })).toBe("A cada 1 hora");
    expect(describeTrigger({ kind: "schedule", daily_at: "18:00" })).toBe("Todo dia às 18:00");
    expect(describeTrigger({ kind: "folder", extensions: [".csv", ".xlsx"] })).toBe("Arquivo novo (.csv, .xlsx)");
  });

  it("nomeia o fluxo anterior quando existe", () => {
    const prev = { id: 7, name: "Importar" } as Flow;
    expect(describeTrigger({ kind: "after", after_flow_id: 7 }, [prev])).toBe("Após “Importar”");
    expect(describeTrigger({ kind: "after", after_flow_id: 99 }, [prev])).toBe("Após outro fluxo");
  });
});
