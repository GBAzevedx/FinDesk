/** Lógica pura da tela Transações (sem React) — testada em logic.test.ts. */
import { formatCents, formatDate } from "@/utils/format";
import type { TxFilters, TxPeriod, TxRow } from "./types";

// ------------------------------------------------------------------ colunas

export type ColumnId =
  | "date"
  | "identifier"
  | "merchant"
  | "category"
  | "status"
  | "recon_status"
  | "amount"
  | "fee"
  | "net"
  | "source"
  | "row";

export const COLUMN_LABELS: Record<ColumnId, string> = {
  date: "Data",
  identifier: "Identificador",
  merchant: "Estabelecimento",
  category: "Categoria",
  status: "Status/tipo",
  recon_status: "Conciliação",
  amount: "Valor bruto",
  fee: "Taxa",
  net: "Valor efetivo",
  source: "Fonte",
  row: "Linha",
};

export const ALL_COLUMNS: ColumnId[] = ["date", "identifier", "merchant", "category", "status", "recon_status", "amount", "fee", "net", "source", "row"];
export const DEFAULT_HIDDEN: ColumnId[] = ["fee", "row"];

/** Preferência de UI (somente colunas ocultas — nunca dados) no localStorage. */
export const PREFS_KEY = "findesk.transactions.columns.v1";

export function parseHiddenColumns(raw: string | null): ColumnId[] {
  if (!raw) return [...DEFAULT_HIDDEN];
  try {
    const v: unknown = JSON.parse(raw);
    if (!v || typeof v !== "object" || !Array.isArray((v as { hidden?: unknown }).hidden)) return [...DEFAULT_HIDDEN];
    const hidden = ((v as { hidden: unknown[] }).hidden).filter((c): c is ColumnId => typeof c === "string" && (ALL_COLUMNS as string[]).includes(c));
    // Nunca esconder todas as colunas: data e valor sempre visíveis.
    return [...new Set(hidden)].filter((c) => c !== "date" && c !== "amount");
  } catch {
    return [...DEFAULT_HIDDEN];
  }
}

export function serializeHiddenColumns(hidden: ColumnId[]): string {
  return JSON.stringify({ hidden: hidden.filter((c) => (ALL_COLUMNS as string[]).includes(c)) });
}

export function loadHiddenColumns(): ColumnId[] {
  try {
    return parseHiddenColumns(localStorage.getItem(PREFS_KEY));
  } catch {
    return [...DEFAULT_HIDDEN];
  }
}

export function saveHiddenColumns(hidden: ColumnId[]): void {
  try {
    localStorage.setItem(PREFS_KEY, serializeHiddenColumns(hidden));
  } catch {
    /* armazenamento indisponível: preferência só nesta sessão */
  }
}

// ------------------------------------------------------------------ filtros

export interface FilterState {
  period: TxPeriod;
  start: string;
  end: string;
  minText: string;
  maxText: string;
  categories: string[];
  statuses: string[];
  reconStatuses: string[];
  sourceIds: number[];
  search: string;
}

export const EMPTY_FILTERS: FilterState = {
  period: "all",
  start: "",
  end: "",
  minText: "",
  maxText: "",
  categories: [],
  statuses: [],
  reconStatuses: [],
  sourceIds: [],
  search: "",
};

export const PERIOD_OPTIONS: { key: TxPeriod; label: string }[] = [
  { key: "all", label: "Todo o período" },
  { key: "this_month", label: "Este mês" },
  { key: "prev_month", label: "Mês anterior" },
  { key: "last_30", label: "Últimos 30 dias" },
  { key: "last_90", label: "Últimos 90 dias" },
  { key: "custom", label: "Personalizado" },
];

/** Converte "1.234,56" em centavos; vazio → null; inválido → undefined (o campo mostra erro e o filtro não é enviado). */
export function parseMoneyFilter(text: string, parse: (t: string) => number | null): number | null | undefined {
  const t = text.trim();
  if (t === "") return null;
  const negative = t.startsWith("-");
  const cents = parse(negative ? t.slice(1) : t);
  if (cents === null) return undefined;
  return negative ? -cents : cents;
}

export function buildFilters(s: FilterState, tzOffsetMinutes: number, parse: (t: string) => number | null): { filters: TxFilters; errors: { min?: string; max?: string; period?: string } } {
  const errors: { min?: string; max?: string; period?: string } = {};
  const min = parseMoneyFilter(s.minText, parse);
  const max = parseMoneyFilter(s.maxText, parse);
  if (min === undefined) errors.min = "Valor inválido";
  if (max === undefined) errors.max = "Valor inválido";
  if (typeof min === "number" && typeof max === "number" && min > max) errors.max = "Máximo menor que o mínimo";
  let period = s.period;
  if (period === "custom" && (!s.start || !s.end || s.end < s.start)) {
    errors.period = "Informe início e fim válidos";
    period = "all";
  }
  const filters: TxFilters = {
    period,
    start: period === "custom" ? s.start : null,
    end: period === "custom" ? s.end : null,
    tz_offset_minutes: tzOffsetMinutes,
    min_cents: typeof min === "number" && !errors.max ? min : null,
    max_cents: typeof max === "number" && !errors.max ? max : null,
    categories: s.categories.length ? s.categories : null,
    statuses: s.statuses.length ? s.statuses : null,
    recon_statuses: s.reconStatuses.length ? s.reconStatuses : null,
    source_ids: s.sourceIds.length ? s.sourceIds : null,
    search: s.search.trim() ? s.search.trim() : null,
  };
  return { filters, errors };
}

export function activeFilterCount(s: FilterState): number {
  return (
    (s.period !== "all" ? 1 : 0) +
    (s.minText.trim() ? 1 : 0) +
    (s.maxText.trim() ? 1 : 0) +
    (s.categories.length ? 1 : 0) +
    (s.statuses.length ? 1 : 0) +
    (s.reconStatuses.length ? 1 : 0) +
    (s.sourceIds.length ? 1 : 0) +
    (s.search.trim() ? 1 : 0)
  );
}

// ---------------------------------------------------------------- formatação

/** Pontos-base (inteiro) → "12,34%". */
export function formatBps(bps: number | null | undefined, opts: { sign?: boolean } = {}): string {
  if (bps === null || bps === undefined) return "—";
  const neg = bps < 0;
  const abs = Math.abs(bps);
  const body = `${Math.trunc(abs / 100)},${String(abs % 100).padStart(2, "0")}%`;
  if (neg) return `-${body}`;
  return opts.sign && bps > 0 ? `+${body}` : body;
}

export type ComparisonStatus = "ok" | "no_base" | "partial_base" | "not_applicable";

export function comparisonText(status: ComparisonStatus, pctBps: number | null): string {
  if (status === "not_applicable") return "Escolha um período para comparar";
  if (status === "no_base") return "Sem base no período anterior";
  if (status === "partial_base") return "Sem base completa no período anterior";
  if (pctBps === null) return "Sem base (anterior igual a zero)";
  return `${formatBps(pctBps, { sign: true })} vs. período anterior`;
}

/** Linhas selecionadas → texto separado por tabulação (cola no Excel). Valores no padrão BR. */
export function rowsToTsv(rows: TxRow[]): string {
  const clean = (v: string | null) => (v ?? "").replace(/[\t\r\n]+/g, " ");
  const head = ["Data", "Identificador", "Estabelecimento", "Categoria", "Status", "Valor bruto", "Valor efetivo", "Conciliação", "Fonte"];
  const body = rows.map((r) =>
    [formatDate(r.date), clean(r.identifier), clean(r.merchant), clean(r.category), clean(r.status), formatCents(r.amount_cents), formatCents(r.effective_cents), r.recon_status_label, clean(r.source_name)].join("\t"),
  );
  return [head.join("\t"), ...body].join("\n");
}

export function safeFileName(s: string): string {
  return s.normalize("NFKD").replace(/[^\w\s-]/g, "").trim().replace(/\s+/g, "_").slice(0, 60) || "transacoes";
}
