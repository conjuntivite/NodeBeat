"""Lista de aparelhos de um switch (lote 5a): junta as linhas gravadas com o estado das portas. Puro, sem I/O."""
from __future__ import annotations

import ipaddress
import re
from datetime import datetime, timedelta

PRESENTE = timedelta(minutes=10)
TROCA = timedelta(hours=24)
REPETIDO = timedelta(hours=1)
PORTA_LIVRE = timedelta(days=7)
MAIOR_REDE = 22
RESSALVA = "Aparelho desligado com IP fixo não aparece: livre quer dizer sem uso visto"


def num_porta(nome: str) -> str | None:
    m = re.search(r"(\d+)\D*$", str(nome))
    return m.group(1) if m else None


def _num(nome) -> int:
    n = num_porta(nome)
    return int(n) if n else 1 << 30


def ips_livres(rede: str | None, usados: set[str]) -> dict:
    if not rede:
        return {"rede": None, "faixas": [], "motivo": "Rede do switch não identificada"}
    net = ipaddress.ip_network(rede, strict=False)
    if net.prefixlen < MAIOR_REDE:
        return {"rede": str(net), "faixas": [], "motivo": f"Rede maior que /{MAIOR_REDE}: não calculado"}
    faixas: list[dict] = []
    for h in net.hosts():
        if str(h) in usados:
            continue
        if faixas and int(ipaddress.ip_address(faixas[-1]["ate"])) + 1 == int(h):
            faixas[-1]["ate"], faixas[-1]["n"] = str(h), faixas[-1]["n"] + 1
        else:
            faixas.append({"de": str(h), "ate": str(h), "n": 1})
    return {"rede": str(net), "faixas": faixas, "motivo": None}


def _iso(d):
    return d.isoformat() if isinstance(d, datetime) else d


def _chave(porta: str) -> str | None:
    """Linha do UniFi ("12") casa pelo número; nome SNMP ("Gi1/0/1") só pelo nome exato (Te1/0/1 também é "1")."""
    return num_porta(porta) if str(porta).isdigit() else None


def montar(linhas: list[dict], portas: dict[str, dict], ips_switches: set[str],
           portas_uplink_unifi: set[str], agora: datetime, macs_switches: set[str] = frozenset()) -> dict:
    por_num = {num_porta(n): v for n, v in portas.items()}
    uplink = {l["porta"] for l in linhas
              if (l.get("ip") and l["ip"] in ips_switches) or l["mac"] in macs_switches
              or num_porta(l["porta"]) in portas_uplink_unifi}
    aparelhos = []
    for l in linhas:
        if l["porta"] in uplink:
            continue
        trocou = l.get("trocou_em") and l["trocou_em"] >= agora - TROCA
        aparelhos.append({
            "mac": l["mac"], "ip": l.get("ip"), "nome": l.get("nome"), "fabricante": l.get("fabricante"),
            "porta": l["porta"], "link": portas.get(l["porta"]) or por_num.get(_chave(l["porta"])),
            "visto_ultimo": _iso(l["visto_ultimo"]), "presente": l["visto_ultimo"] >= agora - PRESENTE,
            "porta_anterior": l.get("porta_anterior") if trocou else None,
            "trocou_em": _iso(l["trocou_em"]) if trocou else None,
        })
    aparelhos.sort(key=lambda x: (_num(x["porta"]), x["mac"]))
    por_ip: dict[str, list[str]] = {}
    for l in linhas:
        if l.get("ip") and l["visto_ultimo"] >= agora - REPETIDO:
            por_ip.setdefault(l["ip"], []).append(l["mac"])
    recentes = [l["porta"] for l in linhas if l["visto_ultimo"] >= agora - PORTA_LIVRE]
    vistas, vistas_num = set(recentes), {_chave(p) for p in recentes} - {None}
    livres = sorted((n for n, v in portas.items() if not v.get("up") and n not in vistas and num_porta(n) not in vistas_num),
                    key=_num)
    up_num = {_chave(u) for u in uplink} - {None}

    def estado(n: str) -> str:
        if n in uplink or num_porta(n) in up_num:
            return "uplink"
        return "livre" if n in livres else "uso"
    return {
        "portas": [{"nome": n, "estado": estado(n)} for n in sorted(portas, key=_num)],
        "aparelhos": aparelhos,
        "uplinks": sorted(({"porta": p, "n": sum(l["porta"] == p for l in linhas)} for p in uplink),
                          key=lambda u: _num(u["porta"])),
        "ips_repetidos": [{"ip": ip, "macs": sorted(m)} for ip, m in sorted(por_ip.items()) if len(m) > 1],
        "portas_livres": livres,
    }
