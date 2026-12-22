# Registro de decisões (ADR resumido)

| # | Decisão | Alternativas consideradas | Motivo |
|---|---|---|---|
| D1 | Centavos `int` em todo o sistema | `float`; `Decimal` em tudo | `float` erra centavos; `int` é exato, rápido e serializa sem perda em JSON (até 2⁵³) |
| D2 | Motor Python separado (sidecar) via stdin/stdout | lógica em Rust; HTTP local | ecossistema de planilhas maduro; stdin/stdout não abre porta nem expõe o motor a outros processos |
| D3 | Leitura com `csv` + `openpyxl`, sem pandas | pandas | pandas converte para `float` e infere tipos por conta própria; o controle explícito evita conversão por palpite |
| D4 | Tokens de arquivo em vez de caminhos | caminhos validados na interface | a interface é tratada como não confiável; tokens ligados ao tipo de uso impedem ler e gravar fora do escolhido |
| D5 | Um arquivo SQLite por ambiente | coluna `workspace` nas tabelas | isolamento físico: um bug de consulta não mistura dados; restaurar a demonstração é apagar um arquivo |
| D6 | Guarda `ws` por requisição + `WorkspaceView` | confiar no estado global do motor | uma dessincronização observada (causa não reproduzida) poderia exibir dados do ambiente errado; agora o motor recusa |
| D7 | Tolerância monetária padrão **zero** | tolerância de alguns centavos | tolerância silenciosa esconde divergência; quando existe, aparece no resumo |
| D8 | Sugestões (1:N, ambíguos) sempre "Em revisão" | confirmação automática por heurística | um falso "conciliado" é pior que trabalho manual |
| D9 | Trilha de auditoria somente-inserção por gatilhos | permissões da aplicação | defesa no próprio banco contra bugs e edições acidentais |
| D10 | Fuso local nos períodos da Visão geral; UTC no banco | tudo em UTC; tudo local | UTC é inequívoco para gravar; o usuário pensa em dias locais |
| D11 | PyInstaller em modo pasta | modo arquivo único | arquivo único extrai para `%TEMP%` a cada execução (mais lento e mais suspeito para o antivírus) |
| D12 | Instalador NSIS por usuário | MSI por máquina | não exige administrador; respeita ambientes corporativos |
| D13 | Não instalar o Build Tools por outros meios depois do bloqueio de política | instalar manualmente, usar outro toolchain | regra explícita: não contornar políticas corporativas |
| D14 | Navegação por estado, sem roteador | React Router | app desktop sem URLs compartilháveis; evita dados em URL |
| D15 | Lista de status em barras de uma só cor, em vez de gráfico empilhado colorido | barras empilhadas por status | a paleta de status (vermelho/âmbar) falhou na validação para daltonismo; ícone + rótulo + valor |
