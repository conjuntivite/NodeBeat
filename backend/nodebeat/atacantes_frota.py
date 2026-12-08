"""Atacantes da frota: um IP da internet por linha, juntando todas as MKs em que ele bateu. Puro, sem banco."""
from __future__ import annotations

from collections import Counter

from nodebeat import classificacao, geoip, painel

FORCA_BRUTA = 5  # falhas do IP na mesma MK antes de um login aceito
MAX_LINHAS = 500


def agrupar(eventos: list[dict], nomes: dict[str, str], ctx: painel.Ctx, pais_de=geoip.pais,
            provedor_de=geoip.provedor, max_linhas: int = MAX_LINHAS, ips_clientes: frozenset[str] = frozenset(),
            ips_botnet: frozenset[str] = frozenset()) -> tuple[list[dict], int]:
    """`eventos` em ordem crescente de recebido_em. Devolve (linhas até o teto, total de IPs)."""
    por_ip: dict[str, dict] = {}
    falhas: Counter = Counter()  # (ip, mk_id) -> falhas vistas até agora
    for ev in eventos:
        if ev["mk_id"] not in nomes:
            continue
        cat = painel.categoria(ev, ctx)
        if cat == ("acesso", "falha_externa"):
            _, ip, via = painel.falha_login(ev)
        elif cat == ("acesso", "login_externo_ok"):
            ip, via = ev["campos"]["ip"], ev["campos"].get("via", "")
        else:
            continue
        g = por_ip.setdefault(ip, {"mks": set(), "tentativas": 0, "usuarios": set(), "vias": set(), "forca_bruta": False,
                                   "primeiro": ev["recebido_em"], "ultimo": ev["recebido_em"], "tempos": [], "vias_falha": set()})
        g["mks"].add(ev["mk_id"])
        if via:
            g["vias"].add(via)
        g["ultimo"] = max(g["ultimo"], ev["recebido_em"])
        if cat[1] == "falha_externa":
            g["tentativas"] += 1
            g["tempos"].append(ev["recebido_em"])
            if via:
                g["vias_falha"].add(via)
            falhas[(ip, ev["mk_id"])] += 1
        else:
            g["usuarios"].add(ev["campos"].get("usuario") or "")
            g["forca_bruta"] |= falhas[(ip, ev["mk_id"])] >= FORCA_BRUTA
    ordem = sorted(por_ip.items(), key=lambda kv: (not kv[1]["usuarios"], -len(kv[1]["mks"]), -kv[1]["tentativas"], kv[0]))
    linhas = []
    for ip, g in ordem[:max_linhas]:
        p = pais_de(ip)
        linhas.append({
            "ip": ip, "pais": p and p.cc, "pais_nome": p and p.nome, "provedor": provedor_de(ip),
            "mks": sorted(({"mk_id": m, "nome": nomes[m]} for m in g["mks"]), key=lambda m: m["nome"]),
            "tentativas": g["tentativas"], "entrou": bool(g["usuarios"]), "usuarios": sorted(g["usuarios"]),
            "forca_bruta": g["forca_bruta"], "vias": sorted(g["vias"]),
            "primeiro": g["primeiro"].isoformat(), "ultimo": g["ultimo"].isoformat(),
            "classificacao": classificacao.classificar(
                cliente=ip in ips_clientes, botnet=ip in ips_botnet, rajada=classificacao.rajada(g["tempos"]),
                portas=g["vias_falha"], pais=p and p.cc, dias={classificacao.dia_br(t) for t in g["tempos"]},
                tentativas=g["tentativas"]),
        })
    return linhas, len(ordem)
