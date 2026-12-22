# Resultados dos testes do FinDesk AI

Data: 22/12/2026. Equipamento e versões em [AI_BENCHMARKS.md](AI_BENCHMARKS.md). Todos os dados de teste são **sintéticos**; nenhum dado pessoal foi usado.

## Testes automatizados (sem modelo real)

| Suíte | Resultado | O que cobre |
|---|---|---|
| `engine/tests/test_ai.py` | **37 aprovados** | Ollama **falso** em 127.0.0.1 (modos ok/lento/sem modelo/sem memória/JSON inválido/incompleto/limite/só raciocínio/raciocínio infinito). Cobre: endpoints só locais; configurações; Ollama fora do ar; IA desativada; streaming e estatísticas; histórico desligado; regenerar; cancelar; erros; respostas truncadas; orçamento de raciocínio; modelo ausente; disco desconectado; mensagem grande; fila; estatísticas de 1.000 linhas × cálculo independente; números ambíguos; checagem de valores; nomes internos; TXT com injeção; PDF com páginas; documentos inválidos; validação de plano; histórico por ambiente. |
| `engine/tests/test_protocol.py` | aprovado | Motor real como processo + Ollama falso. Cobre: mensagens `stream`, listar e limpar conversas, `ai_disabled`, recusa de troca de endpoint (`invalid_params`). |
| Suíte completa do motor | **160 aprovados**, 5 pulados (os reais) | `pytest` |
| `cargo test` | 8 aprovados | Allowlist idêntica à do motor (com os 18 métodos `ai.*`) e token de tipo `Document` |
| Vitest | 30 aprovados | Inclui `Markdown.test.tsx`: HTML do modelo escapado, links sem âncora, tabela, listas soltas numeradas, código aberto durante o streaming |
| mypy estrito / ruff / tsc / eslint | sem apontamentos | |

## Testes reais (Ollama 0.40.25 + qwen3:4b neste PC)

`FINDESK_REAL_AI=1 python -m pytest tests/test_ai_real.py -v` → **5 aprovados em 4 min 18 s**. A saída está em `qa/ai-real-pytest.txt`; os dados de cada teste, em `qa/ai-real-results.jsonl`.

### 1. Comunicação — aprovado

Ollama 0.40.25 em `http://127.0.0.1:11434`; modelo `qwen3:4b` instalado (2.497.293.931 bytes); não é modelo de nuvem; nuvem do Ollama desativada; backend Vulkan.

### 2. Planilha de 1.000 linhas — aprovado

CSV sintético (semente fixa) com 1.000 linhas, um identificador repetido 3 vezes e 8 categorias vazias. Valores calculados de forma independente no teste (inteiros + `Decimal`) e comparados com o motor:

| Medida | Esperado (cálculo independente) | Motor | Resposta do modelo |
|---|---|---|---|
| Total | R$ 1.202.619,28 | igual | "R$ 1.202.619,28" ✔ |
| Média | R$ 1.202,62 | igual | "R$ 1.202,62" ✔ |
| Vazios em categoria | 8 | igual | "8 linhas… todos na coluna categoria" ✔ |
| Identificador repetido | P00042 × 3 | igual | "P00042 com 2 linhas extras (total de 3)" ✔ |
| Valores não verificados | — | — | nenhum |

Tempo: resposta começou em 55,9 s, total de 68,0 s, 15,9 tokens/s, 86% GPU. O orçamento de raciocínio (800 tokens) foi usado.

### 3. Conciliação R$ 1.000,00 × R$ 950,00 — aprovado

Duas planilhas sintéticas, conciliação por identificador e valor. O motor apontou 1 divergência de valor com diferença de −R$ 50,00. A resposta trouxe R$ 1.000,00, R$ 950,00 e R$ 50,00, as datas 05/11 e 06/11, e as causas como **"Possíveis causas (hipóteses)"**: pagamento parcial, desconto ou taxa não registrada, erro de digitação. Também trouxe passos de investigação. Nenhum valor não verificado. Tempo: 58,9 s até o início, 115,8 s no total.

### 4. PDF sintético — aprovado

PDF de 3 páginas gerado no teste.

- Pergunta: "taxa de antecipação e prazo de repasse, com páginas". Resposta: "2,99% ao mês (página 2)" e "30 dias corridos (página 3)" ✔, em 37,6 s.
- Pergunta sobre um dado ausente ("diretor financeiro"). Resposta: "não foi localizado nos trechos analisados" ✔, em 32,3 s.

### 5. Sem internet / somente local — aprovado (evidência)

Durante os testes reais, as conexões dos processos ollama, llama-server e python foram amostradas 6 vezes. Todas as conexões estabelecidas eram 127.0.0.1 ↔ 127.0.0.1, e os serviços escutavam só em 127.0.0.1 ([qa/ai-network-evidence.txt](../qa/ai-network-evidence.txt)). O teste **não desconectou a rede do PC**: a especificação pede para não derrubar a sessão do usuário. A garantia vem do código (`validate_endpoint`, cliente que conecta sempre em 127.0.0.1) e desta observação.

### 6. Falhas — aprovado

| Situação | Resultado |
|---|---|
| Ollama inacessível (porta sem serviço) | `ai_unavailable` em 2,0 s, com instrução para abrir o Ollama |
| Modelo inexistente (`qwen3:0.6b`) | `ai_model_missing` com "ollama pull qwen3:0.6b"; lista de modelos igual antes e depois (**nada baixado**) |
| Cancelar durante a geração real | interrompido 1,0 s após o pedido |

Cobertos com o Ollama falso: sem memória, JSON inválido, resposta incompleta, limite de tokens, disco de modelos desconectado, fila cheia.

### 7. App empacotado sem o Claude Code — aprovado

Build de release de 22/12/2026 (`npx tauri build`, exit 0; instalador `FinDesk_0.1.0_x64-setup.exe`, 22,70 MiB). Duas verificações:

| Verificação | Resultado |
|---|---|
| Motor empacotado (`findesk-engine.exe`, PyInstaller) pelo protocolo JSON-lines, pasta de dados temporária | pronto em 0,72 s; `ai.status` com Ollama 0.40.25, modelo instalado e nuvem desativada. `ai.chat` concluído em 46,1 s (primeira resposta em 41,7 s, 17,8 tokens/s, 86% GPU / 14% CPU), com mensagens de streaming e conversa salva. Encerrou com código 0 ([qa/ai-packaged-test.txt](../qa/ai-packaged-test.txt)) |
| App desktop `findesk.exe` (WebView2), aberto pelo Explorer | "Ativar assistente" → tela inicial → pergunta "o que é uma divergência de valor numa conciliação?". Resposta correta em pt-BR: início em 58,2 s, total 1 min 02 s, 18,1 tokens/s, "Carregado · 86% GPU / 14% CPU". Ao fechar a janela, app e motor encerraram sem processo órfão |

Não testado no app desktop: anexar documento pelo diálogo nativo e "Explicar com IA" a partir de uma conciliação (testados no navegador de desenvolvimento).

### Testes reais com o qwen3:1.7b — 5/5 aprovados (70 s)

Mesma suíte, com `FINDESK_REAL_AI_MODEL=qwen3:1.7b` ([qa/ai-real-pytest-1.7b.txt](../qa/ai-real-pytest-1.7b.txt)). Todos os números conferem, e as respostas sobre PDF ficaram tão boas quanto as do 4b. A análise da conciliação é mais fraca. Comparação completa em [AI_BENCHMARKS.md](AI_BENCHMARKS.md).

Defeito encontrado no próprio teste: a etapa de cancelamento regravava as configurações padrão e trocava para o qwen3:4b, o que inflava o tempo para 15,6 s. **Corrigido**: com o modelo já carregado, o cancelamento leva 0,31 s.

## Testes manuais na interface (servidor de desenvolvimento + Ollama real)

| Teste | Resultado |
|---|---|
| IA desativada → "Ativar assistente" | ✔ tela inicial com "Como posso ajudar com suas operações financeiras?" e 8 sugestões |
| Sugestão "Explicar uma divergência" sem vínculo | Defeito encontrado: o seletor fechava sozinho (o foco ia para o texto). **Corrigido**: o seletor abre na aba Conciliações |
| Pergunta sobre a conciliação de exemplo, **sem** orçamento de raciocínio | Sem resposta após 3 min 46 s (limite consumido raciocinando). A interface mostrou o aviso corretamente. Motivou o orçamento de raciocínio |
| Mesma pergunta com orçamento de 800 | ✔ R$ 250,00 × R$ 240,00, R$ 80,00 pendente e R$ 150,00 × R$ 300,00 duplicado, todos **conferidos no banco**; 1 min 45 s |
| "Explicar com IA" no painel do registro 2 | ✔ contexto "Conciliação nº 1 · grupo 2"; fatos corretos e rascunho de e-mail; 2 min 12 s |
| Defeitos de texto vistos nas respostas reais | Nomes internos (`FATOS_CALCULADOS`, `<dados_nao_confiaveis>`) e "dados não confiáveis" interpretado como dados ruins; "confiança alta" lida como gravidade; listas numeradas reiniciando em 1. **Corrigidos**: marcador renomeado, limpeza determinística dos nomes, rótulo da confiança explicitado, listas soltas |
| Fechar o app desktop (findesk.exe de teste) | ✔ app e motor encerrados em 0,3 s, sem processo órfão |
| Auditoria visual — Configurações → Inteligência Artificial (1024×768, escuro e claro) | Defeitos encontrados: coluna de rótulos larga demais, RAM em "16255,9 MB", driver NVIDIA como versão do Windows (31.0.15.4617), bolinha dos interruptores fora do trilho. **Corrigidos**: rótulos estreitos, GB, "driver 546.17" e interruptor alinhado |
| Auditoria visual — Assistente no tema claro | ✔ legível. Defeito: ao reabrir a conversa, o vínculo perdia "· grupo 2". **Corrigido** |
| Playwright E2E (regressão das telas existentes) | ✔ 6/6, capturas claro/escuro |

## O que não foi testado

- macOS e Linux (sem equipamento).
- Atualização do driver NVIDIA para usar CUDA (proibido nesta fase).
- Outros modelos além do qwen3:4b e do qwen3:1.7b.
- O qwen3:1.7b dentro da interface (só pelos testes reais do motor).
- Leitor de tela no assistente.
- OCR de PDF escaneado: **não implementado**. PDF sem texto gera aviso.
