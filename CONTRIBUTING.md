# Como contribuir

O projeto é pessoal e ainda não está publicado. Estas regras valem para qualquer pessoa (ou agente) que altere o código.

## Antes de abrir uma mudança

1. Leia o [CLAUDE.md](CLAUDE.md). As regras invioláveis valem para todos.
2. Rode toda a verificação localmente:

```powershell
npm run typecheck; npm run lint; npm test; npm run test:engine; npm run test:e2e
```

```powershell
engine\.venv\Scripts\python -m mypy engine\findesk; engine\.venv\Scripts\python -m ruff check engine; engine\.venv\Scripts\python -m ruff format --check engine
```

3. Toda regra financeira nova precisa de um teste de exemplo em `engine/tests/test_recon_rules.py`. Se mexer nas garantias do motor, precisa também de uma propriedade em `test_recon_properties.py`.
4. Toda tela nova precisa entrar em `tests/e2e/visual.spec.ts`, nos dois temas e nas 7 resoluções.

## Estilo

- **Python:** ruff (linha de 140 caracteres) e mypy estrito; pydantic `extra="forbid"` nos parâmetros.
- **TypeScript:** estrito, ESLint e Prettier; nada de `any` sem justificativa.
- **Rust:** `cargo fmt` (`max_width = 140`) e `cargo clippy -D warnings`.
- Textos de interface em pt-BR, frases curtas, sem jargão técnico. Erros dizem o que fazer a seguir.

## Dados de teste

Use apenas dados sintéticos: IDs `DEMO-…`, nomes com "(fictício)". Nada de CPF, cartão ou conta reais. Fixtures versionadas ficam somente em `fixtures/synthetic/`.

## Commits

Mensagens no imperativo, descrevendo o porquê. Não faça commit de `.env`, bancos `.sqlite3`, logs nem capturas (`qa/`).
