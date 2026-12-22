import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { CATEGORIES, TOOLS } from "./catalog";
import { ToolsHub } from "./ToolsHub";

describe("ToolsHub", () => {
  it("mostra todas as categorias e ferramentas como botões acessíveis", () => {
    const html = renderToStaticMarkup(<ToolsHub />);
    for (const c of CATEGORIES) expect(html).toContain(c.label);
    for (const t of TOOLS) expect(html).toContain(t.label);
    expect(html.match(/<button type="button"/g)?.length).toBe(TOOLS.length);
  });
});
