"""Evolução da segurança da frota: quantas MKs estavam invadidas, expostas ou ok no fim de cada dia (SP)."""
from __future__ import annotations

from datetime import date, datetime, time, timedelta

from .rules import SP

ESTADOS = ("invadida", "exposta", "ok")


def por_dia(linhas: list[dict], mk_ids: list[str], hoje: date, dias: int) -> list[dict]:
    """`linhas`: seg_hist em ordem crescente de `em`, incluindo a última de cada MK antes do período."""
    atual: dict[str, str] = {}
    i, out = 0, []
    for n in range(dias - 1, -1, -1):
        dia = hoje - timedelta(days=n)
        fim = datetime.combine(dia + timedelta(days=1), time(), SP)
        while i < len(linhas) and linhas[i]["em"] < fim:
            atual[linhas[i]["mk_id"]] = linhas[i]["estado"]
            i += 1
        conta = {e: 0 for e in ESTADOS}
        for mk in mk_ids:
            if (e := atual.get(mk)) in conta:
                conta[e] += 1
        out.append({"dia": dia.isoformat(), **conta, "sem_leitura": len(mk_ids) - sum(conta.values())})
    return out
