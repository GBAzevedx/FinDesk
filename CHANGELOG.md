# Changelog

Formato baseado em [Keep a Changelog](https://keepachangelog.com/pt-BR/1.1.0/). Versionamento semântico.

## [Não lançado] — 1.0.0 (em preparação)

### Adicionado
- Perfis do assistente (Rápido, Equilibrado, Aprofundado e Personalizado). O raciocínio pode ser desligado de forma nativa nos modelos híbridos; no qwen3:4b, que sempre raciocina, o Equilibrado usa raciocínio oculto limitado a 250 tokens. Configurações antigas migram para um perfil.
- O resultado calculado pelo motor aparece antes da resposta do modelo, num bloco recolhível "Resultado do motor do FinDesk · calculado sem IA".
- Central de automações (migração 9: `automation_flows`, `automation_runs`, `automation_files`) com quatro gatilhos: manual, agendado, arquivo novo numa pasta autorizada e após outro fluxo.
  - Proteções: contra laços, contra reprocessar a própria saída e contra arquivos incompletos (estabilidade e arquivos temporários); limite de execuções por hora; profundidade de encadeamento 3.
  - Só roda com o app aberto, e nenhuma tarefa é criada no Windows.
- Menu lateral em grupos recolhíveis (Principal, Ferramentas, Financeiro, Análise e Sistema), com favoritos.
- Configurações divididas em seções.
- Registro de módulos: `protocol/m_<módulo>.py`, `storage/mNNN_<módulo>.py` e `src-tauri/src/allow/<módulo>.rs`. A ponte de desenvolvimento lê a lista de métodos do motor.
- Tokens de pasta de saída e de pasta monitorada (esta só no desktop), mais seleção de vários arquivos de origem.
- Módulos Documentos, Transações, Despesas, Benefícios e Automações visíveis no menu.
- Simulação empresarial de ponta a ponta (`engine/tests/test_simulation_company.py`, [docs/SIMULATION.md](docs/SIMULATION.md)): 500 funcionários, 10 mil transações, 300 despesas e 50 PDFs, conferidos em centavos exatos.
- 8º modelo de automação, "Conciliar depois de importar": cada planilha que chega na pasta é importada e conciliada com a configuração de uma conciliação de referência (`recon.rerun`). O usuário escolhe a referência e qual fonte é substituída.
- Seletor de mês próprio (`MonthInput`), sempre em português.
- Teste de instalação isolado (`qa/install-test.ps1`): instalar e desinstalar numa pasta temporária, com os dados conferidos por SHA-256 antes e depois ([docs/INSTALLATION.md](docs/INSTALLATION.md)).
- Documentos: [docs/RELEASE_READINESS.md](docs/RELEASE_READINESS.md) (parecer da 1.0), guia do usuário com os módulos novos, README com capturas reais, status e tarefas da 1.0.
- A auditoria visual também acusa conteúdo deslocado em áreas sem rolagem e valores em R$ cortados.
- Versão instalada aberta sobre os dados pessoais, com backup antes: banco migrado da versão 3 para a 10, integridade ok; exemplo A–D, demonstração, exportações e assistente conferidos no app instalado. Classificação: Release Candidate para uso pessoal ([RELEASE_READINESS.md](docs/RELEASE_READINESS.md)).

### Corrigido
- Uma resposta parcial ficava duplicada no histórico ao cancelar a geração. A causa era um efeito colateral dentro de um atualizador de estado executado duas vezes no StrictMode.
- O indicador "modelo carregado" ficava desatualizado: agora atualiza ao gerar e a cada 30 s, e mostra "Carregando o modelo" e "Respondendo · GPU".
- Configurações › IA e Configurações › Backup deslocavam o app inteiro para cima. A causa era um `scrollIntoView` herdado da página única.
- O seletor de mês nativo aparecia em inglês ("December 2026").
- Indicadores cortavam valores em dinheiro em 1024 px ("R$ 1.049.96…"). Agora a fonte diminui com a largura do cartão.
- Acessibilidade (axe):
  - `dl` inválido no resumo da conciliação;
  - estado vazio fora de `row` na tabela virtual;
  - contraste insuficiente em opções desativadas do Backup.
- O Equilibrado escrevia o raciocínio do qwen3:4b, em inglês, como resposta em perguntas longas. O pré-preenchimento foi trocado por raciocínio oculto com limite de 250 tokens (medição em docs/AI_BENCHMARKS.md).
- "Ir para a demonstração" (Visão geral, ambiente de demonstração vazio) abria Configurações na primeira seção, e não em "Dados e demonstração". Achado no app instalado.
- Uma página desconhecida (por exemplo, de uma versão anterior) deixava a tela em branco. Agora abre a Visão geral (`routeById`).
- "Restaurar demonstração" passou a apagar também os comprovantes da demonstração, e somente esses.

## [0.1.0]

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
