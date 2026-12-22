# Checklist de lançamento

Nada é publicado automaticamente. Cada item precisa de evidência (saída de comando, captura ou link do CI).

## Antes de gerar a versão

- [ ] `CHANGELOG.md` atualizado; versão igual em `package.json`, `engine/pyproject.toml`, `engine/findesk/__init__.py`, `src-tauri/Cargo.toml` e `src-tauri/tauri.conf.json`
- [x] `npm run typecheck`, `npm run lint`, `npm test` sem erros (22/12/2026: Vitest 100)
- [x] `npm run test:engine`, mypy e ruff sem erros (22/12/2026: 400 aprovados, 19 pulados)
- [ ] `npm run test:e2e` aprovado, e `docs/VISUAL_QA.md` atualizado com a data e os números
- [x] `npm audit --omit=dev` (0) e `pip-audit -r engine/requirements.txt` (1: Pillow, inalcançável pelo app, K19)
- [x] Varredura de segredos sem ocorrências; nenhum banco, log, modelo ou `.env` versionado
- [ ] Exemplo obrigatório A–D conferido no app desktop real
- [x] `docs/KNOWN_ISSUES.md` e `docs/PROJECT_STATUS.md` revisados (22/12/2026)

## Build (CI Windows)

- [ ] Job `desktop` verde: `cargo fmt`, `clippy -D warnings`, `cargo test` e `tauri build`
- [ ] Instalador testado numa máquina limpa (Windows 10 e 11): instala sem administrador, abre, importa, concilia, exporta e desinstala. **Parcial**: nesta máquina (Windows 11), instalar e desinstalar testados de forma isolada, e a versão instalada aberta sobre os dados pessoais (importar, conciliar e exportar conferidos). Máquina limpa e Windows 10 não testados ([INSTALLATION.md](INSTALLATION.md))
- [x] Após desinstalar, os dados do usuário permanecem (manifesto SHA-256 idêntico) e isso está documentado
- [ ] O app não abre portas (`Get-NetTCPConnection -OwningProcess <pid>` vazio)
- [ ] Nenhuma conexão de rede durante o uso (monitor de rede)

## Decisões do proprietário (bloqueiam a publicação)

- [ ] Licença escolhida
- [ ] Publicar o repositório `GBAzevedx/FinDesk`? Público ou privado?
- [ ] Assinatura de código: adquirir certificado ou documentar a ausência dele
- [ ] Canal privado de relato de vulnerabilidades
