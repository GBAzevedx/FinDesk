# Política de segurança

## Escopo

O FinDesk roda apenas localmente. Ele não tem servidor, contas, telemetria ou sincronização. Os riscos principais estão em arquivos importados maliciosos, no isolamento entre interface e motor e na proteção dos dados em disco. Esses riscos estão descritos em [docs/THREAT_MODEL.md](docs/THREAT_MODEL.md); os controles estão em [docs/SECURITY.md](docs/SECURITY.md).

## Como relatar uma vulnerabilidade

Ainda não existe um canal público. O repositório não foi publicado. Até que exista, relate diretamente ao proprietário do projeto, de forma privada. Não abra issue pública com detalhes exploráveis.

Inclua:
- a versão (Configurações → Motor de processamento);
- os passos para reproduzir, de preferência com um arquivo **sintético**;
- o impacto esperado.

**Nunca envie planilhas reais, dados pessoais ou financeiros.**

## Versões suportadas

| Versão | Suporte |
|---|---|
| 0.1.x (pré-lançamento) | Correções na linha principal |

## O que o FinDesk não faz (por design)

- Não movimenta dinheiro, não acessa internet banking e não executa pagamentos.
- Não executa macros nem fórmulas de planilhas importadas.
- Não remove proteção nem senha de PDFs.
- Não armazena credenciais. Se algum dia precisar, usará o Gerenciador de Credenciais do Windows, nunca texto puro.
- Não afirma que o banco de dados é criptografado. Ele **não** é.
