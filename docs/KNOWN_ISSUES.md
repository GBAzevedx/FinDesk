# Problemas conhecidos

| # | Problema | Impacto | Situação |
|---|---|---|---|
| K1 | Partes do app desktop ainda não testadas: arrastar-e-soltar, fechar durante uma conciliação e instalar pelo instalador NSIS. (Build Tools e WebView2 foram instalados em 21/12/2026 com autorização do dono do PC; para reverter: `scripts\liberar-webview2.ps1 -Restaurar` e `scripts\liberar-ferramentas-desktop.ps1 -Desfazer`.) | Esses caminhos podem ter erros. | Parcial |
| K2 | O instalador não é assinado. | Aviso do SmartScreen. | Depende de decisão do proprietário (certificado) |
| K3 | O SQLite não é criptografado. | Quem acessa a conta do Windows acessa os dados. | Documentado; mitigação pelo BitLocker/conta |
| K4 | ~~O PDF mostra "Página N", sem o total "de M".~~ | — | **Resolvido na 1.0**: rodapé "Página X de Y" (duas passagens), conferido com pypdf no teste |
| K5 | A causa raiz da dessincronização de ambiente vista uma vez durante o desenvolvimento (interface em "demonstração" com o motor em "pessoal") **não foi reproduzida**. | Antes: "Conciliação não encontrada". Agora o motor recusa (`workspace_mismatch`) e a interface ressincroniza. | Mitigado por guarda; causa raiz em aberto |
| K6 | A ponte de desenvolvimento inicia um motor novo quando o servidor Vite reinicia. | Só no desenvolvimento; operações em curso são perdidas. | Aceito |
| K7 | A trilha de auditoria é protegida por gatilhos SQLite, mas não é assinada criptograficamente. | Quem edita o arquivo fora do app consegue alterá-la. | Aceito para uso pessoal; documentado no modelo de ameaças |
| K8 | A Visão geral oferece apenas períodos fixos; o período personalizado existe no motor, mas não na interface. | Funcional. | Planejado (fase 5) |
| K9 | O desempenho com 1 milhão de linhas não foi medido; a medição vai até 100 mil. | Desconhecido acima disso. | Planejado (fase 10) |
| K10 | Os tokens de arquivo não expiram por tempo; o mapa é limpo ao atingir 2.000 tokens ou ao reiniciar. | Tokens antigos ainda valem na mesma sessão. | Aceito (tokens ficam só na memória do processo) |
| K11 | O motor empacotado inclui um console oculto (`--console` + `CREATE_NO_WINDOW`). | Nenhum para o usuário. | Necessário para stdin/stdout |
| K12 | Na lista de execuções (Conciliação), o nome da execução aparece cortado ("Pagam…") mesmo com espaço sobrando na janela de 1366 px do app desktop. | Cosmético; o nome completo aparece no detalhe. | Planejado |
| K13 | Com o raciocínio ligado, o qwen3:4b (Thinking 2507) leva de 1 a 2 minutos por resposta neste PC (14–21 tokens/s). | Só no perfil Aprofundado (74,8 s medidos). | Mitigado na 1.0 por perfis. O Equilibrado, que é o padrão, desliga o raciocínio e responde em 16,1 s; o Rápido (qwen3:1.7b) responde em 4,8 s; e o resultado do motor aparece em 0,03 s. Medição em `docs/AI_BENCHMARKS.md` |
| K14 | O CUDA do Ollama não funciona com o driver NVIDIA 546.17. | Sem a variável `OLLAMA_LLM_LIBRARY=vulkan`, o modelo roda só na CPU ou falha. | Contornado com Vulkan; atualizar o driver resolveria (não feito por restrição da fase) |
| K15 | PDFs escaneados (só imagem) não são lidos: não há OCR. | O documento é aceito com aviso "nenhuma página com texto". | Planejado |
| K16 | A checagem de valores da IA só cobre valores em R$ e somas/diferenças de dois valores conhecidos. | Percentuais e quantidades citados pelo modelo não são conferidos automaticamente. | Aceito; documentado |
| K17 | O app iniciado de dentro de um pacote MSIX (ex.: a partir de outra ferramenta empacotada) grava os dados numa pasta virtualizada (`…\Packages\…\LocalCache\Local\dev.findesk.app`). | Os dados parecem "sumir" se o app for aberto pelo menu Iniciar. | Comportamento do Windows; documentado |
| K18 | Sincronizar uma fonte muito grande na Central de Transações é lento: 500 mil pagamentos levam ~94 s. | Durante a sincronização, outras gravações no mesmo ambiente esperam. As consultas não são afetadas. | Aceito para a 1.0; medido em `docs/PERFORMANCE.md`. Melhoria possível: gravar em lotes com transações menores |
| K19 | `pip-audit` (22/12/2026) aponta o CVE-2026-137940 no Pillow 13.0.0, ainda sem versão corrigida: falha no `ImageMath` com divisão de `INT32_MIN` por −1 a partir de um TIFF montado para isso. | O FinDesk não usa `ImageMath` (conferido no código), então a falha não é alcançável pelo app. | Monitorar; atualizar o Pillow quando sair a correção |
| K20 | O perfil Equilibrado ficou mais lento depois da correção do raciocínio vazado: numa pergunta curta, de 9,7 s para 25,0 s; numa longa, cerca de 50 s. | Respostas mais demoradas no perfil padrão. O Rápido (qwen3:1.7b) não muda. | Aceito: resposta correta antes de rapidez. Medição em `docs/AI_BENCHMARKS.md` |
