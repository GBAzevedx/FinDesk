# Guia de aprendizado

Para quem está começando e quer entender **como** o FinDesk funciona por dentro. Cada módulo tem uma explicação curta, os arquivos para ler e um exercício. Faça os exercícios num ramo seu e rode os testes depois de cada um.

Antes de tudo, prepare o ambiente com [INSTALLATION.md](INSTALLATION.md) e confirme que `npm run test:engine` passa.

---

## Módulo 1 — Por que dinheiro não é `float`

Computadores guardam `0.1` em binário de forma aproximada. Por isso `0.1 + 0.2 == 0.30000000000000004`. Em finanças, centavos "fantasmas" viram divergências falsas. O FinDesk guarda **centavos inteiros**: R$ 98,00 vira `9800`.

**Leia:** `engine/findesk/core/money.py` (`parse_money`, `apply_percentage`) e `src/utils/format.ts`.

**Exercício:** no Python, compare `0.1 + 0.2` com `Decimal("0.1") + Decimal("0.2")`. Depois, em `engine/tests/test_money.py`, acrescente um caso para `"R$ 1.000,01"` e confirme que dá `100001`.

## Módulo 2 — Datas sem adivinhação

`03/04/2025` é 3 de abril no Brasil e 4 de março nos EUA. O FinDesk aceita só `dd/mm/aaaa` ou ISO. Quando uma coluna contém um valor como `12/25/2025`, que só existe como mês/dia, a conciliação é recusada em vez de ler o resto trocado.

**Leia:** `engine/findesk/core/dates.py`.

**Exercício:** escreva um teste mostrando que `"31/02/2025"` é recusado. Qual mensagem aparece?

## Módulo 3 — Ler planilhas com segurança

Arquivos vindos de fora podem ser enormes, corrompidos ou maliciosos (zip bomb, fórmulas). O leitor tem limites e **nunca** calcula fórmulas.

**Leia:** `engine/findesk/ingestion/reader.py` e `engine/findesk/security/paths.py`.

**Exercício:** crie um CSV com separador `|` e importe pela interface. O separador foi detectado? Em que linha de `reader.py` isso acontece?

## Módulo 4 — O motor de conciliação

É uma função **pura**: recebe listas de registros e uma configuração e devolve grupos. Não lê arquivos nem banco, por isso é fácil de testar.

**Leia:** `engine/findesk/reconciliation/engine.py` (comece pela docstring) e `models.py`.

**Exercício:** em `test_recon_rules.py`, crie um caso com um repasse sem referência e confirme que vira `Status.UNEXPECTED`.

## Módulo 5 — Testes de propriedade

Em vez de escrever 10 exemplos, você descreve uma regra que vale **sempre**: "todo registro aparece em exatamente um grupo". O Hypothesis gera centenas de entradas aleatórias tentando quebrar essa regra.

**Leia:** `engine/tests/test_recon_properties.py`.

**Exercício:** quebre a regra de propósito, por exemplo comentando o `groups.append` dos pendentes no motor, rode o teste e veja o contraexemplo mínimo que o Hypothesis encontra. Depois desfaça a mudança.

## Módulo 6 — Banco de dados e auditoria

SQLite é um banco num único arquivo. As decisões manuais ficam numa tabela em que gatilhos impedem alterar ou apagar linhas.

**Leia:** `engine/findesk/storage/db.py` e [DATABASE.md](DATABASE.md).

**Exercício:** abra um banco de teste com `sqlite3` e tente `DELETE FROM recon_decisions;`. Qual erro aparece?

## Módulo 7 — Protocolo entre processos

A interface não chama o Python diretamente: envia uma linha JSON pela entrada padrão do processo e recebe outra pela saída padrão. Há uma lista fechada de métodos.

**Leia:** `engine/findesk/protocol/server.py` e `methods.py`.

**Exercício:** rode `engine\.venv\Scripts\python -m findesk --data-dir C:\temp\fd`, digite `{"v":1,"id":"a","method":"engine.info","params":{}}` e pressione Enter. Depois tente um método inexistente.

## Módulo 8 — A fronteira Rust

O Rust decide qual programa roda, abre os diálogos de arquivo e troca caminhos por tokens. Assim, uma interface comprometida não consegue pedir "leia `C:\Windows\...`".

**Leia:** `src-tauri/src/lib.rs` e `files.rs`.

**Exercício:** leia o teste `tokens_are_bound_to_kind` em `files.rs`. Que ataque ele impede?

## Módulo 9 — Interface React

Cada tela fica em `src/features/<tela>`. As chamadas ao motor usam `useEngineQuery`, que cancela pedidos antigos e recarrega quando os dados mudam.

**Leia:** `src/services/engine/client.ts` e `src/features/history/HistoryPage.tsx`, a tela mais simples.

**Exercício:** acrescente uma coluna "Id" na tabela do Histórico. Rode `npm run typecheck`.

## Módulo 10 — Testes ponta a ponta e acessibilidade

O Playwright abre um navegador de verdade, clica como uma pessoa e compara o que aparece. O axe verifica regras de acessibilidade, como contraste e rótulos.

**Leia:** `tests/e2e/flow.spec.ts`.

**Exercício:** mude temporariamente a cor `--subtle` do tema claro em `src/styles/index.css` para `#999999` e rode `npx playwright test tests/e2e/visual.spec.ts`. Que violação o axe aponta? Desfaça a mudança.
