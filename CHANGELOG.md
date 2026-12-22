# Changelog

Formato baseado em [Keep a Changelog](https://keepachangelog.com/pt-BR/1.1.0/). Versionamento semântico.

## [Não lançado] — 0.1.0

### Adicionado — Fase 9: FinDesk AI (assistente local com Ollama)

- Camada `engine/findesk/ai/`:
  - cliente Ollama só para loopback, com streaming, cancelamento e prazos;
  - configurações com gravação atômica;
  - estatísticas exatas de planilhas e conciliações (fatos calculados);
  - documentos PDF/TXT/CSV/XLSX com trechos e citação;
  - conversas por ambiente;
  - fila (1 geração + 3);
  - orçamento de contexto e de raciocínio;
  - checagem de valores em R$;
  - planos de ação validados com 5 operações fechadas.
- 18 métodos `ai.*` no protocolo, no shell Rust e na ponte de desenvolvimento. Mensagens `stream`. Token de arquivo do tipo `Document` e diálogo `pick_documents`.
- Migração 3: `ai_conversations`, `ai_messages`, `ai_documents`, `ai_doc_chunks`.
- Interface:
  - tela "Assistente IA" com histórico, streaming, parar, regenerar, copiar, Markdown seguro, anexos, vínculos, modo "planejar ação" e 8 sugestões;
  - botões "Analisar com IA" e "Explicar com IA";
  - Configurações → Inteligência Artificial.
- Testes:
  - `test_ai.py` (37, com Ollama falso);
  - `test_ai_real.py` (5, Ollama real, opcional);
  - teste de protocolo com streaming;
  - `Markdown.test.tsx`.
- Documentos:
  - AI_ARCHITECTURE, OLLAMA_SETUP, AI_SECURITY e AI_BENCHMARKS;
  - AI_TEST_RESULTS, AI_USER_GUIDE e AI_TROUBLESHOOTING.

### Corrigido — Fase 9

- "Restaurar demonstração" falhava no app iniciado dentro de um pacote MSIX: a virtualização de arquivos fazia `Path.resolve()` divergir. Agora valida nomes fixos na pasta de dados e recusa links e não-arquivos.
- `formatBytes` mostra GB acima de 1 GiB.

**Motor Python**
- Importação segura de CSV/TSV/TXT/XLSX. Detecta codificação, delimitador e linha de cabeçalho. Tem limites contra arquivos gigantes e zip bombs, rejeita links simbólicos e pontos de nova análise, e nunca avalia fórmulas.
- Conciliação determinística com três estratégias, taxas configuráveis, janela de datas, estornos e detecção de duplicidade. Todo registro aparece em exatamente um grupo.
- Decisões manuais com justificativa obrigatória. A trilha de auditoria só aceita inserções (gatilho no SQLite).
- Exportação XLSX/PDF/CSV atômica, com validação do arquivo gerado e proteção contra injeção de fórmulas.
- Protocolo JSON-lines v1:
  - allowlist de métodos;
  - cancelamento e progresso;
  - guarda de ambiente (`ws`) por requisição.
- Ambiente de demonstração isolado, com gerador de dados fictícios.

**Interface**
- Telas: Visão geral, Planilhas, Conciliação (assistente, resultados, decisões em lote), Relatórios, Histórico e Configurações.
- Paleta de comandos (Ctrl+K), temas claro/escuro/sistema, tabelas virtualizadas.

**Shell desktop e entrega**
- Shell Tauri 2 em Rust:
  - ciclo de vida do motor e allowlist;
  - tokens de arquivo, diálogos nativos e arrastar-e-soltar;
  - log local com rotação.
- Empacotamento do motor com PyInstaller (`scripts/build-engine.ps1`) e workflow de CI para Windows.

**Testes**
- 122 no motor, 24 unitários no frontend, E2E Playwright e auditoria visual (7 resoluções × 2 temas × 8 telas, axe WCAG AA).

### Corrigido durante o desenvolvimento
- Deadlock no Windows ao importar `openpyxl`/`numpy` em thread de trabalho. Os módulos nativos agora são pré-carregados na thread principal.
- Condição de corrida que gerava falsos `duplicate_id` quando um id de requisição era reutilizado.
- Visão geral contava o período em dias UTC. Agora usa o fuso local; execuções feitas à noite em UTC−3 sumiam do período.
- `parseCentsInput` aceitava números acima do inteiro seguro, com perda silenciosa de precisão. Agora recusa.
- Contraste de cores no tema claro ajustado para WCAG AA.
- Colunas de data no padrão americano (mês/dia) eram lidas parcialmente trocadas, sem aviso. Agora a conciliação é recusada com a coluna e um exemplo.
- App desktop: a Visão geral ficava em branco com dados (recharts incompatível com `freezePrototype`). Gráfico reescrito em SVG próprio, recharts removido, limite de erro por tela e E2E com protótipo congelado.
- App desktop: a interface pedia `engine.info` antes de o motor estar pronto. Agora espera o status "ready".
- Shell Rust: validação das chamadas extraída para `prepare_envelope`, com testes; chamada com token **e** caminho agora é recusada.
- A trilha de auditoria podia ser apagada via `DELETE`, que o gatilho não cobria. A migração 2 bloqueia isso.
