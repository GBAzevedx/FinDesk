# Central de automações

Os fluxos repetem tarefas sem programação.
- **Só rodam com o FinDesk aberto.** Nenhuma tarefa é registrada no Agendador do Windows e o app não inicia com o Windows.
- **Nunca alteram arquivos originais:** toda saída é um arquivo novo.

## Gatilhos

| Gatilho | Como funciona |
|---|---|
| Manual | Botão "Executar agora". Se o fluxo tem pasta de entrada, lê os arquivos dela. |
| Agendado | A cada 15 min a 7 dias, ou todo dia num horário fixo. Se o app estava fechado no horário, roda **uma vez** na próxima abertura. Não acumula execuções perdidas. |
| Arquivo novo na pasta | Pasta escolhida no diálogo do Windows, só no app desktop. Vale para os tipos de arquivo marcados e para subpastas até 3 níveis, se a opção estiver ligada. |
| Após outro fluxo | Roda quando o fluxo anterior termina com sucesso e recebe os mesmos arquivos de entrada. Encadeamento de até 3 níveis. |

O app verifica agendas e pastas a cada 30 s (`automations.tick`, por `useAutomationTicker`).

## Proteções

- **Laços:** um fluxo não pode, direta ou indiretamente, disparar a si mesmo (`chain_has_cycle`).
- **Reprocessar a própria saída:** a pasta de saída não pode ser a pasta vigiada nem ficar dentro dela (`check_folders`). A varredura também ignora a pasta de saída.
- **Arquivos incompletos:**
  - um arquivo só é processado depois de ficar sem mudar de tamanho e data pelo tempo de estabilidade (5–600 s, padrão 10 s);
  - temporários são ignorados (`~$`, `.~lock.`, `.tmp`, `.part`, `.crdownload` etc.), assim como arquivos vazios.
- **Cada arquivo é processado uma única vez**, controlado por `automation_files` (caminho relativo, tamanho e `mtime`). Ao criar um fluxo de pasta, os arquivos que já estavam lá são ignorados, a menos que a opção para processá-los esteja marcada.
- **Links e pontos de nova análise** não são seguidos.
- **Limites:**
  - 12 passos por fluxo e 200 arquivos por execução;
  - 12 execuções automáticas por hora por fluxo;
  - uma execução por vez de cada fluxo.
- **Só operações liberadas** (`AUTOMATABLE`): as que gravam arquivos novos ou dados do ambiente. Nenhuma move, renomeia ou apaga arquivos do usuário.
- **Caminhos nunca são digitados:**
  - os parâmetros de caminho só aceitam os marcadores `$file`, `$files`, `$out_dir` e `$out_file:<modelo>`, resolvidos no motor;
  - as pastas vêm de tokens do diálogo do Windows.
- **Pasta indisponível** (disco desconectado): o fluxo fica em espera e a tela mostra "Pasta indisponível".
- **Queda no meio de uma execução:** na abertura seguinte, a execução é marcada como `interrupted`.

## Modelos

| Modelo | Gatilho | Operação | Situação |
|---|---|---|---|
| Importar planilhas que chegarem numa pasta | pasta (.csv, .tsv, .xlsx) | `dataset.import` por arquivo | Testado |
| Converter CSV em Excel ao chegar | pasta (.csv, .tsv) | `sheets.convert` | Testado |
| Unir os PDFs que chegarem | pasta (.pdf) | `documents.pdf.merge` | Testado |
| Transformar fotos de comprovantes em PDF | pasta (.png, .jpg, .jpeg) | `documents.images.to_pdf` por arquivo | Testado |
| Organizar arquivos por mês | pasta | `documents.files.organize` (copia; nunca move) | Testado |
| Procurar duplicados toda semana | agendado (7 dias) | `documents.files.duplicates` (só informa) | Testado |
| Backup diário | agendado (18:00) | `backup.create` | Testado |
| Conciliar depois de importar | pasta (.csv, .tsv, .xlsx) | `dataset.import` por arquivo, depois `recon.rerun` | Testado; editor validado na tela |

### Conciliar depois de importar

- No editor, o usuário escolhe a **conciliação de referência** (só as concluídas) e qual fonte a planilha nova substitui: "Fonte de referência" ou "Fonte de confirmação", os mesmos nomes do assistente de conciliação. Sem isso, o fluxo não é salvo (`no_base_run`).
- `recon.rerun` reaproveita a configuração da conciliação de referência: estratégia, mapeamento de colunas, regra de taxa e tolerâncias. Só troca o conjunto de um lado. A outra fonte continua a mesma.
- Antes de conciliar, confere se a planilha nova tem as colunas mapeadas. Se faltar alguma, a execução falha com a lista das colunas, e nenhuma conciliação é criada (`rerun_missing_columns`).
- Cada arquivo gera uma conciliação nova, com nome "‹referência› · ‹planilha›". A conciliação de referência e suas decisões não mudam.
- Até 20 planilhas por execução.

`engine/tests/test_automation_templates.py` roda cada modelo de ponta a ponta com arquivos sintéticos. O teste confere três coisas:
- a saída existe na pasta de saída;
- os originais mantêm o mesmo sha256;
- nenhum arquivo novo aparece na pasta de entrada.

## Banco (migração 9)

- `automation_flows`: o gatilho (`trigger_json`), os passos (`steps_json`), as pastas e `after_flow_id`.
- `automation_runs`: situação, passos concluídos, quantidade de arquivos, detalhe por passo e erro.
- `automation_files`: os arquivos já vistos e processados.

O detalhe de cada passo guarda só contagens e nomes de arquivos de saída, nunca caminhos completos.

## Métodos

`automations.list`, `.get`, `.save`, `.delete`, `.set_enabled`, `.run` (longo), `.tick` (longo), `.history`, `.catalog`.

Usado pelo 8º modelo: `recon.rerun` (longo), no módulo de conciliação.

## Limitações

- No navegador de desenvolvimento não há pasta de entrada: o gatilho de pasta só funciona no app desktop.
- O histórico das execuções mostra contagens. Para ver os arquivos gerados, abra a pasta de saída.
