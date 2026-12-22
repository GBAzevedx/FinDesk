# Banco de dados

SQLite, **um arquivo por ambiente**: `personal.sqlite3` e `demo.sqlite3`. Os dois ficam na pasta de dados do app (`%LOCALAPPDATA%\dev.findesk.app\data` no desktop). Configuração:
- modo WAL;
- `foreign_keys=ON`;
- migrações controladas por `PRAGMA user_version` (`engine/findesk/storage/db.py`).

> O banco **não é criptografado**. A proteção depende da conta do Windows e, se houver, do BitLocker.

## Tabelas (migrações 1–3)

| Tabela | Finalidade | Observações |
|---|---|---|
| `datasets` | uma planilha importada | `sha256` do arquivo original, `columns_json`, `encoding`, `delimiter`, `sheet`, `header_row`, `warnings_json`. O arquivo original nunca é alterado nem copiado para o banco. |
| `dataset_rows` | linhas importadas | `WITHOUT ROWID`, chave `(dataset_id, row_index)`; `data_json` guarda as células como texto ou valores serializados. |
| `recon_runs` | uma execução de conciliação | `config_json` completo; `fingerprint` **único** (sha256 da configuração sem nome nem ids, dos hashes dos dois arquivos de origem e da versão do algoritmo) torna a execução idempotente; `summary_json` com totais por situação. |
| `recon_groups` | um grupo de resultado | `computed_status` (do motor, imutável) × `status` (atual, após decisões); valores em **centavos inteiros** (`expected_cents`, `actual_cents`, `difference_cents`). |
| `recon_decisions` | trilha de auditoria | **somente inserção**: os gatilhos `recon_decisions_no_update` (migração 1) e `recon_decisions_no_delete` (migração 2) abortam `UPDATE` e `DELETE`, inclusive a exclusão em cascata de uma execução que já tenha decisões; justificativa obrigatória. |
| `operations` | histórico (importação, conciliação, decisão, exportação, demonstração) | `status` em `running/completed/failed/cancelled/interrupted`; execuções interrompidas por queda são marcadas como `interrupted` na abertura. |
| `exports` | relatórios gerados | nome do arquivo (não o caminho completo), `sha256`, tamanho. |
| `settings` | chave/valor | sem segredos. |
| `ai_conversations` | conversa do Assistente IA (migração 3) | `title`, `context_json` (ids de planilha/conciliação/documentos vinculados), `summary` + `summarized_upto` (resumo das mensagens antigas fora da janela). Fica no banco **do ambiente**: demonstração e pessoal não se misturam. |
| `ai_messages` | mensagens (migração 3) | `role` ∈ `user/assistant` e `status` ∈ `complete/stopped/truncated` (CHECK); `stats_json` com métricas reais do Ollama, fontes e avisos; `ON DELETE CASCADE` a partir da conversa. Não é gravada quando "Salvar histórico" está desligado. |
| `ai_documents` | documento anexado ao assistente (migração 3) | nome do arquivo (não o caminho), tipo, `meta_json` (páginas, avisos), contagens. O arquivo original não é copiado nem alterado. |
| `ai_doc_chunks` | trechos indexados (migração 3) | chave `(document_id, seq)`, `location` ("página 2", "linhas 1–15"), `text`; `ON DELETE CASCADE`. |

Índices: `ix_groups_status(run_id, status)`, `ix_groups_key(run_id, match_key)`, `ix_operations_started(started_at)`, `ai_messages_conversation(conversation_id, id)`.

"Limpar histórico" (Configurações → Inteligência Artificial) apaga `ai_conversations`/`ai_messages` do ambiente ativo e executa `VACUUM`. As configurações da IA não ficam no banco: ficam em `ai_settings.json` na pasta de dados (gravação atômica), porque valem para os dois ambientes.

## Datas e horas

Datas e horas de sistema são gravadas em **UTC ISO 8601** (`2026-12-21T23:41:05+00:00`). A Visão geral converte os períodos ("hoje", "30 dias") para **dias locais**, usando o deslocamento de fuso enviado pela interface (`tz_offset_minutes`). Datas de negócio (data do pagamento, data do repasse) são guardadas como `aaaa-mm-dd`, sem fuso.

## Migrações

- Nunca edite uma migração existente; acrescente `(n+1, sql)` em `MIGRATIONS`.
- Cada migração roda dentro de uma transação. Se falhar, o `user_version` não avança.
- Um banco com `user_version` maior que o suportado é recusado: o motor não tenta "rebaixar" o esquema.

## Backup

Por enquanto é manual. Feche o FinDesk e copie a pasta `data`. Um backup/restauração pela interface está no [ROADMAP](ROADMAP.md).
