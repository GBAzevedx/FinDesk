import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { Markdown, parseBlocks } from "./Markdown";

const html = (t: string) => renderToStaticMarkup(<Markdown text={t} />);

describe("Markdown seguro do assistente", () => {
  it("nunca gera HTML a partir do texto do modelo", () => {
    const out = html('<img src=x onerror="alert(1)"> <script>alert(1)</script> **ok**');
    expect(out).not.toContain("<img");
    expect(out).not.toContain("<script");
    expect(out).toContain("&lt;script&gt;");
    expect(out).toMatch(/<strong[^>]*>ok<\/strong>/);
  });

  it("mostra links como texto, sem âncora clicável", () => {
    const out = html("Veja [o site](https://exemplo.invalid/x) e javascript:alert(1)");
    expect(out).not.toContain("<a ");
    expect(out).toContain("https://exemplo.invalid/x");
  });

  it("renderiza tabela com alinhamento e código", () => {
    const out = html("| Conta | Valor |\n|---|---:|\n| A | R$ 1.000,00 |\n\n```excel\n=SOMA(B2:B10)\n```");
    expect(out).toContain("<table");
    expect(out).toContain("R$ 1.000,00");
    expect(out).toContain("=SOMA(B2:B10)");
  });

  it("mantém a numeração de listas soltas (linhas em branco entre itens)", () => {
    const blocks = parseBlocks("1. Primeiro\n   - detalhe\n\n2. Segundo\n\n3. Terceiro");
    expect(blocks).toHaveLength(1);
    expect(blocks[0]).toMatchObject({ t: "list", ordered: true, start: 1 });
    expect((blocks[0] as { items: unknown[] }).items).toHaveLength(3);
  });

  it("preserva o número inicial de uma lista que começa em 3", () => {
    expect(html("3. Revisar")).toContain('<ol start="3"');
  });

  it("bloco de código aberto durante o streaming não quebra", () => {
    expect(() => parseBlocks("Texto\n```\n=PROCV(A2")).not.toThrow();
    expect(parseBlocks("```\n=PROCV(A2").at(-1)).toMatchObject({ t: "code", text: "=PROCV(A2" });
  });
});
