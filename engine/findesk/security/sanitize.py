"""Proteção contra injeção de fórmulas (CSV/Formula Injection) em exportações.

Células de texto que começam com ``=``, ``+``, ``-``, ``@``, tabulação ou
retorno de carro podem ser interpretadas como fórmulas por Excel/LibreOffice.
Elas recebem um apóstrofo inicial. Números legítimos (ex.: ``-10,50``) são
preservados porque são exportados como números, não como texto.
"""

from __future__ import annotations

import re

_DANGEROUS_PREFIX = ("=", "+", "-", "@", "\t", "\r", "\uff1d", "\uff0b", "\uff0d", "\uff20")
_PLAIN_NUMBER = re.compile(r"^[+-]?\d+(?:[.,]\d+)*$")


def neutralize_formula(value: str) -> str:
    """Neutraliza um texto potencialmente interpretado como fórmula."""
    if not value:
        return value
    if value.startswith(_DANGEROUS_PREFIX):
        if _PLAIN_NUMBER.match(value):
            return value  # número simples com sinal (ex.: "-10,50") não é fórmula
        return "'" + value
    return value


def sanitize_cell(value: object) -> object:
    if isinstance(value, str):
        return neutralize_formula(value)
    return value
