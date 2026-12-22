# Benchmarks do FinDesk AI — medidos neste computador

Todos os números abaixo foram medidos em **22/12/2026, neste PC**, com o Ollama e o modelo reais. Nenhum número vem de outra máquina ou de divulgação de terceiros. O script é `scripts/bench_ai.py`: ele usa somente 127.0.0.1, descarrega o modelo antes de cada contexto, mede pelo streaming e lê `/api/ps`, `tasklist` e `nvidia-smi`. As saídas brutas estão em `qa/bench-ai.txt` e `qa/bench-ai-fa.txt`.

## Equipamento

| Item | Valor |
|---|---|
| CPU | Intel Core i3-10100F (4 núcleos / 8 threads) |
| RAM | 15,9 GB |
| GPU | NVIDIA GeForce GTX 1650, 4 GB (driver 546.17) |
| Disco | NVMe de 238 GB (C:) |
| Sistema | Windows 11 Pro 26300 |
| Ollama | 0.40.25, backend **Vulkan** (o CUDA falha com este driver; ver [OLLAMA_SETUP.md](OLLAMA_SETUP.md)) |
| Modelo | `qwen3:4b` = Qwen3-4B **Thinking 2507**, Q4_K_M, 2,50 GB |

## 1. Configuração padrão do Ollama (cache KV f16)

Prompt curto (69 tokens): "explique conciliação". Prompt longo: 2.170 e 5.670 tokens de dados. Limite de 1.536 tokens gerados.

| Contexto | Prompt | Carga | 1º token (raciocínio) | 1º token da resposta | Tokens gerados | Tokens/s | GPU | RAM (pico) | Resultado |
|---|---|---|---|---|---|---|---|---|---|
| 2.048 | 69 | 8,93 s | 11,5 s | 63,6 s | 1.305 | 21,6 | 89% | 3.058 MB | respondeu (705 caracteres) |
| 4.096 | 69 | 8,94 s | 10,1 s | — | 1.536 | 17,6 | 85% | 3.105 MB | **limite atingido raciocinando** |
| 4.096 | 2.170 | 8,96 s | 27,2 s | 152,7 s | 1.523 | 10,6 | 85% | 3.142 MB | respondeu |
| 8.192 | 69 | 9,25 s | 10,6 s | — | 1.536 | 11,8 | 77% | 3.410 MB | limite atingido |
| 8.192 | 5.670 | 9,17 s | 47,7 s | — | 1.536 | 3,7 | 77% | 3.417 MB | limite atingido; 463 s |

Descarregar o modelo levou de 1,85 a 2,30 s. VRAM ocupada: cerca de 3,5 a 3,6 GB de 4 GB.

## 2. Flash attention + cache KV q8_0 (configuração adotada)

Servidor de teste separado (porta 11435) com `OLLAMA_FLASH_ATTENTION=1` e `OLLAMA_KV_CACHE_TYPE=q8_0`; limite de 3.072 tokens; prompt de 69 tokens.

| Contexto | Carga | 1º token | 1º token da resposta | Tokens gerados | Tokens/s | GPU | Memória do modelo | Resultado |
|---|---|---|---|---|---|---|---|---|
| 4.096 | 9,40 s | 10,8 s | 65,3 s | 1.281 | 20,8 | 89% | 2,95 GB | respondeu |
| 6.144 | 9,17 s | 10,6 s | 125,3 s | 2.131 | 16,9 | 86% | 3,06 GB | respondeu |
| 8.192 | 9,86 s | 11,6 s | 92,6 s | 1.346 | 14,9 | 84% | 3,12 GB | respondeu |

Cache KV com contexto de 4.096: **306 MiB** em q8_0, medido no log do llama.cpp. Em f16 seriam cerca de 576 MiB, **calculado e não medido**: 36 camadas × 4.096 posições × 8 cabeças × 128 × (K+V) × 2 bytes. Com contexto de 8.192, a velocidade subiu de 11,8 para 14,9 tokens/s, porque mais camadas couberam na GPU. **Adotado** (variáveis só do usuário).

## 3. O problema do raciocínio longo e o orçamento de raciocínio

O qwen3:4b instalado é a versão **Thinking 2507**: ele sempre raciocina antes de responder. Com `think: false` ele escreve o raciocínio (em inglês) misturado à resposta. Nas tabelas acima, o raciocínio consumiu **1.280 a 2.130 tokens** antes da primeira palavra da resposta.

Medido na interface do FinDesk ("Explique as principais divergências desta conciliação", contexto de 6.144, limite de 3.072):

| Configuração | Resultado | Tempo total |
|---|---|---|
| Sem orçamento | **Nenhuma resposta**: 3.072 tokens só de raciocínio, 14,6 tokens/s | 3 min 46 s |
| Orçamento de 800 tokens (padrão atual) | Resposta completa, valores conferidos com o banco | 1 min 45 s (resposta começou em 54,9 s) |
| Orçamento de 800, pergunta sobre um registro (grupo 2) | Resposta completa, com rascunho de e-mail | 2 min 12 s (começou em 1 min 03 s) |

Experimento isolado (`budget.py`, pergunta "R$ 1.000 × R$ 950"):

| Fase | Medida |
|---|---|
| Fase 1 | 700 tokens de raciocínio em 39,6 s |
| Fase 2 (continuação com o raciocínio encerrado) | Primeiro token em 4,5 s; 878 tokens de prompt em 4,4 s; 318 tokens de resposta |
| Total | **62,3 s**, resposta completa em português |

Conclusão: com o orçamento de raciocínio, **o qwen3:4b é utilizável neste PC, mas lento**: de 1 a 2 minutos por resposta. Pela especificação (§6), a alternativa a propor é o **qwen3:1.7b** (híbrido, permite desligar o raciocínio). Baixado com autorização do proprietário em 22/12/2026 e medido abaixo.

## qwen3:1.7b × qwen3:4b (medido em 22/12/2026)

Modelo `qwen3:1.7b`: Q4_K_M, 1.359.293.444 bytes, 1,7 GB na memória, **100% GPU** (o 4b fica em 86% GPU / 14% CPU), contexto 6.144.

**Ollama direto** (`qa/bench-qwen3-1.7b.txt`): a mesma pergunta curta sobre a divergência R$ 250,00 × R$ 240,00.

| Situação | Tempo total | Tokens/s |
|---|---|---|
| Primeira chamada (carregando o modelo do disco) | 51,5–59,4 s, dos quais 43,6–51,9 s de carregamento | 45–58 |
| Modelo já carregado, raciocínio desligado | **2,5 s** (123 tokens) | 63,0 |
| Modelo já carregado, raciocínio ligado | **8,5 s** (289 tokens, 775 caracteres de raciocínio) | 60,8 |

**Testes reais do FinDesk** (`test_ai_real.py` com `FINDESK_REAL_AI_MODEL=qwen3:1.7b`, mesmo código e mesmos fatos):

| Teste | qwen3:4b | qwen3:1.7b | Qualidade do 1.7b |
|---|---|---|---|
| 2. Planilha de 1.000 linhas | 68 s | **13,6 s** | Total, média, 8 vazios e P00042 ×3 corretos. Mas fez afirmações sem base nos fatos: "todos os valores são únicos" e vazios "em data". |
| 3. Conciliação R$ 1.000,00 × R$ 950,00 | 116 s | **26,0 s** | Valores e datas corretos. Análise fraca: diz "sem alteração de data" com datas diferentes e chama o grupo de "concluído". Não cita taxa, desconto ou pagamento parcial, que o 4b cita. Sugere "ajustar o valor do repasse". |
| 4. PDF: taxa e prazo com página | 37,6 s | **5,1 s** | Igual ao 4b: 2,99% na página 2 e 30 dias na página 3 |
| 4. PDF: informação ausente | 32,3 s | **5,9 s** | Igual: admite que não encontrou |
| 6. Cancelamento | 1,0 s | **0,31 s** | — |
| Suíte inteira | 4 min 18 s | **70 s** | 5/5 aprovados |

Raciocínio do 1.7b: de 192 a 413 tokens. Nunca atingiu o orçamento de 800.

**Conclusão.** O qwen3:1.7b é de 4 a 7 vezes mais rápido e acerta todos os números, que vêm do motor. Em documentos ele é tão bom quanto o 4b. Na **análise de divergências** o raciocínio é visivelmente pior: hipóteses vagas, frases contraditórias e afirmações sem base. O padrão continua o qwen3:4b, por decisão do proprietário em 22/12/2026. O 1.7b pode ser escolhido em Configurações → Inteligência Artificial → Modelo. Trocar de modelo descarrega o anterior: a primeira resposta depois da troca leva de 10 a 50 s a mais.

## Padrões escolhidos a partir destas medições

| Parâmetro | Valor | Motivo |
|---|---|---|
| `num_ctx` | 6.144 | Cabe o contexto de conciliação mais o histórico, com 86% na GPU |
| `max_tokens` | 3.072 | O raciocínio sozinho passa de 1.500 tokens; 768 cortaria todas as respostas |
| `thinking_budget` | 800 | Resposta em cerca de 1 a 2 min; abaixo disso a qualidade do raciocínio cai (não medido de forma sistemática) |
| `temperature` | 0,2 | Respostas objetivas |
| keep-alive | 5 min | Recarregar custa cerca de 9 s |
| Gerações simultâneas | 1, com 3 na fila | 4 GB de VRAM comportam um modelo |

## Como repetir

```powershell
engine\.venv\Scripts\python scripts\bench_ai.py qwen3:4b 11434 4096,6144 3072
```

Ou pela interface: **Configurações → Inteligência Artificial → Teste de desempenho**. Esse teste descarrega o modelo e mede carga, primeiro token, início da resposta, tokens/s e CPU/GPU com uma pergunta fixa.
