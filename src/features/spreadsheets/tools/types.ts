/** Tipos das respostas dos métodos `sheets.*` (espelham engine/findesk/sheets/*). */

import type { Dataset, EngineWarning } from "@/services/engine/types";

export type OperationId =
  | "merge"
  | "split"
  | "dedupe"
  | "find_duplicates"
  | "find_empty"
  | "std_dates"
  | "std_money"
  | "trim"
  | "std_text"
  | "rename"
  | "drop"
  | "reorder"
  | "filter"
  | "sort"
  | "group"
  | "conditional"
  | "compare"
  | "lookup";

/** Conjunto com os campos da migração 4 (conjuntos derivados). */
export interface SheetDataset extends Dataset {
  origin?: "import" | "derived";
  parent_ids?: number[];
  operation?: string | null;
  column_types?: Record<string, string>;
}

export interface SheetStats {
  input_rows: number;
  output_rows: number;
  modified_rows: number;
  modified_cells: number;
  duplicate_rows: number;
  rejected_rows: number;
}

export interface SheetOutput {
  key: string;
  name: string;
  columns: string[];
  column_types: Record<string, string>;
  row_count: number;
  dataset_id: number | null;
  sample?: string[][];
}

export interface SheetResult {
  mode: "preview" | "run";
  operation: OperationId;
  label: string;
  sources: { id: number; name: string; rows: number }[];
  stats: SheetStats;
  warnings: EngineWarning[];
  outputs: SheetOutput[];
  outputs_total: number;
  rejected: { columns: string[]; rows: string[][]; dataset_id: number | null };
  changes: { row: number; column: string; before: string; after: string }[];
  summary: Record<string, unknown>;
  elapsed_ms: number;
  validated?: boolean;
  files?: SheetFile[];
}

export interface SheetFile {
  file_name: string;
  kind: "xlsx" | "csv" | "pdf";
  bytes: number;
  sha256: string;
  rows: number;
  validated: boolean;
  dataset_id?: number;
}

export interface ColumnProfileFull {
  name: string;
  type: string;
  type_label: string;
  empty: number;
  invalid: number;
  examples_invalid: string[];
  ambiguity?: string;
}

export interface DatasetProfile {
  dataset_id: number;
  row_count: number;
  columns: ColumnProfileFull[];
  column_types: Record<string, string>;
}

export interface SheetTemplate {
  id: number;
  name: string;
  operation: OperationId;
  params: Record<string, unknown>;
  created_at: string;
  updated_at: string;
}

export interface CsvOptions {
  encoding: "utf-8-sig" | "utf-8" | "cp1252";
  delimiter: ";" | "," | "\t" | "|";
  number_style: "br" | "us";
}

export const DEFAULT_CSV: CsvOptions = { encoding: "utf-8-sig", delimiter: ";", number_style: "br" };
