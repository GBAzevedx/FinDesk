// Tipos e regras puras da tela de conciliação (revisão 2 do motor).
// Estendem os tipos compartilhados de `services/engine/types.ts` sem alterá-los: campos novos são
// opcionais porque execuções anteriores à migração 10 não os possuem.
import type { Group, GroupDetail, Mapping, MappingField, ReconConfig, RunSummary, StatusCode, Strategy } from "@/services/engine/types";

export type ReconStatus = StatusCode | "late_settlement";
export type ReconField = MappingField | "discount";
export type ReconMapping = Mapping & { discount?: string };

export interface SplitOptions {
  one_to_many: boolean;
  many_to_one: boolean;
  max_group_size: number;
  window_days: number;
  max_combinations: number;
}

export const SPLIT_DEFAULTS: SplitOptions = { one_to_many: false, many_to_one: false, max_group_size: 4, window_days: 7, max_combinations: 20_000 };
export const SPLIT_LIMITS = {
  max_group_size: [2, 10],
  window_days: [0, 60],
  max_combinations: [100, 500_000],
} as const;
export const LATE_MAX_DAYS = 120;
export const MISSING_MAX_DAYS = 365;

export interface ReconConfigV2 extends Omit<ReconConfig, "left" | "right"> {
  left: { dataset_id: number; columns: ReconMapping; money_style: "br" | "us" };
  right: { dataset_id: number; columns: ReconMapping; money_style: "br" | "us" };
  split: SplitOptions;
  negative_is_reversal: boolean;
  late_settlement_days: number;
  missing_after_days: number;
}

export interface ReconGroup extends Omit<Group, "status" | "computed_status"> {
  status: ReconStatus;
  computed_status: ReconStatus;
  gross_cents?: number | null;
  discount_cents?: number | null;
  fee_cents?: number | null;
  reversal_cents?: number | null;
  rule?: string | null;
  rule_label?: string | null;
}

export interface SourceInfo {
  dataset_id: number;
  name: string;
  source_name: string | null;
  header_row: number;
  exact_lines: boolean;
  side: string;
}

export interface ReconNote {
  group_no: number;
  note: string;
  created_at: string;
}

export interface ReconGroupDetail extends Omit<GroupDetail, "status" | "computed_status" | "left_rows" | "right_rows" | "decisions"> {
  status: ReconStatus;
  computed_status: ReconStatus;
  gross_cents?: number | null;
  discount_cents?: number | null;
  fee_cents?: number | null;
  reversal_cents?: number | null;
  rule?: string | null;
  rule_label?: string | null;
  left_rows: { index: number; line?: number; cells: string[] }[];
  right_rows: { index: number; line?: number; cells: string[] }[];
  decisions: { previous_status: ReconStatus; new_status: ReconStatus; justification: string; decided_at: string }[];
  left_source?: SourceInfo;
  right_source?: SourceInfo;
  left_mapping?: Record<string, string>;
  right_mapping?: Record<string, string>;
  notes?: ReconNote[];
  explanation?: string[];
}

export interface ReconSummaryV2 extends Omit<RunSummary, "by_status"> {
  by_status: Partial<Record<ReconStatus, { groups: number; expected_cents: number; actual_cents: number; abs_difference_cents: number }>>;
  abs_difference_cents?: number;
  positive_difference_cents?: number;
  negative_difference_cents?: number;
  net_difference_cents?: number;
  tolerance?: {
    amount_tolerance_cents: number;
    date_tolerance_days: number;
    late_settlement_days: number;
    applied_groups: number;
    applied_abs_cents: number;
  };
  manual_decisions?: number;
}

export const NOTE_MAX = 2000;

/** Diferenças da execução. `null` em execuções antigas (sem os totais separados por sinal). */
export function differenceTotals(s: ReconSummaryV2 | undefined): { positive: number; negative: number; net: number; abs: number } | null {
  if (!s || s.positive_difference_cents === undefined || s.negative_difference_cents === undefined || s.net_difference_cents === undefined) return null;
  return {
    positive: s.positive_difference_cents,
    negative: s.negative_difference_cents,
    net: s.net_difference_cents,
    abs: s.abs_difference_cents ?? s.positive_difference_cents - s.negative_difference_cents,
  };
}

/** Rótulo do campo mapeado (mostrado no painel de detalhes ao lado da coluna de origem). */
export const FIELD_LABELS: Record<ReconField, string> = {
  key: "Chave",
  date: "Data",
  amount: "Valor",
  fee: "Taxa",
  net: "Líquido",
  discount: "Desconto",
  currency: "Moeda",
  status: "Situação",
  description: "Descrição",
  counterparty: "Contraparte",
};

/** Inverte o mapeamento campo → coluna em coluna → rótulos dos campos. */
export function columnRoles(mapping: Record<string, string> | undefined): Map<string, string[]> {
  const out = new Map<string, string[]>();
  for (const [field, column] of Object.entries(mapping ?? {})) {
    if (!column) continue;
    const label = FIELD_LABELS[field as ReconField] ?? field;
    out.set(column, [...(out.get(column) ?? []), label]);
  }
  return out;
}

export interface AdvancedOptions {
  split: SplitOptions;
  negativeIsReversal: boolean;
  lateDays: number;
  missingDays: number;
}

function inRange(v: number, [lo, hi]: readonly [number, number]): boolean {
  return Number.isInteger(v) && v >= lo && v <= hi;
}

/** Mesmas validações do motor (`ReconConfig`), para avisar antes de executar. */
export function advancedProblems(o: AdvancedOptions, strategy: Strategy, dateTol: number, hasDates: boolean): string[] {
  const p: string[] = [];
  const splitOn = o.split.one_to_many || o.split.many_to_one;
  if (splitOn) {
    if (!inRange(o.split.max_group_size, SPLIT_LIMITS.max_group_size)) p.push("Tamanho máximo do grupo deve ficar entre 2 e 10.");
    if (!inRange(o.split.window_days, SPLIT_LIMITS.window_days)) p.push("Janela de liquidação parcial deve ficar entre 0 e 60 dias.");
    if (!inRange(o.split.max_combinations, SPLIT_LIMITS.max_combinations)) p.push("Limite de combinações deve ficar entre 100 e 500.000.");
  }
  if (o.lateDays !== 0) {
    if (!inRange(o.lateDays, [0, LATE_MAX_DAYS])) p.push(`Prazo de liquidação atrasada deve ficar entre 0 e ${LATE_MAX_DAYS} dias.`);
    else if (strategy === "id_amount") p.push("Liquidação atrasada exige uma estratégia que compare datas.");
    else if (o.lateDays <= dateTol) p.push("O prazo de liquidação atrasada deve ser maior que a tolerância de data.");
  }
  if (o.missingDays !== 0) {
    if (!inRange(o.missingDays, [0, MISSING_MAX_DAYS])) p.push(`Prazo para considerar ausente deve ficar entre 0 e ${MISSING_MAX_DAYS} dias.`);
    else if (!hasDates) p.push("O prazo para considerar ausente exige datas nas duas fontes.");
  }
  return p;
}

export type CsvEncoding = "utf-8-sig" | "utf-8" | "cp1252";
export type CsvDelimiter = ";" | "," | "\t";

export const CSV_ENCODINGS: { id: CsvEncoding; label: string }[] = [
  { id: "utf-8-sig", label: "UTF-8 com BOM (Excel)" },
  { id: "utf-8", label: "UTF-8" },
  { id: "cp1252", label: "Windows-1252 (legado)" },
];
export const CSV_DELIMITERS: { id: CsvDelimiter; label: string }[] = [
  { id: ";", label: "Ponto e vírgula (;)" },
  { id: ",", label: "Vírgula (,) — decimal com ponto" },
  { id: "\t", label: "Tabulação" },
];
