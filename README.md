# FinDesk

**Automação financeira pessoal, local e offline para Windows.** Importa planilhas (CSV/TSV/TXT/XLSX), concilia pagamentos esperados com repasses recebidos, destaca divergências, registra decisões com justificativa e exporta relatórios (XLSX, PDF, CSV) — tudo no seu computador.

> English version: [README.en.md](README.en.md)

> **Aviso.** O FinDesk é um projeto pessoal e independente. **Não** é produto oficial nem é associado a qualquer instituição financeira. Ele **não movimenta dinheiro**, não acessa bancos, não realiza pagamentos e não envia dados para a internet.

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
| Shell desktop Tauri 2 (Rust) | Implementado · Testado (`cargo test` 8/8, clippy limpo) · testado manualmente no app desktop |
| Instalador NSIS (`FinDesk_0.1.0_x64-setup.exe`, 22,7 MiB) | Gerado; instalação ainda não testada |
| **Assistente IA local (Ollama, opcional)**: chat com streaming e histórico; explicação de planilhas, conciliações e registros com números calculados pelo motor; documentos PDF/TXT/CSV/XLSX com citação de página/linha; planos de ação validados que nunca executam sozinhos | Implementado · Testado (testes com Ollama falso + 5 testes reais com o qwen3:4b) · Validado visualmente. Resposta em 1–2 min neste PC ([benchmarks](docs/AI_BENCHMARKS.md)) |

Fases futuras (planilhas avançadas, despesas/benefícios, automações) estão em [docs/ROADMAP.md](docs/ROADMAP.md).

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
| `npm run test:engine` | pytest do motor (160 testes; os 5 testes com o Ollama real rodam só com `FINDESK_REAL_AI=1`) |
| `npm test` | Vitest — utilitários e Markdown seguro do assistente (30 testes) |
| `npm run test:e2e` | Playwright — fluxo completo, isolamento da demonstração e auditoria visual |
| `npm run typecheck` / `npm run lint` | TypeScript estrito / ESLint |

Resultados reais e como reproduzi-los: [docs/TESTING.md](docs/TESTING.md).

## Documentação

[Arquitetura](docs/ARCHITECTURE.md) · [Arquitetura da IA](docs/AI_ARCHITECTURE.md) · [Instalar o Ollama](docs/OLLAMA_SETUP.md) · [Guia do assistente](docs/AI_USER_GUIDE.md) · [Segurança da IA](docs/AI_SECURITY.md) · [Benchmarks da IA](docs/AI_BENCHMARKS.md) · [Testes da IA](docs/AI_TEST_RESULTS.md) · [Problemas com a IA](docs/AI_TROUBLESHOOTING.md) · [Banco de dados](docs/DATABASE.md) · [Regras financeiras](docs/FINANCIAL_RULES.md) · [Guia do usuário](docs/USER_GUIDE.md) · [Segurança](docs/SECURITY.md) · [Modelo de ameaças](docs/THREAT_MODEL.md) · [Privacidade](docs/PRIVACY.md) · [QA visual](docs/VISUAL_QA.md) · [Desempenho](docs/PERFORMANCE.md) · [Solução de problemas](docs/TROUBLESHOOTING.md) · [Status do projeto](docs/PROJECT_STATUS.md) · [Guia de aprendizado](docs/LEARNING_GUIDE.md)

## Limitações

- O app desktop foi testado manualmente (abrir/salvar com diálogos nativos, conciliação A–D, exportação, reinício do motor, fechar a janela encerrando o motor). Ainda **não** foram testados: arrastar-e-soltar, fechar **durante** uma conciliação longa e a instalação pelo instalador NSIS.
- O assistente IA é lento neste PC (GTX 1650 4 GB): de 1 a 2 minutos por resposta, porque o qwen3:4b raciocina antes de responder. O workflow de CI (`.github/workflows/ci.yml`) ainda não foi executado.
- O instalador não é assinado digitalmente (não há certificado). O Windows SmartScreen pode exibir aviso; não desative proteções do sistema.
- O banco SQLite **não é criptografado**. Proteja sua conta do Windows (senha/BitLocker).

Lista completa: [docs/KNOWN_ISSUES.md](docs/KNOWN_ISSUES.md).

## Licença

Ainda não definida pelo proprietário do projeto. Até lá, nenhuma licença de uso, cópia ou redistribuição é concedida.
