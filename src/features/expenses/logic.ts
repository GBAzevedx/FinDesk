/** Lógica pura do módulo Despesas (sem React): formatação, validação de formulário e meses. */
import type { Tone } from "@/components/ui/Badge";
import { parseCentsInput } from "@/utils/format";
import type { ExpenseStatus, RegistryKind } from "./types";

export const EXPENSE_STATUS: Record<ExpenseStatus, { label: string; tone: Tone }> = {
  pending: { label: "Pendente", tone: "warning" },
  submitted: { label: "Enviada", tone: "info" },
  approved: { label: "Aprovada", tone: "success" },
  rejected: { label: "Rejeitada", tone: "neutral" },
  reimbursed: { label: "Reembolsada", tone: "primary" },
};
export const EXPENSE_STATUS_ORDER: ExpenseStatus[] = ["pending", "submitted", "approved", "rejected", "reimbursed"];

export const REGISTRY_META: Record<RegistryKind, { label: string; plural: string; field: "category_id" | "cost_center_id" | "department_id" | "owner_id" }> = {
  category: { label: "Categoria", plural: "Categorias", field: "category_id" },
  cost_center: { label: "Centro de custo", plural: "Centros de custo", field: "cost_center_id" },
  department: { label: "Departamento", plural: "Departamentos", field: "department_id" },
  owner: { label: "Responsável", plural: "Responsáveis", field: "owner_id" },
};
export const REGISTRY_KINDS: RegistryKind[] = ["category", "cost_center", "department", "owner"];

export const PAYMENT_METHODS = ["Cartão corporativo", "Cartão pessoal (reembolso)", "Pix", "Transferência", "Boleto", "Dinheiro", "Adiantamento"];

/** Pontos-base (1 bp = 0,01%) → "12,34%"; null → "sem base" (nunca um crescimento inventado). */
export function formatBps(bps: number | null | undefined, opts: { sign?: boolean } = {}): string {
  if (bps === null || bps === undefined) return "sem base";
  const negative = bps < 0;
  const abs = Math.abs(bps);
  const body = `${new Intl.NumberFormat("pt-BR").format(Math.trunc(abs / 100))},${String(abs % 100).padStart(2, "0")}%`;
  if (negative) return `-${body}`;
  return opts.sign && bps > 0 ? `+${body}` : body;
}

/** Valor digitado com sinal opcional ("-45,90" = estorno). null = inválido; vazio também é inválido aqui. */
export function parseSignedCents(text: string): number | null {
  const t = text.trim();
  if (t === "") return null;
  const negative = t.startsWith("-");
  const body = negative ? t.slice(1).trim() : t;
  if (body === "") return null;
  const cents = parseCentsInput(body);
  if (cents === null) return null;
  return negative ? -cents : cents;
}

/** Centavos → texto editável no padrão BR, sem "R$" ("1.234,56" / "-45,90"). */
export function centsToInput(cents: number): string {
  const negative = cents < 0;
  const abs = Math.abs(cents);
  const body = `${new Intl.NumberFormat("pt-BR").format(Math.trunc(abs / 100))},${String(abs % 100).padStart(2, "0")}`;
  return negative ? `-${body}` : body;
}

export function monthOf(date: Date = new Date()): string {
  return `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, "0")}`;
}

export function shiftMonth(month: string, delta: number): string {
  const [y, m] = month.split("-").map(Number) as [number, number];
  const total = y * 12 + (m - 1) + delta;
  return `${Math.floor(total / 12)}-${String((total % 12) + 1).padStart(2, "0")}`;
}

export function monthRange(month: string): { start: string; end: string } {
  const [y, m] = month.split("-").map(Number) as [number, number];
  const last = new Date(Date.UTC(y, m, 0)).getUTCDate();
  return { start: `${month}-01`, end: `${month}-${String(last).padStart(2, "0")}` };
}

const MONTHS = ["janeiro", "fevereiro", "março", "abril", "maio", "junho", "julho", "agosto", "setembro", "outubro", "novembro", "dezembro"];

export function formatMonth(month: string): string {
  const [y, m] = month.split("-").map(Number) as [number, number];
  return `${MONTHS[m - 1] ?? "?"} de ${y}`;
}

export function isValidIsoDate(s: string): boolean {
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(s);
  if (!m) return false;
  const d = new Date(Date.UTC(Number(m[1]), Number(m[2]) - 1, Number(m[3])));
  return d.getUTCFullYear() === Number(m[1]) && d.getUTCMonth() === Number(m[2]) - 1 && d.getUTCDate() === Number(m[3]);
}

export interface ExpenseFormValues {
  expense_date: string;
  description: string;
  amount: string;
  category_id: string;
  cost_center_id: string;
  department_id: string;
  owner_id: string;
  supplier: string;
  payment_method: string;
  status: ExpenseStatus;
  notes: string;
}

export interface ExpensePayload {
  expense_date: string;
  description: string;
  amount_cents: number;
  category_id: number | null;
  cost_center_id: number | null;
  department_id: number | null;
  owner_id: number | null;
  supplier: string;
  payment_method: string;
  status: ExpenseStatus;
  notes: string;
}

const idOrNull = (v: string): number | null => (v === "" ? null : Number(v));

/** Valida o formulário. Valor via parseCentsInput (com sinal opcional); nunca float. */
export function validateExpenseForm(v: ExpenseFormValues): { errors: Partial<Record<keyof ExpenseFormValues, string>>; payload: ExpensePayload | null } {
  const errors: Partial<Record<keyof ExpenseFormValues, string>> = {};
  if (!isValidIsoDate(v.expense_date)) errors.expense_date = "Informe uma data válida.";
  if (v.description.trim() === "") errors.description = "Informe a descrição.";
  else if (v.description.trim().length > 300) errors.description = "Até 300 caracteres.";
  const cents = parseSignedCents(v.amount);
  if (cents === null) errors.amount = "Valor inválido. Use o formato 1.234,56 (negativo para estorno).";
  else if (cents === 0) errors.amount = "O valor não pode ser zero.";
  if (v.supplier.length > 160) errors.supplier = "Até 160 caracteres.";
  if (v.notes.length > 2000) errors.notes = "Até 2.000 caracteres.";
  if (Object.keys(errors).length > 0 || cents === null) return { errors, payload: null };
  return {
    errors,
    payload: {
      expense_date: v.expense_date,
      description: v.description.trim(),
      amount_cents: cents,
      category_id: idOrNull(v.category_id),
      cost_center_id: idOrNull(v.cost_center_id),
      department_id: idOrNull(v.department_id),
      owner_id: idOrNull(v.owner_id),
      supplier: v.supplier.trim(),
      payment_method: v.payment_method.trim(),
      status: v.status,
      notes: v.notes.trim(),
    },
  };
}

/** Nome de arquivo seguro para o diálogo de salvar. */
export function safeFileName(s: string): string {
  return (
    s
      .normalize("NFKD")
      .replace(/[\u0300-\u036f]/g, "")
      .replace(/[^\w\s-]/g, "")
      .trim()
      .replace(/\s+/g, "_")
      .slice(0, 60) || "relatorio"
  );
}

/** Normaliza um nome de coluna para comparação (sem acentos, caixa ou pontuação). */
export function normalizeHeader(s: string): string {
  return s
    .normalize("NFD")
    .replace(/[\u0300-\u036f]/g, "")
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, " ")
    .trim();
}

/**
 * Sugestão de mapeamento por nome de coluna — apenas sugestão: o usuário revisa antes da prévia.
 * Cada coluna é usada no máximo uma vez; o primeiro sinônimo encontrado vence.
 */
export function guessMapping<F extends string>(columns: string[], synonyms: Record<F, readonly string[]>): Partial<Record<F, string>> {
  const norm = columns.map((c) => ({ c, n: normalizeHeader(c) }));
  const used = new Set<string>();
  const out: Partial<Record<F, string>> = {};
  for (const field of Object.keys(synonyms) as F[]) {
    for (const syn of synonyms[field]) {
      const hit = norm.find((x) => !used.has(x.c) && ` ${x.n} `.includes(` ${syn} `));
      if (hit) {
        out[field] = hit.c;
        used.add(hit.c);
        break;
      }
    }
  }
  return out;
}

export const EXPENSE_FIELD_SYNONYMS = {
  date: ["data", "date", "dt", "vencimento"],
  amount: ["valor", "amount", "total", "vlr"],
  description: ["descricao", "historico", "description", "memo", "item"],
  supplier: ["fornecedor", "estabelecimento", "favorecido", "supplier", "merchant"],
  category: ["categoria", "category", "natureza"],
  cost_center: ["centro de custo", "centro", "cc", "cost center"],
  department: ["departamento", "setor", "area", "department"],
  owner: ["responsavel", "colaborador", "funcionario", "solicitante", "owner"],
  payment_method: ["forma de pagamento", "pagamento", "meio", "payment"],
  notes: ["observacoes", "observacao", "obs", "notas", "notes"],
} as const satisfies Record<string, readonly string[]>;
