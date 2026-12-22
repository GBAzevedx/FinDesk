# Regras financeiras

Código: `engine/findesk/core/money.py`, `core/dates.py`, `reconciliation/engine.py`. Testes: `test_money.py`, `test_dates.py`, `test_recon_example.py`, `test_recon_rules.py`, `test_recon_properties.py`.

## Dinheiro

- **Representação interna:** centavos em `int`. Não há `float` em nenhum cálculo monetário, nem no motor nem na interface.
- **Leitura de texto:** o estilo é explícito por fonte:
  - `br`: `1.234,56`;
  - `us`: `1,234.56`.
  O estilo é detectado numa amostra. Se for **ambíguo** (por exemplo, só valores como `1.234`), a interface pede ao usuário que confirme. Nada é convertido por palpite.
- **Células numéricas do Excel:** convertidas via `Decimal(str(valor))`. Ruído binário de `float` (como `0.1+0.2`) é arredondado ao centavo apenas quando o resíduo é menor que 10⁻⁶. Acima disso (frações reais de centavo), o valor é recusado.
- **Aceito:** `R$`, espaços, sinal `+`/`-` (inclusive no fim, `10,00-`) e parênteses contábeis `(10,00)`.
- **Recusado:** mais de 2 casas decimais em texto (`10,123`), separadores misturados ou repetidos (`1.23,45`, `10,00,00`) e, no estilo `br`, ponto decimal (`100.50`).

## Datas

- **Aceitas:** `dd/mm/aaaa`, `dd-mm-aaaa`, `dd.mm.aaaa`, ISO `aaaa-mm-dd` (com hora opcional) e datas nativas do Excel.
- **Recusadas:** anos com 2 dígitos e datas inexistentes (`31/02/2025`).
- **Colunas no padrão mês/dia:** se algum valor da coluna de data só faz sentido como `mm/dd` (ex.: `12/25/2025`), a conciliação inteira é recusada (`date_order_month_first`), com a coluna e o exemplo. Sem essa checagem, os demais valores (`03/04/2025`) seriam lidos trocados em silêncio. Uma coluna americana em que todos os dias são ≤ 12 é indistinguível de uma brasileira; nesse caso vale `dd/mm`, o padrão declarado do app.

## Taxas

O valor líquido esperado do lado de referência é calculado conforme o modo:

| Modo | Valor líquido esperado |
|---|---|
| `none` | valor bruto (ou a coluna "líquido", se mapeada) |
| `column` | bruto − coluna de taxa |
| `percent` | bruto − arredonda(bruto × pontos-base ÷ 10.000) − taxa fixa |

O arredondamento é explícito (`half_up` por padrão, ou `half_even`) e fica registrado na configuração da execução.

## Estratégias de correspondência

| Estratégia | Chave | Regra |
|---|---|---|
| `id_amount` | identificador (ex.: ID da transação/NSU) | compara o valor líquido esperado com o recebido |
| `id_amount_date` | identificador + data | como a anterior, e exige datas dentro de `date_tolerance_days` |
| `amount_date` | sem identificador | casa pares **únicos** de mesmo valor dentro da janela de datas; candidatos múltiplos vão para revisão |

As chaves são normalizadas: espaços colapsados e, por padrão, comparação sem diferença de maiúsculas. Os relatórios exibem a grafia original.

## Situações

| Situação | Quando |
|---|---|
| `reconciled` — Conciliado | esperado = recebido (com tolerância configurada, padrão **zero**) |
| `amount_mismatch` — Divergência de valor | mesma chave, valores diferentes; a diferença é exibida |
| `date_mismatch` — Divergência de data | valores iguais, datas fora da tolerância |
| `pending` — Pendente | referência sem repasse |
| `unexpected` — Registro inesperado | repasse sem referência |
| `duplicate` — Registro duplicado | mais de um registro com a mesma chave, em qualquer lado, que não forma 1:1 |
| `reversed` — Estornado | situação da linha ∈ `reversal_values` (padrão: estorno/estornado/estornada) e sem repasse |
| `in_review` — Em revisão | sugestões (1:N, candidatos múltiplos, estorno com repasse, moeda diferente, linha inválida) |
| `partial`, `missing`, `rejected` | reservadas, ou definidas por decisão manual |

## Garantias (testadas por propriedades)

1. Todo registro de entrada aparece em **exatamente um** grupo.
2. Mesma entrada e mesma configuração produzem a mesma saída (determinismo).
3. Sugestões nunca viram "conciliado" automaticamente.
4. Não há tolerância monetária implícita. Qualquer tolerância aparece no resumo da execução.
5. Em todo grupo, `diferença = recebido − esperado`. Todo grupo conciliado fica dentro da tolerância configurada.
   - Por padrão, um grupo conciliado é 1:1.
   - Ele pode ter mais de um lançamento em dois casos:
     - **parciais 1:N e agrupados N:1** (desligados por padrão): só quando existe uma única solução dentro dos limites; se houver mais de uma, conflito ou limite atingido, o grupo vai para revisão;
     - **estorno compensado com a mesma chave:** o valor fica em `reversal_cents`.
   - O detalhamento está em [FINANCIAL_VALIDATION.md](FINANCIAL_VALIDATION.md).

## Decisões manuais

- Mudar a situação de um grupo exige uma **justificativa** (5 a 1.000 caracteres). Decisões em lote aceitam até 5.000 grupos por vez.
- Cada decisão grava `previous_status → new_status` em `recon_decisions`, que só aceita inserção.
- `computed_status` nunca muda. Os relatórios mostram as duas situações, a calculada e a atual.

## Exemplo obrigatório

| | Referência | Repasse | Resultado |
|---|---|---|---|
| A | 100,00 (taxa 2,00) | 98,00 | Conciliado |
| B | 250,00 | 240,00 | Divergência de valor −10,00 |
| C | 80,00 | — | Pendente |
| D | 150,00 | 150,00 + 150,00 | Registro duplicado |
