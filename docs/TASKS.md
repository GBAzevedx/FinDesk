# Tarefas

## Bloqueadas (decisão ou ação do proprietário)

- [x] **Compilar o shell Tauri.** Feito em 21/12/2026, com autorização do dono do PC (Build Tools + WebView2).
- [ ] **Decidir sobre o repositório `GBAzevedx/FinDesk`.** Publicar? Público ou privado?
- [ ] **Escolher a licença.**
- [ ] **Certificado de assinatura de código.** Adquirir ou documentar a ausência.
- [x] **IA: modelo padrão.** O proprietário decidiu manter o qwen3:4b em 22/12/2026, por analisar melhor. O qwen3:1.7b fica instalado como opção mais rápida em Configurações.
- [ ] **IA: inicialização automática do Ollama.** O instalador oficial registra o Ollama para abrir com o Windows. Manter ou desligar?

## Próximas (independentes do bloqueio)

- [ ] PDF: "Página N de M" (K4)
- [ ] Período personalizado na Visão geral, já suportado pelo motor (K8)
- [ ] Salvar e reutilizar mapeamentos de colunas por origem (fase 3)
- [ ] Backup/restauração do banco pela interface (fase 11)
- [ ] Teste com leitor de tela NVDA (fase 10)
- [ ] Benchmark com 1 milhão de linhas (K9)

## FinDesk AI (fase 9)

- [x] Ollama oficial + qwen3:4b, backend Vulkan, nuvem desativada
- [x] Camada de IA no motor, protocolo, Rust, banco (migração 3)
- [x] Tela do assistente, Configurações → IA, botões contextuais
- [x] Testes com Ollama falso (37) e reais (5/5); motor empacotado + Ollama real
- [x] Documentação AI_*
- [x] Testar o assistente dentro do app desktop (WebView2): pergunta e resposta reais, 1 min 02 s (22/12/2026)
- [ ] Anexar documento pelo diálogo nativo no app desktop
- [ ] OCR de PDF escaneado (exige motor de OCR local; avaliar)
- [ ] E2E do assistente (Playwright) com Ollama falso
- [x] Baixar e medir o qwen3:1.7b (autorizado; 5/5 testes reais, 70 s)
- [ ] Testar o qwen3:1.7b dentro da interface

## App desktop

- [x] `cargo clippy -D warnings` e `cargo test` (8/8)
- [x] Diálogos nativos de abrir e salvar, reiniciar o motor, conciliação A–D e exportação no app desktop
- [ ] Arrastar-e-soltar arquivos na janela
- [x] Fechar a janela encerra o app e o motor (0,3 s, sem órfão — 22/12/2026)
- [ ] Fechar o app **durante** uma conciliação longa (motor deve encerrar, sem órfão)
- [ ] Instalar pelo `FinDesk_0.1.0_x64-setup.exe` e abrir a versão instalada
- [ ] Auditoria visual completa dentro do WebView2 (hoje: amostra manual)
- [ ] Nome cortado na lista de execuções (K12)
- [ ] Checklist completo de [RELEASE_CHECKLIST.md](RELEASE_CHECKLIST.md)
