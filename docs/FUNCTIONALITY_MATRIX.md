# Matriz de funcionalidades

Classificações:
- **Validado**: implementado e validado, com teste automatizado e uso real ou visual.
- **Sem validação**: implementado, sem validação.
- **Parcial**.
- **Só backend**: existe no motor, sem tela.
- **Ausente**.
- **Bloqueado**.

A coluna **Base** traz a situação em 22/12/2026, no commit `10cc236`; a coluna **1.0** é atualizada ao final da fase de prontidão. Evidências em [BASELINE_AUDIT.md](BASELINE_AUDIT.md), [TEST_RESULTS.md](TEST_RESULTS.md) e [VISUAL_QA.md](VISUAL_QA.md).

| Área | Funcionalidade | Base | 1.0 |
|---|---|---|---|
| Operação | Abrir como app Windows, sem servidor de desenvolvimento | Validado (`target/release`) | **Validado**: o `FinDesk.exe` 1.0 instalado abriu sobre os dados pessoais (banco migrado da versão 3 para a 10, integridade ok); exemplo A–D, demonstração e exportações conferidos ([RELEASE_READINESS.md](RELEASE_READINESS.md)) |
| Operação | Motor empacotado, iniciado e encerrado pelo app | Validado | **Validado**: iniciado pelo app instalado e encerrado ao fechar a janela, sem processo órfão |
| Operação | Instalar, atualizar e desinstalar pelo instalador NSIS | Sem validação (gerado, nunca instalado) | **Testado (isolado)**: instalação silenciosa sem administrador (3,1 s) e desinstalação (4,1 s). Nada sobrou, e os dados ficaram intactos (manifesto SHA-256 idêntico). Atualização sobre uma versão anterior: não testada |
| Operação | App funciona sem o Ollama | Validado | Validado |
| Planilhas | Importar CSV/TSV/XLSX com prévia, codificação, delimitador e cabeçalho | Validado | Validado (20 arquivos sintéticos de aceitação + e2e) |
| Planilhas | Vários arquivos e abas de uma vez | Parcial (vários arquivos; uma aba por vez) | Testado (várias abas e "Importar todos"); sem validação visual dedicada |
| Planilhas | Arrastar-e-soltar | Parcial (navegador validado; desktop não testado) | Parcial (navegador validado; desktop não testado) |
| Planilhas | Unificar, separar, duplicados, campos vazios | Ausente | Testado (motor, 41 testes de Planilhas); tela sem validação visual dedicada |
| Planilhas | Padronizar datas, dinheiro e texto; limpar espaços | Ausente | Testado (motor); tela sem validação visual dedicada |
| Planilhas | Renomear, excluir e reordenar colunas; filtrar; ordenar | Ausente | Testado (motor); tela sem validação visual dedicada |
| Planilhas | Agrupar, subtotais, médias e percentuais | Ausente | Validado (tela: 987 créditos agrupados por categoria, com total geral de R$ 519.837,50, igual ao cálculo independente; XLSX gerado, reaberto, sem fórmulas) |
| Planilhas | Comparar planilhas; PROCV/PROCX; SOMASE(S)/CONT.SE(S) | Ausente | Testado (motor; 100 mil × 50 mil medido); tela sem validação visual dedicada |
| Planilhas | CSV↔Excel; tabela para PDF | Ausente | Testado (motor) + automação "Converter CSV em Excel" testada de ponta a ponta |
| Planilhas | Modelos reutilizáveis | Ausente | Testado (motor); tela sem validação visual dedicada |
| Conciliação | Por id, id+valor, id+valor+data e data+valor | Validado | Validado |
| Conciliação | Tolerância de data e de valor (padrão zero, explícita) | Validado | Validado |
| Conciliação | Taxas percentuais e fixas | Validado | Validado |
| Conciliação | Taxa por registro (coluna) | Ausente | Validado (simulação 10 mil e tela de resultado) |
| Conciliação | Repasses parciais 1:N e N:1 | Ausente | Testado (motor; só com combinação única); sem validação visual dedicada |
| Conciliação | Estornos totais e parciais | Parcial | Testado (motor) |
| Conciliação | Liquidação atrasada | Ausente | Testado (motor); selo "Liquidação atrasada" na tela |
| Conciliação | Duplicados, ausentes, inesperados e revisão manual | Validado | Validado |
| Conciliação | Reprocessamento seguro (fingerprint) | Validado | Validado (fingerprint inclui `ENGINE_REVISION=2`) |
| Conciliação | Justificativas com trilha imutável | Validado | Validado |
| Conciliação | Painel lateral com motivo da classificação | Parcial | Validado (capturas com painel aberto, 7 resoluções × 2 temas) |
| Conciliação | Nota manual por grupo | Ausente | Testado (motor; gatilhos append-only); sem validação visual dedicada |
| Transações | Consulta central, filtros, indicadores, comparação de períodos | Ausente | Validado (23 testes + 100 mil medidos; tela com 19.792 linhas conferidas) |
| Despesas | Cadastro, importação, orçamento, comprovantes, relatórios | Ausente | Validado nos lançamentos e indicadores (300 despesas conferidas na tela); comprovantes, orçamentos e relatórios só nos testes |
| Benefícios | Previsto × realizado, duplicados, ausentes, divergentes, lotes | Ausente | Validado (500 beneficiários; conferência na tela igual ao cálculo independente) |
| Documentos | Unir, separar, extrair, reordenar e girar PDFs | Ausente | Testado (motor, 50 testes de Documentos; originais com SHA-256 inalterado); tela vista só sem arquivos |
| Documentos | Comprimir PDF; imagens para PDF | Ausente | Testado (motor) + automação "Transformar fotos em PDF" de ponta a ponta |
| Documentos | Extrair texto e tabelas | Parcial (texto só para a IA) | Testado (motor) |
| Documentos | OCR local | Ausente (Tesseract não instalado) | Bloqueado (Tesseract não instalado; código só usa caminhos fixos) |
| Documentos | Renomear em massa, organizar, duplicados por hash | Ausente | Testado (motor) + automações "Organizar por mês" e "Duplicados semanais" |
| Automações | Gatilhos, modelos, proteções | Ausente | Validado (20 testes; fluxo criado e executado na tela). 8 de 8 modelos; "Conciliar depois de importar" testado e com o editor validado na tela |
| IA | Chat local com streaming, contexto do motor | Validado | Validado |
| IA | Planos de ação validados com confirmação | Validado | Validado |
| IA | Perfis Rápido, Equilibrado e Aprofundado | Ausente (só escolha de modelo) | Testado + medido com o Ollama real; cartões validados na tela. Equilibrado corrigido: o raciocínio vazava em inglês em perguntas longas; agora usa raciocínio oculto limitado ([AI_BENCHMARKS.md](AI_BENCHMARKS.md)) |
| IA | Resultado do motor antes do texto da IA | Ausente | Testado; sem validação visual |
| IA | Cancelar sem duplicar a mensagem parcial | Parcial (bug relatado) | Validado (tela: "Parar resposta" durante a geração; depois de recarregar, a conversa tem uma única resposta parcial marcada "Resposta interrompida") |
| IA | Indicador de estado do modelo (carregando, respondendo, ocioso) | Parcial | Validado (tela: "Modelo não carregado", "Carregando o modelo", "Respondendo · 89% GPU / 11% CPU" e "Carregado") |
| Relatórios | XLSX/PDF/CSV da conciliação, reabertos e conferidos | Validado | Validado |
| Relatórios | PDF com "Página N de M", gráfico e limitações | Parcial | Testado (PDF relido com pypdf: "Página i de n" em cada página); não renderizado visualmente |
| Relatórios | Relatórios por módulo | Ausente | Testado (Transações, Despesas e Benefícios: arquivos reabertos e conferidos) |
| Interface | Menu em grupos, recolhível, favoritos | Ausente | Validado (e2e + capturas) |
| Interface | Configurações por seções | Parcial | Validado (6 seções; capturas de 5) |
| Interface | Tabelas avançadas (colunas configuráveis, seleção, exportar seleção) | Parcial | Parcial (colunas configuráveis vistas em Transações; exportar seleção só nos testes) |
| Interface | Claro/escuro; 1024×768 a 2560×1440 | Parcial (validado em 1280–1920) | Validado (238 capturas de 17 telas, 0 achados, axe 0; [VISUAL_QA.md](VISUAL_QA.md)) |
| Segurança | Allowlist, tokens, sem rede, logs sem dados sensíveis | Validado | Validado (cargo test: allowlist espelha o motor, 144 métodos) |
| Segurança | Criptografia do banco | Ausente (não declarada) | Ausente, não declarada (SQLCipher + DPAPI avaliados em [BACKUP_RECOVERY.md](BACKUP_RECOVERY.md)) |
| Backup | Backup manual/automático, verificar, restaurar, retenção | Ausente (só o automático antes de migrar) | Validado em criar e verificar (28 testes; backup criado pela automação na QA); restaurar só nos testes |
| Desempenho | 100 mil registros na conciliação | Validado (9,1 s, 368 MB) | Validado |
| Desempenho | 500 mil registros | Ausente (não medido) | Validado no motor (500 mil: conciliar 38,8 s, 1,7 GB; sincronizar Transações 94 s, ponto fraco; [PERFORMANCE.md](PERFORMANCE.md)) |
| Distribuição | Assinatura digital | Bloqueado (sem certificado; decisão do proprietário) | Bloqueado (sem certificado; decisão do proprietário) |
