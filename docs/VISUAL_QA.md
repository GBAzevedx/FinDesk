# QA visual

## Como foi feito

`tests/e2e/visual.spec.ts` (Playwright 1.66, Chromium, locale pt-BR, fuso America/Sao_Paulo):

1. Carrega a demonstração com 1.000 pagamentos fictícios.
2. Para cada **tema** (claro, escuro) × **resolução** × **tela**:
   - navega até a tela e espera o conteúdo;
   - salva a captura em `qa/screenshots/<tema>/<LxA>-<tela>.jpg`;
   - mede **transbordamento**: largura do documento maior que a janela, ou elementos fora da janela que não estejam dentro de uma área rolável.
3. Em 1366×768, roda o **axe-core** (regras `wcag2a`, `wcag2aa`, `wcag21aa`) em cada tela e tema.
4. Grava `qa/visual-report.json`.

Resoluções: 1024×768, 1280×720, 1366×768, 1440×900, 1536×864, 1920×1080, 2560×1440.

Telas: Visão geral, Planilhas (conjunto aberto), Conciliação (lista), Resultado (com painel do registro aberto), Nova conciliação, Relatórios, Histórico, Configurações.

## Resultado da última execução (21/12/2026)

| Verificação | Resultado |
|---|---|
| Capturas geradas | **112** (56 claro + 56 escuro) |
| Transbordamento | **0** ocorrências |
| axe WCAG 2.1 AA | **0 violações** nas 16 combinações tela × tema |
| Erros no console | 0 |
| Regressão: Visão geral mostra a execução recém-criada em "30 dias" | aprovado |

Revisão humana (amostra): as capturas foram abertas e inspecionadas em 1024, 1280, 1366, 1920 e 2560, nos dois temas.

## Problemas encontrados e corrigidos nesta auditoria

| Problema | Onde | Correção |
|---|---|---|
| Loop de renderização infinito ("getSnapshot should be cached") | cabeçalho | seletor memorizado |
| Conteúdo encostado na borda do cartão; descrições cortadas | cartões | `p-4`; descrição com `line-clamp-2` |
| Lista de execuções com rolagem horizontal em 1024 | Conciliação | tabela responsiva; colunas secundárias ocultas abaixo de `xl` |
| Contraste < 4,5:1 (primária, sutil, sucesso, aviso, perigo, demonstração) no tema claro | tokens | tons ajustados, todos ≥ 5:1 |
| Região rolável sem foco por teclado | painel do registro | `tabIndex=0`, `role=region`, rótulo |
| Painel do registro espremia a tabela em 1024–1279 | Resultado | abaixo de 1280 vira gaveta sobreposta, que fecha com Esc |
| Avisos cobrindo os botões do painel do registro | Resultado | os avisos foram para o canto inferior **esquerdo** do conteúdo; a ressincronização esperada (início do app, troca intencional de ambiente) não gera mais o aviso "Ambiente ressincronizado" |
| "Valor conciliado R$ 0,00 / Sem conciliações no período" com execução de hoje | Visão geral | períodos calculados em dias **locais**: uma execução às 21h em UTC−3 caía no dia seguinte em UTC |
| IDs e nomes cortados ("DEMO-PG-0…") com espaço sobrando | Planilhas | largura das colunas pelo conteúdo (amostra de 200 linhas, máximo de 360 px) |

## Limitações

- Auditoria completa só no Chromium do Playwright. No WebView2 real foi feita uma revisão manual por amostra (Visão geral, Planilhas, Importar, Nova conciliação, Resultado A–D, Configurações, tema escuro, janela 1366×800); foi ela que achou a Visão geral em branco (ver PROJECT_STATUS, bug 7).
- Não foi feita revisão manual de todas as 112 capturas, só de uma amostra.
- Escala de exibição do Windows (125%/150%) não foi simulada separadamente. As resoluções acima equivalem às larguras em CSS.

## Como reproduzir

```powershell
npx playwright test tests/e2e/visual.spec.ts
```

As capturas ficam em `qa/screenshots`, pasta ignorada pelo git.
