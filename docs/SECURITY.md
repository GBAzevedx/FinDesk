# Controles de segurança

Ameaças e justificativas: [THREAT_MODEL.md](THREAT_MODEL.md). Política de relato: [../SECURITY.md](../SECURITY.md).

## Processo e execução

| Controle | Onde | Situação |
|---|---|---|
| Motor iniciado com caminho fixo, sem shell e sem argumentos vindos da interface | `src-tauri/src/engine.rs` (`Command::new`, sem `cmd /c`) | Implementado · testado manualmente no app desktop |
| Allowlist de métodos na fronteira Rust e de novo no motor | `lib.rs` `ALLOWED_METHODS`; `methods.py` `METHODS` | Testado nos dois lados; `cargo test` confere que as duas listas são idênticas |
| Parâmetros validados com pydantic `extra="forbid"` e limites de tamanho | `methods.py` | Testado |
| Sem `eval`/`exec`/`shell=True`/`new Function`/HTML injetado | varredura `grep` + regras do ESLint | Verificado (varredura em 21/12/2026) |
| Sem `alert/confirm/prompt` nativos | `eslint.config.js` | Verificado |
| Mensagens de erro amigáveis; stack trace só no log sanitizado | `protocol/server.py` | Testado |

## Arquivos

| Controle | Situação |
|---|---|
| Interface nunca envia nem recebe caminhos: tokens UUID ligados ao tipo de uso (entrada/saída) | Dev-bridge: testado (E2E) · Rust: testado (`cargo test`: `files.rs` e `prepare_envelope`) |
| Links simbólicos e pontos de nova análise (reparse points) rejeitados | Testado (`test_reader.py`) |
| Limites: 200 MB por arquivo, 512 colunas, 32.767 caracteres por célula; acima de 1.000.000 de linhas a importação é truncada **com aviso visível** | Testado |
| XLSX: limite de 1 GiB descompactado e razão de compressão máxima de 200× (zip bomb) | Testado |
| XLSX aberto com `read_only=True, data_only=True`: fórmulas não são avaliadas e macros nunca são executadas | Testado |
| Exportações gravadas de forma atômica (arquivo temporário + `os.replace`) e validadas depois de escritas | Testado |
| Injeção de fórmula em CSV/XLSX exportado: células que começam com `= + - @ \t \r` (e as variantes de largura total) são prefixadas com `'` | Testado (`test_sanitize.py`) |
| Arquivo original nunca é alterado | Por design: abertura somente-leitura; hash sha256 registrado na importação |

## Rede e privacidade

- Nenhuma dependência de rede no motor. A varredura não encontrou `requests`, `urllib`, `http` nem `socket`.
- CSP do Tauri: `default-src 'self'`, `connect-src ipc: http://ipc.localhost`, sem `unsafe-eval`, `object-src 'none'`, `frame-ancestors 'none'`.
- A ponte de desenvolvimento escuta apenas em `127.0.0.1`. O app desktop não abre portas.
- Sem telemetria, anúncios ou rastreamento.

## Dados em repouso

- **SQLite não criptografado.** Isso está declarado na interface (Configurações → Privacidade) e na documentação.
- `localStorage` guarda só preferências não sensíveis: tema e barra lateral recolhida.
- Ambientes pessoal e de demonstração ficam em arquivos separados. "Restaurar demonstração" apaga somente `demo.sqlite3`, com verificação do nome e da pasta antes de apagar.

## Logs

- O motor registra apenas o **tipo** da exceção e a sequência `arquivo:linha:função` (`_safe_trace` em `protocol/server.py`). A mensagem da exceção nunca é registrada, porque pode conter dados. Também não vão para o log valores, conteúdo de células ou caminhos completos.
- O shell Rust registra apenas eventos de ciclo de vida. Remove caracteres de controle (contra injeção no log) e faz rotação em 5 MB × 3 arquivos.
- Não existe mascaramento de CPF/CNPJ: o desenho é **não registrar dados**, em vez de registrar e mascarar.

## Dependências (auditoria de 21/12/2026)

| Ferramenta | Resultado |
|---|---|
| `npm audit` (todas as dependências) | 0 vulnerabilidades |
| `pip-audit -r engine/requirements.txt` | nenhuma vulnerabilidade conhecida |
| Varredura de segredos (padrões de chave/token/senha, chaves privadas, CPF) | nenhuma ocorrência |

## Fora do escopo / não feito

- Assinatura de código: não há certificado. O instalador não é assinado e o projeto não finge assinatura.
- Criptografia do banco: não implementada, e o projeto não afirma o contrário.
- Credenciais: o app não armazena nenhuma. Se um recurso futuro exigir, usará o Gerenciador de Credenciais do Windows.
