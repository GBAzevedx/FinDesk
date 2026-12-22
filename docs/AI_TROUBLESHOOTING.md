# Solução de problemas do FinDesk AI

| Mensagem ou sintoma | Causa provável | O que fazer |
|---|---|---|
| "Ollama não encontrado" / `ai_unavailable` | O Ollama não está aberto | Abra o Ollama (menu Iniciar) e clique em **Tentar novamente**. O resto do FinDesk continua funcionando. |
| "Modelo não instalado" / `ai_model_missing` | O modelo escolhido não foi baixado | `ollama pull qwen3:4b`, ou escolha um modelo instalado em Configurações. O FinDesk nunca baixa sozinho. |
| "Pasta dos modelos inacessível" / `ai_storage_unavailable` | O disco definido em `OLLAMA_MODELS` está desconectado | Conecte o disco e clique em **Testar conexão**. Nada é baixado novamente. |
| "Memória insuficiente" / `ai_out_of_memory` | RAM/VRAM insuficientes para o contexto escolhido | Reduza **Contexto** (ex.: 4.096), feche programas pesados ou use **Descarregar** e tente de novo. |
| "A resposta atingiu o limite de tokens" (amarelo) | Raciocínio mais resposta passaram de **Limite de tokens por resposta** | Aumente o limite ou reduza o **Orçamento de raciocínio**. Uma pergunta mais específica também ajuda. |
| A resposta demora 1 a 2 minutos | O qwen3:4b raciocina antes de responder; neste PC gera de 14 a 21 tokens/s | Normal para este modelo e hardware (ver [AI_BENCHMARKS.md](AI_BENCHMARKS.md)). Orçamento de raciocínio menor deixa mais rápido. Alternativa: escolher o `qwen3:1.7b` em Configurações → Inteligência Artificial → Modelo (5–26 s, com análise de divergências mais fraca). |
| "Aguardando a resposta anterior terminar" | Já existe uma geração em curso; o limite é 1 por vez | Espere ou clique em **Parar** na outra conversa. Com 3 pedidos na fila, novos são recusados (`ai_busy`). |
| `ai_timeout` | O modelo não respondeu dentro dos prazos (300 s para começar, 120 s parado, 900 s no total) | Veja se o Ollama está carregando outro modelo e tente de novo. |
| `ai_incomplete` | O Ollama foi fechado ou reiniciado durante a resposta | Abra o Ollama e regenere a resposta. |
| "Valores na resposta que não constam nos dados" | O modelo citou um valor que não veio dos cálculos do FinDesk | Desconsidere esse valor. Os números corretos estão na tela da planilha ou conciliação. |
| GPU não usada (100% CPU) com placa NVIDIA | Driver antigo para o CUDA do Ollama | Use o backend Vulkan: `OLLAMA_LLM_LIBRARY=vulkan` (variável do usuário) e reinicie o Ollama. Ver [OLLAMA_SETUP.md](OLLAMA_SETUP.md). |
| Log do Ollama: "device kernel image is invalid" | CUDA incompatível com o driver 546.17 | Mesmo procedimento acima. Não é preciso mexer no driver. |
| O documento não traz informação | PDF escaneado (sem texto) ou trecho não recuperado | O aviso do anexo diz se nenhuma página tinha texto. Tente perguntar com palavras do documento. |

## Onde olhar

- Log do Ollama: `%LOCALAPPDATA%\Ollama\server.log` (contém só dados técnicos do Ollama).
- Log do FinDesk: na pasta de dados do app, `logs\`. Não contém perguntas, respostas nem valores.
- Modelo carregado e divisão CPU/GPU: `ollama ps`.

## Reiniciar o Ollama

Clique com o botão direito no ícone da bandeja → **Quit Ollama** e abra-o de novo pelo menu Iniciar. Isso é necessário depois de mudar variáveis como `OLLAMA_LLM_LIBRARY`.
