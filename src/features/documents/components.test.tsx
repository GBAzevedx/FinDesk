import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { DuplicatesView, RenamePlan, TablesReview } from "./Review";
import { SortableList } from "./SortableList";

describe("componentes da central de documentos", () => {
  it("lista ordenável tem botões rotulados e desativa os extremos", () => {
    const html = renderToStaticMarkup(
      <SortableList label="Arquivos" items={["a.pdf", "b.pdf"]} getKey={(s) => s} itemLabel={(s) => s} onChange={() => undefined} onRemove={() => undefined} render={(s) => <span>{s}</span>} />,
    );
    expect(html).toContain('aria-label="Mover a.pdf para baixo"');
    expect(html).toContain('aria-label="Remover b.pdf da lista"');
    expect(html).toMatch(/aria-label="Mover a.pdf para cima"[^>]*disabled|disabled[^>]*aria-label="Mover a.pdf para cima"/);
    expect(html).toContain("Alt + seta");
  });

  it("tabelas aparecem como experimentais e o conteúdo é texto escapado", () => {
    const html = renderToStaticMarkup(
      <TablesReview
        data={{ name: "x.pdf", experimental: true, pages_scanned: 1, truncated: false, tables: [{ index: 0, page: 1, columns: 2, irregular_rows: 0, rows: [["<b>a</b>", "1.234,56"]] }] }}
        selected={null}
        onSelected={() => undefined}
      />,
    );
    expect(html).toContain("Experimental");
    expect(html).toContain("&lt;b&gt;a&lt;/b&gt;");
    expect(html).toContain("1.234,56");
  });

  it("prévia de renomear mostra antigo → novo e conflitos", () => {
    const html = renderToStaticMarkup(
      <RenamePlan
        data={{
          plan: [
            { old: "a.txt", new: "x_a.txt", status: "ok" },
            { old: "b.txt", new: "x_a.txt", status: "conflict", message: "Mesmo nome" },
          ],
          source: { files: 2, skipped_links: 0, skipped_hidden: 0, skipped_errors: 0, truncated: false, depth_limited: false },
          warnings: [],
        }}
      />,
    );
    expect(html).toContain("x_a.txt");
    expect(html).toContain("Conflito");
    expect(html).toContain("originais intactos");
  });

  it("duplicados deixam claro que nada foi apagado", () => {
    const html = renderToStaticMarkup(
      <DuplicatesView
        data={{
          groups: [],
          scanned: 3,
          hashed: 0,
          duplicate_files: 0,
          wasted_bytes: 0,
          warnings: [],
          source: { files: 3, skipped_links: 0, skipped_hidden: 0, skipped_errors: 0, truncated: false, depth_limited: false },
        }}
      />,
    );
    expect(html).toContain("Nada foi apagado");
    expect(html).toContain("Nenhum arquivo duplicado");
  });
});
