# Simulação empresarial (§22)

Teste: `engine/tests/test_simulation_company.py`. Dados 100% fictícios: os CPFs são válidos apenas no dígito verificador e os nomes vêm marcados "(fictício)".

```powershell
engine\.venv\Scripts\python -m pytest engine\tests\test_simulation_company.py -s
```

## O que é simulado

| Item | Volume | Caminho no motor |
|---|---|---|
| Funcionários | 500, em 8 departamentos (4 × 63 + 4 × 62) | importação de beneficiários (`finance.benefits`) |
| Benefícios previstos | 1.000 linhas (Alimentação e Refeição para cada funcionário) | lote `2026-12` |
| Créditos realizados | 987 linhas: 13 créditos faltando e 10 com valor diferente | conferência por beneficiário e categoria |
| Despesas | 300, em 5 categorias e 8 departamentos; cadastros criados com opção explícita | importação de despesas (`finance.expenses`) |
| Transações | 10.000 pagamentos + 9.792 repasses (gerador da demonstração, semente 2026) | conciliação e Central de Transações |
| Documentos | 50 PDFs (99 páginas no total) | unir PDFs (`doctools.pdf.merge`) |

## O que é conferido

Cada total é recalculado no teste a partir dos dados gerados, sem usar o motor, e comparado **em centavos exatos**:

- **Benefícios:**
  - contagem por situação: 977 conferidos, 10 divergentes e 13 sem crédito;
  - totais previsto (R$ 528.550,00) e creditado (R$ 519.837,50);
  - diferença líquida (−R$ 8.712,50).
- **Despesas:**
  - 300 importadas, nenhuma rejeitada e nenhuma duplicidade;
  - soma geral (R$ 64.587,65) e soma por departamento.
- **Conciliação:**
  - execução concluída;
  - a soma dos grupos por situação é igual ao total de grupos;
  - 10.000 registros à esquerda e 9.792 à direita.
- **Transações:**
  - 10.000 e 9.792 linhas sincronizadas, sem rejeição;
  - soma dos valores gravados igual à soma das planilhas.
- **Documentos:**
  - o PDF unido tem 99 páginas;
  - os 50 originais mantêm o mesmo SHA-256 depois da operação.

## Tempos medidos (22/12/2026)

Medidos na máquina de desenvolvimento (i3-10100F, 16 GB), em execução isolada:

| Etapa | Tempo |
|---|---|
| Importar 500 beneficiários | 0,01 s |
| Conferir o lote (1.000 chaves) | 0,01 s |
| Importar 300 despesas | 0,02 s |
| Conciliar 10.000 × 9.792 | 0,62–0,66 s |
| Sincronizar 10.000 pagamentos na Central de Transações | 0,49–0,50 s |
| Sincronizar 9.792 repasses | 0,43 s |
| Indicadores da Central de Transações | 0,02 s |
| Unir 50 PDFs | 0,11 s |

O teste completo leva cerca de 3,2 s. Ele passou em 3 execuções seguidas.

## Validação visual com os dados simulados

O banco gerado pela simulação foi copiado para a pasta descartável de QA (`FINDESK_DEV_DATA_DIR`, nunca o banco pessoal). As telas foram abertas no navegador de desenvolvimento.

Números conferidos na tela contra o cálculo independente:

| Tela | Números conferidos |
|---|---|
| Benefícios › Conferência | 977 conferidos; 10 divergentes; 13 sem crédito; previsto R$ 528.550,00; a mais R$ 112,50; a menos R$ 8.825,00; líquido −R$ 8.712,50 |
| Despesas | 300 lançamentos; R$ 64.587,65; 300 sem comprovante |
| Transações | 352 sem repasse; 9.792 repasses; 209 estornos (167 + 42) |

Telas sem números para conferir:
- **Benefícios › Beneficiários:** CPF mascarado por padrão.
- **Automações:** fluxo "Backup diário" criado pelo modelo e executado à mão. O status ficou "Concluído" e o arquivo `.zip` foi criado.

Problema encontrado e corrigido: em 1024 px, os indicadores da Central de Transações cortavam valores ("R$ 1.049.96…"). Agora a fonte diminui com a largura do cartão e a grade usa menos colunas. A auditoria visual passou a acusar qualquer valor em R$ cortado.

## Limites

- A simulação não usa OCR, porque o Tesseract não está instalado nesta máquina.
- A demonstração do app ("Carregar demonstração") continua só com pagamentos e repasses. Os módulos novos não são preenchidos por ela.
