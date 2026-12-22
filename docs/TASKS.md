# Tarefas — 22/12/2026

## Decisões do proprietário (bloqueiam a 1.0 final)

- [x] **Compilar o shell Tauri.** Feito em 21/12/2026, com autorização (Build Tools + WebView2).
- [x] **Repositório `GBAzevedx/FinDesk`.** Criado privado e enviado com autorização (commit `10cc236`). Novos envios só quando pedido.
- [x] **IA: modelo padrão.** qwen3:4b (22/12/2026); qwen3:1.7b como opção rápida.
- [ ] **Escolher a licença.**
- [ ] **Certificado de assinatura de código.** Adquirir ou manter a ausência documentada.
- [ ] **IA: inicialização automática do Ollama com o Windows.** Manter ou desligar?
- [x] **Abrir a versão instalada sobre os dados pessoais.** Feito em 22/12/2026, com autorização e backup; banco migrado da versão 3 para a 10, integridade ok.
- [ ] **Trocar a versão para 1.0.0** e gerar a versão final.

## Feito na preparação da 1.0

- [x] Instalar e desinstalar pelo instalador NSIS, de forma isolada, com os dados intactos
- [x] 8º modelo de automação, "Conciliar depois de importar" (`recon.rerun`)
- [x] Simulação empresarial (500 funcionários, 10 mil transações, 300 despesas, 50 PDFs)
- [x] Benchmark de 250 mil e 500 mil pagamentos
- [x] Auditoria visual: 17 telas × 7 resoluções × 2 temas, 0 achados
- [x] IA: perfis, cancelamento sem duplicar e indicador de estado validados na tela
- [x] IA: raciocínio vazando no Equilibrado, corrigido e medido
- [x] Planilhas: "Agrupar e totalizar" validado na tela com dados conferidos
- [x] PDF: "Página N de M" (K4)
- [x] App instalado: exemplo A–D, demonstração, XLSX/PDF e assistente conferidos; "Ir para a demonstração" corrigido

## Próximas (não bloqueiam)

- [ ] Atualizar sobre uma versão anterior pelo instalador
- [ ] Instalar numa máquina limpa com Windows 10
- [ ] Validação visual das outras 19 ferramentas de Planilhas
- [ ] Tela de Documentos com arquivos reais (no app desktop; no navegador não há diálogo de arquivos)
- [ ] Restaurar um backup pela tela
- [ ] Arrastar-e-soltar no app desktop
- [ ] Fechar o app durante uma conciliação longa (o motor deve encerrar, sem órfão)
- [ ] Sincronização de Transações em lotes menores (K18)
- [ ] Atualizar o Pillow quando sair a correção do CVE-2026-137940 (K19)
- [ ] OCR local (exige o Tesseract; avaliar)
- [ ] Teste com o leitor de tela NVDA
- [ ] Executar o CI do GitHub
- [ ] Demonstração com dados dos módulos novos (hoje só pagamentos e repasses)
