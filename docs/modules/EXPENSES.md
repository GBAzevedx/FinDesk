# Módulo Despesas

Despesas corporativas: lançamentos com prestação de contas, comprovantes, cadastros, orçamentos mensais, limites de gasto, duplicidade provável, comparação mensal e relatórios. **O FinDesk não paga, não reembolsa e não acessa bancos**: as situações "aprovada" e "reembolsada" são apenas registros.

- Motor: `engine/findesk/finance/` (`common`, `models`, `expenses`, `reports`), protocolo em `engine/findesk/protocol/m_finance.py`, migração 5 em `engine/findesk/storage/m005_finance.py`.
- Allowlist do shell: `src-tauri/src/allow/finance.rs` (mesmos nomes de `METHODS`).
- Tela: `src/features/expenses/` (`ExpensesPage`, `EntriesTab`, `ExpensePanel`, `ExpenseForm`, `ImportTab`, `BudgetsTab`, `RegistriesTab`, `ReportsTab`, `shared.tsx`, `logic.ts`, `types.ts`).
- Testes: `engine/tests/test_expenses.py`, `engine/tests/test_expenses_reports.py` (inclui o teste de protocolo dos dois módulos), `src/features/expenses/logic.test.ts`.

## Funcionalidades

| Aba | O que faz |
|---|---|
| Lançamentos | KPIs do mês, filtros (situação, cadastros, sem comprovante, duplicidade, busca, todo o período), tabela virtualizada com ordenação no servidor, seleção para alterar situação em lote, painel lateral com dados, situação, comprovantes e anotações, além de editar e excluir. |
| Importar | A partir de um conjunto **já importado** (tela Planilhas): mapeamento de colunas (com sugestão por nome, sempre revisada), formato monetário obrigatório, inversão de sinal opcional, criação opcional de cadastros ausentes, valores padrão e prévia com linhas válidas, rejeitadas (com motivo) e duplicidades prováveis. Nada é gravado antes da confirmação. |
| Orçamentos e limites | Alertas do mês, orçamentos por categoria e/ou departamento, limites mensais ou por despesa (por categoria, departamento ou responsável), comparação com o mês anterior e configuração da regra de duplicidade. |
| Cadastros | Categorias, centros de custo, departamentos e responsáveis (nome único sem diferenciar maiúsculas, código opcional, ativo/inativo). |
| Relatórios | XLSX, PDF ou CSV por categoria ou departamento, para o período e as situações escolhidas. |

### Situações (prestação de contas)

`pending` Pendente → `submitted` Enviada → `approved` Aprovada / `rejected` Rejeitada → `reimbursed` Reembolsada. A transição é livre (o usuário corrige erros); cada mudança atualiza `updated_at`. **Despesas rejeitadas não contam** em totais do mês, orçamentos, limites, alertas e duplicidade (`COUNTED = status <> 'rejected'`).

### Comprovantes

- O arquivo escolhido pelo usuário (token do shell, nunca um caminho vindo da interface) é validado por `validate_input_file`: PDF, PNG, JPG, TIFF ou BMP, até 25 MB, sem links nem pontos de nova análise.
- O conteúdo é conferido pelos bytes iniciais (`content_mismatch` se a extensão não corresponder).
- O arquivo é **copiado** para `<data_dir>/receipts/<ambiente>/` com o nome `<id>-<sha12>.<ext>`: primeiro para um temporário, depois com `os.replace`. Em seguida o SHA-256 da cópia é recalculado e comparado. **O original nunca é alterado.**
- O mesmo SHA-256 na mesma despesa é recusado (`receipt_exists`). Em outra despesa é aceito, com aviso (`also_attached_to`).
- Máximo de 20 comprovantes por despesa.
- Remover o comprovante apaga só a cópia interna. Excluir a despesa apaga as anotações e os comprovantes (cascata) e depois as cópias internas.
- `expense.receipt.verify` recalcula o SHA-256 da cópia.

## Metodologia dos indicadores

Todo valor está em centavos `int`. Não há tolerância monetária.

| Indicador | Cálculo |
|---|---|
| Total líquido do mês | Σ `amount_cents` das despesas não rejeitadas com `expense_date` no mês. Estornos (negativos) reduzem o total. |
| Despesas / estornos | Σ dos valores positivos e Σ dos negativos, mostrados separadamente do líquido. |
| Variação vs. mês anterior | `(atual − anterior) ÷ |anterior|`, em pontos-base com arredondamento meio para cima (`Decimal`). **"sem base"** quando o mês anterior não tem despesas ou soma zero; nunca é exibido 0% nem 100% inventado. |
| Sem comprovante | Despesas não rejeitadas do mês sem nenhum comprovante. |
| Duplicidade provável | Ver regra abaixo. Excedente do grupo = valor × (n − 1). |
| Orçamento | Gasto = Σ das despesas não rejeitadas do mês no escopo (categoria, departamento ou ambos). Saldo = orçado − gasto. Uso = gasto ÷ orçado em pontos-base. Estourado quando gasto > orçado. |
| Limite mensal | Violado quando Σ do mês no escopo > limite. Excesso = Σ − limite. |
| Limite por despesa | Cada despesa com valor > limite viola. Excesso = Σ (valor − limite). |
| Em aberto | Despesas do mês com situação Pendente ou Enviada. |

### Regra de duplicidade provável (explícita e configurável)

Duas despesas são duplicidade provável quando:

1. têm o **mesmo valor em centavos** — sempre exigido;
2. têm o **mesmo fornecedor** normalizado (sem acentos, caixa, pontuação e espaços extras) — sempre exigido;
3. as datas ficam dentro da **janela** (`date_window_days`, 0 a 30 dias; padrão 0 = mesma data). Datas encadeadas formam um grupo (A~B e B~C ⇒ A, B, C).

Opcionalmente também se exige o mesmo responsável (`match_owner`) ou a mesma descrição normalizada (`match_description`).

**Valor igual sozinho nunca basta.** Despesas sem fornecedor não são avaliadas e são contadas em `not_evaluated_no_supplier`. A regra fica em `fin_settings` (`expense.duplicate_rule`) e aparece na tela.

Na importação, uma linha é duplicidade provável quando casa, por essa mesma regra, com uma despesa já gravada ou com outra linha do mesmo arquivo. Por padrão essas linhas são ignoradas; o usuário pode incluí-las.

### Importação: o que é rejeitado

- data vazia, inválida ou com ano de 2 dígitos (regras de `core.dates.parse_date`);
- se o conjunto tem uma data inequivocamente `mm/dd`, ele é recusado inteiro (`date_order_month_first`);
- valor vazio, inválido ou ambíguo para o estilo escolhido (`1.234` sem estilo definido nunca é convertido), valor zero ou acima de 2⁵³−1 centavos;
- descrição vazia;
- cadastro desconhecido quando "criar cadastros" está desmarcado;
- coluna mapeada que não existe no conjunto (`unknown_column`).

A importação fica registrada em `fin_exp_imports` e em `operations` (`expense_import`), sem valores nem conteúdo nos logs. Cada despesa guarda `import_id` e `source_row`.

## Relatórios

`expense.report` (XLSX, PDF ou CSV) recebe `by` (`category` ou `department`), `start`, `end` e `statuses`.

- O arquivo de saída chega como token (`out_file` → `out_path`), passa por `validate_output_path` e é gravado com `atomic_write`. Arquivos existentes não são sobrescritos sem `overwrite`.
- Validação após a reabertura:
  - XLSX: reaberto com openpyxl, conferindo a soma da coluna de valor em centavos;
  - PDF: título e "Página 1 de";
  - CSV: contagem de linhas e soma em centavos.
- Textos que começam com `= + - @` são neutralizados.
- O XLSX tem as abas Resumo, Por categoria/departamento, Despesas e Metodologia, com cabeçalho congelado e autofiltro.
- O PDF numera as páginas no formato "Página X de Y".
- Cada exportação registra uma operação `export`.

## Migração 5 (`m005_finance.py`) — parte Despesas

Todas as tabelas são `STRICT`. As chaves estrangeiras para cadastros usam `ON DELETE RESTRICT`.

| Tabela | Colunas principais | Integridade |
|---|---|---|
| `fin_settings` | `key` PK, `value` | regra de duplicidade em JSON |
| `fin_exp_categories`, `fin_exp_cost_centers`, `fin_exp_departments`, `fin_exp_owners` | `id`, `name` (NOCASE UNIQUE, 1–80), `code` (≤30), `active` 0/1, `created_at` | exclusão recusada (`registry_in_use`) se usado por despesa, orçamento ou limite |
| `fin_exp_imports` | `dataset_id` (FK `datasets` SET NULL), `dataset_name`, `config_json`, contagens | histórico da importação |
| `fin_expenses` | `expense_date` (GLOB aaaa-mm-dd), `description` (1–300), `amount_cents` ≠ 0, FKs de cadastro RESTRICT, `supplier` ≤160, `payment_method` ≤60, `status` (CHECK nos 5 valores), `notes` ≤2000, `source` manual/import, `import_id` (SET NULL), `source_row` | índices por data, categoria+data, departamento+data, responsável+data, centro de custo, situação e (valor, data) |
| `fin_exp_notes` | `expense_id` (CASCADE), `body` 1–2000 | |
| `fin_exp_receipts` | `expense_id` (CASCADE), `original_name`, `stored_name` UNIQUE, `extension`, `sha256` (64), `byte_size` | |
| `fin_exp_budgets` | `month` (GLOB aaaa-mm), `category_id`/`department_id` RESTRICT (ao menos um), `amount_cents` > 0 | único por (mês, categoria, departamento) via índice de expressão `IFNULL` |
| `fin_exp_limits` | `period` monthly/per_expense, exatamente um entre `category_id`/`department_id`/`owner_id` (RESTRICT), `amount_cents` > 0 | único por escopo e período |

## Métodos do protocolo

`expense.overview`, `expense.list`, `expense.get`, `expense.save`, `expense.delete`, `expense.status.set`, `expense.note.add`, `expense.note.delete`, `expense.receipt.add` (token `file`), `expense.receipt.remove`, `expense.receipt.verify`, `expense.registries`, `expense.registry.save`, `expense.registry.delete`, `expense.import.preview` (longo), `expense.import.commit` (longo), `expense.rule.get`, `expense.rule.set`, `expense.duplicates`, `expense.alerts`, `expense.monthly`, `expense.budget.list`, `expense.budget.save`, `expense.budget.delete`, `expense.limit.list`, `expense.limit.save`, `expense.limit.delete`, `expense.report` (longo; token `out_file`).

## Testes

- `test_expenses.py`:
  - integridade dos cadastros (RESTRICT e `registry_in_use`);
  - CRUD e filtros;
  - regra de duplicidade: mesmo valor com fornecedor diferente **não** é duplicidade;
  - janela encadeada (função pura);
  - orçamento estourado e limites mensais e por despesa;
  - alerta de comprovante ausente;
  - comprovante copiado com o original intacto (SHA-256, tamanho e mtime);
  - isolamento entre demonstração e dados pessoais;
  - comparação mensal "sem base";
  - importação (prévia, rejeições, duplicidades e gravação);
  - data `mm/dd` e mapeamento inválido;
  - estilo `us`.
- `test_expenses_reports.py`:
  - XLSX, CSV e PDF reabertos;
  - fórmula neutralizada;
  - somas em centavos;
  - congelamento e autofiltro;
  - recusa de sobrescrita;
  - determinismo;
  - operações registradas;
  - teste de protocolo pelo servidor JSON-lines real, cobrindo despesas e benefícios, parâmetros inválidos e isolamento do ambiente de demonstração.
- `logic.test.ts`:
  - parse com sinal;
  - pontos-base e "sem base";
  - meses e datas;
  - validação do formulário;
  - sugestão de mapeamento.

## Limitações conhecidas

- Não há fluxo de aprovação com usuários e papéis: o app é monousuário; a situação é registrada pelo próprio usuário.
- Não há visualizador de comprovante na tela (o arquivo fica na pasta interna); não há OCR de comprovantes.
- "Restaurar demonstração" (`WorkspaceManager.reset_demo`, arquivo compartilhado) não apaga `receipts/demo/`; cópias órfãs podem sobrar depois de restaurar a demonstração. Os dados pessoais nunca são tocados.
- Moeda única (BRL). Não há rateio de uma despesa entre vários centros de custo.
- A comparação mensal usa o mês calendário da data da despesa, não a data de pagamento.
