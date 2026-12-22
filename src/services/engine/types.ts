/** Tipos das respostas do motor (espelham engine/findesk/services/*). */

export type Workspace = "personal" | "demo";

export type StatusCode =
  | "reconciled"
  | "pending"
  | "amount_mismatch"
  | "date_mismatch"
  | "late_settlement"
  | "duplicate"
  | "missing"
  | "unexpected"
  | "partial"
  | "in_review"
  | "rejected"
  | "reversed";

export interface EngineInfo {
  version: string;
  protocol: number;
  workspace: Workspace;
}

export interface EngineWarning {
  code: string;
  message: string;
  details: Record<string, unknown>;
}

export interface ColumnProfile {
  name: string;
  empty: number;
  money_style: "br" | "us" | "ambiguous" | "unknown";
  numeric_cells: number;
  date_cells: number;
  leading_zeros: boolean;
}

export type MappingField = "key" | "date" | "amount" | "fee" | "net" | "currency" | "status" | "description" | "counterparty";
export type Mapping = Partial<Record<MappingField, string>>;

export interface InspectResult {
  file_name: string;
  kind: "csv" | "xlsx";
  size_bytes: number;
  encoding: string | null;
  encoding_label: string | null;
  delimiter: string | null;
  sheet: string | null;
  sheets: string[];
  header_row: number;
  columns: string[];
  column_profiles: ColumnProfile[];
  preview: string[][];
  total_rows: number;
  truncated: boolean;
  warnings: EngineWarning[];
  suggested_mapping: { L: Mapping; R: Mapping };
}

export interface ReadOptions {
  encoding: "auto" | "utf-8" | "utf-8-sig" | "cp1252" | "utf-16";
  delimiter: "auto" | "," | ";" | "\t" | "|";
  sheet: string | null;
  header_row: number;
}

export interface Dataset {
  id: number;
  name: string;
  source_name: string;
  source_kind: "csv" | "xlsx" | "demo";
  row_count: number;
  columns: string[];
  encoding: string | null;
  delimiter: string | null;
  sheet: string | null;
  header_row: number;
  warnings: EngineWarning[];
  imported_at: string;
}

export interface DatasetRows {
  columns: string[];
  total: number;
  rows: { index: number; cells: string[] }[];
}

export interface StatusSummary {
  groups: number;
  expected_cents: number;
  actual_cents: number;
  abs_difference_cents: number;
  left_records: number;
  right_records: number;
}

export interface RunSummary {
  by_status: Partial<Record<StatusCode, StatusSummary>>;
  groups: number;
  left_records: number;
  right_records: number;
  expected_cents: number;
  actual_cents: number;
  reconciled_cents: number;
  reconciled_groups: number;
  divergent_groups: number;
  open_groups: number;
  divergence_abs_cents: number;
}

export type Strategy = "id_amount" | "id_amount_date" | "amount_date";

export interface ReconConfig {
  name: string;
  strategy: Strategy;
  left: { dataset_id: number; columns: Mapping; money_style: "br" | "us" };
  right: { dataset_id: number; columns: Mapping; money_style: "br" | "us" };
  fee: { mode: "none" | "column" | "percent"; percent_bps: number; fixed_cents: number; rounding: "half_up" | "half_even" };
  date_tolerance_days: number;
  amount_tolerance_cents: number;
  reversal_values: string[];
  case_sensitive_keys: boolean;
}

export interface Run {
  id: number;
  name: string;
  left_dataset_id: number;
  right_dataset_id: number;
  left_name: string | null;
  right_name: string | null;
  config: ReconConfig;
  status: "running" | "completed" | "interrupted" | "failed";
  summary: RunSummary;
  engine_version: string;
  created_at: string;
  finished_at: string | null;
  reused?: boolean;
}

export interface Group {
  group_no: number;
  status: StatusCode;
  status_label: string;
  computed_status: StatusCode;
  reason: string;
  reason_label: string;
  confidence: "alta" | "media" | "baixa" | null;
  key: string | null;
  left_date: string | null;
  right_date: string | null;
  counterparty: string | null;
  description: string | null;
  expected_cents: number;
  actual_cents: number;
  difference_cents: number;
  left_count: number;
  right_count: number;
}

export interface GroupDetail extends Group {
  left_columns: string[];
  right_columns: string[];
  left_rows: { index: number; cells: string[] }[];
  right_rows: { index: number; cells: string[] }[];
  decisions: { previous_status: StatusCode; new_status: StatusCode; justification: string; decided_at: string }[];
}

export interface GroupsPage {
  total: number;
  groups: Group[];
}

export interface Operation {
  id: number;
  kind: string;
  title: string;
  status: "running" | "completed" | "failed" | "cancelled" | "interrupted";
  ref_id: number | null;
  detail: Record<string, unknown>;
  started_at: string;
  finished_at: string | null;
}

export interface Metrics {
  files: number;
  runs: number;
  records: number;
  reconciled_cents: number;
  divergent_groups: number;
  open_groups: number;
  reports: number;
}

export type Period = "today" | "7d" | "30d" | "month" | "prev_month" | "custom" | "all";

export interface DashboardSummary {
  period: { key: Period; start: string; end: string };
  current: Metrics;
  previous: Metrics | null;
  series: { date: string; reconciled: number; divergent: number; open: number; reconciled_cents: number }[];
  distribution: Partial<Record<StatusCode, number>>;
  recent_operations: Operation[];
  recent_files: { id: number; name: string; source_name: string; row_count: number; imported_at: string }[];
  has_any_data: boolean;
  running_operations: number;
}

export interface ExportRecord {
  id: number;
  run_id: number | null;
  run_name: string | null;
  kind: "xlsx" | "pdf" | "csv";
  file_name: string;
  byte_size: number;
  created_at: string;
}

export interface ExportResult {
  file_name: string;
  kind: "xlsx" | "pdf" | "csv";
  bytes: number;
  sha256: string;
  validated: boolean;
  download_url?: string;
}
