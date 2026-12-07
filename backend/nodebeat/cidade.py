"""Tela 3D da cidade dos ataques: desenho escolhido para cada MK e firewall."""
from __future__ import annotations

DESENHOS: tuple[str, ...] = ("predio", "escola", "casa", "barracao", "sede")


def letreiro_de(equip: dict) -> str:
    return equip.get("letreiro") or equip["nome"]


def _desenho(equip: dict, padrao: str) -> str:
    d = equip.get("desenho")
    return d if d in DESENHOS else padrao


def desenho_mk(mk: dict) -> str:
    return _desenho(mk, "predio")


def desenho_fw(fw: dict) -> str:
    return _desenho(fw, "barracao")
