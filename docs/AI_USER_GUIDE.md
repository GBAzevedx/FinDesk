# Guia do Assistente IA

O Assistente IA explica planilhas, conciliações e documentos usando um modelo de linguagem que roda **no seu computador** (Ollama). Nada é enviado para a internet.

## Primeiro uso

1. Instale o Ollama e o modelo (uma vez só): [OLLAMA_SETUP.md](OLLAMA_SETUP.md).
2. No FinDesk, abra **Assistente IA** na barra lateral e clique em **Ativar assistente**. A ativação também pode ser feita em Configurações → Inteligência Artificial.
3. Escolha uma sugestão ou escreva uma pergunta. A primeira resposta demora alguns segundos a mais porque o modelo precisa ser carregado.

> **Tempo de resposta neste PC:** de 1 a 2 minutos. O modelo raciocina antes de responder, e a tela mostra "Analisando — o modelo raciocina antes de responder" com o tempo decorrido. Você pode clicar em **Parar** a qualquer momento.

## Perguntar sobre uma planilha ou conciliação

- No detalhe de uma planilha, clique em **Analisar com IA**.
- No detalhe de uma conciliação, clique em **Explicar com IA**.
- No painel de um registro (grupo), clique em **Explicar com IA** para explicar só aquele registro.
- Dentro do assistente, o ícone de **corrente** vincula uma planilha ou conciliação à conversa.

Os totais, médias, quantidades e diferenças são calculados pelo FinDesk sobre **todas** as linhas e enviados prontos ao modelo. O modelo explica esses números. Se a resposta citar um valor em R$ que não está nos dados, aparece um aviso amarelo.

## Documentos

Clique no **clipe** para anexar PDF, TXT, CSV ou XLSX. O documento é lido no seu computador e dividido em trechos. As respostas indicam a origem: página, linhas ou aba.

PDFs protegidos por senha são recusados; o FinDesk não remove proteções. PDFs escaneados (só imagem) não têm texto para ler.

## Planejar uma ação

O ícone de **fluxo** liga o modo "Planejar ação". Descreva o que quer, por exemplo "procure duplicidades na planilha de pagamentos". O assistente propõe um plano com as funções do FinDesk e **não executa nada**:

- Ações de leitura (resumo, duplicidades) mostram **Executar**, e o resultado é calculado pelo FinDesk.
- Ações que criam algo (nova conciliação, exportar relatório) mostram **Revisar e executar**, pedem confirmação e abrem a tela normal do FinDesk para você conferir.

## Conversas

- O painel esquerdo lista as conversas do ambiente ativo, com busca, renomear e excluir.
- As conversas de **demonstração** e as **pessoais** ficam separadas.
- **Regenerar** (seta circular) pede outra resposta para a última pergunta. **Copiar** copia a resposta em texto.
- Enter envia; Shift+Enter quebra linha.
- Para não salvar nada, desligue "Salvar histórico de conversas" em Configurações.

## O que o assistente não faz

Ele não confirma conciliações, não altera valores, não registra decisões, não exclui arquivos, não acessa bancos e não movimenta dinheiro. As causas que ele aponta são **hipóteses** para você investigar. Confira sempre antes de decidir.

## Configurações → Inteligência Artificial

| Seção | O que mostra ou faz |
|---|---|
| Estado | Ollama (versão e endereço local), modelo, pasta dos modelos e espaço livre, CPU/RAM/GPU, uso de CPU/GPU do modelo carregado |
| Botões | Testar conexão, Atualizar modelos, Carregar modelo, Descarregar (libera a memória), Teste de desempenho (mede neste computador) |
| Parâmetros | Modelo, contexto, limite de tokens, orçamento de raciocínio, temperatura, tempo para liberar a memória, mensagens anteriores enviadas |
| Chaves | Ativar assistente, Salvar histórico, Mostrar raciocínio do modelo |
| Manutenção | Limpar histórico (pede confirmação) e Restaurar padrões |
