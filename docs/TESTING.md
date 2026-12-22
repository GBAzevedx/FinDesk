# Testes

## Resultado da última execução completa (21/12/2026)

| Suíte | Comando | Resultado |
|---|---|---|
| Motor — pytest (unitários, propriedades com Hypothesis, protocolo, integração) | `npm run test:engine` | **122 aprovados**, 0 falhas, 0 ignorados |
| Motor — tipos | `engine\.venv\Scripts\python -m mypy engine\findesk` | sem erros (30 arquivos, modo estrito) |
| Motor — lint/formato | `ruff check` / `ruff format --check` | sem apontamentos |
| Frontend — unitários (Vitest) | `npm test` | **24 aprovados** |
| Frontend — tipos/lint | `npm run typecheck` / `npm run lint` | sem erros |
| E2E (Playwright, Chromium) | `npm run test:e2e` | **6 aprovados** (3 de fluxo + 3 de auditoria visual) |
| Motor empacotado (PyInstaller) | teste de fumaça manual pelo protocolo | A–D corretos; XLSX/PDF/CSV gerados e validados |
| Shell Rust | `cargo fmt --check` | formatado |
| Shell Rust | `cargo check` | compila sem erros nem avisos (MSVC 14.44, Windows SDK 10.0.26100) |
| Shell Rust | `cargo clippy --all-targets -- -D warnings` | sem apontamentos |
| Shell Rust | `cargo test` | **8 aprovados**: tokens ligados ao uso, nomes de arquivo, allowlist idêntica à do motor Python, recusa de `path` vindo da interface, reescrita de token, filtro de `ws`, ids |

## O que cada suíte cobre

**Motor (`engine/tests`)**
- `test_money.py`, `test_dates.py`: conversões, recusa de ambíguos, arredondamento e ida-e-volta formatar↔ler.
- `test_reader.py`: codificações, delimitadores, cabeçalho, limites, zip bomb, link simbólico, XLSX inválido.
- `test_recon_example.py`: o exemplo obrigatório A–D.
- `test_recon_rules.py`: cada regra (taxa, datas, estornos, duplicidade, 1:N, chaves).
- `test_recon_properties.py`: invariantes com entradas aleatórias (Hypothesis).
- `test_protocol.py`: servidor real em subprocesso. Cobre allowlist, `extra="forbid"`, ids duplicados, cancelamento, guarda de ambiente e exportações sem travar.
- `test_integration_flow.py`: importar → conciliar → decidir → exportar → painel/histórico. Cobre também isolamento da demonstração, fuso da Visão geral e trilha de auditoria imutável.

**E2E (`tests/e2e`)**
- `flow.spec.ts`:
  - **Ambiente pessoal:** importação pelo seletor, assistente, conferência de A–D na tabela, decisão com justificativa obrigatória, exportação XLSX e histórico.
  - **Demonstração:** banner, carga, isolamento em relação aos dados pessoais, restauração e retorno ao pessoal.
  - Ausência de erros no console.
- `visual.spec.ts`: 8 telas × 7 resoluções × 2 temas. Verifica transbordamento horizontal e axe (WCAG 2.1 AA) e salva capturas em `qa/screenshots`. Ver [VISUAL_QA.md](VISUAL_QA.md).

O Playwright sobe um Vite próprio na porta 1421, com pasta de dados temporária e exclusiva (`FINDESK_DEV_DATA_DIR`). Nunca usa dados pessoais.

## Como rodar tudo

```powershell
npm run typecheck; npm run lint; npm test; npm run test:engine; npm run test:e2e
```

## Não coberto ainda

- App desktop: testado **manualmente** (abrir, demonstração, Visão geral, diálogos nativos de abrir/salvar, conciliação A–D, exportação XLSX validada, reinício do motor). Sem automação; arrastar-e-soltar e fechar durante conciliação ainda não testados (KNOWN_ISSUES K1).
- O E2E roda com `Object.prototype` congelado (`tests/e2e/fixtures.ts`), como o app desktop (`freezePrototype`), para pegar bibliotecas que escrevem em protótipos.
- Instalador NSIS — previsto no CI.
- Leitores de tela reais (NVDA). O axe cobre regras automáticas, não a experiência completa.
