"""FinDesk Engine — motor local de processamento financeiro.

Executado como processo filho (sidecar) do aplicativo desktop. Comunica-se
exclusivamente por stdin/stdout com mensagens JSON delimitadas por linha.
Não abre portas de rede e não executa código arbitrário.
"""

__version__ = "0.1.0"
PROTOCOL_VERSION = 1
# Versão do algoritmo de conciliação. Entra na impressão digital (fingerprint)
# das execuções: mudar o algoritmo invalida reaproveitamento de resultados.
RECON_ALGORITHM_VERSION = 1
