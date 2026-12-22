# Validação financeira da conciliação

Como as regras do motor de conciliação (revisão 2, `ENGINE_REVISION = 2`) são verificadas, e o que foi medido. Regras detalhadas: `docs/modules/RECONCILIATION.md`; regras gerais: `docs/FINANCIAL_RULES.md`. Todos os dados de teste são **sintéticos**.

## Garantias e onde são testadas

| Garantia | Como é verificada |
|---|---|
| Dinheiro em centavos `int`; `Decimal` só na conversão | revisão de código; `test_recon_scenarios.py::test_percent_fee_with_discount_and_rounding`, `test_half_up_rounding_on_exact_half_cent` |
| Arredondamento explícito (`ROUND_HALF_UP` padrão, `ROUND_HALF_EVEN` opcional) | `test_half_up_rounding_on_exact_half_cent`; aba Metodologia do XLSX (`test_scenario_01_…`) |
| Sinais preservados; positivas e negativas somadas à parte | `test_signs_are_preserved`; `test_scenario_01_…` (positivas, negativas, líquida = recebido − esperado) |
| Tolerância zero por padrão; tolerância configurada aparece no resumo e nos relatórios | `test_zero_tolerance_never_reconciles_different_amounts`, `test_tolerance_appears_in_summary_and_reports`, propriedade `test_zero_tolerance_never_reconciles_different_values` |
| Cada registro em exatamente um grupo; nenhum registro reaproveitado | propriedades `test_recon_properties.py` (300 exemplos) e `test_recon_invariants.py::test_financial_invariants` (400 exemplos com todas as opções ligadas aleatoriamente); invariantes também conferidas em produção por `services/recon.run_reconciliation` |
| Soma de cada lado preservada | idem (soma da confirmação = recebido total; esperado = soma das composições) |
| Identidade `esperado = bruto − desconto − taxa − estorno`, `diferença = recebido − esperado` | `test_financial_invariants` |
| Determinismo sob permutação das linhas | `test_financial_invariants` (mesma partição de conteúdos após embaralhar as duas fontes) |
| Duplicidade exige a mesma chave | `test_true_duplicate_requires_same_key`, `test_same_amount_legit_payments_are_not_duplicates`, propriedade em `test_financial_invariants` |
| 1:N e N:1 só com combinação única; ambiguidade, conflito ou limite ⇒ revisão | `test_one_to_many_unique_combination_is_reconciled_with_rule`, `test_many_to_one_unique_combination`, `test_ambiguous_combination_goes_to_manual_review`, `test_conflicting_unique_solutions_are_not_chosen`, `test_combination_budget_exhausted_goes_to_review`, `test_combination_respects_window_and_size`, `test_key_*` |
| Estornos totais e parciais (coluna de tipo ou valor negativo) | `test_partial_reversal_by_type_column`, `test_partial_reversal_by_negative_amount_option`, `test_total_reversal_entries_and_marker`, `test_reversal_exceeding_payment_goes_to_review`, `test_partial_reversal_with_wrong_settlement_is_divergence` |
| Liquidação atrasada com classificação própria | `test_late_settlement_key_strategy`, `test_late_settlement_amount_date_strategy`, `test_late_settlement_requires_date_strategy_and_limit_above_tolerance` |
| Ausente × pendente | `test_missing_after_deadline_vs_pending` |
| Exemplo obrigatório A–D (A conciliado com taxa 2,00; B −10,00; C pendente; D duplicado) | `test_recon_example.py` (inalterado) |
| Reprocessamento seguro (cenário 04) | `test_scenario_04_same_reconciliation_twice_no_duplication`, `test_running_duplicate_is_refused`; fluxo completo de desempenho (reexecução reaproveitada) |
| Observações só de inclusão | `test_detail_explanation_lines_and_notes` (UPDATE/DELETE abortados pelos gatilhos da migração 10) |
| Exportações reabertas e conferidas (cenário 01: dois XLSX → conciliação → XLSX e PDF) | `test_scenario_01_two_xlsx_reconcile_export_reopen`, `test_csv_encoding_and_delimiter`, `test_cp1252_refuses_unencodable_text`, `test_export_refuses_overwrite_and_unfinished_run` |
| Proteção contra fórmulas | `test_scenario_01_…` (`@SUM(A1)` gravado como `'@SUM(A1)`) |
| Protocolo dos métodos novos | `test_new_methods_over_protocol` (`recon.export`, `recon.note.add`) |

## Desempenho medido

Ambiente: Windows 11 Pro, Python 3.13.17, Intel64 Family 6 Model 165 (8 núcleos lógicos), execução local em 22/12/2026. Dados gerados por `engine/tests/test_recon_performance.py::synthetic` (semente fixa): ~3 % sem repasse, ~3 % com diferença de valor, ~1 % estornos, ~1 % repasses duplicados, 1 % de repasses inesperados, datas de repasse 0–2 dias depois. Tempo real com `time.perf_counter` **sem** `tracemalloc`; pico de memória do Python medido em uma segunda passada com `tracemalloc` (não inclui a memória do processo fora do alocador do Python).

Reproduzir:

```powershell
$env:FINDESK_PERF='1'; $env:FINDESK_PERF_OUT="$env:TEMP\perf.jsonl"; engine\.venv\Scripts\python -m pytest engine\tests\test_recon_performance.py -q -o addopts=""
```

Sem `FINDESK_PERF`, roda só o caso de 10 mil (com limite de tempo).

### Motor (leitura dos registros + conciliação em memória)

| Registros por lado (ref. / conf.) | Estratégia e opções | Leitura (s) | Conciliação (s) | Pico de memória (MB) | Grupos | Conciliados |
|---|---|---:|---:|---:|---:|---:|
| 10 000 / 9 806 | id_amount | 0,34 | 0,11 | 13,7 | 10 100 | 9 202 |
| 50 000 / 49 020 | id_amount | 1,62 | 0,69 | 67,5 | 50 500 | 46 051 |
| 100 000 / 98 035 | id_amount | 3,88 | 1,20 | 134,9 | 101 000 | 92 059 |
| 10 000 / 9 806 | id_amount_date + atraso 10 dias | 0,35 | 0,12 | 13,7 | 10 100 | 9 202 |
| 50 000 / 49 020 | id_amount_date + atraso 10 dias | 1,80 | 0,60 | 67,5 | 50 500 | 46 051 |
| 100 000 / 98 035 | id_amount_date + atraso 10 dias | 3,29 | 1,38 | 134,9 | 101 000 | 92 059 |
| 10 000 / 9 806 | amount_date | 0,43 | 0,13 | 18,2 | 10 355 | 9 157 |
| 50 000 / 49 020 | amount_date | 1,93 | 0,87 | 97,7 | 51 376 | 45 008 |
| 100 000 / 98 035 | amount_date | 3,91 | 1,94 | 194,1 | 101 532 | 87 746 |
| 10 000 / 9 806 | amount_date + 1:N e N:1 (padrões) | 0,28 | 1,82 | 18,2 | 9 497 | 9 157 |
| 50 000 / 49 020 | amount_date + 1:N e N:1 (padrões) | 1,53 | 8,09 | 97,7 | 48 635 | 45 008 |
| 100 000 / 98 035 | amount_date + 1:N e N:1 (padrões) | 3,37 | 36,20 | 194,1 | 96 477 | 87 746 |

Observação: com 1:N/N:1 ligados, o tempo cresce mais que linearmente porque as sobras (valores divergentes, inesperados) de uma mesma janela de datas formam conjuntos grandes de candidatos. A busca é limitada (`max_combinations` por registro, 2 000 000 nós por execução); ao atingir o limite, o caso vai para revisão manual — nunca é conciliado por palpite. Nesse conjunto sintético nenhuma combinação legítima existe, então os grupos a menos são componentes em revisão (`ambiguous_combination`/`combination_limit`), não conciliações novas.

### Fluxo completo do serviço (id_amount, tolerância de data 2)

Importação de dois CSV → `recon.run` gravando no SQLite → mesma conciliação de novo (reaproveitada) → três exportações, cada uma reaberta e conferida antes de substituir o destino.

| Registros por lado | Importação (s) | Conciliação gravada (s) | Reexecução (s) | XLSX (s / MB) | PDF (s / MB) | CSV (s / MB) |
|---|---:|---:|---:|---:|---:|---:|
| 10 000 | 0,12 | 0,65 | 0,05 | 7,16 / 1,81 | 2,52 / 0,13 | 0,35 / 1,61 |
| 100 000 | 1,35 | 7,28 | 0,64 | 68,06 / 18,04 | 7,63 / 0,29 | 4,73 / 16,15 |

O XLSX completo (com as abas de registros de origem e a reabertura para conferência) é a etapa mais lenta; o PDF limita o detalhamento a `pdf_max_rows` (padrão 2 000) e remete ao XLSX.

## Limitações conhecidas

- O PDF é validado por estrutura e texto (pypdf): páginas, rodapé “Página i de n”, presença do resumo, metodologia e totais. **Não há renderização visual** no ambiente de testes; layout e gráfico não foram conferidos visualmente.
- A tela (assistente com opções avançadas, painel de detalhes, totais por sinal, exportação CSV configurável) passou em `typecheck`, `lint` e testes de lógica (`reconModel.test.ts`), mas **não foi validada visualmente** nem pelos testes E2E nesta etapa.
- Na estratégia valor + data, o valor precisa ser exato; a tolerância de valor vale apenas nas estratégias com identificador.
- Números de linha de origem são exatos, exceto quando a importação ignorou linhas vazias (marcados como aproximados).
- Execuções anteriores à migração 10 não têm composição (bruto/desconto/taxa/estorno) nem totais por sinal; a tela mostra “—” e sugere reexecutar. Por causa do `ENGINE_REVISION` no fingerprint, a primeira reexecução após a atualização cria uma execução nova (não reaproveita a antiga).
