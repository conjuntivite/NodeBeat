"""Respostas públicas da TV: lista fechada de campos, nunca usuário, mk_id nem IP de MK."""
from __future__ import annotations

from collections import Counter

from . import geoip

CAMPOS_ATAQUE = ("ip", "pais", "pais_nome", "lat", "lon", "mk_nome", "via", "n", "sucesso", "quando")
CAMPOS_LOGIN = ("nome", "ip", "pais_nome", "via", "quando")
_CAMPOS_TOP_IP = ("ip", "n", "pais", "pais_nome")


def ataque_publico(a: dict) -> dict:
    return {c: a.get(c) for c in CAMPOS_ATAQUE}


def juntar_publicos(ataques: list[dict]) -> list[dict]:
    """Sem o usuário, grupos que só diferem por ele viram um só (soma n, maior quando)."""
    out: dict[tuple, dict] = {}
    for a in ataques:
        p = ataque_publico(a)
        k = (p["ip"], p["mk_nome"], p["via"], p["sucesso"])
        if k in out:
            out[k]["n"] += p["n"]
            out[k]["quando"] = max(out[k]["quando"], p["quando"])
        else:
            out[k] = p
    return sorted(out.values(), key=lambda g: g["quando"])  # mais antigo primeiro, como ataques.agrupar


def tops_publicos(acesso: dict | None) -> dict:
    if not acesso:
        return {"total": 0, "top_ips": [], "top_paises": [], "por_via": {}, "logins_externos": [], "por_mk": []}
    return {"total": acesso.get("total", 0),
            "top_ips": [{c: i.get(c) for c in _CAMPOS_TOP_IP} for i in acesso.get("top_ips", [])],
            "top_paises": acesso.get("top_paises", []), "por_via": acesso.get("por_via", {}),
            "logins_externos": [{c: lg.get(c) for c in CAMPOS_LOGIN} for lg in acesso.get("logins_externos", [])],
            "por_mk": [{"nome": m.get("nome"), "n": m.get("n")} for m in acesso.get("por_mk", [])]}  # sem mk_id


def ataques_sonicwall(docs: list[dict], pais_de=geoip.pais) -> list[dict]:
    """Lotes de ataques_sonicwall no formato de CAMPOS_ATAQUE; destino sempre "Sede", juntando (ip, tipo)."""
    out: dict[tuple, dict] = {}
    for d in docs:
        k, quando = (d["ip"], d["tipo"]), d["quando"].isoformat()
        if k in out:
            out[k]["n"] += d["n"]
            out[k]["quando"] = max(out[k]["quando"], quando)
            continue
        p = pais_de(d["ip"])
        out[k] = {"ip": d["ip"], "pais": p and p.cc, "pais_nome": p and p.nome, "lat": p and p.lat,
                  "lon": p and p.lon, "mk_nome": "Sede", "via": d["tipo"], "n": d["n"], "sucesso": False,
                  "quando": quando}
    return sorted(out.values(), key=lambda g: g["quando"])


def tops_sonicwall(linhas: list[dict], pais_de=geoip.pais) -> dict:
    """[{ip, tipo, n}] de 24 h -> mesmas chaves de tops_publicos."""
    ips, vias, paises = Counter(), Counter(), Counter()
    for x in linhas:
        ips[x["ip"]] += x["n"]
        vias[x["tipo"]] += x["n"]
    cache = {ip: pais_de(ip) for ip in ips}
    for ip, n in ips.items():
        paises[cache[ip]] += n
    total = sum(ips.values())
    nome = lambda p: p.nome if p else "Desconhecido"  # noqa: E731 (como painel._nome)
    return {"total": total,
            "top_ips": [{"ip": ip, "n": n, "pais": (p := cache[ip]) and p.cc, "pais_nome": nome(p)}
                        for ip, n in ips.most_common(10)],
            "top_paises": [{"pais": p and p.cc, "pais_nome": nome(p), "n": n} for p, n in paises.most_common(5)],
            "por_via": dict(vias.most_common()), "logins_externos": [],
            "por_mk": [{"nome": "Sede", "n": total}] if total else []}
