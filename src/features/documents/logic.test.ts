import { describe, expect, it } from "vitest";
import {
  acceptsFile,
  buildReview,
  buildRun,
  DEFAULT_PARAMS,
  DEFAULT_RULE,
  downloadableName,
  mergeFiles,
  moveItem,
  paramsProblem,
  parsePageGroups,
  parsePageList,
  sourceParams,
  splitPreview,
  toolById,
  TOOLS,
} from "./logic";

const tool = (id: string) => {
  const t = toolById(id);
  if (!t) throw new Error(id);
  return t;
};

describe("lista ordenável", () => {
  it("move itens sem alterar a lista original", () => {
    const list = ["a", "b", "c", "d"];
    expect(moveItem(list, 0, 2)).toEqual(["b", "c", "a", "d"]);
    expect(moveItem(list, 3, 0)).toEqual(["d", "a", "b", "c"]);
    expect(moveItem(list, 1, 9)).toEqual(list);
    expect(list).toEqual(["a", "b", "c", "d"]);
  });

  it("junta arquivos sem repetir e respeita seleção única", () => {
    const a = { token: "t1", name: "a.pdf", size: 10 };
    const b = { token: "t2", name: "b.pdf", size: 20 };
    const a2 = { token: "t3", name: "a.pdf", size: 10 };
    expect(mergeFiles([a], [b, a2], true).map((f) => f.token)).toEqual(["t1", "t2"]);
    expect(mergeFiles([a], [b], false).map((f) => f.token)).toEqual(["t2"]);
  });
});

describe("páginas", () => {
  it("interpreta intervalos como o motor", () => {
    expect(parsePageGroups("1-3, 5;7-8", 10)).toEqual({ ok: true, groups: [[1, 2, 3], [5], [7, 8]] });
    expect(parsePageGroups("3-1", 10).ok).toBe(false);
    expect(parsePageGroups("11", 10).ok).toBe(false);
    expect(parsePageGroups("0", 10).ok).toBe(false);
    expect(parsePageGroups("a", 10).ok).toBe(false);
    expect(parsePageGroups(" ", 10).ok).toBe(false);
    expect(parsePageList("1-3,2", 5)).toEqual({ ok: false, error: "A página 2 foi informada mais de uma vez." });
  });

  it("prevê a separação", () => {
    expect(splitPreview("every", "", 2, 5)).toEqual({ ok: true, sizes: [2, 2, 1] });
    expect(splitPreview("single", "", 1, 3)).toEqual({ ok: true, sizes: [1, 1, 1] });
    expect(splitPreview("ranges", "1-2,4", 1, 5)).toEqual({ ok: true, sizes: [2, 1] });
    expect(splitPreview("every", "", 0, 5).ok).toBe(false);
  });
});

describe("requisições ao motor", () => {
  it("nunca envia caminhos: só tokens de arquivo, pasta e saída", () => {
    const files = [{ token: "f1" }, { token: "f2" }];
    expect(sourceParams(files, null, true)).toEqual({ files: ["f1", "f2"] });
    expect(sourceParams(files, null, false)).toEqual({ file: "f1" });
    expect(sourceParams(files, "dir-1", true)).toEqual({ folder: "dir-1" });
    for (const t of TOOLS) {
      const req = buildRun(t, sourceParams(files, null, t.multiple), "out-1", DEFAULT_PARAMS, { confirmSignature: false });
      if (!req) continue;
      const json = JSON.stringify(req.params);
      expect(json).not.toMatch(/"(path|paths|out_path|out_dir_path|folder_path)"/);
      expect(req.params.out_dir).toBe("out-1");
      expect(req.method.startsWith("documents.")).toBe(true);
    }
  });

  it("monta os parâmetros de cada ferramenta", () => {
    const p = { ...DEFAULT_PARAMS, splitMode: "every" as const, every: 3, name: "  ", angle: 180 as const, pages: " 1,3 " };
    expect(buildRun(tool("split"), { file: "f" }, "o", p, { confirmSignature: true })).toEqual({
      method: "documents.pdf.split",
      params: { file: "f", out_dir: "o", mode: "every", ranges: null, every: 3, confirm_signature: true },
    });
    expect(buildRun(tool("rotate"), { file: "f" }, "o", p, { confirmSignature: false })?.params).toMatchObject({ angle: 180, pages: "1,3", name: null });
    expect(buildRun(tool("ocr"), { file: "f" }, "o", p, { confirmSignature: false, reviewedText: "revisado" })?.params).toMatchObject({ text: "revisado" });
    expect(buildRun(tool("duplicates"), { folder: "d" }, "o", p, { confirmSignature: false })).toBeNull();
    expect(buildReview(tool("duplicates"), { folder: "d" }, p, null)).toEqual({ method: "documents.files.duplicates", params: { folder: "d", recursive: true } });
    expect(buildReview(tool("rename"), { files: ["a"] }, p, "o")?.params).toMatchObject({ out_dir: "o", rule: DEFAULT_RULE });
    expect(buildReview(tool("merge"), { files: ["a"] }, p, null)).toBeNull();
  });

  it("aponta parâmetros incompletos", () => {
    expect(paramsProblem(tool("extract"), { ...DEFAULT_PARAMS, pages: "" }, 4)).toMatch(/Informe/);
    expect(paramsProblem(tool("extract"), { ...DEFAULT_PARAMS, pages: "2-3" }, 4)).toBeNull();
    expect(paramsProblem(tool("rotate"), DEFAULT_PARAMS, 4)).toBeNull();
    expect(paramsProblem(tool("rename"), DEFAULT_PARAMS, 0)).toMatch(/regra/);
    expect(paramsProblem(tool("rename"), { ...DEFAULT_PARAMS, rule: { ...DEFAULT_RULE, prefix: "x" } }, 0)).toBeNull();
    expect(paramsProblem(tool("reorder"), { ...DEFAULT_PARAMS, order: [2, 1] }, 2)).toBeNull();
  });
});

describe("arquivos", () => {
  it("filtra extensões por ferramenta", () => {
    expect(acceptsFile("pdf", "Extrato.PDF")).toBe(true);
    expect(acceptsFile("pdf", "foto.jpg")).toBe(false);
    expect(acceptsFile("images", "scan.TIFF")).toBe(true);
    expect(acceptsFile("any", "programa.exe")).toBe(false);
  });

  it("só oferece download de arquivos do primeiro nível da pasta de saída", () => {
    expect(downloadableName({ name: "a.pdf", size: 1 })).toBe("a.pdf");
    expect(downloadableName({ name: "a.pdf", size: 1, path_in_output: "PDFs/a.pdf" })).toBeNull();
  });
});
