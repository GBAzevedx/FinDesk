"""Central de ferramentas para arquivos e PDFs (módulo Documentos).

Regras do pacote:

* Os arquivos de origem nunca são alterados, movidos ou renomeados: toda saída é
  um arquivo novo, gravado com ``reporting.atomic.atomic_write`` e validado
  reabrindo o resultado.
* PDFs protegidos por senha são recusados (nenhuma proteção é contornada).
* Assinaturas digitais são detectadas e exigem confirmação explícita, porque
  qualquer alteração do PDF invalida a assinatura.
* Limites de tamanho, páginas, pixels e quantidade de arquivos protegem contra
  arquivos enormes e "bombas" de descompressão.
* Nenhuma rede. O OCR (opcional) só usa o Tesseract instalado num caminho fixo.
"""
