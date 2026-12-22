# CLAUDE.md — instruções para agentes neste repositório

FinDesk: app desktop Windows local-first (Tauri 2 + Rust, React 19/TypeScript estrito/Vite/Tailwind 4, motor Python via stdin/stdout JSON-lines, SQLite). Interface em pt-BR, moeda BRL.

## Regras invioláveis

- **Dinheiro nunca em float binário.** Motor: centavos `int` + `Decimal` só na conversão (`engine/findesk/core/money.py`). Frontend: centavos `number` inteiros; `formatCents`/`parseCentsInput` em `src/utils/format.ts`.
- **Sem tolerância monetária implícita.** Padrão é zero; qualquer tolerância é configurada e aparece no resumo.
- **Nada ambíguo é convertido automaticamente** (datas com ano de 2 dígitos, `mm/dd`, valores `1.234` sem estilo definido).
- **Nunca alterar arquivos originais.** Exportações são arquivos novos, gravados de forma atômica e validados.
- **Sem execução arbitrária:** sem `shell=True`, `eval`, `exec`, `new Function`; o frontend nunca escolhe executáveis nem envia caminhos (usa tokens).
- **Sem rede:** nenhuma telemetria, nenhuma API externa, nenhuma porta aberta pelo app desktop.
- **Demonstração isolada:** `demo.sqlite3` separado de `personal.sqlite3`; "Restaurar demonstração" nunca toca dados pessoais. Banner permanente "Ambiente de demonstração — dados fictícios".
- **Logs sem dados sensíveis** (sem valores, CPF/CNPJ completos, caminhos pessoais, conteúdo de documentos).
- Sem `alert/confirm/prompt` nativos (ESLint bloqueia). Sem stack trace na UI.
- Não publicar no GitHub, não criar licença, não registrar tarefas agendadas, não iniciar com o Windows sem autorização do proprietário.
- **IA (fase 9):** somente o Ollama local em `127.0.0.1` (`validate_endpoint`); sem APIs externas, sem nuvem do Ollama, sem download automático de modelos. Os números vêm do motor (`ai/context.py`), nunca do modelo. O modelo não executa nada: planos passam por `validate_plan` (`ALLOWED_OPS`), e o que grava exige confirmação e usa as telas existentes. Conteúdo de arquivos entra em `prompts.untrusted()`. Não baixar outro modelo sem autorização. Não versionar modelos, `ai_settings.json` nem conversas.

## Comandos

```powershell
npm run dev
```

```powershell
npm run test:engine
```

```powershell
npm test
```

```powershell
npm run test:e2e
```

```powershell
npm run typecheck; npm run lint
```

Testes com o Ollama real (lentos, opcionais):

```powershell
$env:FINDESK_REAL_AI='1'; engine\.venv\Scripts\python -m pytest engine\tests\test_ai_real.py -v
```

```powershell
engine\.venv\Scripts\python -m mypy --config-file engine\pyproject.toml engine\findesk; engine\.venv\Scripts\python -m ruff check engine
```

## Mapa

- `engine/findesk/` — `ai` (assistente local: cliente Ollama, contexto, documentos, conversas, prompts) · `core` (dinheiro, datas, cancelamento, erros) · `ingestion` (leitura segura) · `reconciliation` (motor puro) · `services` (casos de uso + SQLite) · `reporting` (XLSX/PDF/CSV) · `protocol` (servidor JSON-lines e allowlist) · `security` (caminhos, sanitização) · `demo`.
- `src/` — `features/*` por tela, `components/ui` (design system), `services/engine` (transporte dev-bridge/Tauri), `stores` (zustand).
- `src-tauri/` — shell Rust: ciclo de vida do motor, allowlist, tokens de arquivo, diálogos, arrastar-e-soltar, log com rotação.
- `scripts/vite-engine-bridge.ts` — ponte de desenvolvimento (somente `127.0.0.1`, via HMR do Vite).

## Ao mudar algo

- Novo método do motor: adicionar em `engine/findesk/protocol/methods.py` **e** em `ALLOWED_METHODS` de `src-tauri/src/lib.rs`, com teste de protocolo.
- Mudança de esquema: nova migração em `engine/findesk/storage/db.py` (nunca editar uma existente) e atualizar `docs/DATABASE.md`.
- Relate resultados como Implementado / Testado / Validado visualmente / Parcial / Bloqueado / Planejado — nunca invente resultados.
