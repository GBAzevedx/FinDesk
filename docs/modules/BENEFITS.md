# Módulo Benefícios

Conferência de benefícios empresariais (alimentação, refeição, mobilidade…) por competência: cadastro de beneficiários, valores **previstos** × créditos **realizados** por beneficiário e categoria, comparação entre lotes e exportação das inconsistências. **O FinDesk não faz pagamentos, não pede credenciais e não acessa fornecedores nem bancos**: ele só confere arquivos já importados.

- Motor: `engine/findesk/finance/benefits.py` (mais `common`, `models` e `reports`); protocolo em `engine/findesk/protocol/m_finance.py`; migração 5 em `engine/findesk/storage/m005_finance.py`.
- Allowlist do shell: `src-tauri/src/allow/finance.rs`.
- Tela: `src/features/benefits/` (`BenefitsPage`, `BeneficiariesTab`, `BatchesTab`, `CompareTab`, `ReportsTab`, `ImportDialog`, `logic.ts`, `types.ts`). Reutiliza componentes de `src/features/expenses/shared.tsx`.
- Testes: `engine/tests/test_benefits.py`, `engine/tests/test_benefits_properties.py` (hypothesis), parte de `engine/tests/test_expenses_reports.py` (protocolo), `src/features/benefits/logic.test.ts`.

## Funcionalidades

| Aba | O que faz |
|---|---|
| Beneficiários | Lista virtualizada com busca (nome; identificador só com termo numérico) e filtro por departamento. O painel lateral edita nome, departamento e ativo. Importação do cadastro. |
| Lotes e créditos | Lotes por competência (aaaa-mm + nome único na competência), totais previstos e creditados, importação de previstos e créditos por lote, exclusão do lote (cascata nas linhas do lote) e categorias configuráveis. |
| Conferência | KPIs, filtros por situação, departamento e busca, tabela de chaves, totais por departamento e por categoria, e lote × lote. |
| Relatórios | Exportação das inconsistências do lote em XLSX, PDF ou CSV; CPF mascarado por padrão. |

### Categorias

Configuráveis (nome único sem diferenciar maiúsculas, ativo, ordem). A migração cria o padrão: Alimentação, Refeição, Mobilidade, Cultura, Premiação, Benefícios flexíveis, Outras. A exclusão é recusada se a categoria for usada em algum lote (`category_in_use`).

### Importações (sempre a partir de um conjunto já importado)

Três tipos, todos com mapeamento → prévia → confirmação:

| Tipo | Campos | Regras |
|---|---|---|
| `beneficiaries` | identificador*, nome, departamento | upsert por identificador; atualiza **só os campos mapeados**; identificador repetido no arquivo é rejeitado |
| `expected` | identificador*, valor*, categoria (ou categoria fixa) | exige lote; valor > 0 (negativo e zero são rejeitados) |
| `credits` | identificador*, valor*, categoria (ou fixa), data, referência | exige lote; estornos negativos aceitos; zero rejeitado; data `mm/dd` inequívoca recusa o conjunto |

Linhas repetidas em previstos e créditos **não são descartadas**: elas são justamente as duplicidades que a conferência precisa mostrar. A prévia só as conta (`file_duplicates`).

Reimportar o mesmo conjunto para o mesmo destino exige confirmação explícita (`allow_reimport`; sem ela, `already_imported`). O formato monetário (`br` ou `us`) é obrigatório na interface.

### Identificador (CPF ou matrícula)

- É sempre gravado como **TEXTO** (`ident TEXT`), com os zeros à esquerda preservados.
- CPF: pontuação opcional; exige 11 dígitos com dígitos verificadores válidos (repetições como `111.111.111-11` são inválidas).
- Uma célula numérica de planilha com menos de 11 dígitos perdeu os zeros à esquerda. Ela é **rejeitada**, nunca completada em silêncio.
- Matrícula: texto aparado, até 40 caracteres.
- **Máscara padrão** `***.456.789-**`. O CPF completo só aparece com "Mostrar CPF completo" (`reveal`) na sessão ou na exportação marcada.
- O protocolo identifica as linhas por chave posicional (`r{n}`), nunca pelo CPF.
- Logs e `operations` não contêm CPF nem valores. O teste dos 500 beneficiários verifica isso no JSON das respostas e na tabela `operations`.

## Metodologia da conferência

**Chave** = (identificador, categoria) dentro do lote. Para cada chave, `classify` (função pura e determinística) atribui **uma única situação**, pela precedência abaixo; vale a primeira que se aplica.

| # | Situação | Condição |
|---|---|---|
| 1 | `unregistered_credit` Crédito sem beneficiário cadastrado | há crédito e o identificador não está no cadastro |
| 2 | `duplicate_expected` Previsão duplicada | mais de uma previsão para a chave |
| 3 | `duplicate_payment` Pagamento duplicado | mais de um crédito para a chave |
| 4 | `missing_credit` Previsto sem crédito | há previsão e nenhum crédito |
| 5 | `unexpected_credit` Crédito sem previsão | há crédito e nenhuma previsão |
| 6 | `ok` Conferido / `divergent` Valor divergente | uma previsão e um crédito: valores iguais em centavos ⇒ ok; senão divergente |

Não há tolerância monetária: 1 centavo de diferença já é `divergent`.

| Indicador | Cálculo |
|---|---|
| Previsto / creditado da chave | Σ dos valores das linhas da chave |
| Diferença da chave | creditado − previsto (centavos com sinal) |
| A mais / a menos / líquido | Σ das diferenças positivas, Σ das negativas e Σ total. São mostrados separadamente para que compensações não escondam erros. |
| Chaves conferidas | chaves `ok` ÷ total de chaves, em pontos-base |
| Inconsistências | chaves com situação ≠ `ok` |
| Cadastrados sem previsão | beneficiários **ativos** sem nenhuma previsão no lote (informativo, não é chave) |
| Por departamento | departamento atual do cadastro; "Sem departamento" quando vazio; "Sem cadastro" para identificador não cadastrado |
| Por categoria | nome atual da categoria |

### Lote × lote

`compare_batches(base, atual, basis)` soma, por chave, o **previsto** ou o **creditado** (`basis`) de cada lote. Cada chave é classificada como:

| Situação | Condição |
|---|---|
| `new` | só no lote atual |
| `removed` | só no lote base |
| `changed` | valores diferentes |
| `same` | valores iguais |

O resultado traz os totais com aumentos e reduções separados e agrupamentos por categoria e departamento. A variação percentual é `change_bps`, que vale "sem base" quando a base é zero. Comparar um lote com ele mesmo é recusado (`same_batch`).

## Relatórios

`benefit.report` recebe `batch_id`, o formato, o token `out_file` e `reveal`. O arquivo é gravado com `atomic_write` e validado na reabertura:

- **XLSX:** abas Resumo, Inconsistências, Por departamento, Por categoria e Metodologia. A validação confere a soma da coluna Diferença em centavos.
- **PDF:** título e "Página X de Y".
- **CSV:** só as inconsistências; a validação confere a contagem de linhas e a soma.

O CPF sai mascarado, salvo se `reveal` estiver marcado. A exportação registra uma operação `export`.

## Migração 5 (`m005_finance.py`) — parte Benefícios

Todas as tabelas são `STRICT`.

| Tabela | Colunas principais | Integridade |
|---|---|---|
| `fin_ben_categories` | `name` NOCASE UNIQUE, `active`, `sort_order` | semeada com 7 categorias; referenciada com RESTRICT |
| `fin_ben_beneficiaries` | `ident` TEXT UNIQUE (1–40), `ident_kind` cpf/matricula, `name` ≤160, `department` ≤80, `active`, `import_id` (SET NULL) | exclusão recusada se o identificador estiver em algum lote (`beneficiary_in_use`) |
| `fin_ben_batches` | `competence` (GLOB aaaa-mm), `name` 1–120 | UNIQUE(competence, name) |
| `fin_ben_imports` | `kind`, `batch_id` (CASCADE), `dataset_id` (SET NULL), `config_json`, contagens | histórico |
| `fin_ben_expected` | `batch_id` (CASCADE), `import_id` (SET NULL), `ident`, `category_id` (RESTRICT), `amount_cents`, `source_row` | índices (batch_id, ident, category_id) |
| `fin_ben_credits` | as mesmas colunas de `fin_ben_expected`, mais `credit_date` e `reference` | idem |

## Métodos do protocolo

`benefit.category.list`, `benefit.category.save`, `benefit.category.delete`, `benefit.beneficiary.list`, `benefit.beneficiary.save`, `benefit.beneficiary.delete`, `benefit.batch.list`, `benefit.batch.save`, `benefit.batch.delete`, `benefit.import.preview` (longo), `benefit.import.commit` (longo), `benefit.compare`, `benefit.batch.compare`, `benefit.report` (longo; token `out_file`).

## Testes

`test_benefits.py`, cenário obrigatório: 500 beneficiários em 8 departamentos com inconsistências conhecidas.

- Inconsistências plantadas:
  - 9 previstos sem crédito;
  - 11 divergentes, com diferenças de ±1, ±100, ±2.500, 12.345, −999, ±50 e 7 centavos;
  - 7 pagamentos duplicados;
  - 2 previsões duplicadas;
  - 3 créditos sem previsão;
  - 5 créditos para identificadores sem cadastro.
- Resultado esperado: 758 chaves, 721 conferidas e 37 inconsistentes. A verificação é **independente**: o teste recalcula os totais a partir dos dados gerados, sem usar o motor.
- O mesmo arquivo cobre ainda:
  - totais por departamento;
  - privacidade (nenhum CPF completo no JSON nem nas operações);
  - zeros à esquerda e máscara;
  - categorias, lotes e integridade;
  - lote × lote;
  - exportações reabertas e mascaradas.

`test_benefits_properties.py` (hypothesis) verifica que:

- toda linha aparece em exatamente um resultado;
- as somas por situação batem com as somas das linhas;
- as situações são coerentes com as contagens;
- o resultado não depende da ordem de entrada.

`logic.test.ts` cobre as situações, a competência, o mapeamento por tipo e o percentual de chaves conferidas.

## Limitações conhecidas

- A chave é (identificador, categoria). Dois créditos legítimos da mesma categoria no mesmo lote (por exemplo, um complemento) aparecem como `duplicate_payment`; o usuário decide.
- O departamento usado nos totais é o **atual** do cadastro, não o da data da competência (não há histórico de lotação).
- Não há conciliação parcial entre previsões e créditos múltiplos da mesma chave: a chave inteira recebe a situação de duplicidade.
- O identificador não é editável no cadastro; para corrigi-lo, é preciso excluir e importar de novo.
- Não lê arquivos de retorno de fornecedores em layouts posicionais (CNAB etc.); apenas CSV/XLSX já importados como conjunto.
