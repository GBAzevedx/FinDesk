# Status do projeto — 22/12/2026 (1.0 em preparação)

Legenda: **Implementado** (o código existe) · **Testado** (teste automatizado passando) · **Validado visualmente** (conferido na tela) · **Parcial** · **Bloqueado** · **Planejado**.

O detalhe por funcionalidade está em [FUNCTIONALITY_MATRIX.md](FUNCTIONALITY_MATRIX.md). A saída dos testes está em [TEST_RESULTS.md](TEST_RESULTS.md). O parecer de lançamento está em [RELEASE_READINESS.md](RELEASE_READINESS.md).

## Por módulo

| Módulo | Status | Evidência |
|---|---|---|
| Conciliação (4 estratégias, taxas, estornos, 1:N/N:1, duplicidade, revisão, trilha imutável) | Implementado · Testado · Validado visualmente | pytest + propriedades (Hypothesis); exemplo A–D; simulação com 10 mil pagamentos conferida na tela |
| Planilhas (importação e 20 ferramentas) | Implementado · Testado; **Agrupar e totalizar validado na tela** | 41 testes de Planilhas; as outras 19 ferramentas não tiveram validação visual dedicada |
| Transações | Implementado · Testado · Validado visualmente | 19.792 linhas conferidas na tela; 500 mil medidos (sincronização lenta, K18) |
| Despesas | Implementado · Testado · Validado nos lançamentos e indicadores | 300 despesas, R$ 64.587,65 conferidos |
| Benefícios | Implementado · Testado · Validado visualmente | 500 beneficiários; conferência na tela igual ao cálculo independente |
| Documentos (PDF, imagens, arquivos) | Implementado · Testado | 50 testes; originais com SHA-256 inalterado. Tela vista só sem arquivos. **OCR: Bloqueado** (Tesseract não instalado) |
| Automações (4 gatilhos, 8 modelos) | Implementado · Testado · Validado visualmente | fluxo "Backup diário" executado na tela; editor do 8º modelo conferido |
| Relatórios (XLSX/PDF/CSV) | Implementado · Testado · Validado | arquivos reabertos e conferidos |
| Backup e restauração | Implementado · Testado | criar e verificar validados; restaurar só nos testes |
| FinDesk AI (Ollama local) | Implementado · Testado · Validado visualmente | perfis, cancelamento sem duplicar e indicador de estado conferidos na tela; Equilibrado corrigido (raciocínio vazava) |
| Interface (17 telas, claro/escuro, 1024×768 a 2560×1440) | Validado visualmente | 238 capturas, 0 achados, axe 0 ([VISUAL_QA.md](VISUAL_QA.md)) |
| Shell Tauri/Rust | Implementado · Testado | `cargo test` 10/10; a allowlist espelha os 144 métodos do motor |
| Instalador NSIS | **Testado (isolado)** | instalar e desinstalar sem administrador, dados intactos ([INSTALLATION.md](INSTALLATION.md)) |
| App instalado aberto | **Validado** | aberto sobre os dados pessoais em 22/12/2026, com backup; banco migrado da versão 3 para a 10 |
| Criptografia do banco | Ausente (não declarada) | avaliação em [BACKUP_RECOVERY.md](BACKUP_RECOVERY.md) |
| Assinatura de código | **Bloqueado** | sem certificado |

## Última verificação completa (22/12/2026)

| Verificação | Resultado |
|---|---|
| `npm run test:engine` (pytest) | 400 aprovados, 19 pulados (Ollama real, desempenho opcional, link simbólico) |
| mypy (estrito) / ruff check | sem apontamentos (98 arquivos) |
| `npm test` (Vitest) | 100 aprovados em 12 arquivos |
| `npm run typecheck` / `npm run lint` | sem erros |
| `npm run test:e2e` | ver [TEST_RESULTS.md](TEST_RESULTS.md) |
| `cargo test` | 10 aprovados |
| `npx tauri build` (pasta isolada) | instalador de 23,4 MB gerado |
| `npm audit --omit=dev` | 0 vulnerabilidades |
| `pip-audit` | 1: Pillow, CVE-2026-137940, inalcançável pelo app (K19) |
| Arquivos versionados proibidos e segredos | nenhum |

## Corrigido nesta rodada (1.0)

1. **IA: o Equilibrado mostrava o raciocínio do modelo, em inglês, como resposta** em perguntas longas. O pré-preenchimento foi trocado por raciocínio oculto com limite de 250 tokens (medido: 3 de 3 limpas).
2. **Uma página desconhecida deixava o app em branco.** Agora abre a Visão geral, com teste.
3. **Configurações › IA e › Backup deslocavam o app inteiro para cima** (`scrollIntoView`).
4. **Valores em R$ cortados** em indicadores de 1024 a 1536 px.
5. **Seletor de mês em inglês** (o controle nativo foi trocado pelo `MonthInput`).
6. **Resposta parcial duplicada ao cancelar a IA** (efeito colateral no StrictMode).
7. Acessibilidade: `dl` inválido, estado vazio fora de `row` e contraste de opções desativadas.

## Decisões pendentes do proprietário

- Licença.
- Certificado de assinatura de código.
- Inicialização automática do Ollama com o Windows (o instalador oficial do Ollama a registra; o FinDesk não).
- Trocar o número de versão para 1.0.0 e gerar a versão final.
