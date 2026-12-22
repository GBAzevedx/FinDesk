/**
 * Parâmetros das ferramentas de planilha: valores padrão, validação antes da prévia e montagem
 * da chamada ao motor. Funções puras (testadas em params.test.ts).
 *
 * Os conjuntos escolhidos ficam fora dos parâmetros (seleção separada): assim um modelo salvo
 * pode ser reaplicado a outros conjuntos.
 */

import type { OperationId } from "./types";

export type ValueType = "text" | "number" | "money" | "date";
export type Style = "br" | "us";
export type CondOp = "eq" | "ne" | "contains" | "not_contains" | "starts_with" | "ends_with" | "gt" | "gte" | "lt" | "lte" | "empty" | "not_empty";

export interface Condition {
  column: string;
  op: CondOp;
  value: string | null;
  type: ValueType;
  money_style: Style;
  case_sensitive: boolean;
}

export interface SortKey {
  column: string;
  type: ValueType;
  desc: boolean;
  money_style: Style;
}

export type AggFunc = "sum" | "avg" | "min" | "max" | "count" | "count_non_empty" | "pct";
export interface Aggregation {
  func: AggFunc;
  column: string | null;
  type: "money" | "number";
  money_style: Style;
}

export interface SumColumn {
  column: string;
  type: "money" | "number";
  money_style: Style;
}

export interface ParamsMap {
  merge: { align: "by_name" | "by_position"; match_names: "exact" | "normalized"; add_source_column: boolean; source_column_name: string };
  split: { column: string; max_parts: number; case_sensitive: boolean };
  dedupe: { columns: string[]; keep: "first" | "last"; case_sensitive: boolean; trim: boolean; ignore_empty_keys: boolean };
  find_duplicates: { columns: string[]; only_duplicates: boolean; case_sensitive: boolean; trim: boolean; ignore_empty_keys: boolean };
  find_empty: { columns: string[]; mode: "any" | "all" };
  std_dates: { columns: string[]; order: "dmy" | "mdy"; on_invalid: "reject" | "keep"; output: "date" | "text"; keep_time: boolean };
  std_money: { columns: string[]; style: "auto" | Style; output: "number" | "cents" | "br_text"; on_invalid: "reject" | "keep" };
  trim: { columns: string[]; collapse_internal: boolean; remove_line_breaks: boolean };
  std_text: { columns: string[]; case: "none" | "upper" | "lower" | "title"; remove_accents: boolean; trim: boolean };
  rename: { mapping: Record<string, string> };
  drop: { columns: string[] };
  reorder: { order: string[] };
  filter: { conditions: Condition[]; combinator: "and" | "or" };
  sort: { keys: SortKey[] };
  group: {
    group_by: string[];
    aggregations: Aggregation[];
    include_total: boolean;
    subtotals: boolean;
    case_sensitive: boolean;
    order: "key" | "first_seen";
  };
  conditional: { conditions: Condition[]; combinator: "and" | "or"; sum_columns: SumColumn[]; group_by: string | null };
  compare: {
    key_left: string[];
    key_right: string[];
    compare_columns: { left: string; right: string }[];
    case_sensitive: boolean;
    typed: boolean;
    money_style: Style;
    include_equal: boolean;
  };
  lookup: {
    key_left: string[];
    key_right: string[];
    bring: { column: string; as_name: string | null }[];
    on_duplicate: "none" | "first" | "last";
    missing_value: string;
    status_column: boolean;
    case_sensitive: boolean;
  };
}

export type AnyParams = ParamsMap[OperationId];

export type SourceKind = "one" | "two" | "many";

export function sourceKind(op: OperationId): SourceKind {
  if (op === "merge") return "many";
  if (op === "compare" || op === "lookup") return "two";
  return "one";
}

export function newCondition(column = ""): Condition {
  return { column, op: "eq", value: "", type: "text", money_style: "br", case_sensitive: false };
}

export function defaultParams<K extends OperationId>(op: K): ParamsMap[K] {
  const d: { [P in OperationId]: ParamsMap[P] } = {
    merge: { align: "by_name", match_names: "normalized", add_source_column: true, source_column_name: "Arquivo de origem" },
    split: { column: "", max_parts: 200, case_sensitive: false },
    dedupe: { columns: [], keep: "first", case_sensitive: false, trim: true, ignore_empty_keys: true },
    find_duplicates: { columns: [], only_duplicates: true, case_sensitive: false, trim: true, ignore_empty_keys: true },
    find_empty: { columns: [], mode: "any" },
    std_dates: { columns: [], order: "dmy", on_invalid: "reject", output: "date", keep_time: false },
    std_money: { columns: [], style: "auto", output: "number", on_invalid: "reject" },
    trim: { columns: [], collapse_internal: true, remove_line_breaks: false },
    std_text: { columns: [], case: "none", remove_accents: false, trim: true },
    rename: { mapping: {} },
    drop: { columns: [] },
    reorder: { order: [] },
    filter: { conditions: [newCondition()], combinator: "and" },
    sort: { keys: [{ column: "", type: "text", desc: false, money_style: "br" }] },
    group: {
      group_by: [],
      aggregations: [{ func: "count", column: null, type: "money", money_style: "br" }],
      include_total: true,
      subtotals: false,
      case_sensitive: false,
      order: "key",
    },
    conditional: { conditions: [newCondition()], combinator: "and", sum_columns: [], group_by: null },
    compare: { key_left: [], key_right: [], compare_columns: [], case_sensitive: false, typed: true, money_style: "br", include_equal: true },
    lookup: { key_left: [], key_right: [], bring: [], on_duplicate: "none", missing_value: "", status_column: true, case_sensitive: false },
  };
  return structuredClone(d[op]) as ParamsMap[K];
}

/** Monta os parâmetros enviados ao motor: configuração + conjuntos escolhidos. */
export function toPayload(op: OperationId, p: AnyParams, sel: number[]): Record<string, unknown> {
  const kind = sourceKind(op);
  const base = structuredClone(p) as Record<string, unknown>;
  if (op === "rename") {
    // Só envia o que realmente muda de nome.
    const mapping = (p as ParamsMap["rename"]).mapping;
    base.mapping = Object.fromEntries(Object.entries(mapping).filter(([k, v]) => v.trim() !== "" && v.trim() !== k));
  }
  if (op === "lookup") {
    base.bring = (p as ParamsMap["lookup"]).bring.map((b) => ({ column: b.column, as_name: b.as_name?.trim() ? b.as_name.trim() : null }));
  }
  if (kind === "many") return { ...base, dataset_ids: sel };
  if (kind === "two") return { ...base, left_id: sel[0], right_id: sel[1] };
  return { ...base, dataset_id: sel[0] };
}

/** Aplica um modelo salvo: começa dos padrões e sobrepõe só as chaves conhecidas. */
export function applyTemplate<K extends OperationId>(op: K, saved: Record<string, unknown>): ParamsMap[K] {
  const base = defaultParams(op) as Record<string, unknown>;
  for (const k of Object.keys(base)) if (k in saved) base[k] = saved[k];
  return base as ParamsMap[K];
}

const TYPED_OPS: CondOp[] = ["gt", "gte", "lt", "lte"];

function checkConditions(conds: Condition[], cols: string[]): string | null {
  if (conds.length === 0) return "Adicione ao menos uma condição.";
  for (const [i, c] of conds.entries()) {
    if (!c.column || !cols.includes(c.column)) return `Escolha a coluna da condição ${i + 1}.`;
    if (c.op !== "empty" && c.op !== "not_empty" && (c.value ?? "").trim() === "") return `Informe o valor da condição ${i + 1}.`;
    if (TYPED_OPS.includes(c.op) && c.type === "text") return `Na condição ${i + 1}, escolha o tipo (número, dinheiro ou data) para comparar maior/menor.`;
  }
  return null;
}

/** Mensagem do primeiro problema da configuração, ou `null` se pronta para a prévia. */
export function validate(op: OperationId, p: AnyParams, sel: number[], colsA: string[], colsB: string[] = []): string | null {
  const kind = sourceKind(op);
  if (kind === "one" && sel.length !== 1) return "Escolha o conjunto de dados.";
  if (kind === "two" && (sel.length !== 2 || sel[0] === sel[1])) return "Escolha dois conjuntos diferentes (A e B).";
  if (kind === "many" && sel.length < 2) return "Escolha ao menos dois conjuntos para unificar.";
  const has = (c: string) => colsA.includes(c);
  switch (op) {
    case "split": {
      const q = p as ParamsMap["split"];
      return q.column && has(q.column) ? null : "Escolha a coluna que separa os arquivos.";
    }
    case "std_dates":
    case "std_money":
    case "std_text":
    case "drop": {
      const q = p as { columns: string[] };
      if (q.columns.length === 0) return "Escolha ao menos uma coluna.";
      if (op === "drop" && q.columns.length >= colsA.length) return "Não é possível excluir todas as colunas.";
      return null;
    }
    case "reorder":
      return (p as ParamsMap["reorder"]).order.length ? null : "Defina a nova ordem das colunas.";
    case "rename": {
      const m = (p as ParamsMap["rename"]).mapping;
      const changed = Object.entries(m).filter(([k, v]) => v.trim() !== "" && v.trim() !== k);
      if (changed.length === 0) return "Informe ao menos um novo nome.";
      const finalNames = colsA.map((c) => (m[c]?.trim() ? m[c]!.trim() : c));
      const dupe = finalNames.find((n, i) => finalNames.indexOf(n) !== i);
      return dupe ? `O nome “${dupe}” ficaria repetido.` : null;
    }
    case "filter":
      return checkConditions((p as ParamsMap["filter"]).conditions, colsA);
    case "conditional": {
      const q = p as ParamsMap["conditional"];
      return checkConditions(q.conditions, colsA) ?? (q.sum_columns.some((s) => !has(s.column)) ? "Escolha a coluna de cada soma." : null);
    }
    case "sort": {
      const keys = (p as ParamsMap["sort"]).keys;
      if (keys.length === 0 || keys.some((k) => !has(k.column))) return "Escolha a coluna de cada critério de ordenação.";
      return null;
    }
    case "group": {
      const q = p as ParamsMap["group"];
      if (q.aggregations.length === 0) return "Adicione ao menos um cálculo.";
      if (q.aggregations.some((a) => a.func !== "count" && (!a.column || !has(a.column)))) return "Escolha a coluna de cada cálculo.";
      return null;
    }
    case "compare":
    case "lookup": {
      const q = p as ParamsMap["compare"] | ParamsMap["lookup"];
      if (q.key_left.length === 0) return "Escolha a coluna-chave de A.";
      const right = q.key_right.length ? q.key_right : q.key_left;
      if (right.length !== q.key_left.length) return "Use o mesmo número de colunas-chave em A e B.";
      if (right.some((c) => !colsB.includes(c))) return "A coluna-chave não existe em B; escolha a correspondente.";
      if (op === "lookup" && (q as ParamsMap["lookup"]).bring.length === 0) return "Escolha ao menos uma coluna para trazer de B.";
      return null;
    }
    default:
      return null;
  }
}

/** Nome de arquivo seguro para sugerir no diálogo de salvar. */
export function safeFileName(s: string): string {
  return (
    s
      .normalize("NFKD")
      .replace(/[\u0300-\u036f]/g, "")
      .replace(/[^\w\s.-]/g, " ")
      .trim()
      .replace(/\s+/g, "_")
      .slice(0, 80) || "planilha"
  );
}
