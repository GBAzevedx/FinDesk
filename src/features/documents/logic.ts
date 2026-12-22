/**
 * Lógica pura da central de documentos (sem React, testável no Vitest).
 * As validações aqui são só para dar retorno imediato na interface: o motor revalida tudo.
 */
import type { SourceFilter } from "@/services/engine/transport";

export type ToolId =
  | "merge"
  | "split"
  | "extract"
  | "reorder"
  | "rotate"
  | "compress"
  | "images_to_pdf"
  | "ocr"
  | "text"
  | "tables"
  | "rename"
  | "organize"
  | "duplicates";

export type ToolGroup = "pdf" | "images" | "text" | "files";

/** Como a ferramenta conclui: grava arquivos direto, pede revisão antes de exportar, ou só analisa. */
export type ToolKind = "write" | "review" | "plan" | "analyze";

export interface ToolDef {
  id: ToolId;
  group: ToolGroup;
  title: string;
  description: string;
  filter: SourceFilter;
  multiple: boolean;
  minFiles: number;
  /** A ordem dos arquivos importa (lista ordenável). */
  ordered: boolean;
  /** Aceita uma pasta inteira (somente no app desktop). */
  folder: boolean;
  kind: ToolKind;
  experimental?: boolean;
}

export const GROUPS: { id: ToolGroup; title: string; description: string }[] = [
  { id: "pdf", title: "PDF", description: "Unir, separar, extrair, reordenar, rotacionar e comprimir." },
  { id: "images", title: "Imagens", description: "Converter imagens em PDF e reconhecer texto (OCR local opcional)." },
  { id: "text", title: "Texto e tabelas", description: "Extrair texto e tabelas de PDFs com texto selecionável." },
  { id: "files", title: "Organizar arquivos", description: "Renomear em massa, organizar em pastas e achar duplicados." },
];

export const TOOLS: ToolDef[] = [
  { id: "merge", group: "pdf", title: "Unir PDFs", description: "Junta vários PDFs na ordem escolhida.", filter: "pdf", multiple: true, minFiles: 2, ordered: true, folder: false, kind: "write" },
  { id: "split", group: "pdf", title: "Separar PDF", description: "Por intervalos, a cada N páginas ou uma página por arquivo.", filter: "pdf", multiple: false, minFiles: 1, ordered: false, folder: false, kind: "write" },
  { id: "extract", group: "pdf", title: "Extrair páginas", description: "Cria um PDF novo só com as páginas escolhidas.", filter: "pdf", multiple: false, minFiles: 1, ordered: false, folder: false, kind: "write" },
  { id: "reorder", group: "pdf", title: "Reordenar páginas", description: "Muda a ordem das páginas num PDF novo.", filter: "pdf", multiple: false, minFiles: 1, ordered: false, folder: false, kind: "write" },
  { id: "rotate", group: "pdf", title: "Rotacionar páginas", description: "Gira todas ou algumas páginas em 90, 180 ou 270 graus.", filter: "pdf", multiple: false, minFiles: 1, ordered: false, folder: false, kind: "write" },
  { id: "compress", group: "pdf", title: "Comprimir PDF", description: "Compressão sem perdas; só grava se o arquivo diminuir.", filter: "pdf", multiple: true, minFiles: 1, ordered: false, folder: false, kind: "write" },
  { id: "images_to_pdf", group: "images", title: "Imagens em PDF", description: "PNG, JPG, TIFF e BMP em um PDF, na ordem escolhida.", filter: "images", multiple: true, minFiles: 1, ordered: true, folder: false, kind: "write" },
  { id: "ocr", group: "images", title: "Reconhecer texto (OCR)", description: "Texto de imagens com o Tesseract instalado no computador.", filter: "images", multiple: false, minFiles: 1, ordered: false, folder: false, kind: "review" },
  { id: "text", group: "text", title: "Extrair texto", description: "Texto por página, revisado antes de salvar em TXT.", filter: "pdf", multiple: false, minFiles: 1, ordered: false, folder: false, kind: "review" },
  { id: "tables", group: "text", title: "Extrair tabelas", description: "Detecta colunas alinhadas e exporta CSV ou XLSX.", filter: "pdf", multiple: false, minFiles: 1, ordered: false, folder: false, kind: "review", experimental: true },
  { id: "rename", group: "files", title: "Renomear em massa", description: "Gera cópias com novos nomes; os originais não mudam.", filter: "any", multiple: true, minFiles: 1, ordered: true, folder: true, kind: "plan" },
  { id: "organize", group: "files", title: "Organizar em pastas", description: "Copia para subpastas por tipo ou por data.", filter: "any", multiple: true, minFiles: 1, ordered: false, folder: true, kind: "plan" },
  { id: "duplicates", group: "files", title: "Arquivos duplicados", description: "Agrupa arquivos idênticos pelo sha256. Nada é apagado.", filter: "any", multiple: true, minFiles: 1, ordered: false, folder: true, kind: "analyze" },
];

export function toolById(id: string | null | undefined): ToolDef | null {
  return TOOLS.find((t) => t.id === id) ?? null;
}

// ----------------------------------------------------------------- arquivos

const EXT: Record<SourceFilter, string[]> = {
  sheets: [".csv", ".tsv", ".txt", ".xlsx"],
  pdf: [".pdf"],
  images: [".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp"],
  pdf_images: [".pdf", ".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp"],
  any: [".csv", ".tsv", ".txt", ".xlsx", ".pdf", ".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp"],
};

export function extOf(name: string): string {
  const i = name.lastIndexOf(".");
  return i > 0 ? name.slice(i).toLowerCase() : "";
}

export function acceptsFile(filter: SourceFilter, name: string): boolean {
  return EXT[filter].includes(extOf(name));
}

export function acceptLabel(filter: SourceFilter): string {
  return EXT[filter].map((e) => e.slice(1).toUpperCase()).filter((e) => e !== "JPEG" && e !== "TIFF").join(", ");
}

/** Move o item de `from` para `to` (lista nova; índices fora do intervalo não mudam nada). */
export function moveItem<T>(list: readonly T[], from: number, to: number): T[] {
  if (from === to || from < 0 || to < 0 || from >= list.length || to >= list.length) return [...list];
  const next = [...list];
  const [item] = next.splice(from, 1);
  next.splice(to, 0, item as T);
  return next;
}

/** Junta arquivos novos à lista sem repetir tokens nem nomes iguais com o mesmo tamanho. */
export function mergeFiles<T extends { token: string; name: string; size: number }>(current: readonly T[], added: readonly T[], multiple: boolean): T[] {
  if (!multiple) return added.length ? [added[0] as T] : [...current];
  const seen = new Set(current.map((f) => `${f.name}|${f.size}`));
  const out = [...current];
  for (const f of added) {
    const key = `${f.name}|${f.size}`;
    if (seen.has(key) || out.some((x) => x.token === f.token)) continue;
    seen.add(key);
    out.push(f);
  }
  return out.slice(0, 200);
}

// ------------------------------------------------------------------ páginas

export type PageGroups = { ok: true; groups: number[][] } | { ok: false; error: string };

/** Espelha `parse_page_groups` do motor: "1-3,5" → [[1,2,3],[5]] (páginas a partir de 1). */
export function parsePageGroups(spec: string, total: number): PageGroups {
  const text = spec.trim();
  if (!text) return { ok: false, error: "Informe as páginas, por exemplo: 1-3,5,7-9." };
  const groups: number[][] = [];
  for (const raw of text.split(/[,;]/)) {
    const part = raw.replace(/\s+/g, "");
    if (!part) continue;
    const m = /^(\d{1,6})(?:[-–](\d{1,6}))?$/.exec(part);
    if (!m) return { ok: false, error: `Intervalo inválido: “${part}”. Use, por exemplo, 1-3,5,7-9.` };
    const a = Number(m[1]);
    const b = Number(m[2] ?? m[1]);
    if (a < 1 || b < 1) return { ok: false, error: "As páginas começam em 1." };
    if (a > b) return { ok: false, error: `O intervalo “${part}” está em ordem decrescente. Use ${b}-${a}.` };
    if (total > 0 && b > total) return { ok: false, error: `O PDF tem ${total} página(s); “${part}” está fora do documento.` };
    const g: number[] = [];
    for (let i = a; i <= b; i++) g.push(i);
    groups.push(g);
  }
  if (groups.length === 0) return { ok: false, error: "Informe ao menos uma página." };
  return { ok: true, groups };
}

export function parsePageList(spec: string, total: number): { ok: true; pages: number[] } | { ok: false; error: string } {
  const r = parsePageGroups(spec, total);
  if (!r.ok) return r;
  const seen = new Set<number>();
  const pages: number[] = [];
  for (const p of r.groups.flat()) {
    if (seen.has(p)) return { ok: false, error: `A página ${p} foi informada mais de uma vez.` };
    seen.add(p);
    pages.push(p);
  }
  return { ok: true, pages };
}

export type SplitMode = "ranges" | "every" | "single";

/** Quantos arquivos a separação vai gerar e com quantas páginas cada um. */
export function splitPreview(mode: SplitMode, ranges: string, every: number, total: number): { ok: true; sizes: number[] } | { ok: false; error: string } {
  if (total < 1) return { ok: false, error: "Selecione um PDF válido." };
  if (mode === "single") return { ok: true, sizes: Array.from({ length: total }, () => 1) };
  if (mode === "every") {
    if (!Number.isInteger(every) || every < 1) return { ok: false, error: "Informe a quantidade de páginas por arquivo." };
    const sizes: number[] = [];
    for (let s = 0; s < total; s += every) sizes.push(Math.min(every, total - s));
    return { ok: true, sizes };
  }
  const r = parsePageGroups(ranges, total);
  return r.ok ? { ok: true, sizes: r.groups.map((g) => g.length) } : r;
}

// ------------------------------------------------------------ renomear (prévia local)

export interface RenameRule {
  prefix: string;
  suffix: string;
  find: string;
  replace: string;
  case_sensitive: boolean;
  numbering: boolean;
  start: number;
  digits: number;
  number_position: "prefix" | "suffix";
  date: "none" | "modified" | "today";
  date_format: "yyyy-mm-dd" | "yyyymmdd" | "dd-mm-yyyy";
  date_position: "prefix" | "suffix";
  separator: "_" | "-" | " " | "";
  lowercase_extension: boolean;
}

export const DEFAULT_RULE: RenameRule = {
  prefix: "",
  suffix: "",
  find: "",
  replace: "",
  case_sensitive: true,
  numbering: false,
  start: 1,
  digits: 3,
  number_position: "suffix",
  date: "none",
  date_format: "yyyy-mm-dd",
  date_position: "prefix",
  separator: "_",
  lowercase_extension: true,
};

/** Regra "vazia": a cópia teria o mesmo nome do original. */
export function ruleIsNoop(rule: RenameRule): boolean {
  return !rule.prefix && !rule.suffix && !rule.find && !rule.numbering && rule.date === "none";
}

// ------------------------------------------------------------------ resultados

export interface CreatedFile {
  name: string;
  size: number;
  sha256?: string;
  pages?: number;
  path_in_output?: string;
  source?: string;
}

/** Arquivos no topo da pasta de saída podem ser baixados no navegador; os de subpastas só aparecem listados. */
export function downloadableName(f: CreatedFile): string | null {
  const rel = f.path_in_output ?? f.name;
  return rel.includes("/") ? null : rel;
}

export function savedPct(before: number, after: number): string {
  if (before <= 0) return "0%";
  return `${(((before - after) * 100) / before).toFixed(1).replace(".", ",")}%`;
}

/** Monta os parâmetros de origem (tokens) aceitos pelo motor. */
export function sourceParams(files: readonly { token: string }[], folderToken: string | null, multiple: boolean): Record<string, unknown> {
  if (folderToken) return { folder: folderToken };
  if (multiple) return { files: files.map((f) => f.token) };
  return { file: files[0]?.token };
}

// ------------------------------------------------------------ parâmetros e requisições

export interface ToolParams {
  name: string;
  splitMode: SplitMode;
  ranges: string;
  every: number;
  pages: string;
  angle: 90 | 180 | 270;
  order: number[];
  pageSize: "a4" | "letter" | "fit";
  orientation: "auto" | "portrait" | "landscape";
  marginMm: number;
  lang: "por" | "eng" | "por+eng";
  pageMarkers: boolean;
  tableFormat: "csv" | "xlsx";
  selectedTables: number[] | null;
  rule: RenameRule;
  orgMode: "category" | "date";
  dateSource: "modified" | "name";
  granularity: "year" | "month";
  recursive: boolean;
}

export const DEFAULT_PARAMS: ToolParams = {
  name: "",
  splitMode: "ranges",
  ranges: "",
  every: 1,
  pages: "",
  angle: 90,
  order: [],
  pageSize: "a4",
  orientation: "auto",
  marginMm: 10,
  lang: "por",
  pageMarkers: true,
  tableFormat: "xlsx",
  selectedTables: null,
  rule: DEFAULT_RULE,
  orgMode: "category",
  dateSource: "modified",
  granularity: "month",
  recursive: true,
};

export interface EngineRequest {
  method: string;
  params: Record<string, unknown>;
}

const nameOrNull = (s: string) => (s.trim() ? s.trim() : null);
const pagesOrNull = (s: string) => (s.trim() ? s.trim() : null);

/** Chamada de leitura/prévia (não grava nada): extração para revisão, prévia de plano ou análise. */
export function buildReview(tool: ToolDef, src: Record<string, unknown>, p: ToolParams, outDir: string | null): EngineRequest | null {
  switch (tool.id) {
    case "ocr":
      return { method: "documents.ocr.extract", params: { ...src, lang: p.lang } };
    case "text":
      return { method: "documents.text.extract", params: { ...src, pages: pagesOrNull(p.pages) } };
    case "tables":
      return { method: "documents.tables.extract", params: { ...src, pages: pagesOrNull(p.pages) } };
    case "rename":
      return { method: "documents.files.rename_preview", params: { ...src, rule: p.rule, recursive: p.recursive, ...(outDir ? { out_dir: outDir } : {}) } };
    case "organize":
      return {
        method: "documents.files.organize_preview",
        params: { ...src, mode: p.orgMode, date_source: p.dateSource, granularity: p.granularity, recursive: p.recursive, ...(outDir ? { out_dir: outDir } : {}) },
      };
    case "duplicates":
      return { method: "documents.files.duplicates", params: { ...src, recursive: p.recursive } };
    default:
      return null;
  }
}

/** Chamada que grava arquivos novos na pasta de saída. */
export function buildRun(tool: ToolDef, src: Record<string, unknown>, outDir: string, p: ToolParams, opts: { confirmSignature: boolean; reviewedText?: string }): EngineRequest | null {
  const base = { ...src, out_dir: outDir };
  const sig = { confirm_signature: opts.confirmSignature };
  switch (tool.id) {
    case "merge":
      return { method: "documents.pdf.merge", params: { ...base, name: nameOrNull(p.name), ...sig } };
    case "split":
      return {
        method: "documents.pdf.split",
        params: { ...base, mode: p.splitMode, ranges: p.splitMode === "ranges" ? p.ranges : null, every: p.splitMode === "every" ? p.every : null, ...sig },
      };
    case "extract":
      return { method: "documents.pdf.extract", params: { ...base, pages: p.pages.trim(), name: nameOrNull(p.name), ...sig } };
    case "reorder":
      return { method: "documents.pdf.reorder", params: { ...base, order: p.order, name: nameOrNull(p.name), ...sig } };
    case "rotate":
      return { method: "documents.pdf.rotate", params: { ...base, angle: p.angle, pages: pagesOrNull(p.pages), name: nameOrNull(p.name), ...sig } };
    case "compress":
      return { method: "documents.pdf.compress", params: { ...base, ...sig } };
    case "images_to_pdf":
      return {
        method: "documents.images.to_pdf",
        params: { ...base, page_size: p.pageSize, orientation: p.orientation, margin_mm: p.marginMm, name: nameOrNull(p.name) },
      };
    case "ocr":
      return { method: "documents.ocr.export", params: { ...base, text: opts.reviewedText ?? "", name: nameOrNull(p.name) } };
    case "text":
      return { method: "documents.text.export", params: { ...base, pages: pagesOrNull(p.pages), page_markers: p.pageMarkers, name: nameOrNull(p.name) } };
    case "tables":
      return { method: "documents.tables.export", params: { ...base, pages: pagesOrNull(p.pages), tables: p.selectedTables, format: p.tableFormat, name: nameOrNull(p.name) } };
    case "rename":
      return { method: "documents.files.rename", params: { ...base, rule: p.rule, recursive: p.recursive } };
    case "organize":
      return { method: "documents.files.organize", params: { ...base, mode: p.orgMode, date_source: p.dateSource, granularity: p.granularity, recursive: p.recursive } };
    default:
      return null;
  }
}

/** Motivo para não executar ainda (texto para a interface) ou `null` se está pronto. */
export function paramsProblem(tool: ToolDef, p: ToolParams, totalPages: number): string | null {
  switch (tool.id) {
    case "split": {
      const r = splitPreview(p.splitMode, p.ranges, p.every, totalPages);
      return r.ok ? null : r.error;
    }
    case "extract": {
      const r = parsePageList(p.pages, totalPages);
      return r.ok ? null : r.error;
    }
    case "rotate": {
      if (!p.pages.trim()) return null;
      const r = parsePageList(p.pages, totalPages);
      return r.ok ? null : r.error;
    }
    case "reorder":
      return p.order.length === totalPages && totalPages > 0 ? null : "Carregue o PDF para definir a nova ordem.";
    case "text":
    case "tables": {
      if (!p.pages.trim()) return null;
      const r = parsePageList(p.pages, totalPages);
      return r.ok ? null : r.error;
    }
    case "rename":
      return ruleIsNoop(p.rule) ? "Defina ao menos uma regra (prefixo, sufixo, substituição, numeração ou data)." : null;
    default:
      return null;
  }
}
