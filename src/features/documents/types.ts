/** Tipos das respostas do motor para o módulo Documentos (espelham engine/findesk/doctools). */
import type { CreatedFile } from "./logic";

export interface ItemError {
  code: string;
  message: string;
}

export interface PdfPageRow {
  n: number;
  width_mm?: number;
  height_mm?: number;
  rotation?: number;
  has_text?: boolean;
  excerpt?: string;
  error?: string;
}

export interface InspectPdf {
  kind: "pdf";
  name: string;
  size: number;
  error?: ItemError;
  encrypted?: boolean;
  pages?: number;
  signed?: boolean;
  has_text?: boolean;
  text_pages?: number;
  text_pages_examined?: number;
  page_rows?: PdfPageRow[];
  page_rows_truncated?: boolean;
  note?: string;
}

export interface InspectImage {
  kind: "image";
  name: string;
  size: number;
  error?: ItemError;
  width?: number;
  height?: number;
  format?: string;
  frames?: number;
  exif_rotated?: boolean;
  thumbnail?: string | null;
  note?: string;
}

export interface InspectFile {
  kind: "file";
  name: string;
  size: number;
  ext: string;
  mtime: number;
  error?: undefined;
}

export type InspectItem = InspectPdf | InspectImage | InspectFile;

export interface OcrStatus {
  available: boolean;
  languages: string[];
  has_portuguese?: boolean;
  how_to_enable: string;
  validated: boolean;
}

export interface Capabilities {
  ocr: OcrStatus;
  pdf_preview_render: boolean;
  limits: Record<string, number>;
}

export interface CompressResult {
  source: string;
  before: number;
  after: number;
  pages: number;
  status: "reduced" | "not_reduced";
  name?: string;
  saved_pct?: number;
}

export interface WriteResult {
  files: CreatedFile[];
  warnings: string[];
  results?: CompressResult[];
  skipped?: number;
  folders?: { folder: string; files: number }[];
}

export interface TextPage {
  n: number;
  text: string;
  chars: number;
}

export interface TextResult {
  name: string;
  pages: TextPage[];
  total_chars: number;
  pages_without_text: number;
  truncated: boolean;
  signed: boolean;
  note?: string;
}

export interface Table {
  index: number;
  page: number;
  columns: number;
  rows: string[][];
  irregular_rows: number;
  preview_truncated?: boolean;
}

export interface TablesResult {
  name: string;
  experimental: true;
  tables: Table[];
  pages_scanned: number;
  truncated: boolean;
}

export interface OcrResult {
  name: string;
  text: string;
  chars: number;
  lang: string;
  review_required: true;
}

export interface SourceSummary {
  files: number;
  skipped_links: number;
  skipped_hidden: number;
  skipped_errors: number;
  truncated: boolean;
  depth_limited: boolean;
}

export interface RenameRow {
  old: string;
  new: string;
  status: "ok" | "same" | "conflict" | "exists" | "invalid";
  message?: string;
}

export interface OrganizeRow {
  source: string;
  name: string;
  folder: string;
  origin: string;
}

export interface PlanResult<R> {
  plan: R[];
  source: SourceSummary;
  warnings: string[];
}

export interface DuplicateGroup {
  sha256: string;
  size: number;
  files: { name: string; rel: string; mtime: number }[];
}

export interface DuplicatesResult {
  groups: DuplicateGroup[];
  scanned: number;
  hashed: number;
  duplicate_files: number;
  wasted_bytes: number;
  warnings: string[];
  source: SourceSummary;
}
