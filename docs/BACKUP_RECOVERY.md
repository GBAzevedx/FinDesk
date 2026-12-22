# Backup e recuperação

Central de backups do FinDesk (Configurações → Backup e restauração). Código em `engine/findesk/backup/`, métodos em `engine/findesk/protocol/m_backup.py` (espelhados em `src-tauri/src/allow/backup.rs`), interface em `src/features/settings/BackupSection.tsx`.

> O banco **não é criptografado**, e os backups também não. Um backup tem os mesmos dados do banco: proteja a pasta de destino como protegeria a pasta de dados. Ver "Criptografia do banco: avaliação" no fim.

## O que a central faz

| Recurso | Como funciona |
|---|---|
| Backup manual | "Criar backup agora". Inclui os ambientes que existem (pessoal e, se houver, demonstração). |
| Backup automático | **Desligado por padrão.** Só roda com o FinDesk aberto: ao abrir o app (primeira abertura de um banco no processo do motor; no máximo um por hora) e, se escolhido, a cada 6 h, 12 h, 24 h, 3 dias ou 7 dias, por um temporizador **dentro do motor**. Não cria tarefa agendada do Windows nem inicia com o Windows. Se o app ficar fechado, o próximo backup acontece na abertura. A interface informa isso. |
| Destino | Padrão: `<pasta de dados>\backups\snapshots`. Ou uma pasta escolhida pelo usuário (diálogo nativo → token `out_dir` → `out_dir_path`). O caminho escolhido fica em `backup_settings.json` para os automáticos. Se a pasta sumir (HD externo desconectado), o erro é claro (`backup_dir_unavailable`), nada trava e **nenhuma pasta é criada em outro lugar**. |
| Lista | Data, tipo (manual, automático, segurança), ambientes, tamanho, versão do app e do esquema, estado da verificação. |
| Verificação | sha256 e tamanho de cada item contra o manifesto, digest do manifesto, itens fora do manifesto, e `PRAGMA integrity_check` numa cópia temporária extraída. |
| Restauração | Ambiente por ambiente, com confirmação explícita no Dialog do projeto, backup de segurança automático e rollback. |
| Retenção | Mantém os N mais recentes (manual + automático) **por pasta**; backups de segurança: os 5 mais recentes, à parte. Só apaga arquivos com nome de backup do FinDesk **e** manifesto válido do FinDesk. |
| Espaço | Espaço usado pelos backups e espaço livre no disco de destino. |

## Formato

Um arquivo `.zip` por backup, chamado `findesk-backup-AAAAMMDDTHHMMSSZ-<tipo>[-n].zip` (UTC):

```
manifest.json
databases/personal.sqlite3       instantâneo consistente
databases/demo.sqlite3           (se o ambiente existir)
settings/ai_settings.json        (se existir)
files/receipts/...               (se a pasta data/receipts existir; outro módulo pode criá-la)
```

`manifest.json`:

```json
{
  "format": "findesk-backup",
  "format_version": 1,
  "app_version": "0.1.0",
  "schema_version": 3,
  "created_at": "2026-12-22T14:05:00+00:00",
  "created_ns": 1797948300000000000,
  "kind": "manual",
  "workspaces": { "personal": { "schema_version": 3, "size": 4096 } },
  "contents": { "ai_settings": true, "receipts": 0 },
  "items": [{ "name": "databases/personal.sqlite3", "sha256": "…", "size": 4096 }],
  "items_digest": "sha256 da lista de itens"
}
```

O manifesto **não** tem caminhos pessoais, nomes de usuário, valores nem conteúdo: só nomes internos, tamanhos, hashes, versões e contagens. Também ficam **fora** do backup: logs, `backup_settings.json` (tem o caminho escolhido), os backups de migração (`backups/*.bak`) e os modelos do Ollama.

O `items_digest` detecta edição acidental do manifesto. **Não é assinatura**: quem altera o zip de propósito consegue recalcular os hashes.

## Consistência com WAL

O banco roda em modo WAL: transações recentes podem estar só no `-wal`. Copiar o arquivo `.sqlite3` em uso daria um backup incompleto ou corrompido. Por isso o FinDesk **nunca** copia o arquivo do banco:

- `Database.backup_to()` (`storage/db.py`) usa a API de backup online do SQLite (`sqlite3.Connection.backup`) pela própria conexão do motor. Ela lê as páginas como a conexão as vê, incluindo o que ainda está no WAL.
- O lock da conexão fica preso durante a cópia. Nenhuma gravação deste processo entra no meio, então o resultado é um instantâneo de um ponto no tempo. As consultas esperam alguns instantes; os bancos do FinDesk são pequenos.
- A cópia sai com `journal_mode=DELETE`: um arquivo único, sem `-wal` nem `-shm`.
- Antes de entrar no zip, o instantâneo passa por `PRAGMA integrity_check`. Se o banco atual estiver corrompido, o backup é cancelado (`source_corrupted`). Um backup "bom" de um banco ruim não é criado.

O teste `test_backup_while_writing_in_wal_contains_recent_data` grava 300 linhas, confirma que o `-wal` tem dados sem checkpoint, mantém uma thread gravando durante o backup e confere que as linhas estão no backup e que a verificação passa.

## Gravação do backup

1. Confere o espaço livre no destino e na pasta de dados (estimativa + 50 MB; senão, `disk_full` com o espaço necessário).
2. Cria os instantâneos numa pasta temporária `backups/.staging-*` da pasta de dados.
3. Grava o zip como `.<nome>.<hex>.tmp` no destino. O sha256 é calculado sobre os bytes efetivamente gravados.
4. Reabre o zip: `testzip`, manifesto e hash de cada item.
5. Só então renomeia com `os.replace` para o nome final.
6. Aplica a retenção.

Em qualquer falha o temporário é apagado e nada existente é alterado. Temporários deixados por uma queda são removidos no próximo backup na mesma pasta, só os que seguem o padrão do FinDesk.

O fluxo segue o `reporting/atomic.py` (temporário, validação reabrindo, `os.replace`), mas foi reimplementado em streaming: `atomic_write` lê o arquivo inteiro na memória para calcular o hash, e um backup com comprovantes pode ser grande.

Erros que o usuário vê:

| Código | Mensagem |
|---|---|
| `backup_dir_unavailable` | a pasta escolhida não está disponível (disco externo) |
| `disk_full` | espaço insuficiente (antes de gravar, ou ENOSPC/WinError 112 durante a gravação) |
| `file_locked` | arquivo bloqueado por outro programa (WinError 32/33) |
| `permission_denied` | sem permissão de gravação |
| `backup_busy` | já existe um backup ou restauração em andamento |
| `nothing_to_backup` | ainda não há dados |

Comprovantes bloqueados por outro programa ficam de fora, com aviso no resultado. Falha num banco ou nas configurações interrompe o backup.

## Restauração e rollback

`backup/restore.py`:

1. **Extrai e valida** numa pasta temporária (`backups/.staging-*`). Confere manifesto, sha256, tamanho, `integrity_check` e versão do esquema de cada banco escolhido.
   - Banco de esquema **mais novo** que o do app: recusado (`backup_newer_schema`).
   - Banco **mais antigo**: aceito e migrado normalmente ao reabrir; a migração também faz o seu `.bak`.
   - Backup adulterado: recusado (`backup_invalid`) antes de qualquer alteração.
2. **Reserva os ambientes afetados.** `WorkspaceManager.exclusive()`: outras requisições que tentarem abrir esses bancos recebem `restore_in_progress`, e o outro ambiente segue livre. A restauração é recusada se houver operação em andamento no ambiente (`operations` ou `recon_runs` com `status='running'`; código `operation_in_progress`).
3. **Backup de segurança** do estado atual dos ambientes afetados (tipo "segurança", na pasta padrão). Se falhar, nada é alterado.
4. **Troca.** Fecha as conexões e grava o diário `backups/restore-journal.json`. Move os originais (`.sqlite3`, `-wal`, `-shm`) para `<staging>/rollback/` e coloca os bancos restaurados com `os.replace` (mesmo volume).
5. **Reabre e confere**: `integrity_check` e versão do esquema igual à do app, depois de migrar.
6. Sucesso: o diário recebe `committed: true` e depois é apagado com a pasta temporária. A operação "Backup restaurado" entra no histórico do próprio ambiente restaurado.
7. **Qualquer falha nos passos 4–5** fecha as conexões, devolve os originais, reabre o estado anterior e informa `restore_failed` ("O estado anterior foi mantido.").

O comportamento por item:

- **Ambientes:** restaurar só um ambiente é permitido. Restaurar a demonstração não fecha, não lê para o backup de segurança e não altera nenhum arquivo do ambiente pessoal, e vice-versa. O teste compara hash e data de modificação dos arquivos pessoais.
- **Configurações da IA** (`ai_settings.json`): só com a opção marcada. Entram no mesmo diário e rollback.
- **Comprovantes:** só com a opção marcada, e **apenas acrescenta** os arquivos ausentes. Nunca sobrescreve nem apaga arquivos atuais.

### Queda no meio (recuperação de operações interrompidas)

- `WorkspaceManager.__init__` chama `backup/journal.py::recover_interrupted_restore` **antes de abrir qualquer banco**.
  - Diário sem `committed`: os originais voltam de `rollback/`; um ambiente que não existia antes perde o arquivo restaurado.
  - Diário com `committed`: só limpeza.
  - Depois disso, as pastas `.staging-*` restantes são apagadas.
- O diário é gravado de forma atômica (temporário + `fsync` + `os.replace`). Se mesmo assim ficar ilegível, nada é movido e a pasta temporária com os originais **não** é apagada. Recuperação manual: com o FinDesk fechado, copie `backups\.staging-*\rollback\*.sqlite3` de volta para a pasta de dados.
- Backups interrompidos não deixam nada além do temporário do zip (removido depois) e da pasta temporária (removida na abertura). Os originais nunca são alterados por um backup.
- O `_recover_interrupted` do `Database`, que já existia, continua marcando como `interrupted` as operações que estavam `running`. Um backup nunca grava uma operação `running` antes do instantâneo: o histórico do backup manual é registrado só depois de concluído.

## Preferências

`backup_settings.json` na pasta de dados guarda `auto_enabled`, `on_open`, `interval_hours`, `retention`, `destination`, `custom_dir` e o estado (último resultado, último automático, última restauração e verificações por arquivo, invalidadas se o tamanho ou a data do arquivo mudarem).

Por que não usar a tabela `settings`: as preferências valem para os dois ambientes e não podem voltar no tempo quando um banco antigo é restaurado. É o mesmo padrão de `ai_settings.json`. Não há migração de esquema (a migração 8 continua vazia e reservada).

## Métodos do protocolo

| Método | Parâmetros | Observação |
|---|---|---|
| `backup.status` | — | estado, destino, espaço, preferências, ambientes |
| `backup.list` | — | backups da pasta padrão e da escolhida |
| `backup.create` | `workspaces?` | longo; progresso e cancelamento |
| `backup.verify` | `location`, `name` | longo |
| `backup.restore` | `location`, `name`, `workspaces`, `restore_files`, `restore_settings`, `confirm: true` | longo; sem `confirm` → `confirmation_required` |
| `backup.settings.update` | `auto_enabled?`, `on_open?`, `interval_hours?`, `retention?`, `destination?`, `out_dir` (token) | |

A interface nunca envia caminhos. Um backup é identificado por `location` (`default`/`custom`) e pelo nome, revalidado pelo motor contra o padrão de nome. Links simbólicos e pontos de nova análise são recusados. Entradas do zip com `..`, caminho absoluto, unidade ou barra invertida são recusadas (`archive.safe_member`).

## Testes executados

`engine/tests/test_backup.py` (27 testes) e `engine/tests/test_backup_protocol.py` (1 teste, motor real como processo filho). Tudo em `tmp_path` com bancos sintéticos:

- backup com o banco aberto e gravando em WAL (dados recentes presentes, verificação ok, manifesto sem caminhos);
- inclusão de `ai_settings.json` e comprovantes; logs e `backup_settings.json` ficam de fora;
- verificação detecta: conteúdo trocado (sha divergente), zip com bytes corrompidos (inclusive `zlib.error`), banco corrompido com manifesto recalculado (`integrity_check`), manifesto editado (digest), item fora do manifesto; restaurar backup adulterado é recusado sem alterar nada;
- nomes de entrada com travessia de pasta são recusados, inclusive na restauração;
- restauração completa com conferência dos dados, backup de segurança com o estado anterior e histórico;
- rollback quando a conferência falha depois da troca, e quando a troca do segundo banco falha no meio (arquivo em uso simulado);
- recusa de banco de esquema mais novo; banco de esquema antigo é migrado;
- recusa com operação em andamento; bloqueio de outras threads durante a restauração;
- restaurar a demonstração não toca o pessoal (hash e data de modificação iguais, conexão não fechada);
- configurações e comprovantes opcionais e não destrutivos;
- recuperação na abertura de restauração interrompida (rollback) e de diário já confirmado (só limpeza);
- retenção apaga só backups do FinDesk (preserva `.txt`, zip de outro programa, arquivo com o mesmo padrão de nome mas sem manifesto); segurança mantida à parte (5);
- destino inexistente (HD desconectado) com erro claro e sem criar pasta; disco cheio simulado (`shutil.disk_usage`) e ENOSPC durante a gravação;
- regras do automático, intervalo respeitado, falha registrada sem travar, e backup ao abrir o app pela thread real.

Última execução (22/12/2026):
- testes do backup: 28 aprovados;
- suíte inteira do motor: 383 aprovados e 5 ignorados (os opcionais da IA real);
- `ruff check engine` sem erros;
- `mypy` estrito executado de `engine\` (config do `pyproject.toml`) sem erros em 98 arquivos;
- `npm run typecheck`, `npm run lint` e `npx vitest run` (56 testes) sem erros.

## Limitações

- O backup **não é criptografado** (o banco também não).
- Durante o instantâneo, as consultas do motor esperam a cópia terminar (lock da conexão).
- A detecção de "operação em andamento" usa as tabelas `operations` e `recon_runs`. Uma requisição longa que não registra operação e já tinha a conexão aberta (ex.: uma resposta do assistente sendo gerada) pode falhar ao gravar no fim, se o mesmo ambiente for restaurado nesse instante. Ela recebe erro e não corrompe nada. Recomendação ao coordenador: o servidor expor as requisições longas em andamento por ambiente (ver relatório).
- A restauração de um backup externo (arquivo fora das pastas conhecidas) não está disponível: só backups da pasta padrão ou da pasta escolhida.
- O backup automático depende do app aberto, por decisão: sem tarefas do Windows.
- Testado somente com bancos sintéticos pequenos; não há medição de desempenho com bancos grandes.
- Interface: verificada por `typecheck`/`lint`; **não** validada visualmente nesta fase.

## Criptografia do banco: avaliação

**Situação atual:** o banco SQLite e os backups **não são criptografados**. A proteção depende da conta do Windows e, se houver, do BitLocker. Nada nesta fase muda isso.

### O que SQLCipher + DPAPI/Credential Manager exigiria

1. **Biblioteca.**
   - O `sqlite3` da biblioteca padrão não cifra. Seria preciso o `sqlcipher3`, ou `sqlcipher3-binary` com wheels para Windows, ou compilar o SQLCipher (OpenSSL ou LibTomCrypt) e empacotá-lo no sidecar (PyInstaller).
   - Impacto: dependência nativa nova no build, atualizações de segurança do OpenSSL e licença BSD do SQLCipher (requer aviso).
   - A API de backup online e o `VACUUM INTO` funcionam entre bancos SQLCipher, inclusive com o `sqlcipher_export`.
2. **Chave.**
   - Uma chave aleatória de 256 bits por instalação. Ela é protegida pelo **DPAPI** do usuário (`CryptProtectData`, via `pywin32` ou `ctypes`) e guardada num arquivo ao lado dos dados, ou no **Credential Manager** (`keyring`/`win32cred`).
   - O DPAPI amarra a chave à conta do Windows: protege contra cópia do arquivo para outra máquina ou conta, mas não contra quem já usa a conta.
   - A chave nunca vai para logs, para o manifesto nem para a interface.
3. **Recuperação da chave.**
   - Se o perfil do Windows for perdido (formatação, senha redefinida por administrador), o DPAPI deixa de abrir a chave e **os dados ficam irrecuperáveis**.
   - Seria obrigatória uma **chave de recuperação** exibida uma vez ao ativar (para imprimir ou guardar), com confirmação e um teste de recuperação.
4. **Backup protegido.**
   - Hoje o zip tem bancos abertos. Com SQLCipher, os bancos dentro do zip ficariam cifrados com a chave da instalação.
   - Para restaurar em outra máquina, o backup precisaria levar a chave cifrada por uma senha do usuário (Argon2id + AES-GCM) ou exigir a chave de recuperação.
   - O manifesto continuaria sem segredos; o `integrity_check` da verificação passaria a exigir a chave.
5. **Migração com rollback.**
   - Uma migração única de "banco aberto → cifrado": `ATTACH ... KEY` e `sqlcipher_export`, ou backup online para um arquivo novo cifrado.
   - Depois, `integrity_check` e contagem de linhas, troca com `os.replace` usando o mesmo diário e rollback desta fase, e o original guardado num backup de segurança até a confirmação.
   - Precisa ser opcional e reversível (decifrar de volta) e testada com queda no meio.
6. **macOS no futuro.**
   - DPAPI e Credential Manager são do Windows. No macOS o equivalente é o **Keychain** (`keyring` cobre os dois).
   - A camada de chave precisa ser uma interface com implementações por sistema. O formato do banco (SQLCipher) é portátil.

### Recomendação (plano, não implementado)

1. **Agora:** manter como está e declarar com clareza, na interface e nesta documentação, que banco e backups não são cifrados. Recomendar BitLocker e uma pasta de destino protegida.
2. **Fase A — cifrar só os backups.**
   - Opcional: um zip cifrado com senha do usuário (Argon2id + AES-256-GCM), sem dependência nativa nova (`cryptography`).
   - Resolve o risco mais comum (HD externo perdido) sem risco de travar o app.
3. **Fase B — SQLCipher opcional.**
   - Com a camada de chave (DPAPI/Credential Manager; Keychain no futuro), chave de recuperação obrigatória, migração com rollback e testes de queda.
   - Só depois de avaliar o empacotamento do `sqlcipher3` no build do sidecar e com autorização do proprietário.

Nada disso foi instalado ou implementado.
