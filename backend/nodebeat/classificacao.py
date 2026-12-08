"""Comportamento de um IP atacante e a ação que a pessoa deve tomar (puro). O NodeBeat só sugere: não bloqueia nada."""
from __future__ import annotations

from datetime import date, datetime, timedelta

from .rules import SP

RAJADA_N, RAJADA_JANELA = 10, timedelta(minutes=10)
PORTAS_SCAN = 10
DIAS_RECORRENTE = 2
MESMA_PORTA_MIN = 2

# (comportamento, ação): a primeira regra que bater vence; cliente vem antes de tudo (nunca sugerir bloquear cliente)
CLIENTE = ("Cliente validado", "Monitoramento de disponibilidade")
BOTNET = ("Botnet", "Bloqueio pelo SonicWall")
FLOOD = ("Possível flood", "Investigar possível flood")
PORT_SCAN = ("Possível port scan", "Alerta de possível port scan")
ESTRANGEIRO = ("Estrangeiro recorrente", "Alerta de segurança")
MESMA_PORTA = ("Mesma porta", "Verificar possível equipamento de cliente")


def dia_br(d: datetime) -> date:
    return d.astimezone(SP).date()


def rajada(tempos: list[datetime]) -> bool:
    """Algum intervalo de RAJADA_JANELA com RAJADA_N tentativas ou mais; `tempos` em ordem."""
    return any(tempos[i + RAJADA_N - 1] - tempos[i] <= RAJADA_JANELA for i in range(len(tempos) - RAJADA_N + 1))


def classificar(*, cliente: bool, botnet: bool, rajada: bool, portas: set[str], pais: str | None, dias: set[date],
                tentativas: int) -> dict | None:
    regras = (
        (cliente, CLIENTE),
        (botnet, BOTNET),
        (rajada, FLOOD),
        (len(portas) >= PORTAS_SCAN, PORT_SCAN),
        (pais is not None and pais != "BR" and len(dias) >= DIAS_RECORRENTE, ESTRANGEIRO),
        (pais == "BR" and len(portas) == 1 and tentativas >= MESMA_PORTA_MIN, MESMA_PORTA),
    )
    for bateu, (comportamento, acao) in regras:
        if bateu:
            return {"comportamento": comportamento, "acao": acao}
    return None


def barrados(janelas: list[dict], portas: dict[str, list[str]], ips_clientes: set[str] | frozenset[str],
             pais_de=None) -> list[dict]:
    """Janelas de 10 min do SonicWall (store.janelas_sonicwall) -> um IP por linha com a classificação; mais tentativas
    primeiro."""
    if pais_de is None:
        from . import geoip
        pais_de = geoip.pais
    por_ip: dict[str, dict] = {}
    for d in janelas:
        g = por_ip.setdefault(d["ip"], {"tipos": set(), "n": 0, "primeiro": d["primeiro"], "ultimo": d["ultimo"],
                                        "por_janela": {}})
        g["tipos"].add(d["tipo"])
        g["n"] += d["n"]
        g["primeiro"], g["ultimo"] = min(g["primeiro"], d["primeiro"]), max(g["ultimo"], d["ultimo"])
        g["por_janela"][d["quando"]] = g["por_janela"].get(d["quando"], 0) + d["n"]
    out = []
    for ip, g in por_ip.items():
        p, ps = pais_de(ip), portas.get(ip, [])
        out.append({"ip": ip, "pais": p and p.cc, "pais_nome": p and p.nome, "tipos": sorted(g["tipos"]), "n": g["n"],
                    "primeiro": g["primeiro"], "ultimo": g["ultimo"], "portas": ps,
                    "classificacao": classificar(
                        cliente=ip in ips_clientes, botnet="botnet" in g["tipos"],
                        # shortcut: janelas fixas de 10 min; uma rajada que cruza a borda de duas janelas não conta
                        rajada=any(n >= RAJADA_N for n in g["por_janela"].values()),
                        portas=set(ps), pais=p and p.cc, dias={dia_br(t) for t in g["por_janela"]}, tentativas=g["n"])})
    return sorted(out, key=lambda x: (-x["n"], x["ip"]))
