# Como desenvolver um módulo do FinDesk

Guia para quem adiciona ou altera um módulo (Planilhas, Documentos, Transações, Despesas, Benefícios, Backup, Automações, Conciliação). Leia junto com o [CLAUDE.md](../CLAUDE.md), cujas regras continuam valendo.

## Regras que não mudam

- **Dinheiro:** centavos `int` no motor (`findesk/core/money.py`: `parse_money`, `format_brl`…) e `number` inteiro no frontend (`src/utils/format.ts`: `formatCents`, `parseCentsInput`). Nunca `float` para dinheiro. Arredondamento sempre explícito (`ROUND_HALF_UP` do `Decimal`) e documentado.
- **Nada ambíguo é convertido em silêncio.** Datas com ano de 2 dígitos, `mm/dd` e valores `1.234` sem estilo definido viram aviso ou exigem escolha do usuário (`findesk/core/dates.py`, `money.py`).
- **Originais nunca são alterados.** Toda saída é um arquivo **novo**:
  - em pasta escolhida pelo usuário: `security/paths.py::unique_output_path`, que nunca sobrescreve;
  - ou em caminho escolhido no diálogo de salvar (`validate_output_path`).
  - Grave sempre com `reporting/atomic.py::atomic_write`: arquivo temporário, validação reabrindo o arquivo e `os.replace`.
- **Sem execução arbitrária:** nada de `eval`, `exec`, `shell=True` nem `subprocess` com entrada do usuário. Fórmulas de planilhas nunca são avaliadas. Conteúdo exportado que comece com `= + - @` passa por `security/sanitize.py`.
- **Sem rede.** Nenhum módulo abre conexões (só a camada de IA fala com o Ollama em 127.0.0.1).
- **Logs sem dados sensíveis:** sem valores, CPF/CNPJ completos, caminhos completos ou conteúdo de documentos. Use `display_name()` para nomes de arquivo.
- **Interface pt-BR.** Mensagens de erro curtas, sem stack trace. `alert`, `confirm` e `prompt` nativos são proibidos (ESLint); use `components/ui/Dialog`.
- **Status honestos:** nunca dizer que algo foi testado sem ter sido.

## Arquivos de cada módulo (um dono por arquivo)

| Camada | Onde | Observação |
|---|---|---|
| Métodos do protocolo | `engine/findesk/protocol/m_<modulo>.py` → `METHODS: dict[str, Method]` | Cada chave fica numa linha que começa com 4 espaços e aspas: `    "modulo.acao": Method(...)`. O teste do Rust e a ponte leem essas linhas |
| Allowlist do shell | `src-tauri/src/allow/<modulo>.rs` → `pub const METHODS: &[&str]` | Os mesmos nomes do Python. O teste `allowlist_matches_python_methods_file` falha se divergir |
| Esquema SQLite | `engine/findesk/storage/mNNN_<modulo>.py` → `SQL = """…"""` | Números reservados: 4 sheets · 5 finance · 6 transactions · 7 documents · 8 backup · 9 automations · 10 recon. Tabelas com prefixo do módulo, dinheiro em `INTEGER` (centavos), `FOREIGN KEY` explícitas, índices para os filtros usados. Atualize `docs/DATABASE.md` |
| Lógica | `engine/findesk/<modulo>/…` ou `engine/findesk/services/<modulo>.py` | Funções puras sempre que possível, testáveis sem banco |
| Testes do motor | `engine/tests/test_<modulo>*.py` | pytest; dados **sintéticos** gerados no próprio teste (`tmp_path`) |
| Tela | `src/features/<modulo>/` (página default export em `<Modulo>Page.tsx`) | A rota já existe em `src/app/routes.ts` com `hidden: true`; o coordenador remove o `hidden` depois da validação visual |
| Testes do frontend | `src/features/<modulo>/*.test.ts(x)` | Vitest (jsdom não está configurado: teste lógica pura e componentes renderizados com `react-dom/server` como em `Markdown.test.tsx`) |

Arquivos **compartilhados** só são alterados pelo coordenador:
- `protocol/methods.py`, `storage/db.py`, `src-tauri/src/lib.rs`, `allow/mod.rs`;
- `src/app/*`, `src/stores/ui.ts`, `src/components/**`, `src/services/engine/*`;
- `scripts/vite-engine-bridge.ts`;
- `package.json` e `requirements*.txt`.

Componentes genéricos novos ficam dentro da pasta do módulo.

## Esqueleto de um método

```python
# engine/findesk/protocol/m_exemplo.py
from __future__ import annotations

from typing import Any

from pydantic import Field

from findesk.core.cancel import Progress
from findesk.protocol.base import Method, _P, path_field, paths_field
from findesk.services.workspace import WorkspaceView


class ConsolidarParams(_P):
    paths: list[str] = paths_field()          # vem de `files: [tokens]`, preenchido pelo Rust/ponte
    out_dir_path: str = path_field()          # vem de `out_dir: token`
    remover_duplicados: bool = False


def _consolidar(ws: WorkspaceView, p: ConsolidarParams, prog: Progress) -> dict[str, Any]:
    ...  # validar com security.paths.validate_input_files / validate_directory
    prog.update("Lendo arquivos", i, total)   # progresso
    prog.token.check()                         # cancelamento (lança CancelledError)
    return {...}                               # só tipos JSON; dinheiro em centavos int


METHODS: dict[str, Method] = {
    "exemplo.consolidar": Method(ConsolidarParams, _consolidar, long_running=True),
}
```

- `long_running=True` roda em thread do motor com progresso e cancelamento (`$cancel`). No frontend, chame com `call(method, params, { timeoutMs: 30 * 60_000, onProgress })`.
- Erros: lance `ValidationError`, `FileAccessError`, `NotFoundError`, `ConflictError` ou `LimitExceededError` (`core/errors.py`) com mensagem em pt-BR e `code`.
- Operações que gravam: registre com `log_operation_start` e `log_operation_end` (`services/workspace.py`). Elas aparecem no Histórico.
- Banco: `ws.db()` → `Database` com `query`, `query_one` e `transaction()`. SQL sempre parametrizado.

## Arquivos e pastas: tokens

A interface **nunca** envia caminhos. Ela recebe tokens das funções do transporte (`src/services/engine/transport.ts`, via `getTransport()`):

| Interface envia | Motor recebe | Como obter o token |
|---|---|---|
| `file: token` | `path` | `pickInputFiles()` (planilhas), `pickSourceFiles(filtro, múltiplos)`, arrastar e soltar |
| `files: [tokens]` | `paths: [...]` | idem (até 200) |
| `out_file: token` | `out_path` | `pickOutputFile(nome, "xlsx" \| "pdf" \| "csv" \| "zip")` |
| `out_dir: token` | `out_dir_path` | `pickDirectory("output")` — pasta onde o motor cria arquivos novos |
| `folder: token` | `folder_path` | `pickDirectory("folder")` — pasta autorizada para leitura (**só no app desktop**; `transport.supportsFolders`) |

- **No navegador de desenvolvimento**, `pickDirectory("output")` cria uma pasta temporária. Os arquivos gravados nela são baixados com `transport.downloadFromDirUrl(token, nome)`; no desktop, essa função devolve `null` e o arquivo já está na pasta escolhida. Devolva sempre os nomes dos arquivos criados no resultado do método.
- Filtros de `pickSourceFiles`: `sheets`, `pdf`, `images`, `pdf_images`, `any`.
- O motor revalida tudo: extensão por operação, link simbólico ou ponto de nova análise, tamanho e repetidos (`validate_input_files`).

## Interface

- Componentes existentes:
  - `Button`, `Card`, `Dialog`, `Field`, `Badge` e `Kpi`;
  - `States` (vazio, erro, carregando), `Tooltip`, `Toaster` (`toast`) e `Markdown`;
  - `VirtualTable` para listas grandes.
- Consultas: `useEngineQuery(method, params)`, que recarrega quando os dados mudam. Ações: `call(...)`. Depois de gravar, chame `useUi.getState().bumpData()`: as consultas recarregam sozinhas.
- Visual: tokens do Tailwind do projeto (`bg-surface`, `text-muted`, `border-border`, `text-primary`…), verde esmeralda, temas claro e escuro, ícones `lucide-react` e nenhum emoji.
  - Valores monetários alinhados à direita, com `tabular-nums`.
  - Datas e identificadores com `whitespace-nowrap`.
- Fluxo de toda transformação: selecionar → configurar → **prévia** (originais × resultado, modificados, duplicados, rejeitados, avisos) → executar → validar → exportar.
- Acessibilidade: rótulos em todos os campos, navegação por teclado e foco visível.

## Verificação antes de entregar

```powershell
engine\.venv\Scripts\python -m pytest engine\tests -q -o addopts=""
engine\.venv\Scripts\python -m ruff check engine; engine\.venv\Scripts\python -m mypy engine\findesk
npm run typecheck; npm run lint; npx vitest run
```

O Rust (`cargo test`) é compilado pelo coordenador. Não rode `cargo`, `npm run dev`, `tauri build` nem servidores.
