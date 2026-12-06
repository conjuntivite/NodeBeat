"""Saúde, interfaces e túneis do firewall por SNMP v2c (só leitura) e a banda a partir das amostras."""
from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

from . import snmp
from .aparelhos import OID_ARP

SP = ZoneInfo("America/Sao_Paulo")

_SONIC = "1.3.6.1.4.1.8741.1.3"
# shortcut: OIDs da MIB SonicWall pela documentação; conferir com um walk no SonicWall real (Task 10) e anotar a versão
OIDS = {
    "cpu": f"{_SONIC}.1.3.0", "ram": f"{_SONIC}.1.4.0",
    "conexoes": f"{_SONIC}.1.2.0", "conexoes_max": f"{_SONIC}.1.1.0",
    "if_nome": "1.3.6.1.2.1.31.1.1.1.1", "if_status": "1.3.6.1.2.1.2.2.1.8",
    "if_rx": "1.3.6.1.2.1.31.1.1.1.6", "if_tx": "1.3.6.1.2.1.31.1.1.1.10",
    # tabela de SAs (sonicSAStatEntry): coluna 2 = peer, coluna 14 = nome da política
    "sa_peer": f"{_SONIC}.2.1.1.1.2", "sa_nome": f"{_SONIC}.2.1.1.1.14",
    # conferido no TZ370 (05/12): 7 = criado (MM/DD/YYYY HH:MM:SS, hora local), 9 = bytes cifrados (enviados), 11 = decifrados
    "sa_desde": f"{_SONIC}.2.1.1.1.7", "sa_tx": f"{_SONIC}.2.1.1.1.9", "sa_rx": f"{_SONIC}.2.1.1.1.11",
    # a mesma ARP dos aparelhos (lida a cada 10 min); aqui a cada leitura de saúde, para pegar IP alternando de MAC
    "arp_mac": OID_ARP,
    # ficha (MIB SonicWall snwlSys*; conferido no TZ 370 com SonicOS 7.3.4) e o sysName
    "modelo": "1.3.6.1.4.1.8741.2.1.1.1.0", "serie": "1.3.6.1.4.1.8741.2.1.1.2.0",
    "firmware": "1.3.6.1.4.1.8741.2.1.1.3.0", "rom": "1.3.6.1.4.1.8741.2.1.1.4.0", "nome": "1.3.6.1.2.1.1.5.0",
}
_FICHA = ("modelo", "serie", "firmware", "rom", "nome")


def _texto(v) -> str | None:
    return v.decode(errors="replace") if isinstance(v, bytes) else (str(v) if v is not None else None)


def _num(v) -> int | None:
    return v if isinstance(v, int) else None


def _desde(v) -> str | None:
    try:
        return datetime.strptime(_texto(v) or "", "%m/%d/%Y %H:%M:%S").replace(tzinfo=SP).isoformat()
    except ValueError:
        return None


def _por_indice(linhas: list[tuple[str, object]], prefixo: str) -> dict[str, object]:
    return {o[len(prefixo) + 1:]: v for o, v in linhas}


async def ler(ip: str, community: str, get=snmp.get, walk=snmp.walk) -> dict:
    """OID sem resposta vira None (ou lista vazia); timeout levanta SnmpErro para o worker marcar o SNMP como fora."""
    d: dict = {k: await get(ip, community, OIDS[k]) for k in ("cpu", "ram", "conexoes", "conexoes_max")}
    t = {k: _por_indice(await walk(ip, community, OIDS[k]), OIDS[k])
         for k in ("if_nome", "if_status", "if_rx", "if_tx", "sa_peer", "sa_nome", "sa_desde", "sa_tx", "sa_rx", "arp_mac")}
    d["interfaces"] = [{"nome": _texto(nome), "up": t["if_status"].get(i) == 1,
                        "rx_bytes": t["if_rx"].get(i), "tx_bytes": t["if_tx"].get(i)}
                       for i, nome in t["if_nome"].items()]
    d["arp"] = [{"ip": i.split(".", 1)[1], "mac": mac.hex(":"), "if": i.split(".", 1)[0]}
                for i, mac in t["arp_mac"].items()
                if isinstance(mac, bytes) and len(mac) == 6 and any(mac) and "." in i]  # MAC zerado = entrada incompleta
    d["tuneis"] = [{"peer": _texto(peer), "nome": _texto(t["sa_nome"].get(i)), "rx": _num(t["sa_rx"].get(i)),
                    "tx": _num(t["sa_tx"].get(i)), "desde": _desde(t["sa_desde"].get(i))} for i, peer in t["sa_peer"].items()]
    try:  # a ficha é extra: timeout nela não pode marcar o SNMP como fora nem perder a amostra
        ficha = {k: _texto(await get(ip, community, OIDS[k])) or None for k in _FICHA}
    except snmp.SnmpErro:
        ficha = {"modelo": None, "firmware": None}
    # sem modelo nem firmware a MIB não é da SonicWall: sem ficha
    d["ficha"] = {"fabricante": "SonicWall", **ficha} if ficha["modelo"] or ficha["firmware"] else None
    return d


def banda(amostras: list[dict]) -> list[dict]:
    """[{nome, up, serie: [{em, rx_bps, tx_bps}]}] por interface; contador que voltou (reinício) não vira ponto."""
    out: dict[str, dict] = {}
    anterior: dict[str, tuple[datetime, int, int]] = {}
    for a in sorted(amostras, key=lambda x: x["em"]):
        for i in a.get("interfaces") or []:
            nome, rx, tx = i["nome"], i.get("rx_bytes"), i.get("tx_bytes")
            linha = out.setdefault(nome, {"nome": nome, "up": i.get("up"), "serie": []})
            linha["up"] = i.get("up")
            if rx is None or tx is None:
                continue
            if nome in anterior:
                em0, rx0, tx0 = anterior[nome]
                seg = (a["em"] - em0).total_seconds()
                if seg > 0 and rx >= rx0 and tx >= tx0:
                    linha["serie"].append({"em": a["em"], "rx_bps": (rx - rx0) * 8 / seg,
                                           "tx_bps": (tx - tx0) * 8 / seg})
            anterior[nome] = (a["em"], rx, tx)
    return list(out.values())
