"""Aparelhos da rede: tabela ARP do firewall por SNMP e fabricante pelo MAC (tabela OUI local, sem rede)."""
from __future__ import annotations

import csv
import gzip
import io
from functools import cache
from pathlib import Path

from . import snmp
from .mapa import norm_mac

OID_ARP = "1.3.6.1.2.1.4.22.1.2"  # ipNetToMediaPhysAddress; o IP são os 4 últimos números do OID
_OUI = Path(__file__).parent / "dados" / "oui.csv.gz"
_IGNORAR = {"00:00:00:00:00:00", "ff:ff:ff:ff:ff:ff"}


async def ler_arp(ip: str, community: str, walk=snmp.walk) -> list[tuple[str, str]]:
    out = []
    for oid, valor in await walk(ip, community, OID_ARP):
        mac = norm_mac(valor.hex() if isinstance(valor, bytes) else str(valor))
        if mac and mac.lower() not in _IGNORAR:
            out.append((".".join(oid.split(".")[-4:]), mac.lower()))
    return out


@cache
def _tabela() -> dict[str, str]:
    return dict(csv.reader(io.StringIO(gzip.decompress(_OUI.read_bytes()).decode())))


def fabricante(mac: str) -> str | None:
    """Prefixo mais longo primeiro: MA-S (9 hex), MA-M (7), MA-L (6); blocos menores são revendidos pela IEEE."""
    hexa, tabela = mac.replace(":", "").upper(), _tabela()
    return next((f for n in (9, 7, 6) if (f := tabela.get(hexa[:n]))), None)
