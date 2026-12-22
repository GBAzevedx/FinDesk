"""Explicação em texto claro da classificação de um grupo de conciliação.

Função pura: recebe o grupo (como gravado em ``recon_groups``) e a configuração da execução e
devolve frases em pt-BR com os números exatos que levaram à classificação. Nada aqui consulta
modelos de IA: é o próprio motor explicando a regra que aplicou.
"""

from __future__ import annotations

from datetime import date
from typing import Any

from findesk.core.money import format_brl
from findesk.reconciliation.models import REASON_LABELS, RULE_LABELS, STATUS_LABELS


def _d(iso: str | None) -> str:
    return date.fromisoformat(iso[:10]).strftime("%d/%m/%Y") if iso else "—"


def _days(a: str | None, b: str | None) -> int | None:
    if not a or not b:
        return None
    return (date.fromisoformat(b[:10]) - date.fromisoformat(a[:10])).days


def _signed(c: int) -> str:
    return ("+" if c > 0 else "") + format_brl(c)


def _plural(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"


def explain_group(g: dict[str, Any], cfg: dict[str, Any], *, right_max_date: str | None = None) -> list[str]:
    """Frases que explicam por que o grupo recebeu a situação calculada."""
    out: list[str] = []
    reason = g["reason"]
    status = g["computed_status"]
    exp, act, diff = g["expected_cents"], g["actual_cents"], g["difference_cents"]
    tol = int(cfg.get("amount_tolerance_cents", 0))
    tol_days = int(cfg.get("date_tolerance_days", 0))
    late = int(cfg.get("late_settlement_days", 0) or 0)
    missing_after = int(cfg.get("missing_after_days", 0) or 0)
    strategy = cfg.get("strategy", "id_amount")
    split = cfg.get("split") or {}
    nl, nr = g["left_count"], g["right_count"]

    rule = g.get("rule") or strategy
    out.append(f"Classificação: {STATUS_LABELS.get(status, status)}. {REASON_LABELS.get(reason, reason)}")
    out.append(f"Regra aplicada: {RULE_LABELS.get(rule, rule)}.")

    gross, disc, fee, rev = g.get("gross_cents"), g.get("discount_cents"), g.get("fee_cents"), g.get("reversal_cents")
    if nl:
        if gross is not None and (disc or fee or rev):
            parts = [f"bruto {format_brl(gross)}"]
            if disc:
                parts.append(f"desconto {format_brl(disc)}")
            if fee:
                parts.append(f"taxa {format_brl(fee)}")
            if rev:
                parts.append(f"estorno {format_brl(rev)}")
            out.append(
                f"Valor esperado {format_brl(exp)} = " + " − ".join(parts) + f" ({_plural(nl, 'registro', 'registros')} da referência)."
            )
        else:
            out.append(f"Valor esperado {format_brl(exp)} ({_plural(nl, 'registro', 'registros')} da referência).")
    else:
        out.append("Nenhum registro na fonte de referência: nada era esperado.")
    if nr:
        out.append(f"Valor recebido {format_brl(act)} ({_plural(nr, 'registro', 'registros')} da confirmação).")
    else:
        out.append("Nenhum registro na fonte de confirmação.")
    out.append(f"Diferença (recebido − esperado): {_signed(diff)}.")

    days = _days(g.get("left_date"), g.get("right_date"))
    tol_txt = "zero (exato)" if tol == 0 else format_brl(tol)
    if reason == "exact":
        out.append("Recebido igual ao esperado, centavo a centavo.")
    elif reason == "within_tolerance":
        out.append(f"A diferença de {format_brl(abs(diff))} está dentro da tolerância configurada explicitamente ({format_brl(tol)}).")
    elif reason == "amount_differs":
        side = "a menos" if diff < 0 else "a mais"
        out.append(f"Recebido {format_brl(abs(diff))} {side}; a tolerância de valor é {tol_txt}.")
    elif reason == "date_differs" and days is not None:
        txt = f"Referência em {_d(g['left_date'])}, confirmação em {_d(g['right_date'])}: {abs(days)} dia(s) de diferença; tolerância de {tol_days} dia(s)."
        if late and days > late:
            txt += f" O atraso passa do limite configurado de {late} dia(s)."
        elif late and days < 0:
            txt += " O repasse é anterior ao pagamento, por isso não conta como atraso."
        out.append(txt)
    elif reason == "late_settlement" and days is not None:
        out.append(
            f"Repasse {days} dia(s) depois da referência ({_d(g['left_date'])} → {_d(g['right_date'])}): acima da tolerância de"
            f" {tol_days} dia(s) e dentro do limite de atraso de {late} dia(s)."
        )
    elif reason == "no_settlement":
        if strategy == "amount_date":
            out.append(f"Nenhum repasse com o mesmo valor e moeda dentro de ±{tol_days} dia(s) da data {_d(g.get('left_date'))}.")
        else:
            out.append(f"Nenhum registro da confirmação com a chave “{g.get('key') or '—'}”.")
        if missing_after:
            out.append(f"Ainda dentro do prazo de {missing_after} dia(s) para considerar o repasse ausente (ou sem data para avaliar).")
    elif reason == "missing_past_deadline":
        out.append(
            f"O prazo de {missing_after} dia(s) após {_d(g.get('left_date'))} já passou e a fonte de confirmação tem registros até"
            f" {_d(right_max_date)}: o repasse não veio."
        )
    elif reason == "no_reference":
        out.append("Repasse sem pagamento correspondente na fonte de referência" + (f" (chave “{g['key']}”)." if g.get("key") else "."))
    elif reason in ("duplicate_left", "duplicate_right"):
        out.append(
            "Duplicidade exige a mesma chave: os registros repetidos têm a mesma chave e o mesmo conteúdo (valor, data, descrição)."
            " Pagamentos legítimos de mesmo valor com chaves diferentes nunca são marcados como duplicados."
        )
    elif reason == "duplicate_key_left":
        out.append(
            "A chave deveria ser única na referência, mas aparece em registros com conteúdo diferente: verifique reenvio ou chave reutilizada."
        )
    elif reason in ("split_settlement", "batch_settlement"):
        out.append(
            f"Soma exata, combinação única, até {split.get('max_group_size', 4)} registros dentro de ±{split.get('window_days', 7)} dia(s)."
            " Nenhum registro desta combinação aparece em outra combinação possível."
        )
    elif reason in (
        "ambiguous_combination",
        "combination_limit",
        "split_or_duplicate",
        "ambiguous_candidates",
        "ambiguous_late_candidates",
    ):
        out.append("O motor nunca escolhe entre alternativas: decida manualmente qual correspondência é a correta.")
    elif reason == "split_incomplete":
        out.append(f"Falta receber {format_brl(abs(diff))} para completar o valor esperado.")
    elif reason in ("reversal", "reversal_total"):
        out.append("Estornado: nada a receber deste pagamento, por isso o esperado é zero.")
    elif reason == "reversal_partial":
        out.append(f"O estorno de {format_brl(rev or 0)} foi descontado; o restante confere com o repasse.")
    elif reason == "reversal_with_settlement":
        out.append(f"O pagamento foi estornado, mas há {format_brl(act)} recebidos: confirme se haverá débito do estorno.")
    elif reason == "currency_mismatch":
        out.append("Não há conversão de moedas: registros em moedas diferentes nunca são conciliados automaticamente.")
    if g["status"] != status:
        out.append(
            f"Situação atual definida por decisão manual: {STATUS_LABELS.get(g['status'], g['status'])} (calculada: {STATUS_LABELS.get(status, status)})."
        )
    return out
