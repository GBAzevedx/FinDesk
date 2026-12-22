/** Tipos das respostas do motor para o módulo Benefícios. Dinheiro sempre em centavos inteiros. */

export type BenefitStatus = "ok" | "divergent" | "missing_credit" | "unexpected_credit" | "duplicate_payment" | "duplicate_expected" | "unregistered_credit";
export type BenefitImportKind = "beneficiaries" | "expected" | "credits";
export type IdentKind = "cpf" | "matricula";

export interface BenefitCategory {
  id: number;
  name: string;
  active: boolean;
  sort_order: number;
  usage: number;
}

export interface Beneficiary {
  id: number;
  /** Mascarado por padrão (***.456.789-**); completo apenas com "mostrar identificadores". */
  ident: string;
  ident_kind: IdentKind;
  name: string;
  department: string;
  active: boolean;
  created_at: string;
  updated_at: string;
}

export interface BeneficiaryPage {
  rows: Beneficiary[];
  total: number;
  departments: { name: string; value: string; count: number }[];
}

export interface Batch {
  id: number;
  competence: string;
  name: string;
  created_at: string;
  expected_rows: number;
  expected_cents: number;
  credit_rows: number;
  credited_cents: number;
}

export interface BenefitMapping {
  ident: string;
  name?: string | null;
  department?: string | null;
  amount?: string | null;
  category?: string | null;
  date?: string | null;
  reference?: string | null;
}

export interface BenefitPreview {
  kind: BenefitImportKind;
  dataset: { id: number; name: string; row_count: number };
  total_rows: number;
  valid_rows: number;
  rejected_rows: number;
  valid_cents: number;
  file_duplicates: number;
  unregistered: number;
  updates: number;
  numeric_idents: number;
  already_imported: { import_id: number; created_at: string; rows: number }[];
  valid: { row: number; ident: string; name?: string; department?: string; amount_cents?: number | null; category?: string }[];
  rejected: { row: number; reason: string; raw: Record<string, string> }[];
  truncated: boolean;
}

export interface BenefitImportResult {
  import_id: number;
  kind: BenefitImportKind;
  imported_rows: number;
  rejected_rows: number;
  file_duplicates: number;
  unregistered: number;
  updates: number;
}

export interface GroupTotals {
  name: string;
  keys: number;
  inconsistent: number;
  expected_cents: number;
  credited_cents: number;
  difference_positive_cents: number;
  difference_negative_cents: number;
  difference_net_cents: number;
  difference_abs_cents: number;
}

export interface CompareSummary {
  keys: number;
  inconsistent: number;
  expected_cents: number;
  credited_cents: number;
  expected_lines: number;
  credit_lines: number;
  difference_positive_cents: number;
  difference_negative_cents: number;
  difference_net_cents: number;
  difference_abs_cents: number;
  by_status: Record<BenefitStatus, { count: number; expected_cents: number; credited_cents: number; difference_cents: number; label: string }>;
  by_department: GroupTotals[];
  by_category: GroupTotals[];
  registered_without_expected: number;
  batch: Batch;
}

export interface CompareRow {
  key: string;
  ident: string;
  name: string;
  department: string;
  registered: boolean;
  category_id: number;
  category: string;
  status: BenefitStatus;
  status_label: string;
  expected_cents: number;
  credited_cents: number;
  difference_cents: number;
  abs_difference_cents: number;
  expected_lines: number;
  credit_lines: number;
}

export interface CompareResult {
  summary: CompareSummary;
  total: number;
  rows: CompareRow[];
}

export type BatchDiffStatus = "new" | "removed" | "changed" | "same";

export interface BatchCompareRow {
  key: string;
  ident: string;
  name: string;
  department: string;
  category: string;
  status: BatchDiffStatus;
  base_cents: number | null;
  current_cents: number | null;
  delta_cents: number;
}

export interface BatchGroup {
  name: string;
  base_cents: number;
  current_cents: number;
  delta_cents: number;
  change_bps: number | null;
}

export interface BatchCompareResult {
  base: Batch;
  current: Batch;
  basis: "expected" | "credited";
  counts: Record<BatchDiffStatus, number>;
  totals: { base_cents: number; current_cents: number; delta_cents: number; change_bps: number | null; increase_cents: number; decrease_cents: number };
  by_category: BatchGroup[];
  by_department: BatchGroup[];
  total: number;
  rows: BatchCompareRow[];
}
