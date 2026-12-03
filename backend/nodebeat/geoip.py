"""Geolocalização offline por país e provedor (DB-IP Lite, só IPv4)."""
from __future__ import annotations

import csv
import gzip
import ipaddress
import re
from bisect import bisect_right
from dataclasses import dataclass
from pathlib import Path

_DADOS = Path(__file__).parent / "dados"


@dataclass(frozen=True)
class Pais:
    cc: str
    nome: str
    lat: float
    lon: float


# (inícios, fins, ccs, países por cc); None até carregar
_dados: tuple[list[int], list[int], list[str], dict[str, Pais]] | None = None


def carregar(faixas_csv_gz: Path, paises_csv: Path) -> None:
    global _dados
    inicios, fins, ccs = [], [], []
    with gzip.open(faixas_csv_gz, "rt", newline="") as f:
        for ini, fim, cc in csv.reader(f):
            inicios.append(int(ini))
            fins.append(int(fim))
            ccs.append(cc)
    with open(paises_csv, newline="", encoding="utf-8") as f:
        paises = {r["cc"]: Pais(r["cc"], r["nome"], float(r["lat"]), float(r["lon"]))
                  for r in csv.DictReader(f)}
    _dados = (inicios, fins, ccs, paises)


def precarregar() -> None:
    """Carrega a base padrão se ainda não carregou (~3 s); a API chama no startup, fora do event loop."""
    if _dados is None:
        carregar(_DADOS / "geoip-pais.csv.gz", _DADOS / "paises.csv")


def pais(ip: str) -> Pais | None:
    try:
        a = ipaddress.IPv4Address(ip)
    except ValueError:
        return None
    precarregar()
    inicios, fins, ccs, paises = _dados
    n = int(a)
    i = bisect_right(inicios, n) - 1
    if i < 0 or n > fins[i]:
        return None
    return paises.get(ccs[i])


# provedor (ASN) das faixas do Brasil: (inícios, fins, nomes); None até carregar
_asn: tuple[list[int], list[int], list[str]] | None = None
_SUFIXO = re.compile(r"[\s,.-]*\b(LTDA|ME|EPP|EIRELI|S\.?A\.?|S/A)\.?\s*$", re.I)


def _limpo(nome: str) -> str:
    """Tira os sufixos societários do nome registrado ("X TELECOM LTDA - ME" -> "X TELECOM")."""
    while (n := _SUFIXO.sub("", nome)) != nome:
        nome = n
    return nome.strip()


def carregar_asn(faixas_csv_gz: Path) -> None:
    global _asn
    inicios, fins, nomes = [], [], []
    with gzip.open(faixas_csv_gz, "rt", newline="", encoding="utf-8") as f:
        for ini, fim, nome in csv.reader(f):
            inicios.append(int(ini))
            fins.append(int(fim))
            nomes.append(_limpo(nome))
    _asn = (inicios, fins, nomes)


def provedor(ip: str) -> str | None:
    """Nome do dono da faixa do IP público (o provedor de internet), sem sufixo societário."""
    try:
        n = int(ipaddress.IPv4Address(ip))
    except ValueError:
        return None
    if _asn is None:
        carregar_asn(_DADOS / "geoip-asn.csv.gz")
    inicios, fins, nomes = _asn
    i = bisect_right(inicios, n) - 1
    return nomes[i] if i >= 0 and n <= fins[i] else None
