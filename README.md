# FinDesk

**Automação financeira pessoal, local e offline para Windows.** Importa planilhas (CSV/TSV/TXT/XLSX), concilia pagamentos esperados com repasses recebidos, destaca divergências, registra decisões com justificativa e exporta relatórios (XLSX, PDF, CSV) — tudo no seu computador.

> English version: [README.en.md](README.en.md)

> **Projeto de portfólio feito com vibecoding.** Todo o código foi escrito por IA ([Claude Code](https://claude.com/claude-code), da Anthropic) sob a minha direção: eu defini o produto, as regras e os critérios de aceite, e validei cada entrega. Detalhes em [Como este projeto foi feito](#como-este-projeto-foi-feito).

> **Aviso.** O FinDesk é um projeto pessoal e independente. **Não** é produto oficial nem é associado a qualquer instituição financeira. Ele **não movimenta dinheiro**, não acessa bancos, não realiza pagamentos e não envia dados para a internet.

![Visão geral, tema claro, com dados fictícios da demonstração](docs/images/visao-geral-claro.jpg)

![Resultado de uma conciliação, tema escuro, com o painel do registro aberto](docs/images/conciliacao-escuro.jpg)

Capturas da auditoria visual (`npm run test:e2e`), com os dados fictícios do ambiente de demonstração.

## Como este projeto foi feito

O FinDesk foi construído com **vibecoding**: desenvolvimento conduzido em linguagem natural, em que a IA escreve o código e a pessoa dirige o produto. A ferramenta foi o **Claude Code**, agente de programação da Anthropic, trabalhando no meu computador com acesso ao terminal, ao navegador e à tela.

**O meu papel**
- Ter a ideia e escrever as especificações de cada fase, do primeiro protótipo à preparação da 1.0.
- Definir as regras que o código não pode quebrar ([CLAUDE.md](CLAUDE.md)): dinheiro nunca em ponto flutuante, nenhuma tolerância monetária implícita, nada ambíguo convertido sozinho, arquivos originais nunca alterados, nada enviado para a internet.
- Decidir prioridades e escolhas de produto: qual modelo de IA usar, o que fica fora do escopo, quando instalar sobre os dados reais.
- Autorizar cada ação sensível: instalar ferramentas, baixar modelos, mexer nos dados pessoais, publicar no GitHub.
- Validar as entregas usando o app e cobrar relatórios honestos (Implementado / Testado / Validado / Parcial / Bloqueado), sem resultado inventado.

**O papel da IA**
- Escrever o código (Python, TypeScript, Rust), os testes e a documentação.
- Rodar os testes, abrir o app, conferir as telas e corrigir o que encontrava.
- Registrar o que ficou de fora e por quê ([KNOWN_ISSUES.md](docs/KNOWN_ISSUES.md)).

**O que o projeto demonstra**
- Transformar uma necessidade real (conciliação financeira) em especificação clara, com critérios verificáveis, como o [exemplo A–D](#exemplo-obrigatório).
- Dirigir um agente de IA num projeto grande sem perder o controle: cerca de 45 mil linhas de código de aplicação e 8 mil de testes do motor, com 144 operações do motor, 17 telas e 42 documentos técnicos.
- Exigir qualidade verificável: 400 testes do motor, 100 testes do frontend, testes de ponta a ponta com auditoria visual em 7 resoluções e 2 temas, e acessibilidade WCAG AA.
- Tratar segurança e privacidade como requisito: o app não acessa a rede, o frontend envia tokens no lugar de caminhos de arquivo, os logs não guardam dados sensíveis e a IA local nunca executa nada sozinha.
- Integrar IA local (Ollama) com limites claros: os números vêm sempre do motor de cálculo, nunca do modelo.

## O que já funciona

| Área | Situação |
|---|---|
| Importação CSV/TSV/TXT/XLSX com detecção de codificação, delimitador e cabeçalho | Implementado e testado |
| Conciliação determinística (identificador + valor; + data; valor + janela de datas) | Implementado e testado |
| Taxas (coluna, percentual em pontos-base, valor fixo) com arredondamento explícito | Implementado e testado |
| Decisões manuais com justificativa obrigatória e trilha de auditoria somente-inserção | Implementado e testado |
| Exportação XLSX / PDF / CSV com validação do arquivo gerado | Implementado e testado |
| Visão geral (indicadores reais do período), relatórios, histórico | Implementado e testado (E2E) |
| Ambiente de demonstração isolado com dados 100% fictícios | Implementado e testado (E2E) |
| Tema claro/escuro, 1024×768 até 2560×1440, WCAG AA (axe: 0 violações) | Validado visualmente |
| Planilhas: 20 ferramentas (unificar, separar, duplicados, padronizar, filtrar, agrupar, PROCV/PROCX, SOMASE, comparar, converter) | Implementado e testado; "Agrupar e totalizar" validado na tela |
| Transações, Despesas e Benefícios | Implementado, testado e validado na tela com dados simulados ([simulação](docs/SIMULATION.md)) |
| Documentos (unir, separar, comprimir e girar PDFs; imagens para PDF; texto e tabelas) | Implementado e testado; OCR bloqueado (sem Tesseract) |
| Automações (manual, agendada, pasta, após outro fluxo; 8 modelos) | Implementado, testado e validado na tela; só rodam com o app aberto |
| Backup e restauração | Implementado e testado |
| Shell desktop Tauri 2 (Rust) | Implementado · Testado (`cargo test` 10/10) · testado manualmente no app desktop (versão 0.1) |
| Instalador NSIS (`FinDesk_0.1.0_x64-setup.exe`, 23,4 MiB) | Instalação e desinstalação testadas de forma isolada, com os dados intactos; o app instalado foi aberto sobre os dados pessoais, com backup, e o exemplo A–D conferido ([instalação](docs/INSTALLATION.md), [prontidão](docs/RELEASE_READINESS.md)) |
| **Assistente IA local (Ollama, opcional)**: chat com streaming e histórico; explicação de planilhas, conciliações e registros com números calculados pelo motor; documentos PDF/TXT/CSV/XLSX com citação de página/linha; planos de ação validados que nunca executam sozinhos | Implementado · Testado (testes com Ollama falso + 5 testes reais com o qwen3:4b) · Validado visualmente. Perfis Rápido, Equilibrado e Aprofundado ([benchmarks](docs/AI_BENCHMARKS.md)) |

Situação completa: [docs/PROJECT_STATUS.md](docs/PROJECT_STATUS.md) e [docs/RELEASE_READINESS.md](docs/RELEASE_READINESS.md).

### Assistente IA (opcional)

Desativado por padrão. Usa somente o **Ollama local** em `127.0.0.1:11434`: nenhuma API externa, nenhum serviço pago, nada enviado para a internet. A IA **não** confirma conciliações, não altera valores e não executa comandos. Instalação: [docs/OLLAMA_SETUP.md](docs/OLLAMA_SETUP.md) · Uso: [docs/AI_USER_GUIDE.md](docs/AI_USER_GUIDE.md) · Segurança: [docs/AI_SECURITY.md](docs/AI_SECURITY.md).

## Exemplo obrigatório

| Pagamento | Situação | Motivo |
|---|---|---|
| A — R$ 100,00, taxa R$ 2,00, repasse R$ 98,00 | **Conciliado** | líquido esperado = repasse |
| B — R$ 250,00, repasse R$ 240,00, sem taxa | **Divergência de valor** (−R$ 10,00) | diferença nunca é absorvida em silêncio |
| C — R$ 80,00, sem repasse | **Pendente** | nenhum repasse encontrado |
| D — R$ 150,00, dois repasses idênticos | **Registro duplicado** | dois repasses para a mesma chave |

Coberto por `engine/tests/test_recon_example.py`, pelo teste de protocolo, pelo pacote empacotado e pelo teste E2E `tests/e2e/flow.spec.ts`.

## Como executar (desenvolvimento)

Pré-requisitos: Windows 10/11, Node.js 22+, Python 3.12+ (testado com 3.13).

```powershell
npm ci
```

```powershell
python -m venv engine\.venv
```

```powershell
engine\.venv\Scripts\python -m pip install -r engine\requirements-dev.txt
```

```powershell
npm run dev
```

Abra `http://127.0.0.1:1420`. No modo navegador, o Vite inicia o motor Python localmente e repassa as mensagens pelo próprio canal do servidor de desenvolvimento (somente `127.0.0.1`). Detalhes em [docs/INSTALLATION.md](docs/INSTALLATION.md).

## Testes

| Comando | O que roda |
|---|---|
| `npm run test:engine` | pytest do motor (400 testes; os testes com o Ollama real rodam só com `FINDESK_REAL_AI=1`) |
| `npm test` | Vitest — utilitários, telas e Markdown seguro do assistente (100 testes) |
| `npm run test:e2e` | Playwright — fluxo completo, isolamento da demonstração e auditoria visual |
| `npm run typecheck` / `npm run lint` | TypeScript estrito / ESLint |

Resultados reais e como reproduzi-los: [docs/TESTING.md](docs/TESTING.md).

## Documentação

[Arquitetura](docs/ARCHITECTURE.md) · [Arquitetura da IA](docs/AI_ARCHITECTURE.md) · [Instalar o Ollama](docs/OLLAMA_SETUP.md) · [Guia do assistente](docs/AI_USER_GUIDE.md) · [Segurança da IA](docs/AI_SECURITY.md) · [Benchmarks da IA](docs/AI_BENCHMARKS.md) · [Testes da IA](docs/AI_TEST_RESULTS.md) · [Problemas com a IA](docs/AI_TROUBLESHOOTING.md) · [Banco de dados](docs/DATABASE.md) · [Regras financeiras](docs/FINANCIAL_RULES.md) · [Guia do usuário](docs/USER_GUIDE.md) · [Segurança](docs/SECURITY.md) · [Modelo de ameaças](docs/THREAT_MODEL.md) · [Privacidade](docs/PRIVACY.md) · [QA visual](docs/VISUAL_QA.md) · [Desempenho](docs/PERFORMANCE.md) · [Solução de problemas](docs/TROUBLESHOOTING.md) · [Status do projeto](docs/PROJECT_STATUS.md) · [Guia de aprendizado](docs/LEARNING_GUIDE.md)

## Limitações

- O app desktop foi testado manualmente (abrir/salvar com diálogos nativos, conciliação A–D, exportação, reinício do motor, fechar a janela encerrando o motor). A versão instalada pelo instalador NSIS também foi aberta e conferida. Ainda **não** foram testados: arrastar-e-soltar e fechar **durante** uma conciliação longa.
- O assistente IA é lento neste PC (GTX 1650 4 GB): no perfil Equilibrado, de 25 a 60 s por resposta; no Rápido (qwen3:1.7b), alguns segundos. O workflow de CI (`.github/workflows/ci.yml`) ainda não foi executado.
- O instalador não é assinado digitalmente (não há certificado). O Windows SmartScreen pode exibir aviso; não desative proteções do sistema.
- O banco SQLite **não é criptografado**. Proteja sua conta do Windows (senha/BitLocker).

Lista completa: [docs/KNOWN_ISSUES.md](docs/KNOWN_ISSUES.md).

## Licença

Ainda não definida pelo proprietário do projeto. Até lá, nenhuma licença de uso, cópia ou redistribuição é concedida.
