# Solução de problemas

| Sintoma | Causa provável | O que fazer |
|---|---|---|
| "Motor de processamento indisponível" | ambiente Python não criado (desenvolvimento) ou pacote incompleto | dev: crie `engine\.venv` e instale `requirements-dev.txt`; desktop: reinstale o app |
| "O motor parou inesperadamente" | erro interno ou falta de memória | Configurações → **Reiniciar motor**; veja o log em `%LOCALAPPDATA%\dev.findesk.app\logs` |
| "Não foi possível identificar o padrão automaticamente: confirme manualmente." | coluna só com valores como `1.234` | escolha o padrão (brasileiro/americano) em **Padrão dos valores em texto** |
| "Ano com 2 dígitos é ambíguo. Use o ano completo (aaaa)." | ano com 2 dígitos (ou datas no padrão `mm/dd/aaaa`) | corrija na planilha de origem, usando `dd/mm/aaaa` |
| Valores lidos como texto, sem conversão | célula formatada como texto com separadores mistos | ajuste a coluna na origem; o FinDesk não "adivinha" |
| Fórmulas aparecem vazias | o Excel não salvou o resultado calculado | abra no Excel, salve e importe de novo (o FinDesk não calcula fórmulas) |
| "Arquivo não autorizado. Selecione-o novamente." | o token do arquivo expirou (por exemplo, após reiniciar) | escolha o arquivo de novo |
| "Ambiente ressincronizado" | a interface e o motor estavam em ambientes diferentes | nenhuma ação: o FinDesk voltou ao ambiente ativo do motor |
| Importação truncada em 1.000.000 de linhas | limite de segurança | divida o arquivo |
| "A planilha tem taxa de compressão suspeita e foi recusada por segurança." | taxa de compressão anômala no XLSX | o arquivo pode estar corrompido ou ser malicioso; peça uma nova exportação na origem |
| Execução marcada como "interrompida" | o app foi fechado no meio da conciliação | execute de novo; nada foi gravado pela metade |
| SmartScreen avisa "Editor desconhecido" | instalador não assinado | decida se confia na origem; **não** desative o SmartScreen |
| `npm run dev`: "port 1420 is in use" | outro servidor de desenvolvimento aberto | feche-o (o Vite usa `strictPort`) |
| `cargo`: "linking with link.exe failed" | Visual Studio Build Tools ausente | instale o Build Tools, se a política permitir, ou use o CI |

## Coletar informações para relatar um problema

1. Configurações → Motor de processamento: anote a versão.
2. Copie o arquivo `findesk.log`. Ele **não** contém valores nem conteúdo de planilhas, mas confira antes de enviar.
3. Reproduza com um arquivo **sintético**. Nunca envie dados reais.
