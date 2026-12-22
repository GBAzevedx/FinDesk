# Checklist de lançamento

Nada é publicado automaticamente. Cada item precisa de evidência (saída de comando, captura ou link do CI).

## Antes de gerar a versão

- [ ] `CHANGELOG.md` atualizado; versão igual em `package.json`, `engine/pyproject.toml`, `engine/findesk/__init__.py`, `src-tauri/Cargo.toml` e `src-tauri/tauri.conf.json`
- [ ] `npm run typecheck`, `npm run lint`, `npm test` sem erros
- [ ] `npm run test:engine`, mypy e ruff sem erros
- [ ] `npm run test:e2e` aprovado, e `docs/VISUAL_QA.md` atualizado com a data e os números
- [ ] `npm audit --omit=dev` e `pip-audit -r engine/requirements.txt` sem vulnerabilidades altas
- [ ] Varredura de segredos sem ocorrências
- [ ] Exemplo obrigatório A–D conferido no app desktop real
- [ ] `docs/KNOWN_ISSUES.md` e `docs/PROJECT_STATUS.md` revisados

## Build (CI Windows)

- [ ] Job `desktop` verde: `cargo fmt`, `clippy -D warnings`, `cargo test` e `tauri build`
- [ ] Instalador testado numa máquina limpa (Windows 10 e 11): instala sem administrador, abre, importa, concilia, exporta e desinstala
- [ ] Após desinstalar, os dados do usuário permanecem e isso está documentado
- [ ] O app não abre portas (`Get-NetTCPConnection -OwningProcess <pid>` vazio)
- [ ] Nenhuma conexão de rede durante o uso (monitor de rede)

## Decisões do proprietário (bloqueiam a publicação)

- [ ] Licença escolhida
- [ ] Publicar o repositório `GBAzevedx/FinDesk`? Público ou privado?
- [ ] Assinatura de código: adquirir certificado ou documentar a ausência dele
- [ ] Canal privado de relato de vulnerabilidades
