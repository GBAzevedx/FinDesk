# Módulo Documentos — central de ferramentas para arquivos e PDFs

Tela **Documentos** (`src/features/documents/`) e motor em `engine/findesk/doctools/` + `engine/findesk/protocol/m_documents.py`. Allowlist do shell: `src-tauri/src/allow/documents.rs`. Não há migração (a número 7 continua reservada e vazia): o módulo só registra as operações gravadoras no Histórico (`operations`, `kind = "documents"`).

## Princípios

- **Originais nunca são alterados, movidos ou renomeados.** Toda saída é um arquivo novo na pasta escolhida (`pickDirectory("output")` → `out_dir`), com nome livre escolhido por `security/paths.unique_output_path` (`nome (2).ext`…).
- **Gravação atômica e validada:** `doctools/common.write_new_file` usa `reporting/atomic.atomic_write` e, logo antes do `os.replace`, recusa se um arquivo com o mesmo nome apareceu durante a gravação (`output_exists`). Cada PDF gerado é reaberto com o pypdf e o número de páginas é conferido (e também a rotação, na rotação, e a ordem/dimensões, na reordenação). Cópias de arquivos são conferidas pelo sha256.
- **Fluxo da interface:** selecionar (botão ou arrastar) → lista ordenável → parâmetros → prévia/impacto (com aviso de assinatura) → executar com progresso e cancelamento → resultado (arquivos criados, tamanhos; no navegador, links de download) → nova operação.
- **Sem rede, sem execução arbitrária.** A única execução externa é o Tesseract (opcional), descrito abaixo.
- **Logs sem caminhos nem conteúdo.** O Histórico guarda só o tipo de operação, a quantidade de arquivos e o código de erro.

## Ferramentas e métodos

| Ferramenta | Método | Entrada → saída |
|---|---|---|
| Capacidades (OCR, limites) | `documents.capabilities` | — |
| Pré-visualização | `documents.inspect` | `files` → PDF: páginas, dimensões (mm), rotação, se tem texto, assinatura, criptografia, trecho por página (até 50 páginas com trecho, 300 listadas). Imagem: dimensões após EXIF, quadros, miniatura PNG base64 ≤ 240 px. **Não há miniatura de páginas de PDF** (sem renderizador). |
| Unir PDFs | `documents.pdf.merge` | `files` (ordem da lista, ≥ 2) → 1 PDF |
| Separar PDF | `documents.pdf.split` | `file` + `mode`: `ranges` (`"1-3,5,7-9"`, um arquivo por intervalo), `every` (N páginas), `single` |
| Extrair páginas | `documents.pdf.extract` | `file` + `pages` (na ordem informada, sem repetição) |
| Reordenar | `documents.pdf.reorder` | `file` + `order` (permutação completa de 1..N) |
| Rotacionar | `documents.pdf.rotate` | `file` + `angle` (90/180/270) + `pages` opcional (vazio = todas) |
| Comprimir | `documents.pdf.compress` | `files` → compressão **sem perdas** (recompressão dos fluxos de conteúdo + remoção de objetos repetidos/sem referência). Tamanho antes/depois informado; **se não reduzir, nada é gravado** (`status: not_reduced`). Imagens não são reamostradas. |
| Imagens em PDF | `documents.images.to_pdf` | `files` (PNG, JPG, TIFF, BMP; ordem da lista) → 1 PDF; página A4, carta ou ajustada à imagem; orientação automática; EXIF aplicado; transparência sobre fundo branco; TIFF com vários quadros vira várias páginas (até 50). JPEG sem rotação é embutido sem recompressão. |
| Extrair texto | `documents.text.extract` → `documents.text.export` | Texto por página para revisão (prévia limitada a 300 mil caracteres) → TXT UTF-8 (CRLF), com marcadores de página opcionais. A exportação reextrai o texto completo. |
| Extrair tabelas (**experimental**) | `documents.tables.extract` → `documents.tables.export` | Heurística sobre o texto em modo *layout* do pypdf: blocos de 2+ linhas com colunas separadas por 2+ espaços, colunas pelas posições do cabeçalho mais largo. Sempre exibidas para revisão; o usuário escolhe quais exportar. CSV (`;`, UTF-8 com BOM, uma tabela por arquivo) ou XLSX (uma aba por tabela). Valores ficam **texto** — nada é convertido para número ou data. Células que começam com `= + - @` são neutralizadas (`security/sanitize`). |
| OCR (opcional) | `documents.ocr.extract` → `documents.ocr.export` | Imagem → texto para revisão (editável na tela) → TXT com o texto revisado. |
| Renomear em massa | `documents.files.rename_preview` → `documents.files.rename` | `files` ou `folder` → **cópias** com novos nomes: prefixo, sufixo, substituir texto (com ou sem diferenciar maiúsculas), numeração (início, dígitos, posição; segue a ordem da lista), data (modificação ou hoje; `aaaa-mm-dd`, `aaaammdd`, `dd-mm-aaaa`), separador, extensão em minúsculas. Prévia antigo → novo com conflitos no lote e na pasta de saída; conflitos recebem número. |
| Organizar em pastas | `documents.files.organize_preview` → `documents.files.organize` | `files` ou `folder` → cópias em subpastas da pasta de saída por **tipo** (PDFs, Imagens, Planilhas, Documentos de texto, Apresentações, Compactados, Áudio, Vídeos, XML e notas fiscais, Outros) ou por **data** (ano ou ano/mês) pela data de modificação ou pela data escrita no nome (`aaaa-mm-dd`, `aaaammdd`, `dd-mm-aaaa`; anos de 2 dígitos são ambíguos e vão para “Sem data no nome”). A data de modificação é preservada nas cópias. |
| Duplicados | `documents.files.duplicates` | `files` ou `folder` → grupos de arquivos idênticos (mesmo tamanho + sha256). **Nada é apagado.** |

Parâmetro `confirm_signature` (padrão `false`) em todas as operações de PDF que gravam.

## Segurança

- **PDF protegido por senha/criptografado:** recusado com `pdf_encrypted` e mensagem clara. Nenhuma senha é tentada e nenhuma proteção é contornada (inclusive PDFs com senha de proprietário vazia).
- **Assinatura digital:** detectada por `/Perms` no catálogo, `/SigFlags` com o bit *SignaturesExist*, campos `/FT /Sig` preenchidos (`/V`), `/V` com `/ByteRange` e, por último, varredura bruta por `/ByteRange`. A pré-visualização mostra “Assinado digitalmente” e a etapa de prévia avisa. Sem `confirm_signature: true` o motor recusa com `signature_confirmation_required` (`details.files` com os nomes); a interface abre um diálogo de confirmação. O resultado informa que a assinatura não é mantida. O original continua assinado e intacto.
- **PDF corrompido:** `pdf_invalid` (ou `pdf_empty`), sem caminho completo na mensagem.
- **Limites** (`doctools/common.py`): PDF até 200 MB e 2.000 páginas por arquivo; PDF gerado até 5.000 páginas; soma das entradas até 1 GB; separação até 500 arquivos; imagem até 60 MB e 60 megapixels por imagem/quadro (verificado **antes** de decodificar; `DecompressionBombError` do Pillow também é tratado); até 50 quadros por TIFF; até 200 arquivos por chamada; pasta: até 5.000 arquivos e 8 níveis; cópia até 500 MB por arquivo e 8 GB por operação; hash até 4 GB por arquivo. A descompressão de fluxos de PDF é limitada pelo próprio pypdf (`ZLIB_MAX_OUTPUT_LENGTH` e afins).
- **Imagens:** `Image.open(..., formats=["PNG","JPEG","TIFF","BMP"])` — formatos que acionariam programas externos (ex.: EPS/Ghostscript) nunca são abertos.
- **Pastas:** percorridas com `os.scandir` sem seguir links simbólicos nem pontos de nova análise; arquivos/pastas ocultos e de sistema, `desktop.ini`, `thumbs.db` e `~$*` são ignorados; a pasta de saída é excluída da leitura quando fica dentro da pasta de origem. Subpastas de saída recusam links e arquivos com o mesmo nome.
- **Caminhos:** a interface só envia tokens (`file`, `files`, `out_dir`, `folder`); o motor revalida com `validate_input_file(s)` / `validate_directory`. Nomes de saída passam por `safe_file_name`.

## OCR — estado honesto

- **Opcional.** O motor procura o Tesseract somente em `C:\Program Files\Tesseract-OCR\tesseract.exe` e `C:\Program Files (x86)\Tesseract-OCR\tesseract.exe` (caminhos fixos; nada vem da interface, do usuário ou de variáveis de ambiente). O executável é revalidado (arquivo regular, nome `tesseract.exe`, sem link).
- Execução: `subprocess.Popen` com **lista de argumentos fixa**, `shell=False`, sem janela, `stdin` nulo, idioma de lista fechada (`por`, `eng`, `por+eng`), entrada normalizada num PNG temporário (limites de pixels aplicados, EXIF aplicado), tempo limite de 180 s, cancelamento (o processo é encerrado) e saída limitada a 5 MB.
- Só imagens: não há renderizador de páginas de PDF no motor, então PDFs digitalizados não passam por OCR aqui.
- **Nesta máquina o Tesseract não está instalado.** A chamada real **não foi validada**; os testes cobrem o executável ausente, a recusa de executável com outro nome, um *stub* do executor (argumentos exatos) e tempo limite/cancelamento com um processo falso. Sem o Tesseract, a tela mostra como habilitar e as demais ferramentas funcionam normalmente. O FinDesk não baixa nem instala nada.

## Interface

- Cartões agrupados (PDF, Imagens, Texto e tabelas, Organizar arquivos). A ferramenta aberta fica em `route.params.tool`.
- Lista ordenável (`SortableList.tsx`): botões subir/descer, arrastar e Alt + seta; mudanças anunciadas em região `aria-live`. Reordenar páginas usa a mesma lista, com o trecho de texto de cada página.
- Pasta inteira só no desktop (`transport.supportsFolders`); no navegador a tela explica e oferece escolher arquivos.
- No navegador, a pasta de saída é temporária e os arquivos do primeiro nível têm link de download (`downloadFromDirUrl`); arquivos em subpastas (Organizar) só aparecem listados.
- Texto, tabelas e OCR sempre aparecem para revisão antes de exportar; o texto do OCR pode ser corrigido.

## Testes

- `engine/tests/test_doctools.py` — união (ordem, sha256 dos originais, Histórico), `unique_output_path` nunca sobrescreve, corrida na gravação, separação (3 modos), intervalos inválidos, extração, reordenação, rotação (seleção e todas), compressão (redução real e “não reduziu → nada gravado”), PDF criptografado (criado com `PdfWriter.encrypt`), PDF corrompido, assinatura (campo `/Sig` mínimo, com e sem `/ByteRange`), limite de páginas, pré-visualização, cancelamento sem arquivo parcial, imagens em PDF (ordem, EXIF, orientação automática, transparência, ajustar à imagem), imagem gigante, `DecompressionBombError`, imagem inválida, miniatura, texto (revisão/exportação/digitalizado), detecção de tabelas (pura e em PDF, injeção de fórmula), OCR ausente, *stub* e tempo limite/cancelamento.
- `engine/tests/test_doctools_files.py` — regras de nome, conflitos na prévia, cópias sem tocar nos originais (sha256), numeração de conflitos, varredura de pasta (links, ocultos, profundidade, limite, não recursivo), exclusividade arquivos × pasta, organização por tipo (pasta de saída dentro da origem, segunda execução sem sobrescrever) e por data (nome e modificação; ano de 2 dígitos não convertido), arquivo com nome de pasta, duplicados por hash, cancelamento.
- `engine/tests/test_doctools_protocol.py` — `documents.capabilities` e `documents.pdf.merge` pelo servidor JSON-lines real; parâmetros inválidos; mensagem sem caminho; allowlist do Rust igual aos métodos do Python.
- `src/features/documents/logic.test.ts` e `components.test.tsx` — páginas/intervalos, prévia de separação, requisições só com tokens, filtros de extensão, lista ordenável acessível, prévias renderizadas.

## Limitações conhecidas

- Sem miniatura de páginas de PDF e sem OCR de PDF (não há renderizador de PDF no projeto).
- União/separação copiam páginas (`add_page`): marcadores (*outline*), formulários interativos e links internos entre documentos podem não ser preservados.
- A compressão é só sem perdas; PDFs com imagens grandes quase não diminuem (não há reamostragem de imagens).
- Tabelas: heurística experimental — tabelas sem alinhamento por espaços, células com quebra de linha ou colunas desalinhadas podem sair erradas; por isso a revisão é obrigatória.
- Arrastar para reordenar usa HTML5 drag-and-drop; no app desktop, se o arraste de arquivos do Windows estiver ativo na janela, o arraste interno pode não funcionar — os botões e o teclado continuam funcionando.
- No navegador, arquivos enviados recebem a data do envio; “data de modificação” em renomear/organizar só reflete o arquivo real no app desktop.
- OCR não validado com o Tesseract real nesta máquina.
