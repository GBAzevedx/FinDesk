# Guia do usuário

## 1. Primeiros passos

Ao abrir o FinDesk pela primeira vez, você está no **ambiente pessoal**, e ele vem vazio. O FinDesk nunca mostra dados de exemplo aqui. Para conhecer o sistema sem usar seus dados, vá em **Configurações → Demonstração → Carregar demonstração**. Enquanto a demonstração estiver ativa, uma faixa no topo avisa: *"Ambiente de demonstração — dados fictícios"*.

## 2. Importar planilhas

1. Clique em **Importar planilha**. Também funciona arrastar o arquivo para a janela (no app desktop) ou usar Ctrl+K → "Importar".
2. Formatos: **CSV, TSV, TXT e XLSX**. O arquivo original **nunca é alterado**.
3. Confira a prévia. O FinDesk detecta codificação, separador e linha de cabeçalho; se algo estiver errado, ajuste nas opções.
4. Avisos aparecem antes de confirmar, por exemplo: linhas vazias ignoradas, fórmulas que não serão calculadas ou valores em formato ambíguo.

> Fórmulas de planilhas **não são executadas**: o FinDesk lê o último valor salvo pelo Excel.

## 3. Nova conciliação

**Conciliação → Nova conciliação**:

1. **Fontes.** A *Referência* é o que você espera receber, por exemplo as vendas. A *Confirmação* é o que de fato entrou, por exemplo os repasses ou o extrato.
2. **Estratégia:**
   - *Identificador + valor*: há um ID comum, como ID da transação ou NSU.
   - *Identificador + valor + data*: exige também datas próximas.
   - *Valor + janela de datas*: sem ID. Só concilia pares únicos; ambiguidades vão para revisão.
3. **Mapeamento de colunas.** O FinDesk sugere as colunas pelo nome; confira antes de executar. Em **Padrão dos valores em texto**, confirme o brasileiro (`1.234,56`) ou o americano (`1,234.56`). Quando a detecção não consegue decidir, aparece o aviso *"Não foi possível identificar o padrão automaticamente: confirme manualmente."*
4. **Regras.** Taxa por coluna, percentual ou fixa; tolerância de datas; tolerância de valor (padrão **nenhuma**).
5. **Executar.** Executar de novo com os mesmos arquivos e a mesma configuração abre o resultado já existente, sem duplicar.

## 4. Entender o resultado

| Situação | O que significa | O que fazer |
|---|---|---|
| Conciliado | valores batem | nada |
| Divergência de valor | mesmo ID, valores diferentes | confira taxa ou estorno parcial; decida com justificativa |
| Divergência de data | valor igual, data fora da tolerância | confira atraso do repasse |
| Pendente | esperado e não recebido | acompanhe |
| Registro inesperado | recebido sem referência | investigue a origem |
| Registro duplicado | o mesmo ID aparece mais de uma vez | confira se houve repasse em dobro |
| Estornado | marcado como estorno na origem | nada |
| Em revisão | o FinDesk tem uma sugestão, mas não decide sozinho | revise e decida |

Clique numa linha para ver os dois lados, os valores e o histórico de decisões. Use os filtros por situação e a busca por chave ou contraparte.

## 5. Decidir manualmente

Selecione um ou mais registros e escolha **Aceitar como conciliado**, **Marcar em revisão** ou **Rejeitar**. Toda decisão exige uma **justificativa** (mínimo de 5 caracteres) e fica registrada para sempre no histórico. A situação calculada original continua visível.

## 6. Relatórios

Em **Exportar**, escolha **XLSX** (abas Resumo, uma por situação, Decisões e Metodologia), **PDF** (resumo para impressão) ou **CSV** (separado por ponto e vírgula). O arquivo é salvo onde você escolher e verificado depois de gravado. Todos os relatórios gerados ficam listados em **Relatórios**.

## 7. Histórico

Lista importações, conciliações, decisões, exportações e ações da demonstração, com duração e situação. Dá para filtrar por tipo.

## 8. Demonstração

- **Carregar demonstração** gera dados fictícios (100 a 100.000 pagamentos) num banco separado.
- **Restaurar demonstração** apaga **somente** o banco de demonstração. Seus dados pessoais nunca são tocados.
- **Voltar ao ambiente pessoal**: use o link na faixa do topo.

## 9. Atalhos

| Atalho | Ação |
|---|---|
| Ctrl+K | paleta de comandos |
| Esc | fecha diálogos e o painel do registro |
| Tab / Shift+Tab | navegação por teclado (todos os controles são acessíveis) |
