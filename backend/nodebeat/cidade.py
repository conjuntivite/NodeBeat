"""Tela 3D da cidade dos ataques: desenho escolhido para cada MK e firewall."""
from __future__ import annotations

DESENHOS: tuple[str, ...] = ("predio", "escola", "casa", "barracao", "sede", "condominio")


def letreiro_de(equip: dict) -> str:
    return equip.get("letreiro") or equip["nome"]


def _desenho(equip: dict, padrao: str) -> str:
    d = equip.get("desenho")
    return d if d in DESENHOS else padrao


def desenho_mk(mk: dict) -> str:
    return _desenho(mk, "predio")


def desenho_fw(fw: dict) -> str:
    return _desenho(fw, "barracao")


def locais_publicos(mks: list[dict], fws: list[dict]) -> list[dict]:
    """Lista da TV: só nome e desenho (nunca id, IP ou usuário)."""
    def item(e: dict, d: str, fw: bool) -> dict:
        x = {"nome": e["nome"], "desenho": d}
        if fw:
            x["fw"] = True
        if d == "sede":
            x["letreiro"] = letreiro_de(e)
        return x
    itens = [item(m, desenho_mk(m), False) for m in mks] + [item(f, desenho_fw(f), True) for f in fws]
    return sorted(itens, key=lambda x: x["nome"].casefold())
