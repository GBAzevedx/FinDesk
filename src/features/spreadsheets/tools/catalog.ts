import type { OperationId } from "./types";

export type Category = "combine" | "clean" | "analyze" | "compare" | "convert";

export const CATEGORIES: { id: Category; label: string; description: string }[] = [
  { id: "combine", label: "Combinar", description: "Juntar ou separar planilhas" },
  { id: "clean", label: "Limpar e padronizar", description: "Uma cópia corrigida, sem alterar o original" },
  { id: "analyze", label: "Analisar", description: "Duplicidades, vazios, filtros, totais" },
  { id: "compare", label: "Comparar e cruzar", description: "Duas planilhas por chave, PROCV/PROCX" },
  { id: "convert", label: "Converter e exportar", description: "CSV ↔ Excel, PDF" },
];

export interface ToolInfo {
  id: OperationId | "convert" | "export";
  label: string;
  description: string;
  category: Category;
}

export const TOOLS: ToolInfo[] = [
  { id: "merge", category: "combine", label: "Unificar planilhas", description: "Empilha vários conjuntos, alinhando colunas pelo nome e indicando o arquivo de origem." },
  { id: "split", category: "combine", label: "Separar por coluna", description: "Um conjunto (ou arquivo) para cada valor de uma coluna, como filial ou mês." },
  { id: "dedupe", category: "clean", label: "Remover duplicados", description: "Mantém a primeira ou a última ocorrência por colunas escolhidas." },
  { id: "trim", category: "clean", label: "Limpar espaços", description: "Remove espaços no início e no fim e espaços repetidos." },
  { id: "std_text", category: "clean", label: "Padronizar textos", description: "Maiúsculas, minúsculas ou iniciais maiúsculas; acentos opcionais." },
  { id: "std_dates", category: "clean", label: "Padronizar datas", description: "Converte para dd/mm/aaaa. Datas ambíguas vão para os rejeitados." },
  { id: "std_money", category: "clean", label: "Padronizar valores", description: "Converte valores monetários em centavos exatos; ambíguos exigem escolha." },
  { id: "rename", category: "clean", label: "Renomear colunas", description: "Novos nomes para as colunas da cópia." },
  { id: "drop", category: "clean", label: "Excluir colunas", description: "Remove colunas da cópia (o original continua completo)." },
  { id: "reorder", category: "clean", label: "Reordenar colunas", description: "Define a ordem das colunas da cópia." },
  { id: "find_duplicates", category: "analyze", label: "Identificar duplicidades", description: "Marca grupos de registros repetidos sem remover nada." },
  { id: "find_empty", category: "analyze", label: "Identificar campos vazios", description: "Linhas com campos obrigatórios em branco e totais por coluna." },
  { id: "filter", category: "analyze", label: "Filtrar linhas", description: "Condições por texto, número, dinheiro ou data, combinadas com E/OU." },
  { id: "sort", category: "analyze", label: "Ordenar", description: "Até 5 critérios, respeitando números, valores e datas." },
  { id: "group", category: "analyze", label: "Agrupar e totalizar", description: "Subtotais, médias, contagens e percentuais por grupo." },
  { id: "conditional", category: "analyze", label: "SOMASE / CONT.SE", description: "Soma e contagem das linhas que atendem a um ou mais critérios." },
  { id: "compare", category: "compare", label: "Comparar duas planilhas", description: "Por chave: só em A, só em B e diferenças coluna a coluna." },
  { id: "lookup", category: "compare", label: "Cruzar por identificador", description: "PROCV/PROCX: traz colunas de outro conjunto pela chave." },
  { id: "convert", category: "convert", label: "Converter arquivos", description: "CSV/TSV → Excel ou Excel → CSV (UTF-8 com BOM e “;” para o Excel BR)." },
  { id: "export", category: "convert", label: "Exportar conjunto", description: "XLSX, CSV ou PDF com cabeçalho repetido e paginação." },
];

export function toolLabel(id: string): string {
  return TOOLS.find((t) => t.id === id)?.label ?? id;
}
