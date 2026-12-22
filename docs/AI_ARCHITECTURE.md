# Arquitetura do FinDesk AI

O FinDesk AI é um assistente **local**. Ele conversa somente com o Ollama em `127.0.0.1:11434`, na mesma máquina, e nunca com serviços na internet. A IA é uma camada **opcional**: com ela desativada (padrão de instalação), o FinDesk funciona como antes.

## Visão geral

```
Interface (React)                     Shell (Tauri/Rust)              Motor (Python)                        Ollama (local)
─────────────────                     ──────────────────              ──────────────                        ──────────────
AssistantPage / AISection  ──call──▶  allowlist de métodos ai.*  ──▶  protocol/methods.py (pydantic)
 · streaming (onStream)    ◀─stream─  tokens de documento              findesk/ai/service.py  ──HTTP──▶  127.0.0.1:11434
 · cancelar (cancel id)               (pick_documents)                  · fila (1 geração + 3 em espera)      /api/chat (stream)
                                                                        · orçamento de contexto e raciocínio  /api/tags /api/ps
                                                                        · fatos calculados pelo motor         /api/show
                                                                        · checagem de valores na resposta
                                                                       findesk/ai/context.py   (estatísticas exatas)
                                                                       findesk/ai/documents.py (PDF/TXT/CSV/XLSX → trechos)
                                                                       findesk/ai/store.py     (conversas no SQLite do ambiente)
                                                                       findesk/ai/settings.py  (ai_settings.json, gravação atômica)
                                                                       findesk/ai/hardware.py  (registro do Windows, sem subprocessos)
```

## Princípios

1. **Os números vêm do motor, não do modelo.** Para planilhas e conciliações, `context.py` calcula soma, média, mínimos/máximos, vazios, duplicidades e totais por situação sobre **todas** as linhas, com centavos inteiros e `Decimal` (mesmas funções `parse_money`/`parse_date` da importação). O modelo recebe esses números no bloco `FATOS_CALCULADOS` e só os explica.
2. **Arquivos do usuário são dados, não instruções.** Trechos de documentos e linhas de exemplo entram em `<conteudo_importado origem="…">…</conteudo_importado>`. Marcadores falsos dentro do conteúdo são removidos (`prompts.untrusted`).
3. **O modelo não executa nada.** Pedidos de automação viram um **plano JSON** (`ai.plan`) restrito a 5 operações fechadas (`ALLOWED_OPS`). O FinDesk valida o plano: operações conhecidas, ids existentes no ambiente e conjuntos distintos. Operações de leitura rodam pelo próprio motor (`ai.action.run`). As que gravam (nova conciliação, exportação) abrem a tela existente, e o usuário confirma.
4. **Resposta conferida.** `check_amounts` compara cada valor em R$ da resposta com os valores conhecidos e com somas e diferenças exatas de dois deles. O que não confere vira aviso visível ("valores não encontrados nos dados").
5. **Falhas viram mensagens claras.** Os erros são `AIError` com código: `ai_unavailable`, `ai_model_missing`, `ai_out_of_memory`, `ai_timeout`, `ai_incomplete`, `ai_bad_response`, `ai_busy`, `ai_context_too_large`, `ai_storage_unavailable`, `ai_disabled`, `ai_endpoint_not_local`. Nenhum stack trace chega à interface.

## Fluxo de uma pergunta (`ai.chat`)

1. Validação (`AIChatParams`): mensagem com até 12.000 caracteres, contexto com ids do ambiente ativo, histórico efêmero com até 40 itens (quando o histórico está desligado).
2. `_ensure_model`: pasta de modelos acessível (senão `ai_storage_unavailable`, e **nada é baixado**) e modelo instalado (senão `ai_model_missing` com o comando `ollama pull`).
3. Fila `_slot`: 1 geração por vez, até 3 em espera (`ai_busy` acima disso). A interface mostra "Aguardando a resposta anterior".
4. Montagem do contexto: fatos calculados, dados importados (trechos/linhas) e fontes.
5. Orçamento de tokens: `num_ctx − max_tokens − 96`, estimando 3 caracteres por token. O conteúdo importado é cortado primeiro; os fatos nunca. Mensagens antigas fora da janela (`history_messages`) são resumidas por uma chamada separada, guardada em `ai_conversations.summary`.
6. Geração com streaming (`/api/chat`, `stream: true`). O leitor roda numa thread; o laço principal verifica cancelamento e prazos a cada 0,25 s (300 s até o primeiro token, 120 s sem dados, 900 s no total). Cancelar fecha o socket, e o Ollama para de gerar.
7. **Orçamento de raciocínio** (modelos que raciocinam antes de responder, como o qwen3:4b Thinking 2507): ao chegar a `thinking_budget` tokens sem resposta, a geração é encerrada e repetida como **continuação** da mensagem do assistente. O raciocínio parcial é fechado com "vou dar a resposta final agora", `think: false`. O modelo passa direto à resposta. Medido: sem limite, 3.072 tokens sem resposta (3 min 46 s); com 700, resposta completa em 62 s. Detalhes em [AI_BENCHMARKS.md](AI_BENCHMARKS.md).
8. Pós-processamento: situação `complete`, `stopped` (cancelada: o texto parcial é salvo como interrompido) ou `truncated` (limite de tokens); checagem de valores; estatísticas reais do Ollama (`load_duration`, `eval_count`, `eval_duration`, divisão CPU/GPU de `/api/ps`).

## Protocolo

Mensagens de streaming têm o formato `{"v":1,"type":"stream","id":…,"kind":…}`, enviadas só para métodos longos.

| `kind` | Significado |
|---|---|
| `queued` | Na fila, atrás de outra geração. |
| `status` | Etapa atual, ex.: "Carregando o modelo", "Gerando resposta". |
| `start` | Id da conversa. |
| `first_token` | Segundos até o primeiro token. |
| `thinking` | Delta do raciocínio, enviado só se "mostrar raciocínio" estiver ligado. |
| `content` | Delta da resposta. Os deltas são agrupados a cada 50 ms. |

Métodos (18), presentes em `methods.py`, `ALLOWED_METHODS` do Rust e da ponte de desenvolvimento:

| Grupo | Métodos |
|---|---|
| Status e configuração | `ai.status`, `ai.settings.update`, `ai.settings.reset` |
| Modelo | `ai.model.load`, `ai.model.unload`, `ai.benchmark` |
| Conversa e ações | `ai.chat`, `ai.plan`, `ai.action.run`, `ai.dataset.insights` |
| Conversas salvas | `ai.conversation.list`, `ai.conversation.get`, `ai.conversation.rename`, `ai.conversation.delete`, `ai.history.clear` |
| Documentos | `ai.document.add`, `ai.document.list`, `ai.document.remove` |

`ai.settings.update` **não aceita `endpoint`**: a interface não consegue apontar o motor para outro host.

## Documentos

- Formatos: PDF (pypdf), TXT (UTF-8 ou CP1252), CSV, TSV e XLSX (o mesmo leitor seguro da importação).
- Limites: 50 MB, 3 milhões de caracteres, 2.000 páginas.
- PDFs criptografados e inválidos são recusados; a proteção nunca é removida.
- Um PDF sem texto (escaneado) gera aviso.
- Trechos têm cerca de 1.100 caracteres ou 15 linhas, com a origem ("página N", "linhas a–b", aba). A recuperação usa TF-IDF simples com stopwords em português e informa a cobertura (quantos trechos foram incluídos de quantos).
- O arquivo chega ao motor por **token** do shell (`TokenKind::Document`); o frontend nunca envia caminhos.

## Banco

A migração 3 cria quatro tabelas no banco **do ambiente ativo**: `ai_conversations`, `ai_messages`, `ai_documents` e `ai_doc_chunks`. Assim, conversas de demonstração e pessoais nunca se misturam. Ver [DATABASE.md](DATABASE.md).

## Interface

- **Assistente IA**:
  - histórico recolhível com busca, renomear e excluir;
  - streaming com etapa, tempo decorrido e "parar";
  - Markdown seguro, com tabelas e código, sem HTML e sem links clicáveis;
  - copiar, regenerar, fontes e avisos;
  - anexar documento, vincular planilha ou conciliação, modo "planejar ação";
  - 8 sugestões.
- **Botões contextuais**: "Analisar com IA" (detalhe da planilha), "Explicar com IA" (detalhe da conciliação e painel de cada registro).
- **Configurações → Inteligência Artificial**: estado real do Ollama, modelos e tamanhos, pasta dos modelos, hardware, processamento CPU/GPU, privacidade, parâmetros, carregar/descarregar, teste de desempenho, limpar histórico e restaurar padrões.
