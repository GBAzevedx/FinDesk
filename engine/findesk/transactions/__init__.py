"""Módulo Transações: consulta central das movimentações financeiras importadas.

Um conjunto de dados já importado (``datasets``) é registrado como **fonte** com um
mapeamento de colunas e um papel (pagamentos esperados, repasses recebidos ou
movimentações gerais). O motor normaliza as linhas para ``tx_transactions``
(centavos inteiros, datas ISO), com rejeições explícitas. O conjunto original
nunca é alterado. Ver docs/modules/TRANSACTIONS.md.
"""
