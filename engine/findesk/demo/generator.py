"""Gerador reproduzível de dados **fictícios** para o ambiente de demonstração.

* Nenhum CPF, cartão, conta bancária ou pessoa real.
* Identificadores claramente sintéticos (prefixo ``DEMO-``).
* Estabelecimentos com nomes inventados e marcados como fictícios.
* Mesma ``seed`` + mesmo ``volume`` ⇒ exatamente os mesmos dados.
"""

from __future__ import annotations

import random
from dataclasses import dataclass
from datetime import date, timedelta

from findesk.core.money import apply_percentage, format_brl
from findesk.ingestion.reader import Table

VOLUMES = (100, 1_000, 10_000, 50_000, 100_000)
BASE_DATE = date(2025, 10, 1)

_PREFIX = [
    "Padaria",
    "Mercado",
    "Farmácia",
    "Auto Peças",
    "Livraria",
    "Restaurante",
    "Papelaria",
    "Pet Shop",
    "Hortifruti",
    "Ótica",
    "Academia",
    "Lavanderia",
    "Floricultura",
    "Café",
    "Bicicletaria",
]
_SUFFIX = [
    "Aurora",
    "Horizonte",
    "Ipê",
    "Jacarandá",
    "Maré",
    "Serra Azul",
    "Bem-Te-Vi",
    "Cerrado",
    "Vila Nova",
    "Primavera",
    "Sabiá",
    "Araucária",
    "Lagoa",
    "Boa Vista",
    "Coqueiral",
]
_METHODS = [
    # (nome, taxa em bps, prazo de repasse em dias, peso)
    ("Pix simulado", 0, 0, 30),
    ("Cartão de débito", 149, 1, 30),
    ("Cartão de crédito", 299, 30, 35),
    ("Boleto simulado", 0, 2, 5),
]


@dataclass
class DemoData:
    payments: Table
    settlements: Table
    scenario_counts: dict[str, int]


def _amount(rng: random.Random) -> int:
    # distribuição assimétrica: muitos valores pequenos, poucos grandes
    reais = int(rng.lognormvariate(4.2, 1.0))
    return max(5_00, min(reais * 100 + rng.choice([0, 0, 50, 90, 99]), 25_000_00))


def generate(volume: int = 1_000, seed: int = 2025) -> DemoData:
    if volume not in VOLUMES:
        raise ValueError(f"Volume deve ser um de {VOLUMES}")
    rng = random.Random(seed)  # noqa: S311 - dados fictícios, não criptografia
    merchants = [f"{p} {s} (fictício)" for p in _PREFIX for s in _SUFFIX]
    weights = [m[3] for m in _METHODS]

    pay_cols = ["id_transacao", "data_pagamento", "estabelecimento", "forma_pagamento", "valor_bruto", "taxa", "status"]
    set_cols = ["referencia", "data_repasse", "valor_repasse", "banco"]
    payments: list[list[str | None]] = []
    settlements: list[list[str | None]] = []
    counts = {
        "exato": 0,
        "divergencia_valor": 0,
        "sem_repasse": 0,
        "duplicado": 0,
        "atrasado": 0,
        "estorno": 0,
        "estorno_com_repasse": 0,
        "inesperado": 0,
    }

    for i in range(1, volume + 1):
        tx = f"DEMO-PG-{i:06d}"
        day = BASE_DATE + timedelta(days=rng.randrange(0, 61))
        method, bps, delay, _ = rng.choices(_METHODS, weights=weights)[0]
        gross = _amount(rng)
        fee = apply_percentage(gross, bps)
        net = gross - fee
        roll = rng.random()
        status = "Aprovado"
        if roll < 0.02:
            status = "Estornado"
        payments.append(
            [
                tx,
                day.strftime("%d/%m/%Y"),
                rng.choice(merchants),
                method,
                format_brl(gross).replace("R$ ", ""),
                format_brl(fee).replace("R$ ", "") if fee else "",
                status,
            ]
        )
        settle_day = day + timedelta(days=delay)
        if status == "Estornado":
            if roll < 0.004:
                counts["estorno_com_repasse"] += 1
                settlements.append([tx, settle_day.strftime("%d/%m/%Y"), format_brl(net).replace("R$ ", ""), "Banco Fictício S.A."])
            else:
                counts["estorno"] += 1
            continue
        scenario = rng.random()
        if scenario < 0.04:
            counts["sem_repasse"] += 1
            continue
        value = net
        if scenario < 0.09:
            counts["divergencia_valor"] += 1
            value = net - rng.randint(1, max(2, min(net // 10, 50_00)))
        elif scenario < 0.11:
            counts["atrasado"] += 1
            settle_day += timedelta(days=rng.randint(5, 20))
        else:
            counts["exato"] += 1
        row: list[str | None] = [tx, settle_day.strftime("%d/%m/%Y"), format_brl(value).replace("R$ ", ""), "Banco Fictício S.A."]
        settlements.append(row)
        if 0.11 <= scenario < 0.13:
            counts["duplicado"] += 1
            settlements.append(list(row))

    extras = max(1, volume // 100)
    for j in range(1, extras + 1):
        counts["inesperado"] += 1
        day = BASE_DATE + timedelta(days=rng.randrange(0, 61))
        settlements.append(
            [f"DEMO-RP-EXTRA-{j:05d}", day.strftime("%d/%m/%Y"), format_brl(_amount(rng)).replace("R$ ", ""), "Banco Fictício S.A."]
        )

    rng.shuffle(settlements)
    return DemoData(
        payments=Table(pay_cols, payments, "csv", encoding="utf-8", delimiter=";"),  # type: ignore[arg-type]
        settlements=Table(set_cols, settlements, "csv", encoding="utf-8", delimiter=";"),  # type: ignore[arg-type]
        scenario_counts=counts,
    )
