# Prontidão para a 1.0 — parecer de 22/12/2026

## Parecer

**Classificação: Release Candidate (uso pessoal).** Em 22/12/2026, com autorização e depois de um backup, a versão instalada foi aberta sobre os dados pessoais. O banco migrou da versão 3 para a 10 com a integridade ok e sem perder dados. No app instalado foram conferidos o exemplo A–D, a demonstração de 1.000 pagamentos, as exportações XLSX e PDF e o assistente local. Não há pendência técnica aberta; as três que faltam são decisões do proprietário. Não é "Estável para uso pessoal" porque ainda não houve um período de uso real. **Ainda não é uma versão para distribuir a terceiros** (sem licença e sem assinatura).

| Pendência | Por que bloqueia | Quem resolve |
|---|---|---|
| Sem assinatura de código | O SmartScreen avisa "Editor desconhecido". O FinDesk não finge assinatura | Proprietário: certificado |
| Sem licença | Não pode ser distribuído | Proprietário |
| Versão ainda 0.1.0 nos arquivos | O instalador sai como `FinDesk_0.1.0_x64-setup.exe` | Depois das decisões acima |

### Abertura da versão instalada (22/12/2026)

| Verificação | Resultado |
|---|---|
| Backup antes de instalar | `Documents\Labtatil\FINDESK-backups\antes-da-1.0-20261222-201417` (pasta real com 292 arquivos e cópia virtualizada com 336; 0 diferenças de SHA-256) |
| Instalação (NSIS, usuário atual) | 3,1 s, código 0, em `%LOCALAPPDATA%\FinDesk` |
| Migração do `personal.sqlite3` | versão 3 → 10; `integrity_check` ok; 37 tabelas; a conversa e as 2 mensagens do assistente preservadas |
| Ambiente pessoal | o app abre nele por padrão; sem dados de demonstração misturados |
| Demonstração de 1.000 pagamentos | 1.010 grupos; R$ 102.042,57 conciliados; +R$ 2.842,79 / −R$ 5.570,16, iguais ao E2E |
| Exemplo A–D importado pelo diálogo nativo | A Conciliado (R$ 98,00), B Divergência de valor, C Pendente, D Registro duplicado; os arquivos originais não mudaram |
| Exportações | XLSX (214,7 KB, 10 abas, sem fórmulas) e PDF (3 páginas, "Página N de M") reabertos e conferidos fora do app |
| Assistente (Equilibrado, qwen3:4b) | respondeu em português; primeira palavra em 25,3 s, total 31,1 s, 21,8 tokens/s, 89% GPU |
| Fechar e reabrir | a execução da demonstração continua lá; nenhum processo órfão |
| Atualizar por cima (mesma versão, build com a correção abaixo) | 3,1 s, código 0; banco intacto (v10, integridade ok) |

Achado e corrigido nesta abertura: "Ir para a demonstração" (Visão geral, demonstração vazia) abria Configurações na seção errada.

Incidente: ao trazer a janela para a frente, uma ferramenta de automação abriu por engano o executável antigo da 0.1 (`src-tauri\target\release`) ao lado da 1.0, durante cerca de um minuto. Ele foi fechado pelo número do processo, sem deixar motor órfão; o banco continuou na versão 10, com integridade ok. Registro em `qa/open-test-log.txt`.

## O que foi verificado

| Área | Situação | Onde |
|---|---|---|
| Testes automatizados | pytest 400/19 pulados, Vitest 100, cargo 10, mypy e ruff limpos, typecheck e lint limpos | [TEST_RESULTS.md](TEST_RESULTS.md) |
| Interface | 17 telas × 7 resoluções × 2 temas, 0 achados, axe 0 | [VISUAL_QA.md](VISUAL_QA.md) |
| Simulação empresarial | números da tela iguais ao cálculo independente, em centavos | [SIMULATION.md](SIMULATION.md) |
| Desempenho | 500 mil pagamentos: conciliar em 38,8 s (pico de 1,7 GB); sincronizar Transações em 94 s (ponto fraco, K18) | [PERFORMANCE.md](PERFORMANCE.md) |
| Instalador | instalação e desinstalação isoladas; nada sobra; dados intactos (SHA-256) | [INSTALLATION.md](INSTALLATION.md) |
| IA local | perfis, cancelamento e indicador conferidos na tela; vazamento de raciocínio corrigido e medido | [AI_BENCHMARKS.md](AI_BENCHMARKS.md) |
| Segurança | allowlist de 144 métodos espelhada no Rust; sem rede (só Ollama em 127.0.0.1); tokens no lugar de caminhos; sem `eval`/`shell=True` | [SECURITY.md](SECURITY.md), [THREAT_MODEL.md](THREAT_MODEL.md) |
| Dependências | `npm audit` 0; `pip-audit` 1 inalcançável (Pillow `ImageMath`, K19) | [KNOWN_ISSUES.md](KNOWN_ISSUES.md) |

## O que não está pronto e não é declarado como pronto

- **OCR**: Bloqueado (Tesseract não instalado).
- **Criptografia do banco**: ausente. O SQLite **não** é criptografado; o FinDesk não diz que é.
- **Validação visual dedicada** de 19 das 20 ferramentas de Planilhas, da tela de Documentos com arquivos e do restaurar backup: só testes automatizados.
- **Arrastar-e-soltar no app desktop** e **atualizar sobre uma versão anterior** (só foi testada a reinstalação da mesma versão): não testados.
- **CI no GitHub**: o workflow existe, mas não foi executado.

## Onde estão os arquivos

- Instalador testado: `release\FinDesk_0.1.0_x64-setup.exe` (23,4 MB, SHA-256 `156C7510…74CCDFD`), fora do Git.
- Executável do mesmo build: gerado numa pasta de build temporária, fora do repositório. Um `npx tauri build` recria tudo em `src-tauri\target\release\`.

## Para gerar a versão final

1. Decisões do proprietário (tabela acima).
2. Trocar a versão para 1.0.0 nos cinco arquivos listados em [RELEASE_CHECKLIST.md](RELEASE_CHECKLIST.md).
3. Repetir a verificação completa e o teste de instalação.
