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

## Volume alto: 250 mil e 500 mil (22/12/2026, 1.0)

Script de medição: `bench_large.py`, fora do repositório (pasta temporária da sessão). Ele usa o mesmo gerador e a mesma conciliação do `bench_engine.py`, mais a Central de Transações.

A demonstração do app continua limitada a 100 mil. Só a medição contornou esse limite.

Mesma máquina, sem outros testes rodando:

| Pagamentos | Registros | Gerar | Gravar | Conciliar | Página de grupos | Sincronizar Transações | 1ª página | Busca | Indicadores | Pico* | Banco | Coerente |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 250.000 | 493.644 | 4,3 s | 2,7 s | 19,4 s | 0,04 s | 42,4 s | 0,01 s | 0,28 s | 0,46 s | 873 MB | 247 MB | sim |
| 500.000 | 987.232 | 8,6 s | 5,4 s | 38,8 s | 0,09 s | 94,0 s | 0,03 s | 0,57 s | 0,91 s | 1.693 MB | 494 MB | sim |

\* Pico do processo até aquele volume. As duas medições rodaram em sequência no mesmo processo.

"Coerente":
- todo registro está em exatamente um grupo, e as situações somam o total de grupos;
- a Central de Transações tem todas as linhas, sem rejeição.

Em 500 mil, a conciliação cresce de forma linear: 100 mil levam 9,1 s, e 500 mil levam 38,8 s.

O ponto fraco é a **sincronização com a Central de Transações**: 94 s em 500 mil. Ela roda numa transação de escrita única, e outras gravações no mesmo ambiente esperam o fim. As consultas continuam rápidas: página, busca e indicadores levam menos de 1 s.

## Interface

- Tabelas virtualizadas: só as linhas visíveis existem no DOM.
- Resultados paginados no motor (500 por página), com filtro e ordenação no SQLite.
- Bundle de produção (`vite build`): chunk principal de 381 kB (122 kB gzip). O gráfico é um SVG próprio, num chunk pequeno carregado apenas na Visão geral (o recharts, de 418 kB, foi removido).

## Limites conhecidos

- A conciliação roda em um único processo Python. 500 mil pagamentos (≈ 1 milhão de registros nos dois lados) foram medidos: 38,8 s e 1,7 GB de pico.
- Sincronizar 500 mil pagamentos na Central de Transações leva ~94 s e bloqueia outras gravações do ambiente nesse tempo.
- A importação de XLSX muito grandes é mais lenta que a de CSV, por causa da descompactação e do XML. Não há medição publicada ainda.
