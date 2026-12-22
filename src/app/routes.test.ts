import { describe, expect, it } from "vitest";
import { ROUTES, routeById } from "./routes";

describe("routeById", () => {
  it("devolve a rota pedida quando ela existe", () => {
    for (const r of ROUTES) expect(routeById(r.id).id).toBe(r.id);
  });

  it("cai na Visão geral para uma rota desconhecida, sem derrubar o app", () => {
    expect(routeById("sheets").id).toBe("dashboard");
    expect(routeById("").id).toBe("dashboard");
  });

  it("não deixa módulo escondido do menu na 1.0", () => {
    expect(ROUTES.filter((r) => r.hidden).map((r) => r.id)).toEqual([]);
  });
});
