# Módulo Planilhas (Central de Planilhas)

Status: **Implementado e testado** (motor, protocolo e interface). **Ainda não validado visualmente**: nesta etapa não foram usados navegador, servidor de desenvolvimento nem Tauri.

## Visão geral

- **Importação** (`engine/findesk/ingestion/**`, `engine/findesk/services/datasets.py`):
  - Formatos: CSV, TSV, TXT e XLSX, com vários arquivos de uma vez.
  - Em pastas de trabalho, cada aba escolhida (ou todas) vira um conjunto separado.
  - Opções: codificação, separador, linha do cabeçalho e nomes de coluna personalizados.
  - O perfil de cada coluna mostra o tipo detectado, a quantidade de valores fora do padrão e as ambiguidades.
- **Ferramentas** (`engine/findesk/sheets/**`): 18 operações sobre conjuntos já importados.
  - Toda operação tem duas fases. A **prévia** processa todas as linhas e não grava nada. A **execução** grava um conjunto **derivado novo**.
  - Os conjuntos de origem e os arquivos originais **nunca** são alterados.
- **Exportação e conversão** (`sheets/export.py`): geram XLSX, CSV e PDF.
  - Os arquivos são sempre novos e nunca sobrescrevem um existente.
  - A gravação é atômica (`atomic_write`), com fórmulas neutralizadas e validação final que reabre o arquivo.
- **Interface** (`src/features/spreadsheets/**`):
  - Lista e detalhe dos conjuntos; o botão "Analisar com IA" foi mantido.
  - Área **Ferramentas** com cartões por categoria e um assistente passo a passo.
  - Diálogos "Converter arquivos" e "Exportar conjunto".
  - `ImportDialog` estendido.

## Métodos do protocolo (`protocol/m_sheets.py` ↔ `src-tauri/src/allow/sheets.rs`)

| Método | Uso | Longo |
|---|---|---|
| `sheets.catalog` | Lista de operações (id, rótulo, categoria) | não |
| `sheets.inspect` | Prévia de um arquivo (`file`); inclui `sheets_info` (abas com linhas e colunas). Erro do arquivo volta como `{ok:false,error}` | sim |
| `sheets.inspect_many` | Prévia de vários arquivos (`files`); o erro de um arquivo não impede os demais | sim |
| `sheets.import` | Importa `files` com `items[i] = {options, sheets: null \| "all" \| [nomes], name}`. Retorna `{imported, failed}` | sim |
| `sheets.profile` | Perfil das colunas de um conjunto: tipo, vazios, valores inválidos | sim |
| `sheets.preview` | `{operation, params, sample_rows}`: contagens completas, amostras e nada gravado | sim |
| `sheets.run` | Executa e grava o derivado. Pode exportar em seguida: `out_file` (resultado principal) ou `out_dir` + `export_kind` (todas as partes) | sim |
| `sheets.export` | Exporta um conjunto para `out_file` (XLSX, CSV ou PDF) | sim |
| `sheets.export_many` | Exporta vários conjuntos para uma pasta (`out_dir`) | sim |
| `sheets.convert` | Converte arquivos (`files`) CSV/TSV → XLSX ou XLSX → CSV, gravando em `out_dir` | sim |
| `sheets.template.list` / `.save` / `.delete` | Modelos reutilizáveis de parâmetros | não |
| `sheets.dataset.delete` | Exclui um conjunto **derivado**; importados são recusados | não |

O frontend envia apenas tokens: `file`, `files`, `out_file` e `out_dir`. O shell Rust e a ponte de desenvolvimento os trocam pelos caminhos (`path`, `paths`, `out_path` e `out_dir_path`). Os métodos `dataset.*` continuam existindo, sem alteração de nome nem de assinatura.

## Operações e parâmetros

Os modelos pydantic ficam em `sheets/models.py` (`extra="forbid"`). Parâmetros inválidos retornam `invalid_params`, e uma coluna inexistente retorna `column_not_found`.

| Operação | Parâmetros principais | Saída |
|---|---|---|
| `merge` | `dataset_ids` (≥2), `align` by_name/by_position, `match_names` normalized/exact, `add_source_column`, `source_column_name` | Pilha única. A coluna "Arquivo de origem" traz o arquivo e a aba |
| `split` | `column`, `max_parts` (≤200), `case_sensitive` | Um conjunto por valor, com os vazios em "(vazio)". Exporta um arquivo por parte para a pasta |
| `dedupe` | `columns` (vazio = linha inteira), `keep` first/last, `trim`, `case_sensitive`, `ignore_empty_keys` | Cópia sem as repetições; `duplicate_rows` e `duplicate_groups` |
| `find_duplicates` | Mesmos parâmetros de `dedupe` + `only_duplicates` | Linhas marcadas com "Grupo de duplicidade", "Ocorrência" e "Ocorrências no grupo", sem remover nada |
| `find_empty` | `columns` (vazio = todas), `mode` any/all | Linhas com vazios + "Campos vazios"; `per_column` |
| `std_dates` | `columns`, `order` dmy/mdy, `on_invalid` reject/keep, `output` date/text, `keep_time` | Datas em dd/mm/aaaa |
| `std_money` | `columns`, `style` auto/br/us, `output` number/cents/br_text, `on_invalid` | Valores exatos e `totals_cents` |
| `trim` | `columns`, `collapse_internal`, `remove_line_breaks` | Texto sem espaços sobrando |
| `std_text` | `columns`, `case` none/upper/lower/title, `remove_accents`, `trim` | Texto padronizado |
| `rename` / `drop` / `reorder` | `mapping` / `columns` / `order` | Cópia com as colunas ajustadas |
| `filter` | `conditions[]` (`column`, `op`, `value`, `type` text/number/money/date, `money_style`, `case_sensitive`), `combinator` and/or | Linhas que atendem ao filtro |
| `sort` | `keys[]` (≤5: `column`, `type`, `desc`, `money_style`) | Ordenação estável e tipada, com os vazios no fim |
| `group` | `group_by` (≤5), `aggregations[]` (sum/avg/min/max/count/count_non_empty/pct), `include_total`, `subtotals`, `order` | Tabela de totais, com subtotais e "Total geral" |
| `conditional` | `conditions`, `combinator`, `sum_columns[]`, `group_by` opcional | SOMASE/SOMASES e CONT.SE/CONT.SES: `count` e `sums[].cents` |
| `compare` | `left_id`, `right_id`, `key_left`, `key_right`, `compare_columns`, `typed`, `money_style`, `include_equal` | Situação (Só em A / Só em B / Igual / Diferente / Chave repetida) e "X (A)/X (B)" |
| `lookup` | `left_id`, `right_id`, chaves, `bring[]` (`as_name`), `on_duplicate` none/first/last, `missing_value`, `status_column` | PROCV/PROCX com a coluna "Resultado da busca" |

Linhas que não podem ser processadas, como data ambígua, valor inválido ou condição não comparável no tipo escolhido, **são rejeitadas com o motivo**. Na execução elas vão para um conjunto derivado separado, "(rejeitados)", que tem a coluna "Motivo da rejeição". Nenhuma linha some em silêncio.

## Regras de arredondamento e ambiguidade

- **Dinheiro sempre em centavos `int`**, com `Decimal` apenas na conversão (`core.money`). Somas são exatas.
  - Médias e percentuais usam `ROUND_HALF_UP` com 2 casas: 0,005 vira 0,01.
  - O percentual de cada grupo é calculado sobre o total geral dos valores válidos.
- **Estilo monetário**:
  - `auto` só é aceito quando a coluna é inequivocamente BR ou US.
  - `1.234` sem vírgula é **ambíguo**: a prévia falha com `money_style_ambiguous` e exige a escolha de BR ou US.
  - O ruído de ponto flutuante do Excel, como 0,30000000000000004, é corrigido de forma determinística pelo `parse_money`.
  - Valores com mais de 2 casas decimais reais são rejeitados.
- **Datas**:
  - Ano com 2 dígitos é rejeitado.
  - Em `dmy`, se a coluna tiver evidência de mês/dia (por exemplo, 12/25/2025), as datas em que dia e mês são ≤ 12 e diferentes entre si viram ambíguas e são rejeitadas. Aparece o aviso `date_order_month_first`.
  - Para converter nesse caso, o usuário precisa escolher `mdy` explicitamente.
- **Identificadores** com zeros à esquerda continuam texto: "001" e "1" são chaves diferentes. Em chaves numéricas vindas do XLSX, `123.0` é tratado como "123".
- Comparações de chave ignoram espaços nas pontas e diferenças de maiúsculas (configurável).
  - Acentos **não** são ignorados em chaves, apenas em nomes de coluna (`match_names=normalized`) e no `split`, que agrupa sem diferenciar maiúsculas.
- **Sem tolerância monetária implícita**: `compare` com `typed` compara valores exatos.

## Exportação

- **XLSX** (xlsxwriter, `constant_memory`):
  - Texto com fórmulas neutralizadas (`'=`).
  - Dinheiro com o formato `#,##0.00`, percentuais e datas `dd/mm/yyyy`.
  - Números com mais de 15 dígitos são gravados como texto.
  - Validação: reabre com openpyxl e confere o cabeçalho e o número de linhas.
- **CSV**:
  - Padrão Excel BR: UTF-8 com BOM, `;` e números `1234,56`.
  - Também aceita UTF-8 ou Windows-1252. Caracteres fora do Windows-1252 retornam `encoding_error`, sem deixar arquivo parcial.
  - Validação: releitura e contagem das linhas.
- **PDF** (reportlab):
  - A4 paisagem, cabeçalho repetido em todas as páginas, "Página X de Y" e data de geração.
  - Limites: 20 colunas e 20.000 linhas (`LimitExceededError`).
  - Validação com pypdf.
- **Pastas de saída**: nome livre automático, como "nome (2).xlsx". Nunca sobrescreve.
- **Registro**: cada exportação grava uma linha em `exports` e em `operations`, com kind `sheets`.

## Migração 4 (`storage/m004_sheets.py`)

```sql
ALTER TABLE datasets ADD COLUMN origin TEXT NOT NULL DEFAULT 'import' CHECK (origin IN ('import', 'derived'));
ALTER TABLE datasets ADD COLUMN parent_ids_json TEXT;
ALTER TABLE datasets ADD COLUMN operation TEXT;
ALTER TABLE datasets ADD COLUMN params_json TEXT;
ALTER TABLE datasets ADD COLUMN column_types_json TEXT;
CREATE INDEX ix_datasets_origin ON datasets(origin);
CREATE TABLE sheets_templates (
  id INTEGER PRIMARY KEY,
  name TEXT NOT NULL UNIQUE,
  operation TEXT NOT NULL,
  params_json TEXT NOT NULL,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
) STRICT;
CREATE INDEX ix_sheets_templates_operation ON sheets_templates(operation);
```

- `datasets` **não** é recriada, porque `recon_runs` tem chaves estrangeiras para ela.
- Os derivados herdam o `source_kind` do primeiro conjunto de origem, o que respeita o CHECK `csv/xlsx/demo`.
  - Na demonstração, os derivados ficam no `demo.sqlite3`.
- `column_types_json` registra colunas `money`, `percent`, `date` ou `number`. O `dataset.rows` usa esses tipos para exibir valores no formato BR.

## Desempenho medido

Ambiente: Windows 11, Python 3.13, SQLite local, base sintética de 100.000 linhas × 5 colunas (código, nome, data, valor BR, cidade). Script: `perf.py` (fora do repositório).

Medição de 22/12/2026. A coluna de memória vem de uma segunda execução com `tracemalloc`, que deixa o processo várias vezes mais lento; por isso os tempos da tabela são da execução sem rastreamento.

| Etapa (100 mil linhas) | Prévia | Execução (grava + valida) | Pico de memória Python na execução | Linhas no resultado |
|---|---|---|---|---|
| Análise do CSV (perfil de 5 mil linhas + contagem) | 0,40 s | — | — | — |
| Importação do CSV | — | 0,82 s | — | 100.000 |
| Limpar espaços | 0,96 s | 1,92 s | 6,2 MB | 100.000 |
| Padronizar datas | 1,62 s | 2,49 s | 6,2 MB | 100.000 |
| Padronizar valores | 1,33 s | 2,55 s | 6,2 MB | 100.000 |
| Remover duplicados | 0,83 s | 1,44 s | 18,6 MB | 60.432 |
| Identificar duplicidades | 1,36 s | 2,01 s | 21,0 MB | 67.073 |
| Filtrar (valor > 10.000,00) | 1,09 s | 1,86 s | 6,3 MB | 80.022 |
| Ordenar (cidade + valor desc.) | 1,70 s | 3,58 s | 43,8 MB | 100.000 |
| Agrupar (4 cálculos) | 2,76 s | 2,61 s | 6,0 MB | 9 |
| SOMASE/CONT.SE | 0,69 s | 0,71 s | 5,9 MB | 1 |
| Unificar (100 mil + 50 mil) | 0,74 s | 2,10 s | 6,2 MB | 150.000 |
| Comparar (100 mil × 50 mil) | 2,73 s | 3,71 s | 38,2 MB | 100.000 |
| PROCV/PROCX (100 mil × 50 mil) | 1,25 s | 2,09 s | 20,5 MB | 100.000 |
| Separar por coluna (8 partes) | 0,75 s | 1,49 s | 9,2 MB | 100.000 |
| Exportar XLSX | — | 14,32 s | — | 100.000 |
| Exportar CSV | — | 1,36 s | — | 100.000 |

A exportação para XLSX é a etapa mais lenta: a escrita do xlsxwriter mais a validação, que reabre o arquivo com o openpyxl. Ela roda com progresso e cancelamento, sem travar a interface, porque o motor é um processo separado.

Observações:

- A prévia processa todas as linhas, mas guarda só as amostras.
- A execução grava cada derivado numa única transação, inserida em lotes de 2.000 linhas e lida em lotes de 5.000 (`row_index > ?`, sem `OFFSET`).
- Cancelar (`Progress` → `CancelledError`) desfaz tudo: rollback e operação registrada como `cancelled`. Isso é testado.
- Memória:
  - Operações de fluxo (trim, datas, valores, filtro, merge) mantêm só o lote atual.
  - `sort` guarda apenas as chaves e os índices (limite de 2.000.000 linhas).
  - `dedupe`, `find_duplicates`, `compare` e `lookup` mantêm um índice de chaves.
  - `group` aceita até 100.000 grupos.

## Interface

- **Planilhas** mostra a lista de conjuntos, com a coluna "Origem" (Importado ou Derivado · ferramenta) e, abaixo, a área **Ferramentas**: cartões por categoria (Combinar; Limpar e padronizar; Analisar; Comparar e cruzar; Converter e exportar).
- **Detalhe do conjunto** tem as ações "Analisar com IA" (mantida), "Exportar", "Ferramentas" (abre a área de ferramentas já com o conjunto escolhido) e "Excluir" (somente derivados, com confirmação). Valores ficam alinhados à direita com algarismos tabulares.
- **Assistente** (`tools/ToolWizard.tsx`): Seleção → Parâmetros (com modelos salvos) → Prévia e revisão → Executar e validar → Resultado.
  - A prévia mostra as contagens: origem, resultado, alteradas, duplicadas e rejeitadas.
  - Também mostra o resumo, os avisos, a amostra do resultado (`VirtualTable`), exemplos de alterações e as linhas rejeitadas com o motivo.
  - O resultado lista os conjuntos gerados e os arquivos exportados, com "Validado" e "Baixar" no modo navegador.
- **ImportDialog**:
  - Mantém os seletores do e2e: `import-file-input`, "Importar N linhas", "Importação concluída" e "Fechar".
  - Novidades: selos de tipo por coluna, contagem de valores fora do padrão (com exemplos na dica), alerta de colunas ambíguas, escolha de várias abas, nomes de coluna personalizados e "Importar todos (N arquivos)" para a fila.
  - No desktop, arquivos soltos na janela são ignorados quando a página ativa é a Central de Documentos.

## Testes

- `engine/tests/test_sheets_ops.py`: 26 testes unitários, um ou mais por operação. Casos-limite cobertos:
  - chave repetida no PROCV;
  - datas ambíguas e ordem mês/dia;
  - estilo monetário ambíguo;
  - ruído de ponto flutuante;
  - colunas inexistentes;
  - conjunto vazio;
  - cancelamento com rollback;
  - modelos;
  - exclusão restrita a derivados.
- `engine/tests/test_sheets_acceptance.py`:
  - Cria **20 arquivos físicos**: 10 XLSX e 10 CSV em cp1252, UTF-8 e UTF-8 com BOM, com datas BR, "1.234,56", códigos com zeros e acentos.
  - Inclui 15 grupos conhecidos de duplicidade (10 pares e 5 trios).
  - Fluxo: importa, unifica, confere a contagem exata de duplicidades, padroniza datas e valores e exporta para XLSX.
  - Reabre o XLSX com openpyxl e compara linha a linha com o esperado calculado de forma independente.
  - Confere o sha256 dos 20 originais.
- `engine/tests/test_sheets_import.py`: cabeçalhos personalizados, perfil de tipos, `inspect_files` com erro isolado, várias abas e regras do perfil.
- `engine/tests/test_sheets_export.py`:
  - XLSX tipado e neutralização de fórmulas;
  - CSV Excel BR, US e cp1252 (com `encoding_error`);
  - PDF com paginação e cabeçalho repetido;
  - exportação para pasta sem sobrescrever;
  - conversão CSV ↔ XLSX;
  - exibição BR de valores.
- `engine/tests/test_sheets_protocol.py`: servidor JSON-lines real. Cobre `sheets.import`, `sheets.preview` (sem gravar), `sheets.run`, `sheets.export`, erros (`column_not_found`, `unknown_operation`, caminho reservado recusado) e modelos. Também confere a paridade entre a allowlist Rust e o Python.
- `src/features/spreadsheets/tools/params.test.ts`: montagem e validação dos parâmetros e aplicação de modelos.
- `src/features/spreadsheets/tools/ToolsHub.test.tsx`: renderização (SSR) das categorias e dos cartões.

## Limitações conhecidas

- O XLSX importado é lido somente como valores, sem executar fórmulas. A importação de XLSX é mais lenta que a de CSV, por causa do openpyxl em modo somente leitura.
- O PDF tem limite de 20 colunas e 20.000 linhas; para bases maiores, use XLSX ou CSV.
- Na unificação, a coluna de origem identifica arquivo e aba pelo nome do conjunto de origem, e não pelo caminho.
- A interface ainda não foi validada visualmente (sem navegador nesta etapa) nem por e2e com as novas telas.
- A exportação imediata pelo `sheets.run` cobre um arquivo (resultado principal) ou uma pasta (todas as partes). O conjunto de rejeitados pode ser exportado depois, pelo "Exportar".
