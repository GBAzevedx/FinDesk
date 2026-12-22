# Arquitetura

## Visão de alto nível

```
┌──────────────────────────── Janela FinDesk (WebView2) ────────────────────────────┐
│ React 19 + TypeScript estrito                                                      │
│  features/* (telas) → services/engine/client.ts (call/cancel/progresso)            │
│                       └─ transport.ts: "tauri" | "dev-bridge" | "none"             │
└───────────────┬───────────────────────────────────────────────────────────────────┘
                │ IPC Tauri (invoke engine_call / evento engine://message)
┌───────────────▼──────────────── Shell Rust (src-tauri) ───────────────────────────┐
│ allowlist de métodos · tokens de arquivo (token→caminho) · diálogos nativos       │
│ arrastar-e-soltar · ciclo de vida do motor (start/restart/kill) · log com rotação │
└───────────────┬───────────────────────────────────────────────────────────────────┘
                │ stdin/stdout, JSON por linha (protocolo v1) — sem shell, sem rede
┌───────────────▼──────────────── Motor Python (engine/findesk) ────────────────────┐
│ protocol/server.py → methods.py (pydantic extra="forbid") → services/*            │
│ ingestion · reconciliation (puro) · reporting · storage (SQLite WAL)              │
└───────────────┬───────────────────────────────────────────────────────────────────┘
                ▼
   %LOCALAPPDATA%\dev.findesk.app\data\personal.sqlite3 | demo.sqlite3
```

### Por que essa divisão

- **Python para o domínio financeiro.** `Decimal`, `csv` e `openpyxl` são maduros para planilhas e dinheiro. O motor puro (`reconciliation/engine.py`) não faz E/S e é testado com propriedades (Hypothesis).
- **Rust como fronteira de confiança.** A interface é tratada como não confiável: só chama métodos da allowlist e nunca vê caminhos reais. O Rust decide qual executável roda; nenhum caminho vem da interface.
- **stdin/stdout em vez de HTTP local.** Nenhuma porta é aberta, e outro processo não consegue "falar" com o motor.

## Protocolo JSON-lines (v1)

Requisição (uma linha):

```json
{"v":1,"id":"r12","method":"recon.run","params":{...},"ws":"personal"}
```

| Mensagem do motor | Quando |
|---|---|
| `{"type":"ready","version","protocol":1}` | motor pronto (depois do pré-carregamento dos módulos nativos) |
| `{"type":"progress","id","done","total","stage"}` | operações longas |
| `{"type":"result","id","ok":true,"result":...}` | sucesso |
| `{"type":"result","id","ok":false,"error":{"code","message","details?"}}` | erro com mensagem amigável em pt-BR, sem stack trace |

Regras:
- **Métodos e validação.** Allowlist fechada (`METHODS` em `protocol/methods.py`), espelhada em `ALLOWED_METHODS` (`src-tauri/src/lib.rs`). Parâmetros validados por pydantic com `extra="forbid"`.
- **Concorrência.** No máximo 8 requisições pendentes e 2 workers. Ids duplicados em voo são recusados (`duplicate_id`). O id é liberado **antes** de a resposta ser enviada.
- **Controle.** `$cancel` (params.target) e `$shutdown`.
- **Guarda de ambiente.** Se `ws` não corresponde ao ambiente ativo, o motor recusa com `workspace_mismatch` (`details.active`). Exceções: `engine.info` e `workspace.set`. Cada requisição fica presa ao `WorkspaceView` capturado no despacho, de modo que uma troca de ambiente no meio de uma operação não mistura bancos.
- **Pré-carregamento.** `openpyxl`, `pypdf`, `reportlab` e `xlsxwriter` são importados na thread principal antes do `ready`. No Windows, importar módulos nativos numa thread de trabalho, enquanto a principal está bloqueada em `stdin`, causava deadlock. Há teste de regressão.

## Arquivos: tokens em vez de caminhos

1. O usuário escolhe um arquivo pelo diálogo nativo (ou arrasta para a janela).
2. O Rust gera um token UUID v4 e guarda `token → (caminho, Entrada|Saída)`.
3. A interface recebe `{token, name, size}` e chama, por exemplo, `dataset.import {file: token}`.
4. O Rust troca `file` por `path`. Tokens de saída só valem para `export.run`, e qualquer `path` enviado pela interface é recusado.
5. O motor revalida o arquivo: extensão, link simbólico ou ponto de nova análise, tamanho e limites.

No modo de desenvolvimento no navegador, `scripts/vite-engine-bridge.ts` faz o mesmo papel. Os uploads vão para uma pasta temporária e são referenciados por token. A ponte escuta apenas em `127.0.0.1`.

## Frontend

- Navegação por estado (`stores/ui.ts`): sem roteador e sem URLs com dados.
- `useEngineQuery`: chamadas com cancelamento, refeitas quando os dados mudam (`dataVersion`).
- Tabelas grandes usam `VirtualTable` (`@tanstack/react-virtual`); resultados são paginados de 500 em 500 pelo motor.
- Design system em `src/components/ui`: tokens CSS em `styles/index.css`, Radix para diálogos e menus.
- Gráfico de barras em SVG próprio, carregado sob demanda (sem biblioteca: compatível com `freezePrototype`).

## Estrutura de pastas

| Pasta | Conteúdo |
|---|---|
| `engine/findesk/core` | dinheiro, datas, cancelamento, erros tipados |
| `engine/findesk/ingestion` | leitura de CSV/XLSX com limites |
| `engine/findesk/reconciliation` | modelos e motor puro |
| `engine/findesk/services` | casos de uso (datasets, recon, dashboard, workspace) |
| `engine/findesk/reporting` | XLSX/PDF/CSV, gravação atômica |
| `engine/findesk/security` | validação de caminhos, sanitização de texto e log |
| `engine/findesk/demo` | gerador de dados fictícios |
| `src/features/*` | uma pasta por tela |
| `src-tauri/src` | `lib.rs` (comandos), `engine.rs` (processo), `files.rs` (tokens), `logging.rs` |

Decisões e alternativas descartadas: [DECISIONS.md](DECISIONS.md).
