# Guia para entrevistas

Como apresentar o FinDesk como projeto de portfólio, com honestidade sobre o que está pronto e o que não está.

## Pitch de 30 segundos

"FinDesk é um app desktop local para conciliar pagamentos esperados com repasses recebidos. A parte difícil não é a interface, é a **correção**: dinheiro em centavos inteiros, nada de conversão por palpite, todo registro em exatamente um grupo, provado com testes de propriedade, e trilha de auditoria imutável. A arquitetura trata a interface como não confiável: ela fala com um motor Python por stdin/stdout através de um shell Rust que só aceita uma lista fechada de métodos e troca caminhos por tokens."

## Perguntas prováveis e respostas

**Por que Python + Rust + React, e não um só?**
- O domínio financeiro e as planilhas ficam no Python, com `Decimal`, `openpyxl`, `csv` e Hypothesis.
- O Rust é a fronteira de confiança.
- React dá uma interface rica.
- O custo é a complexidade de empacotamento (PyInstaller + Tauri), documentado em [DECISIONS.md](DECISIONS.md).

**Como você garante que nada "some" na conciliação?**
Com uma propriedade testada com Hypothesis: para entradas aleatórias, cada registro aparece em exatamente um grupo, as contagens fecham e `diferença = recebido − esperado`.

**Qual foi o bug mais difícil?**
Um deadlock no Windows. Importar `openpyxl`, que carrega `numpy` e DLLs, numa thread de trabalho travava enquanto a thread principal estava bloqueada lendo stdin. Diagnóstico: `faulthandler` com dump de todas as threads. Solução: pré-carregar os módulos nativos na thread principal antes de anunciar `ready`, mais um teste de regressão que exporta pelo protocolo.

**E um bug de lógica?**
Dois:
- **Fuso horário.** A Visão geral contava "hoje" em UTC, então uma conciliação feita às 21h em São Paulo caía no dia seguinte e sumia do período. Hoje os períodos são calculados em dias locais.
- **Datas americanas.** `03/04/2025` era lido como 3 de abril mesmo numa coluna claramente americana. Agora a coluna é recusada com um exemplo.

**O que você NÃO conseguiu fazer?**
Por um tempo, compilar o shell Rust: uma política bloqueava o WebView2 e, por tabela, o Build Tools. Não contornei; diagnostiquei a chave exata e só alterei com autorização explícita do dono do PC. Ao rodar o app desktop de verdade apareceu um bug que nenhum teste no navegador pegava (`freezePrototype` quebrando o recharts), e o E2E passou a reproduzir essa condição. Ainda faltam: arrastar-e-soltar, fechar durante uma conciliação e testar a instalação.

**Segurança?**
- Arquivos: limites contra zip bomb e arquivos gigantes, rejeição de links simbólicos, fórmulas nunca avaliadas, prefixo contra injeção de fórmula nas exportações.
- Fronteira: allowlist dupla de métodos.
- Rede: nenhuma; a CSP bloqueia conexões externas.
- Logs: só tipo de exceção e linha, nunca dados.
- O banco **não** é criptografado, e eu digo isso explicitamente em vez de prometer.

**Acessibilidade?**
axe-core (WCAG 2.1 AA) em 8 telas × 2 temas, com 0 violações. Contraste recalculado para ≥ 5:1 no tema claro. Navegação completa por teclado. Ainda não testei com leitor de tela real.

## Números para citar (medidos)

- 122 testes no motor, 24 unitários no frontend e 6 E2E; 112 capturas em 7 resoluções.
- 100 mil pagamentos (197 mil registros) conciliados em 9,1 s, com pico de 368 MB, num i3-10100F.
