# Módulo Conciliação (revisão 2 do motor)

Compara uma **fonte de referência** (o que se espera receber: vendas, cobranças) com uma **fonte de confirmação** (o que foi recebido: repasses, extrato). Cada registro das duas fontes termina em **exatamente um grupo**, com situação, motivo, regra aplicada e composição do valor esperado.

- Motor puro: `engine/findesk/reconciliation/` (`models.py`, `engine.py`, `explain.py`) — sem E/S, determinístico.
- Caso de uso + SQLite: `engine/findesk/services/recon.py`.
- Relatórios: `engine/findesk/reporting/recon_report.py` (XLSX, PDF, CSV, com verificação após gravar).
- Protocolo: núcleo em `protocol/methods.py` (`recon.run/list/get/groups/group/decide`, `export.run`); métodos novos em `protocol/m_recon.py` (`recon.export`, `recon.note.add`); allowlist do shell em `src-tauri/src/allow/recon.rs`.
- Migração 10: `engine/findesk/storage/m010_recon.py`.
- Tela: `src/features/reconciliation/` (`NewReconWizard`, `RunDetail`, `GroupPanel`, `ExportMenu`, `DecisionDialog`, `ReconStatusBadge`, `reconModel.ts`) e `src/features/reports/ReportsPage.tsx`.
- Testes: `engine/tests/test_recon_*.py`, `test_integration_flow.py`, `src/features/reconciliation/reconModel.test.ts`.
- Validação financeira e desempenho medidos: `docs/FINANCIAL_VALIDATION.md`.

## Dinheiro

- Centavos `int` em todo o caminho; `Decimal` só na conversão de texto e no cálculo de percentual (`core/money.apply_percentage`), com arredondamento explícito: `ROUND_HALF_UP` (comercial, padrão) ou `ROUND_HALF_EVEN` (bancário).
- Sinais preservados: estornos negativos continuam negativos; diferenças positivas e negativas são somadas **separadamente** (uma nunca compensa a outra no resumo).
- **Valor esperado** de um registro de referência:
  1. coluna `net` (líquido) mapeada ⇒ é o esperado;
  2. senão `base = bruto − desconto` e
     - taxa por coluna: `esperado = base − taxa`;
     - taxa percentual: `esperado = base − arred(base × bps / 10 000) − tarifa fixa`;
     - sem taxa: `esperado = base`.
- **Composição do grupo** (gravada a partir da migração 10): `esperado = bruto − desconto − taxa − estorno`; `diferença = recebido − esperado`. A identidade é verificada nos testes de propriedade.

## Estratégias

| Estratégia | Agrupamento | Datas |
|---|---|---|
| `id_amount` | pela chave (normalizada; maiúsculas opcionais) | não comparadas |
| `id_amount_date` | pela chave | dentro de `date_tolerance_days`; além disso, até `late_settlement_days` ⇒ liquidação atrasada |
| `amount_date` | por (valor exato, moeda) e janela de datas | pares **mutuamente únicos** apenas |

Na estratégia `amount_date` o valor precisa coincidir exatamente (é a própria chave de busca); a tolerância de valor só se aplica nas estratégias com identificador.

## Opções (todas desligadas por padrão)

| Opção | Campo em `ReconConfig` | Limites | Efeito |
|---|---|---|---|
| Tolerância de valor | `amount_tolerance_cents` | ≥ 0 | diferença ≤ tolerância ⇒ conciliado com motivo `within_tolerance`; aparece no resumo, no XLSX e no PDF (grupos e total aplicado) |
| Tolerância de data | `date_tolerance_days` | 0–60 | janela de datas |
| Liquidação atrasada | `late_settlement_days` | 0–120, > tolerância de data, exige estratégia com data | situação própria `late_settlement` (conta como divergência) |
| Prazo para ausente | `missing_after_days` | 0–365, exige data nas duas fontes | sem pagamento: **ausente** se a confirmação cobre datas ≥ data + prazo; senão **pendente** |
| Parciais 1:N | `split.one_to_many` | — | um registro pago em várias partes |
| Agrupados N:1 | `split.many_to_one` | — | um repasse pagando vários registros |
| Tamanho máximo do grupo | `split.max_group_size` | 2–10 (padrão 4) | |
| Janela das partes | `split.window_days` | 0–60 (padrão 7) | todas as partes dentro da janela (quando há datas) |
| Orçamento de combinações | `split.max_combinations` | 100–500 000 (padrão 20 000) por busca; teto global de 2 000 000 nós por execução | limite atingido ⇒ revisão manual (`combination_limit`) |
| Negativo é estorno | `negative_is_reversal` | — | valor negativo na referência é tratado como estorno |
| Valores de estorno | `reversal_values` | — | valores da coluna `status` que marcam estorno |

## Classificações

| Situação | Quando |
|---|---|
| Conciliado | valores iguais (ou dentro da tolerância explícita); 1:N/N:1 só com **combinação única** e sem conflito |
| Divergência de valor | mesma chave, valor diferente além da tolerância |
| Divergência de data | valor certo, data fora da tolerância (e fora do prazo de atraso, se houver) |
| Liquidação atrasada | valor certo, data depois da janela e dentro de `late_settlement_days` |
| Registro duplicado | **mesma chave** e conteúdo idêntico (referência ou confirmação). Mesmo valor com chaves diferentes **não** é duplicidade |
| Registro ausente / Pendente | sem repasse (ver prazo para ausente) |
| Registro inesperado | só na confirmação |
| Conciliação parcial | partes recebidas somam menos que o esperado (`split_incomplete`) |
| Em revisão | ambiguidade, várias soluções, limite atingido, moeda diferente, dados inválidos, mesma chave com conteúdos diferentes, repasse sobre estorno total etc. |
| Estornado | estorno total sem repasse |
| Rejeitado | apenas por decisão manual |

Regras aplicadas (`rule`): `id_amount`, `id_amount_date`, `amount_date`, `amount_date_late`, `split_1n`, `merge_n1`, `reversal`, `validation`.

### Estornos

- Registro de referência com `status` em `reversal_values` (ou negativo, com `negative_is_reversal`) e **mesma chave** de um original: é lançado contra o original (`reversal_cents`), reduzindo o esperado.
  - esperado resultante 0 e nada recebido ⇒ **Estornado** (`reversal_total`);
  - esperado 0 e recebido 0 ⇒ Conciliado (`reversal_settled`);
  - esperado 0 e recebido ≠ 0 ⇒ Em revisão (`reversal_with_settlement`);
  - esperado > 0 e recebido = esperado ⇒ Conciliado (`reversal_partial`);
  - estorno maior que o original ⇒ Em revisão (`reversal_exceeds`).
- Na estratégia `amount_date` (sem chave), um registro marcado como estorno vira grupo próprio **Estornado**.

### Busca de combinações (1:N e N:1)

- Por identificador: as partes já estão no grupo da chave; vale o limite de tamanho e a janela. Soma exata e dentro dos limites ⇒ conciliado; partes idênticas que somam o esperado ⇒ revisão (`split_or_duplicate`, pode ser parcelamento ou duplicidade).
- Por valor e data: só entre as **sobras** dos pares únicos, mesma moeda e mesmo sinal, dentro da janela, partes menores que o alvo. Busca em profundidade com poda (`_subset_search`), interrompida na **segunda solução** ou no orçamento. Uma combinação só é aceita se for a única do dono, se nenhum membro aparecer em outra solução e se nenhum membro estiver entre candidatos de um caso ambíguo ou que estourou o limite. Todo o resto forma componentes conexos em **revisão manual**.

## Reprocessamento seguro

- `fingerprint` = SHA-256 de (versão do algoritmo, `ENGINE_REVISION`, conjuntos, mapeamentos e todas as opções). A mesma conciliação executada de novo **reaproveita** a execução concluída (nada é duplicado; decisões preservadas — cenário 04 testado).
- Execução idêntica em andamento ⇒ recusada (`run_in_progress`). Falha marca apenas aquela execução.
- Após gravar, o serviço confere invariantes: nenhum índice repetido, todos os registros presentes, soma da confirmação preservada.

## Trilha de auditoria

- Decisões manuais (`recon_decisions`, já existente): situação anterior, nova, justificativa, data.
- **Observações** (`recon_notes`, migração 10): texto de 1 a 2 000 caracteres, só inclusão — gatilhos SQL abortam `UPDATE`/`DELETE`. Cada observação também gera uma entrada em `operations` (tipo `decision`), sem o texto.

## Painel de detalhes (`recon.group`)

Retorna, além dos campos do grupo: colunas e células de origem das duas fontes, nome do arquivo de origem, **linha original** (`line = índice + linha do cabeçalho + 1`; marcada como aproximada quando a importação ignorou linhas vazias), mapeamento usado (a tela destaca as colunas usadas como chave, valor etc.), composição (bruto/desconto/taxa/estorno), regra aplicada, explicação em frases (`explain.py`), histórico de decisões e observações. O botão **Explicar com IA** abre o assistente local com `{run_id, group_no}`.

## Relatórios (`recon.export`)

Parâmetros: `run_id`, `kind` (`xlsx` | `pdf` | `csv`), `out_file` (token de saída; o shell converte em `out_path`), `overwrite`, `csv_encoding` (`utf-8-sig` padrão, `utf-8`, `cp1252`), `csv_delimiter` (`;` padrão, `,`, tabulação), `include_records`, `pdf_max_rows` (50–20 000). `export.run` continua funcionando com as opções padrão. Só execuções concluídas podem ser exportadas.

- **XLSX**: Resumo executivo, Resultados (14 primeiras colunas iguais às anteriores + situação calculada, regra, bruto, desconto, taxa, estorno), Divergências, Pendências, Estornos, Decisões, Observações, Registros de origem (referência e confirmação, com nº do grupo e linha), Metodologia. Formatação monetária, datas reais, cabeçalho congelado, filtros, larguras, formatação condicional. Proteção contra fórmulas em todo texto vindo dos dados.
- **PDF**: capa com indicadores, resumo executivo, tabela por situação, gráfico de barras, composição, período das transações × data de geração, metodologia, detalhamento (limitado a `pdf_max_rows`; o XLSX tem tudo), decisões, observações, limitações; cabeçalhos repetidos, rodapé “Página X de Y”.
- **CSV**: 20 colunas, valores com duas casas sem separador de milhar (decimal `,`, ou `.` quando o separador é `,`), proteção contra fórmulas; `cp1252` recusa texto não representável (`csv_encoding_unsupported`) em vez de trocar caracteres.
- **Verificação após gravar** (antes de o arquivo temporário substituir o destino): XLSX reaberto com openpyxl — abas, contagem de linhas e somas em centavos de cada tabela e contagem de registros de origem comparadas com o banco; CSV relido — linhas e somas; PDF relido com pypdf — nº de páginas, “Página i de n” em cada página e presença do resumo, da metodologia e dos totais (esperado, recebido, conciliado, grupos). Divergência ⇒ o arquivo não é entregue. O PDF **não** é renderizado visualmente (não há renderizador no ambiente de testes). Gravação atômica; arquivo existente só é substituído com `overwrite`.

## Compatibilidade

- Colunas e chaves antigas de `recon_runs`/`recon_groups` e do resumo não foram removidas nem renomeadas (lidas por `ai/context.py` e pelo painel). Campos novos são opcionais; execuções anteriores à migração 10 mostram “—” na composição.
- A nova situação `late_settlement` ainda não está no `STATUS_META` compartilhado: a tela de conciliação usa o mapa local `ReconStatusBadge.tsx`.
