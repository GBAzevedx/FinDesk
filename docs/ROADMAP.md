# Roadmap

Status por fase: **Concluída** (implementada e testada) · **Parcial** · **Planejada**.

| Fase | Escopo | Status |
|---|---|---|
| 0 | Auditoria do ambiente | Concluída. Build Tools e WebView2 instalados em 21/12/2026 com autorização do dono do PC |
| 1 | Fundação: motor, protocolo, SQLite, design system, ambientes | Concluída |
| 2 | Fatia vertical: importar 2 arquivos → mapear → conciliar → ver → exportar → histórico | Concluída: navegador (E2E) e app desktop (teste manual) |
| 3 | Planilhas avançadas: limpeza, tipos por coluna, mesclagem, deduplicação, templates de mapeamento salvos | Planejada |
| 4 | Conciliação avançada: 1:N/N:1 confirmáveis, regras por contraparte, conciliação incremental, reabrir e comparar execuções | Parcial (sugestões 1:N já vão para revisão) |
| 5 | Visão geral e relatórios: períodos personalizados na interface, relatórios por contraparte, PDF com "página N de M" | Parcial (períodos fixos, KPIs com comparação, gráfico diário) |
| 6 | Despesas e benefícios: categorias, orçamento, saldos de benefícios | Planejada |
| 7 | Documentos: PDFs (leitura sem remover proteção), vínculo a lançamentos | Planejada |
| 8 | Automações: pastas observadas e regras, **sem** tarefas agendadas do Windows sem autorização | Planejada |
| 9 | Assistente de IA opcional: Ollama local, desligado por padrão, sem download automático; provedor externo só com prévia e consentimento | **Implementada e testada** (Ollama local; provedores externos fora do escopo desta etapa). Pendências: OCR de PDF escaneado, qwen3:4b mantido como padrão; qwen3:1.7b instalado como opção rápida |
| 10 | Auditoria completa: segurança, acessibilidade (NVDA), desempenho com 1 milhão de linhas | Parcial (axe AA, `npm audit`/`pip-audit`, benchmark até 100 mil) |
| 11 | Distribuição: instalador NSIS via CI, atualização manual, backup/restauração | Parcial (instalador NSIS gerado, instalação não testada; CI escrito, não executado) |

Próximos passos concretos: [TASKS.md](TASKS.md).
