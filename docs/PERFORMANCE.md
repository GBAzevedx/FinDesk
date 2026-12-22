# Desempenho

## Medição (21/12/2026)

Comando reproduzível:

```powershell
engine\.venv\Scripts\python.exe scripts\bench_engine.py
```

O benchmark gera a demonstração (pagamentos + repasses), grava no SQLite e concilia (`id_amount` com taxa). Depois lê uma página filtrada de grupos.

**Máquina:** Intel Core i3-10100F (4 núcleos/8 threads), 16 GB RAM, Windows 11, Python 3.13.17.

| Pagamentos | Registros (ambos os lados) | Tempo total | Pico do processo* | Página filtrada (500 grupos) | Resultado coerente |
|---|---|---|---|---|---|
| 1.000 | 1.969 | 0,08 s | 41,6 MB | 0,8 ms | sim |
| 10.000 | 19.706 | 0,79 s | 73,7 MB | 3,5 ms | sim |
| 100.000 | 197.298 | 9,10 s | 368,0 MB | 21,2 ms | sim |

\* Pico acumulado do processo até aquele volume, incluindo o interpretador e as bibliotecas.

"Coerente": todo registro aparece em exatamente um grupo e os totais por situação somam o total de grupos.

Pacote PyInstaller (`findesk-engine.exe`, modo pasta, 53 MB): o motor fica **pronto em 0,57 s** a frio, já com os módulos nativos pré-carregados.

## Interface

- Tabelas virtualizadas: só as linhas visíveis existem no DOM.
- Resultados paginados no motor (500 por página), com filtro e ordenação no SQLite.
- Bundle de produção (`vite build`): chunk principal de 381 kB (122 kB gzip). O gráfico é um SVG próprio, num chunk pequeno carregado apenas na Visão geral (o recharts, de 418 kB, foi removido).

## Limites conhecidos

- A conciliação roda em um único processo Python. Com 1 milhão de linhas, o limite de importação, a estimativa linear seria de ~90 s e ~3 GB, mas **isso não foi medido**.
- A importação de XLSX muito grandes é mais lenta que a de CSV, por causa da descompactação e do XML. Não há medição publicada ainda.
