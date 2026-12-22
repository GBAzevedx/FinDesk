# Auditoria inicial — FinDesk 1.0 (22/12/2026)

Esta é a situação **antes** do trabalho de prontidão para a versão 1.0. Ela vale para o commit `10cc236`, o primeiro versionado. Uma cópia do código ficou em `FINDESK-backups/codigo-baseline-2026-12-22.zip`, fora da pasta do projeto. Os bancos pessoais não foram tocados. Nenhum `git reset` foi feito.

A matriz detalhada por funcionalidade está em [FUNCTIONALITY_MATRIX.md](FUNCTIONALITY_MATRIX.md).

## Ambiente verificado

| Item | Especificação informada | Detectado neste PC |
|---|---|---|
| CPU | i3-10100F | Intel Core i3-10100F 3,60 GHz ✔ |
| Memória | 16 GB | 15,9 GB utilizáveis ✔ |
| GPU | GTX 1650 Ti | **GTX 1650** (não Ti), 4 GB, driver 546.17 |
| SSD | 128 GB | **238 GB NVMe** (108 GB livres em C:) |
| HD externo | 5 TB | **Não conectado** durante a auditoria |
| Sistema | Windows | Windows 11 Pro 10.0.26300 |
| Ollama | — | 0.40.25 local (127.0.0.1:11434), backend Vulkan; qwen3:4b (padrão) e qwen3:1.7b |

Consequências:
- A GPU tem a mesma VRAM (4 GB) da versão Ti, e o qwen3:4b ocupa 86% GPU e 14% CPU. Os perfis de IA consideram isso.
- Sem HD externo, os testes de backup em destino externo usam pastas temporárias. A simulação de "HD desconectado" é feita com uma pasta removida.

## O que já funcionava

Motor, interface e shell:
- **Motor Python** (JSON-lines, allowlist, cancelamento, guarda de ambiente):
  - dinheiro em centavos;
  - datas sem ambiguidade silenciosa;
  - leitura segura de CSV e XLSX;
  - conciliação com 3 estratégias, taxas, estornos, duplicidade e revisão manual;
  - decisões com trilha imutável;
  - exportação XLSX, PDF e CSV validada;
  - ambientes pessoal e demonstração isolados.
- **Interface** com 8 telas, temas claro e escuro e paleta de comandos.
- **Shell Tauri**: tokens de arquivo, diálogos nativos, arrastar-e-soltar e log com rotação.
- **Motor empacotado** (PyInstaller, 53 MB).

Testes e builds:
- 160 testes do motor e 30 de interface;
- E2E 6/6, 0 violações axe e 8 testes Rust;
- `tauri build` gera o `findesk.exe` e o instalador NSIS (não assinado).

IA local:
- assistente com Ollama: chat com streaming, planilhas, conciliações, documentos PDF e TXT, e planos de ação validados;
- teste real 5/5 com qwen3:4b e com qwen3:1.7b;
- testado no app desktop.

## Lacunas encontradas (antes da 1.0)

| Prioridade | Lacuna |
|---|---|
| **P0** | Nenhum backup do usuário: só o automático antes de migrar. Não havia como restaurar dados. |
| **P0** | Instalação pelo instalador NSIS nunca testada; o app só tinha rodado a partir de `target/release`. |
| **P1** | Planilhas: só importar e visualizar. Nenhuma ferramenta de transformação (unificar, separar, duplicados, padronizar, filtrar, agrupar, comparar, PROCV, converter). |
| **P1** | Documentos: inexistente. O assistente lê PDFs, mas não há ferramentas (unir, separar, girar, imagens para PDF, renomear, organizar). |
| **P1** | Transações, Despesas, Benefícios e Automações: inexistentes. |
| **P1** | Conciliação: sem 1:N e N:1 (repasses parciais), sem liquidação atrasada, sem nota por grupo; o relatório não mostra a soma das positivas e negativas em separado. |
| **P1** | IA: resposta de 1 a 2 min com o qwen3:4b. Sem perfis Rápido/Equilibrado/Aprofundado, e o resultado do motor só aparece junto com o texto da IA. |
| **P1** | IA: ao cancelar, a mensagem parcial podia aparecer duplicada. O indicador "modelo carregado" não distinguia carregando × respondendo × ocioso. |
| **P2** | Menu lateral sem grupos; Configurações numa página única; a Visão geral só tem períodos fixos (K8). |
| **P2** | Arrastar-e-soltar e fechar durante uma conciliação longa: não testados no desktop (K1). |
| **P2** | O PDF não mostra "Página N de M" (K4); o nome da execução fica cortado na lista (K12). |
| **P3** | Instalador sem assinatura (K2): depende de certificado do proprietário. SQLite não criptografado (K3): avaliar SQLCipher + DPAPI. |

## Plano de execução

1. **Base comum para módulos em paralelo**: cada módulo com seus próprios arquivos de protocolo, migração, allowlist e tela.
   - Tokens para vários arquivos e para pastas de saída e de leitura, no Rust e na ponte de desenvolvimento.
   - Escolha de arquivos de origem (PDF e imagens).
   - Guia: [MODULE_DEVELOPMENT.md](MODULE_DEVELOPMENT.md).
2. **Módulos desenvolvidos em paralelo por agentes, com arquivos exclusivos**:
   - Planilhas;
   - Documentos;
   - Despesas e Benefícios;
   - Transações;
   - Backup;
   - Conciliação e relatórios.
3. **Integração pelo coordenador**: migrações, rotas, menu, configurações e verificação completa.
4. **Correções da IA** (perfis, cancelamento, indicador) e a central de Automações, que depende de Planilhas e Documentos.
5. **QA visual** em 7 resoluções, claro e escuro, mais os cenários de aceitação 01–20 e a simulação profissional.
6. **Instalador** testado em instalação isolada, antes de tocar na instalação pessoal.
7. **Documentação e relatório final.**
