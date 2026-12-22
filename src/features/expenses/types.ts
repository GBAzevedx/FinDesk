/** Tipos das respostas do motor para o módulo Despesas. Dinheiro sempre em centavos inteiros. */

export type ExpenseStatus = "pending" | "submitted" | "approved" | "rejected" | "reimbursed";
export type RegistryKind = "category" | "cost_center" | "department" | "owner";

export interface RegistryItem {
  id: number;
  name: string;
  code: string;
  active: boolean;
  usage: number;
  expenses: number;
  created_at: string;
}

export type Registries = Record<RegistryKind, RegistryItem[]>;

export interface Expense {
  id: number;
  expense_date: string;
  description: string;
  amount_cents: number;
  category_id: number | null;
  category_name: string | null;
  cost_center_id: number | null;
  cost_center_name: string | null;
  department_id: number | null;
  department_name: string | null;
  owner_id: number | null;
  owner_name: string | null;
  supplier: string;
  payment_method: string;
  status: ExpenseStatus;
  status_label: string;
  notes: string;
  source: "manual" | "import";
  import_id: number | null;
  source_row: number | null;
  receipt_count: number;
  note_count: number;
  duplicate_group: number | null;
  created_at: string;
  updated_at: string;
}

export interface Receipt {
  id: number;
  original_name: string;
  extension: string;
  sha256: string;
  byte_size: number;
  created_at: string;
}

export interface ExpenseDetail extends Expense {
  duplicate_of: number[];
  receipts: Receipt[];
  notes_log: { id: number; body: string; created_at: string }[];
}

export interface ExpenseTotals {
  count: number;
  net_cents: number;
  positive_cents: number;
  negative_cents: number;
  without_receipt: number;
}

export interface ExpensePage {
  rows: Expense[];
  total: number;
  totals: ExpenseTotals;
}

export interface ExpenseFilter {
  start?: string | null;
  end?: string | null;
  statuses?: ExpenseStatus[] | null;
  category_id?: number | null;
  cost_center_id?: number | null;
  department_id?: number | null;
  owner_id?: number | null;
  search?: string | null;
  only_missing_receipt?: boolean;
  only_duplicates?: boolean;
}

export interface Overview {
  month: string;
  count: number;
  net_cents: number;
  positive_cents: number;
  negative_cents: number;
  open_count: number;
  without_receipt: number;
  previous_cents: number | null;
  change_bps: number | null;
  duplicate_groups: number;
  budgets_over: number;
  limit_violations: number;
}

export interface Budget {
  id: number;
  month: string;
  category_id: number | null;
  category_name: string | null;
  department_id: number | null;
  department_name: string | null;
  amount_cents: number;
  spent_cents: number;
  remaining_cents: number;
  used_bps: number | null;
  over: boolean;
}

export interface Limit {
  id: number;
  period: "monthly" | "per_expense";
  scope: "category" | "department" | "owner";
  ref_id: number;
  ref_name: string;
  amount_cents: number;
}

export interface LimitViolation extends Limit {
  spent_cents: number;
  excess_cents: number;
  expense_ids: number[];
}

export interface DuplicateGroup {
  group: number;
  amount_cents: number;
  supplier: string;
  count: number;
  excess_cents: number;
  expenses: Expense[];
}

export interface DuplicateRule {
  date_window_days: number;
  match_owner: boolean;
  match_description: boolean;
}

export interface Duplicates {
  rule: DuplicateRule;
  groups: DuplicateGroup[];
  group_count: number;
  expense_count: number;
  not_evaluated_no_supplier: number;
}

export interface Alerts {
  month: string;
  missing_receipts: { count: number; total_cents: number; rows: Expense[] };
  duplicates: Duplicates;
  budgets_over: Budget[];
  budgets: Budget[];
  limit_violations: LimitViolation[];
}

export interface MonthlyRow {
  group_id: number | null;
  name: string;
  current_cents: number;
  previous_cents: number | null;
  delta_cents: number | null;
  change_bps: number | null;
  base: "ok" | "none";
  current_count: number;
  previous_count: number;
}

export interface Monthly {
  month: string;
  previous_month: string;
  by: string;
  has_previous: boolean;
  rows: MonthlyRow[];
  totals: { current_cents: number; previous_cents: number | null; delta_cents: number | null; change_bps: number | null };
  methodology: string;
}

export interface ImportMapping {
  date: string;
  description: string;
  amount: string;
  category?: string | null;
  cost_center?: string | null;
  department?: string | null;
  owner?: string | null;
  supplier?: string | null;
  payment_method?: string | null;
  notes?: string | null;
}

export interface ImportPreviewRow {
  row: number;
  expense_date: string;
  description: string;
  amount_cents: number;
  supplier: string;
  category: string;
  department: string;
  owner: string;
  reason?: string;
}

export interface ImportPreview {
  dataset: { id: number; name: string; row_count: number };
  total_rows: number;
  valid_rows: number;
  rejected_rows: number;
  duplicate_rows: number;
  valid_cents: number;
  duplicate_cents: number;
  to_create: Partial<Record<RegistryKind, string[]>>;
  already_imported: { import_id: number; created_at: string; rows: number }[];
  valid: ImportPreviewRow[];
  rejected: { row: number; reason: string; raw: Record<string, string> }[];
  duplicates: ImportPreviewRow[];
  truncated: boolean;
}

export interface ImportResult {
  import_id: number;
  imported_rows: number;
  rejected_rows: number;
  skipped_duplicates: number;
  created_registries: Partial<Record<RegistryKind, string[]>>;
}

export interface ReportResult {
  file_name: string;
  kind: "xlsx" | "pdf" | "csv";
  bytes: number;
  sha256: string;
  validated: boolean;
  rows: number;
}
