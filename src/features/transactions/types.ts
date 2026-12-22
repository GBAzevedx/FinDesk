/** Tipos do módulo Transações (espelham engine/findesk/transactions/*). Dinheiro SEMPRE em centavos inteiros. */

export type TxRole = "expected" | "settlement" | "general";
export type TxPeriod = "all" | "this_month" | "prev_month" | "last_30" | "last_90" | "custom";
export type TxSortKey = "date" | "amount" | "net" | "identifier" | "merchant" | "category" | "status" | "source" | "recon_status" | "row";
export type TxField = "identifier" | "date" | "amount" | "net" | "fee" | "merchant" | "category" | "status" | "description";
export type MoneyStyle = "br" | "us";

export interface TxFilters {
  period: TxPeriod;
  start?: string | null;
  end?: string | null;
  tz_offset_minutes?: number;
  min_cents?: number | null;
  max_cents?: number | null;
  categories?: string[] | null;
  statuses?: string[] | null;
  recon_statuses?: string[] | null;
  source_ids?: number[] | null;
  roles?: TxRole[] | null;
  kinds?: ("normal" | "reversal")[] | null;
  search?: string | null;
}

export interface SourceConfig {
  mapping: Partial<Record<TxField, string>>;
  money_style: MoneyStyle;
  reversal_values: string[];
}

export interface TxSource {
  id: number;
  dataset_id: number;
  dataset_name: string;
  file_name: string;
  imported_at: string;
  dataset_rows: number;
  name: string;
  role: TxRole;
  role_label: string;
  mapping: Partial<Record<TxField, string>>;
  money_style: MoneyStyle;
  reversal_values: string[];
  status: "pending" | "syncing" | "ready" | "failed";
  stale: boolean;
  row_count: number;
  rejected_count: number;
  warning_count: number;
  recon_run_id: number | null;
  recon_run_name: string | null;
  recon_run_at: string | null;
  last_error: { code: string; message: string } | null;
  sync_ms: number | null;
  created_at: string;
  updated_at: string;
  synced_at: string | null;
  sync?: { accepted: number; rejected: number; fee_mismatches: number; elapsed_ms: number };
}

export interface SuggestResult {
  dataset_id: number;
  dataset_name: string;
  columns: string[];
  mapping: Partial<Record<TxField, string>>;
  money_styles: Record<string, "br" | "us" | "ambiguous" | "unknown">;
  suggested_money_style: MoneyStyle | null;
  already_registered: number | null;
  fields: { key: TxField; label: string; required: boolean }[];
}

export interface PreviewRow {
  row_index: number;
  date: string;
  time: string | null;
  amount_cents: number;
  net_cents: number | null;
  fee_cents: number | null;
  effective_cents: number;
  identifier: string | null;
  merchant: string | null;
  category: string | null;
  status: string | null;
  kind: "normal" | "reversal";
  fee_mismatch: boolean;
}

export interface PreviewResult {
  columns: string[];
  sampled: number;
  total_rows: number;
  accepted: number;
  rejected: number;
  reversals: number;
  fee_mismatches: number;
  reasons: { reason: string; label: string; count: number }[];
  accepted_rows: PreviewRow[];
  rejected_rows: { row_index: number; reason: string; reason_label: string; cells: string[] }[];
  error: { code: string; message: string } | null;
}

export interface TxRow {
  id: number;
  source_id: number;
  source_name: string;
  role: TxRole;
  row_index: number;
  date: string;
  time: string | null;
  amount_cents: number;
  net_cents: number | null;
  fee_cents: number | null;
  effective_cents: number;
  identifier: string | null;
  merchant: string | null;
  category: string | null;
  status: string | null;
  description: string | null;
  kind: "normal" | "reversal";
  fee_mismatch: boolean;
  recon_status: string;
  recon_status_label: string;
  recon_run_id: number | null;
  recon_group_no: number | null;
}

export interface TxPage {
  total: number;
  offset: number;
  rows: TxRow[];
  period: { start: string; end: string } | null;
}

export interface TxDetail extends TxRow {
  original: { column: string; value: string; field: TxField | null; field_label: string | null }[];
  origin: {
    dataset_id: number;
    dataset_name: string;
    file_name: string;
    sheet: string | null;
    imported_at: string;
    synced_at: string | null;
    data_row_number: number;
    header_row: number;
    file_line: number | null;
    file_line_exact: boolean;
  };
  recon: {
    run_id: number;
    run_name: string;
    run_created_at: string;
    group_no: number;
    status: string;
    status_label: string;
    computed_status: string;
    manual: boolean;
    expected_cents: number;
    actual_cents: number;
    difference_cents: number;
    left_count: number;
    right_count: number;
  } | null;
}

export interface FacetItem {
  value: string;
  label: string;
  count: number;
}

export interface TxFacets {
  categories: FacetItem[];
  statuses: FacetItem[];
  recon_statuses: FacetItem[];
  sources: { id: number; name: string; role: TxRole; role_label: string; count: number }[];
  date_range: { min: string; max: string } | null;
  total_transactions: number;
}

export interface TxMetrics {
  rows: number;
  count: number;
  volume_cents: number;
  ticket_cents: number | null;
  reversals: number;
  reversals_cents: number;
  linked: number;
  divergent: number;
  divergence_bps: number | null;
  pending: number;
  pending_cents: number;
  unreconciled: number;
  unreconciled_cents: number;
  expected_rows: number;
  received_count: number;
  received_cents: number;
  settlement_rows: number;
}

export type DeltaKey = "volume_cents" | "ticket_cents" | "count" | "divergence_bps" | "reversals" | "pending_cents" | "received_cents";

export interface TxSummary {
  period: { start: string; end: string } | null;
  current: TxMetrics;
  previous: TxMetrics | null;
  comparison: { status: "ok" | "no_base" | "partial_base" | "not_applicable"; period: { start: string; end: string } | null; first_date?: string | null };
  deltas: Record<DeltaKey, { previous: number | null; pct_bps: number | null }>;
  methodology: Record<string, string>;
  warnings: { code: string; message: string; run_id: number }[];
  has_expected_source: boolean;
  has_settlement_source: boolean;
  has_sources: boolean;
}

export interface TxExportResult {
  file_name: string;
  kind: "xlsx" | "pdf" | "csv";
  bytes: number;
  rows: number;
  validated: boolean;
}
