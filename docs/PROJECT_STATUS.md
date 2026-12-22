# Status do projeto — 22/12/2026

Legenda: **Implementado** (código existe) · **Testado** (teste automatizado passando) · **Validado visualmente** (capturas revisadas) · **Parcial** · **Bloqueado** · **Planejado**.

## Por componente

| Componente | Status | Evidência |
|---|---|---|
| Motor: dinheiro, datas, leitura segura de CSV/XLSX | Implementado · Testado | pytest (`test_money`, `test_dates`, `test_reader`) |
| Motor: conciliação (3 estratégias, taxas, estornos, duplicidade, revisão) | Implementado · Testado | `test_recon_example`, `test_recon_rules`, propriedades (Hypothesis) |
| Exemplo obrigatório A–D | Testado em 4 níveis | motor, protocolo, executável empacotado e E2E na interface |
| Decisões com justificativa e trilha imutável (UPDATE/DELETE bloqueados) | Implementado · Testado | `test_audit_trail_cannot_be_updated_or_deleted` + E2E |
| Exportação XLSX/PDF/CSV validada | Implementado · Testado | protocolo + E2E (XLSX) + executável empacotado (3 formatos) |
| Protocolo JSON-lines (allowlist, cancelamento, guarda de ambiente) | Implementado · Testado | `test_protocol.py` |
| Ambientes pessoal/demonstração isolados | Implementado · Testado | integração + E2E |
| Interface (8 telas, temas, paleta de comandos) | Implementado · Testado · Validado visualmente | E2E 6/6; 112 capturas; axe 0 violações |
| Motor empacotado (PyInstaller) | Implementado · Testado | `findesk-engine.exe` (53 MB) pronto em 0,62 s; teste de fumaça A–D + exportações |
| Shell Tauri/Rust | Implementado · Testado | `cargo check`/`clippy -D warnings` limpos; `cargo test` 8/8 (allowlist idêntica à do motor, recusa de caminhos, tokens por tipo de uso) |
| App desktop (WebView2) | Testado manualmente no app desktop (21/12/2026) | abrir, motor pronto, demonstração, Visão geral com gráfico, diálogo nativo de abrir (2 arquivos), conciliação A–D, diálogo nativo de salvar + XLSX validado, reinício do motor, dados preservados ao reabrir. **Não testado:** arrastar-e-soltar, fechar durante conciliação |
| Instalador NSIS | Gerado · instalação não testada | `FinDesk_0.1.0_x64-setup.exe` (22,6 MB, currentUser, não assinado) |
| CI Windows | Implementado · **não executado** | `.github/workflows/ci.yml` (repositório não publicado) |
| **FinDesk AI (fase 9)**: Ollama local, chat com streaming, planilhas, conciliações, documentos, planos de ação validados | Implementado · Testado · Validado visualmente | `test_ai.py` 37 (Ollama falso), `test_ai_real.py` 5/5 com o qwen3:4b real, motor empacotado + Ollama real, capturas claro/escuro. Ver [AI_TEST_RESULTS.md](AI_TEST_RESULTS.md) |
| FinDesk AI: desempenho | Parcial | 1–2 min por resposta com o qwen3:4b (padrão). O qwen3:1.7b, instalado, leva de 5 a 26 s, mas analisa divergências pior ([AI_BENCHMARKS.md](AI_BENCHMARKS.md)) |
| FinDesk AI: OCR de PDF escaneado | Planejado | PDF sem texto gera aviso |
| FinDesk AI no app desktop (WebView2) | Testado · Validado visualmente | pergunta e resposta reais no `findesk.exe` de release (1 min 02 s, GPU). Anexo pelo diálogo nativo ainda não testado |
| Documentação | Implementado | raiz + 27 documentos em `docs/` |
| Fases 3, 6–8 | Planejado | [ROADMAP.md](ROADMAP.md) |
| Fases 4, 5, 10, 11 | Parcial | [ROADMAP.md](ROADMAP.md) |

## Última verificação completa

| Verificação | Resultado |
|---|---|
| `npm run test:engine` | 160 aprovados, 5 pulados (testes com o Ollama real; executados à parte: 5/5) |
| mypy (estrito) / ruff check | sem apontamentos |
| `npm test` (Vitest) | 30 aprovados |
| `npm run typecheck` / `npm run lint` / `npm run build` | sem erros |
| `npm run test:e2e` | 6 aprovados, agora com `Object.prototype` congelado como no app desktop; 0 transbordamentos; 0 violações axe; 0 erros de console |
| `cargo clippy -D warnings` / `cargo test` | limpo / 8 aprovados |
| `npx tauri build` | `findesk.exe` + instalador NSIS gerados |
| `npm audit` / `pip-audit` / varredura de segredos | 0 / 0 / 0 |
| Benchmark de 100 mil pagamentos | 9,10 s, pico de 368 MB |

## Bugs encontrados e corrigidos nesta etapa

1. **Visão geral usava dias UTC.** Uma conciliação feita à noite no Brasil não aparecia no período. Agora usa dias locais, com teste de regressão no motor e asserção no E2E.
2. **Datas americanas eram lidas trocadas em silêncio** (`03/04/2025` numa coluna com `12/25/2025`). Agora a conciliação é recusada com a coluna e um exemplo. Testes adicionados.
3. **A trilha de auditoria aceitava `DELETE`.** A migração 2 adicionou um gatilho, com teste.
4. **`parseCentsInput` perdia precisão acima de 2⁵³.** Agora recusa. Achado pelo novo teste unitário.
5. **`npm run test:engine` não funcionava no Windows.** O cmd.exe não interpreta o caminho com `/`. Trocado por um script Node multiplataforma.
6. **Interface:**
   - colunas de planilha cortadas;
   - painel do registro espremendo a tabela abaixo de 1280 px (agora é uma gaveta);
   - avisos cobrindo as ações do painel;
   - aviso falso "Ambiente ressincronizado" ao recarregar.

7. **App desktop: Visão geral ficava em branco com dados.** O recharts depende do `decimal.js-light`, que atribui `valueOf` no próprio protótipo; com `freezePrototype` do Tauri isso lança erro, e a tela inteira sumia. O gráfico virou um SVG próprio (sem dependência, ~418 kB a menos), as telas ganharam um limite de erro, e o E2E passou a rodar com `Object.prototype` congelado.
8. **App desktop: corrida na inicialização.** A interface pedia `engine.info` antes de o motor ficar pronto (erro no log a cada abertura). A versão agora é pedida só após o status "ready".

9. **Fase 9: "Restaurar demonstração" falhava com RuntimeError** no app iniciado de dentro de um pacote MSIX (virtualização de arquivos fazia `resolve()` divergir). Corrigido.
10. **Fase 9: o qwen3:4b não respondia**: gastava todo o limite raciocinando (3 min 46 s, sem resposta). Corrigido com o orçamento de raciocínio: 1–2 min com resposta completa.
11. **Fase 9: textos das respostas.** Nomes internos do prompt apareciam nas respostas, e "dados não confiáveis" era lido como dados ruins. Listas numeradas reiniciavam em 1 e o seletor de vínculo fechava sozinho. Corrigidos, com testes.
12. **Fase 9: GPU NVIDIA não usada.** O CUDA falhava com o driver 546.17. Resolvido sem tocar no driver, com o backend Vulkan (variável só do usuário).

## Bloqueios

Nenhum no momento. O Build Tools (MSVC 14.44, Windows SDK 10.0.26100) e o WebView2 159 foram instalados com autorização do dono do PC (o diagnóstico fica só na cópia local, fora do repositório).

## Decisões pendentes do proprietário

Licença · publicação do repositório `GBAzevedx/FinDesk` · certificado de assinatura. (Compilação do shell: resolvida.) **Fase 9** (modelo padrão: qwen3:4b, decidido em 22/12/2026): manter ou desligar a inicialização automática do Ollama com o Windows. Ver [TASKS.md](TASKS.md).
