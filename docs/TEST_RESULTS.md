# Resultados dos testes

A saída bruta da última verificação completa fica em `qa/full-verify.txt`; a do e2e, em `qa/e2e-run.txt` e `qa/visual-report.json`.

## Verificação completa — 22/12/2026 (1.0 em preparação)

| Verificação | Comando | Resultado |
|---|---|---|
| Motor (pytest) | `npm run test:engine` | **400 aprovados**, 19 pulados |
| Lint do motor | `ruff check` | sem problemas |
| Formatação do motor | `ruff format --check` | 38 arquivos fora do padrão (só estilo; não faz parte dos comandos do CLAUDE.md) |
| Tipos do motor | `mypy findesk` (a partir de `engine/`) | sem problemas em 98 arquivos |
| Tipos do frontend | `npm run typecheck` | sem erros |
| Lint do frontend | `npm run lint` | sem erros |
| Frontend (vitest) | `npm test` | **100 aprovados** em 12 arquivos |
| Shell Rust | `cargo test` | **10 aprovados** (inclui: a allowlist espelha os 144 métodos do motor) |
| Lint do Rust | `cargo clippy --all-targets -- -D warnings` | sem avisos |
| Dependências | `npm audit --omit=dev` · `pip-audit -r engine/requirements.txt` | 0 · 1 (Pillow, CVE-2026-137940, inalcançável pelo app: K19) |
| Instalador | `qa/install-test.ps1` (pasta isolada, sem abrir o app) | instalar 3,1 s e desinstalar 4,1 s; nada proibido no pacote; dados intactos (SHA-256) |
| App instalado sobre os dados pessoais | à mão, com backup antes (`qa/open-test-log.txt`) | banco migrado da versão 3 para a 10, integridade ok; A–D, demonstração, XLSX/PDF e assistente conferidos |
| IA real, na tela (Ollama 0.40.25, qwen3:4b) | manual, com Ollama em 127.0.0.1 | perfis, cancelar sem duplicar, indicador de estado; raciocínio vazado corrigido (`qa/think-leak.txt`) |
| E2E + auditoria visual | `npm run test:e2e` | **6 de 6 aprovados**; 238 capturas; 0 achados de layout; axe 0 |

Os 19 testes pulados só rodam por opção ou dependem do ambiente:
- `test_ai_real.py`: exige o Ollama real (`FINDESK_REAL_AI=1`); é lento e opcional;
- `test_recon_performance.py`: medições pesadas (`FINDESK_PERF=1`);
- `test_reader.py`: o teste de link simbólico é pulado quando o Windows não permite criar symlinks sem privilégio.

## Testes de aceitação por módulo

| Módulo | Arquivo(s) | O que comprova |
|---|---|---|
| Planilhas | `test_sheets_*.py` | 20 arquivos sintéticos de aceitação (as medições de 100 mil linhas em SHEETS.md vieram de um script fora do repositório) |
| Conciliação | `test_recon_*.py` | 1:1, 1:N/N:1 com combinação única, estornos, liquidação atrasada, fingerprint |
| Transações | `test_transactions*.py` | sincronização, filtros e indicadores com 100 mil linhas |
| Despesas | `test_expenses*.py` | importação com rejeições e duplicidades; relatórios reabertos |
| Benefícios | `test_benefits.py` | 500 beneficiários, contagens e centavos conferidos de forma independente |
| Documentos | `test_doctools*.py` | operações em PDF; originais com SHA-256 inalterado |
| Automações | `test_automations.py`, `test_automation_templates.py` | gatilhos e proteções; os 8 modelos rodados de ponta a ponta; `recon.rerun` com uma ou várias planilhas, colunas faltando e lado inválido |
| Backup | `test_backup*.py` | criar, verificar, restaurar e recuperar uma restauração interrompida |
| Migrações | `test_migration_numbers.py` | numeração contínua (7 e 8 reservados); banco novo chega à versão 10 |
| Simulação (§22) | `test_simulation_company.py` | empresa fictícia inteira; ver [SIMULATION.md](SIMULATION.md) |

## Flutuações conhecidas

`test_automations.py::test_manual_run_failure` usava um CSV "quebrado" que às vezes era lido como UTF-32. Ele foi trocado por um `.xlsx` corrompido e passou em 5 execuções seguidas.
