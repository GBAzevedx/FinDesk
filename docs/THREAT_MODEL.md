# Modelo de ameaças

Metodologia: STRIDE simplificado sobre os limites de confiança do app.

## Ativos

1. Dados financeiros importados: planilhas e resultados.
2. Integridade das conclusões: um "conciliado" falso é pior que um erro visível.
3. Trilha de auditoria das decisões.
4. A máquina do usuário: o app não pode virar vetor de execução de código.

## Limites de confiança

```
[Arquivo importado] ──(não confiável)──► [Motor Python]
[Interface WebView] ──(não confiável)──► [Shell Rust] ──► [Motor Python] ──► [SQLite]
```

A interface é tratada como não confiável, porque um XSS hipotético não deve permitir ler arquivos arbitrários nem executar programas.

## Ameaças e mitigações

| # | Ameaça | Categoria | Mitigação | Risco residual |
|---|---|---|---|---|
| T1 | Planilha com fórmula/macro maliciosa | Elevação | `data_only=True`; sem avaliação de fórmulas; macros nunca executadas | Baixo |
| T2 | XLSX "zip bomb" ou arquivo gigante | Negação de serviço | limites de tamanho, descompactação (1 GiB), razão (200×), linhas e colunas | Baixo |
| T3 | Link simbólico ou ponto de nova análise apontando para arquivo sensível | Divulgação | rejeitados antes da abertura | Baixo |
| T4 | Interface comprometida pede caminho arbitrário | Divulgação/Adulteração | interface só manipula tokens; `path` vindo da interface é recusado; tokens ligados ao tipo de uso | Baixo (testado no Rust: `cargo test` recusa `path` e tokens do tipo errado) |
| T5 | Interface comprometida chama método perigoso | Elevação | allowlist dupla; não existe método que execute comandos | Baixo |
| T6 | Exportação vira vetor de injeção (CSV aberto no Excel) | Adulteração | prefixo `'` em células iniciadas por `= + - @` | Baixo |
| T7 | Valor convertido errado (float, separador ambíguo) leva a conclusão falsa | Adulteração | centavos inteiros, estilo explícito, recusa de ambíguos, testes de propriedade | Baixo |
| T8 | Tolerância escondida faz divergência parecer conciliada | Adulteração | tolerância padrão zero, sempre visível no resumo e nos relatórios | Baixo |
| T9 | Alguém altera ou apaga a decisão registrada | Repúdio | gatilhos SQLite bloqueiam UPDATE/DELETE em `recon_decisions` | Médio: quem tem acesso ao arquivo pode editá-lo fora do app (não há assinatura criptográfica da trilha) |
| T10 | Mistura entre dados pessoais e demonstração | Divulgação/Adulteração | bancos separados; guarda `ws` por requisição; restauração só apaga `demo.sqlite3` | Baixo |
| T11 | Logs vazam dados | Divulgação | sanitização; sem valores nem caminhos completos | Baixo |
| T12 | Outro usuário ou malware local lê o banco | Divulgação | **não mitigado pelo app**: depende da conta do Windows e do BitLocker | Médio (documentado) |
| T13 | Dependência comprometida | Cadeia de suprimentos | versões fixadas, `npm ci`, `pip-audit`/`npm audit` no CI | Médio |
| T14 | Outro processo conversa com o motor | Falsificação | sem porta de rede; stdin/stdout privados do processo filho | Baixo |

## Fora do escopo

- Atacante com privilégios de administrador na máquina.
- Ataques físicos.
- Envio de dados a serviços externos: o app não faz isso.
