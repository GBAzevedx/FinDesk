# Privacidade

**Resumo:** tudo fica no seu computador. O FinDesk não envia nada para lugar nenhum.

| Pergunta | Resposta |
|---|---|
| O app acessa a internet? | Não. O motor não tem código de rede, e a política de segurança da janela bloqueia conexões externas. |
| Há telemetria, análise de uso ou anúncios? | Não. |
| Onde ficam meus dados? | `%LOCALAPPDATA%\dev.findesk.app\data\personal.sqlite3` (arquivo local, **não criptografado**). |
| Os arquivos que importo são alterados? | Não. O app só os lê e guarda uma cópia das linhas no banco local. |
| Os relatórios vão para onde? | Para o local que você escolher no diálogo "Salvar". |
| A demonstração usa dados reais? | Não. São dados 100% fictícios, gerados no computador, em um banco separado. |
| O que fica nos logs? | Eventos técnicos (início, erros por código), sem valores, conteúdo de planilhas ou caminhos completos. |
| Como apago tudo? | Feche o app e apague a pasta `%LOCALAPPDATA%\dev.findesk.app`. Desinstalar o app não apaga seus dados automaticamente. |

## Assistente de IA (planejado, opcional)

Se for implementado:
- será **desligado por padrão**;
- dará preferência a um modelo local (Ollama), **sem download automático**;
- usará provedor externo apenas se você ativar e aprovar uma prévia exata do que será enviado;
- nunca confirmará conciliações, executará comandos, enviará e-mails ou alterará cálculos.
