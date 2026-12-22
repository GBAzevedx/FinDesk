# Módulo Transações

Consulta central das movimentações financeiras importadas. O módulo **não importa arquivos**: ele lê conjuntos já importados (`datasets`/`dataset_rows`) e mantém uma cópia normalizada própria, consultável com filtros, ordenação e paginação no servidor.

- Motor: `engine/findesk/transactions/` (`models`, `normalize`, `store`, `query`, `export`), protocolo em `engine/findesk/protocol/m_transactions.py`, migração 6 em `engine/findesk/storage/m006_transactions.py`.
- Allowlist do shell: `src-tauri/src/allow/transactions.rs`.
- Tela: `src/features/transactions/` (`TransactionsPage`, `SourcesView`, `SourceDialog`, `KpiStrip`, `FiltersBar`, `DetailPanel`, `TxExportMenu`, `logic.ts`).
- Testes: `engine/tests/test_transactions.py`, `test_transactions_protocol.py`, `test_transactions_perf.py`, `src/features/transactions/logic.test.ts`.

## Modelo

### Fonte (`tx_sources`)

Um conjunto importado vira **fonte** (no máximo uma fonte por conjunto) com:

| Item | Conteúdo |
|---|---|
| Mapeamento | coluna do conjunto → campo: `date` e `amount` obrigatórios; `identifier`, `net`, `fee`, `merchant`, `category`, `status`, `description` opcionais. `amount`, `net` e `fee` precisam ser colunas distintas. |
| Estilo monetário | `br` (`1.234,56`) ou `us` (`1,234.56`) — sempre explícito. A sugestão só propõe um estilo quando nenhuma coluna monetária é ambígua ou conflitante. |
| Valores de estorno | valores de `status` (sem diferença de maiúsculas) que marcam a linha como estorno; padrão `estorno, estornado, estornada`. |
| Papel | `expected` (Pagamentos esperados), `settlement` (Repasses recebidos), `general` (Movimentações gerais). Define a contribuição para os indicadores. |

`config_hash` identifica a configuração; `synced_hash` a configuração que gerou as linhas atuais. Diferentes ⇒ `stale` (a UI pede nova sincronização). Mudar só o nome ou o papel não reprocessa (o papel é atualizado nas linhas em SQL); mudar mapeamento/estilo/estornos reprocessa.

### Normalização (`tx_transactions`, `tx_rejections`)

Para cada linha do conjunto:

- **Data**: `core.dates.parse_date`; ano de 2 dígitos, formato desconhecido ou data inexistente ⇒ rejeitada. Anos fora de 1900–2100 ⇒ rejeitada. Se o conjunto contém data inequivocamente `mm/dd` (ex.: `12/31/2025`), a **fonte inteira é recusada** (`date_order_month_first`), sem gravar nada — nunca se mistura ordem de data.
- **Valores**: `core.money.parse_money` com o estilo da fonte ⇒ centavos `int`. Inválido/ambíguo ⇒ rejeitada com motivo (`invalid_amount`, `invalid_net`, `invalid_fee`); |valor| > 10¹² centavos ⇒ `amount_too_large`.
- **Valor efetivo** = líquido informado; senão bruto − taxa; senão bruto. Se líquido e taxa existem e bruto − taxa ≠ líquido, prevalece o líquido e a linha recebe `fee_mismatch = 1` (mostrado no detalhe). Nenhuma tolerância.
- **Estorno**: `kind = 'reversal'` quando o status normalizado está na lista da fonte.
- Textos: espaços colapsados; `*_norm` (minúsculas, sem acento) para pesquisa e ordenação.
- Linhas rejeitadas vão para `tx_rejections` com motivo, campo e detalhe; a tela "Fontes" lista cada uma com as células originais.

A materialização ocorre **numa única transação** em lotes de 5.000 linhas (paginação por chave sobre `dataset_rows`), com progresso e cancelamento entre lotes. Cancelar ou falhar mantém as linhas anteriores intactas (a fonte fica `stale`). Remover a fonte apaga só `tx_sources`/`tx_transactions`/`tx_rejections` (cascata); o conjunto, o arquivo e as conciliações permanecem.

### Vínculo com a conciliação

`store.ensure_links` liga cada transação ao grupo da **execução concluída mais recente** que contém o conjunto (`recon_groups.left_rows_json`/`right_rows_json` guardam `row_index`). A situação **atual** do grupo é copiada para `tx_transactions.recon_status` (sem junções nas consultas). Atualização:

- execução mais recente mudou (nova ou apagada) ⇒ revincula a fonte toda;
- mesma execução, decisões manuais novas (`recon_decisions`, somente inserção) ⇒ atualiza só os grupos decididos depois de `tx_sources.recon_decision_seen`.

Sem conciliação a linha fica "Sem conciliação" (`recon_status` nulo; filtro `none`).

## Indicadores (metodologia)

Todos usam a **data da transação** (nunca a data de importação ou de conciliação), os mesmos filtros da tabela e aritmética inteira em centavos (`Decimal` com `ROUND_HALF_UP` apenas para ticket e percentuais). O texto de cada metodologia vem do motor (`query.METHODOLOGY`) e aparece no tooltip de cada indicador e na aba "Metodologia" do XLSX/PDF.

| Indicador | Cálculo |
|---|---|
| Volume processado | Σ valor bruto das transações `expected` + `general`, sem estornos. |
| Ticket médio | volume ÷ quantidade, arredondado ao centavo (meio para cima); quantidade 0 ⇒ "—". |
| Quantidade | nº de transações `expected` + `general`, sem estornos. |
| % divergências | transações da base de volume ligadas a grupo com situação atual em {divergência de valor, de data, duplicidade, inesperado, ausente} ÷ transações da base ligadas a alguma conciliação, em pontos-base. Sem vínculo ⇒ sem percentual. |
| Estornos | quantidade e Σ bruto das linhas marcadas como estorno (fora do volume). |
| Valor pendente | Σ valor efetivo das transações `expected` com situação atual **Pendente** (sem repasse). Esperados ainda não conciliados são informados à parte (`unreconciled`). |
| Valor recebido | Σ valor efetivo das transações `settlement`, sem estornos (data do repasse). |

### Regra contra dupla contagem

Uma venda e o seu repasse são o **mesmo dinheiro** visto dos dois lados. Por isso:

1. Repasses (`settlement`) **nunca** entram em volume, quantidade ou ticket — só em "recebido".
2. Pendente é calculado somente no lado esperado.
3. Se duas fontes ligadas à **mesma execução de conciliação** não formam exatamente o par {esperado, repasse} (ex.: as duas marcadas como "gerais"), o resumo emite o aviso `possible_double_count`, exibido acima dos indicadores.

Exemplo verificado em teste (`test_kpis_example_ad_without_double_counting`, dados fictícios):

| Pagamento esperado | Bruto | Taxa | Repasse recebido |
|---|---|---|---|
| A | R$ 100,00 | R$ 2,00 | R$ 98,00 (conciliado) |
| B | R$ 250,00 | — | R$ 240,00 (divergência de valor) |
| C | R$ 80,00 | — | nenhum (pendente) |
| D | R$ 150,00 | — | R$ 150,00 duas vezes (duplicidade) |

Resultado: volume R$ 580,00 (e não R$ 1.218,00, que seria somar os dois lados), quantidade 4, ticket R$ 145,00, recebido R$ 638,00, pendente R$ 80,00 (C), divergências 2 de 4 vinculadas = 50,00% (B e D). O teste recalcula cada número de forma independente a partir das linhas de entrada. Depois de aceitar B manualmente a divergência cai para 25,00%; uma nova execução com tolerância explícita de R$ 10,00 passa a ser a referência do vínculo.

### Comparação de períodos

Com período definido (atalho ou personalizado), o período anterior é o intervalo imediatamente antes, com o mesmo número de dias e os mesmos filtros.

- `not_applicable`: "Todo o período" — não há comparação.
- `no_base`: nenhuma transação no período anterior ⇒ variações nulas ("Sem base").
- `partial_base`: a primeira transação do escopo é posterior ao início do período anterior ⇒ variações nulas ("Sem base completa") — evita "crescimento" enganoso.
- `ok`: variação em pontos-base; anterior igual a zero ⇒ variação nula.

## Consultas

`transactions.query` usa uma única tabela (`tx_transactions`), filtro montado por `query.build_where` (somente parâmetros vinculados), ordenação com desempate por `id` (paginação estável — testada para todas as chaves nos dois sentidos) e `LIMIT/OFFSET` (máx. 1.000 por página; a tela usa 200). Pesquisa: substring em `identifier_norm`/`merchant_norm`. Filtros: período, valor mínimo/máximo (bruto, centavos), categorias, status, situação de conciliação (inclui `none`), fontes, papéis, tipo.

Exportação (`transactions.export`): XLSX (Transações, Resumo, Metodologia), CSV (`;`, UTF-8 com BOM, decimal com vírgula) ou PDF (até 2.000 linhas, com filtros, indicadores, metodologia e limitações). Gravação atômica (`reporting.atomic.atomic_write`), proteção contra fórmulas (`neutralize_formula`), validação reabrindo o arquivo, registro em `exports` e `operations`. Seleção: até 10.000 ids. O caminho vem do token `out_file` (o frontend nunca envia caminhos).

## Métodos do protocolo

`transactions.sources`, `transactions.source.suggest`, `transactions.source.preview`, `transactions.source.add`*, `transactions.source.update`*, `transactions.source.sync`*, `transactions.source.remove`, `transactions.source.rejections`, `transactions.query`, `transactions.facets`, `transactions.summary`, `transactions.get`, `transactions.export`* (*longa duração, com progresso/cancelamento).

## Esquema — migração 6

```sql
CREATE TABLE tx_sources (
  id INTEGER PRIMARY KEY,
  dataset_id INTEGER NOT NULL UNIQUE REFERENCES datasets(id) ON DELETE CASCADE,
  name TEXT NOT NULL,
  role TEXT NOT NULL CHECK (role IN ('expected','settlement','general')),
  config_json TEXT NOT NULL, config_hash TEXT NOT NULL,
  status TEXT NOT NULL CHECK (status IN ('pending','syncing','ready','failed')),
  synced_hash TEXT, dataset_sha256 TEXT,
  row_count INTEGER NOT NULL DEFAULT 0, rejected_count INTEGER NOT NULL DEFAULT 0, warning_count INTEGER NOT NULL DEFAULT 0,
  recon_run_id INTEGER, recon_decision_seen INTEGER NOT NULL DEFAULT 0,
  last_error TEXT, sync_ms INTEGER,
  created_at TEXT NOT NULL, updated_at TEXT NOT NULL, synced_at TEXT
) STRICT;

CREATE TABLE tx_transactions (
  id INTEGER PRIMARY KEY,
  source_id INTEGER NOT NULL REFERENCES tx_sources(id) ON DELETE CASCADE,
  role TEXT NOT NULL CHECK (role IN ('expected','settlement','general')),
  row_index INTEGER NOT NULL,
  tx_date TEXT NOT NULL, tx_time TEXT,
  amount_cents INTEGER NOT NULL, net_cents INTEGER, fee_cents INTEGER, effective_cents INTEGER NOT NULL,
  identifier TEXT, identifier_norm TEXT, merchant TEXT, merchant_norm TEXT,
  category TEXT, status TEXT, status_norm TEXT, description TEXT,
  kind TEXT NOT NULL CHECK (kind IN ('normal','reversal')),
  fee_mismatch INTEGER NOT NULL DEFAULT 0 CHECK (fee_mismatch IN (0,1)),
  recon_run_id INTEGER, recon_group_no INTEGER, recon_status TEXT,
  UNIQUE (source_id, row_index)
) STRICT;
CREATE INDEX ix_tx_date ON tx_transactions(tx_date, tx_time, id);
CREATE INDEX ix_tx_source_date ON tx_transactions(source_id, tx_date);
CREATE INDEX ix_tx_amount ON tx_transactions(amount_cents);
CREATE INDEX ix_tx_category ON tx_transactions(category);
CREATE INDEX ix_tx_status ON tx_transactions(status_norm);
CREATE INDEX ix_tx_recon ON tx_transactions(recon_run_id, recon_group_no);
CREATE INDEX ix_tx_recon_status ON tx_transactions(recon_status);

CREATE TABLE tx_rejections (
  source_id INTEGER NOT NULL REFERENCES tx_sources(id) ON DELETE CASCADE,
  row_index INTEGER NOT NULL, reason TEXT NOT NULL, field TEXT, detail TEXT,
  PRIMARY KEY (source_id, row_index)
) STRICT, WITHOUT ROWID;
```

`role` e `recon_status` são cópias desnormalizadas (de `tx_sources.role` e `recon_groups.status`) para que filtros, ordenação e indicadores não precisem de junções em 100 mil+ linhas. Não há índices para identificador, estabelecimento e valor efetivo (custo de inserção maior que o ganho medido); ordenar por essas colunas faz varredura.

## Desempenho medido

`engine/tests/test_transactions_perf.py` (100.000 pagamentos + repasses do gerador de demonstração, conciliados; máquina de desenvolvimento compartilhada com outros processos — números variam entre execuções). Execução de 22/12/2026:

| Etapa | Tempo |
|---|---|
| Sincronizar pagamentos (100 mil linhas) | 7.693 ms |
| Sincronizar repasses | 12.542 ms |
| 1ª página, data desc. | 9 ms |
| Página com deslocamento profundo | 17 ms |
| Pesquisa de texto | 195 ms |
| Filtros combinados | 61 ms |
| Facetas | 291 ms |
| Indicadores (período, com comparação) | 1.304 ms |
| Indicadores (todo o histórico) | 312 ms |
| Exportar CSV com 100 mil linhas | 11.749 ms |
| (referência: conciliação do módulo de conciliação) | 9.685 ms |

Execução anterior, sob mais carga e ainda com três índices extras: 18,8 s / 26,6 s para sincronizar e 26,4 s para exportar o CSV.

## Limitações

- A linha do arquivo só é exata quando a importação não descartou linhas vazias (aviso `empty_rows` no conjunto); caso contrário o detalhe mostra a linha de dados e informa a linha do arquivo como indeterminada.
- A situação de conciliação depende de `recon.decide` sempre registrar `recon_decisions`; uma alteração de `recon_groups.status` sem decisão não seria percebida até a próxima execução.
- A sincronização ocorre numa transação de escrita única: outras escritas no mesmo ambiente aguardam o término (≈10 s por 100 mil linhas na medição acima).
- Somente a execução de conciliação concluída mais recente que contém o conjunto é considerada.
- PDF limitado a 2.000 linhas; seleção para exportar limitada a 10.000 transações.
- Interface não validada visualmente (sem servidor de desenvolvimento/navegador nesta etapa); shell Rust não compilado nesta etapa.
