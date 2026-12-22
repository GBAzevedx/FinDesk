/** Lógica pura do módulo Benefícios (testável sem DOM). */
import type { Tone } from "@/components/ui/Badge";
import type { BatchDiffStatus, BenefitImportKind, BenefitMapping, BenefitStatus } from "./types";

export const BENEFIT_STATUS: Record<BenefitStatus, { label: string; tone: Tone; hint: string }> = {
  ok: { label: "Conferido", tone: "success", hint: "Uma previsão e um crédito com o mesmo valor em centavos." },
  divergent: { label: "Valor divergente", tone: "danger", hint: "Uma previsão e um crédito com valores diferentes. Diferença = creditado − previsto." },
  duplicate_payment: { label: "Pagamento duplicado", tone: "danger", hint: "Mais de um crédito para o mesmo beneficiário e categoria no lote." },
  duplicate_expected: { label: "Previsão duplicada", tone: "warning", hint: "Mais de uma previsão para o mesmo beneficiário e categoria no lote." },
  missing_credit: { label: "Previsto sem crédito", tone: "warning", hint: "Valor previsto sem nenhum crédito correspondente." },
  unexpected_credit: { label: "Crédito sem previsão", tone: "warning", hint: "Crédito realizado sem valor previsto para a chave." },
  unregistered_credit: { label: "Crédito sem beneficiário cadastrado", tone: "danger", hint: "Crédito para um identificador que não está no cadastro de beneficiários." },
};

/** Ordem de exibição; a precedência de classificação é definida no motor (ver docs/modules/BENEFITS.md). */
export const BENEFIT_STATUS_ORDER: BenefitStatus[] = ["ok", "divergent", "duplicate_payment", "duplicate_expected", "missing_credit", "unexpected_credit", "unregistered_credit"];
export const INCONSISTENT_STATUSES: BenefitStatus[] = BENEFIT_STATUS_ORDER.filter((s) => s !== "ok");

export const BATCH_DIFF: Record<BatchDiffStatus, { label: string; tone: Tone }> = {
  new: { label: "Novo no lote", tone: "info" },
  removed: { label: "Saiu do lote", tone: "warning" },
  changed: { label: "Valor alterado", tone: "danger" },
  same: { label: "Sem alteração", tone: "neutral" },
};

export const IMPORT_KIND: Record<BenefitImportKind, { title: string; description: string; needsBatch: boolean; fields: { key: keyof BenefitMapping; label: string; required?: boolean }[] }> = {
  beneficiaries: {
    title: "Importar beneficiários",
    description: "Cadastro por CPF ou matrícula. Registros existentes são atualizados apenas nos campos mapeados.",
    needsBatch: false,
    fields: [
      { key: "ident", label: "CPF ou matrícula", required: true },
      { key: "name", label: "Nome" },
      { key: "department", label: "Departamento" },
    ],
  },
  expected: {
    title: "Importar valores previstos",
    description: "Quanto cada beneficiário deveria receber, por categoria, neste lote. Valores devem ser maiores que zero.",
    needsBatch: true,
    fields: [
      { key: "ident", label: "CPF ou matrícula", required: true },
      { key: "amount", label: "Valor", required: true },
      { key: "category", label: "Categoria" },
    ],
  },
  credits: {
    title: "Importar créditos realizados",
    description: "O que foi efetivamente creditado (arquivo de retorno do fornecedor). Estornos negativos são aceitos.",
    needsBatch: true,
    fields: [
      { key: "ident", label: "CPF ou matrícula", required: true },
      { key: "amount", label: "Valor", required: true },
      { key: "category", label: "Categoria" },
      { key: "date", label: "Data do crédito" },
      { key: "reference", label: "Referência" },
    ],
  },
};

export const BENEFIT_FIELD_SYNONYMS = {
  ident: ["cpf", "matricula", "registro", "identificador", "id"],
  name: ["nome", "beneficiario", "colaborador", "funcionario", "name"],
  department: ["departamento", "setor", "area", "lotacao", "department"],
  amount: ["valor", "credito", "amount", "total", "vlr"],
  category: ["categoria", "beneficio", "produto", "category"],
  date: ["data", "date", "dt"],
  reference: ["referencia", "pedido", "protocolo", "reference", "nsu"],
} as const satisfies Record<keyof BenefitMapping, readonly string[]>;

/** Competência no formato aaaa-mm (mês 01–12, ano 2000–2099). */
export function isValidCompetence(s: string): boolean {
  const m = /^(\d{4})-(\d{2})$/.exec(s);
  if (!m) return false;
  const y = Number(m[1]);
  const mo = Number(m[2]);
  return y >= 2000 && y <= 2099 && mo >= 1 && mo <= 12;
}

export function validateBatchForm(competence: string, name: string): { competence?: string; name?: string } {
  const errors: { competence?: string; name?: string } = {};
  if (!isValidCompetence(competence)) errors.competence = "Competência inválida (use aaaa-mm).";
  const n = name.trim();
  if (!n) errors.name = "Informe o nome do lote.";
  else if (n.length > 120) errors.name = "Máximo de 120 caracteres.";
  return errors;
}

/** Mapeamento limpo para o motor: campos vazios viram null; exige os obrigatórios do tipo. */
export function buildBenefitMapping(kind: BenefitImportKind, m: Partial<Record<keyof BenefitMapping, string>>): BenefitMapping | null {
  const fields = IMPORT_KIND[kind].fields;
  if (fields.some((f) => f.required && !m[f.key])) return null;
  const out: BenefitMapping = { ident: m.ident ?? "" };
  for (const f of fields) if (f.key !== "ident") out[f.key] = m[f.key] || null;
  return out;
}

/** Percentual de chaves conferidas, em pontos-base inteiros (null sem chaves). */
export function okShareBps(keys: number, inconsistent: number): number | null {
  if (keys <= 0) return null;
  return Math.round(((keys - inconsistent) * 10000) / keys);
}
