"""Versões e ficha dos equipamentos: comparação de versões, última RouterOS publicada e leitura do sysDescr."""
from __future__ import annotations

import json
import logging
import re
from datetime import datetime, timedelta

log = logging.getLogger(__name__)

CHAVE = "routeros:ultimas"
INTERVALO = timedelta(days=1)
# linha (1º número da versão) -> canal publicado; a linha 6 compara com a long-term, nunca com a 7
FEEDS = {"7": "https://upgrade.mikrotik.com/routeros/NEWESTa7.stable",
         "6": "https://upgrade.mikrotik.com/routeros/NEWEST6.long-term"}
_VERSAO = re.compile(r"^\d+(\.\d+)*$")


def versao(v: str | None) -> tuple[int, ...] | None:
    """"7.25.2" -> (7, 25, 2); rc, beta ou lixo -> None (sem selo é melhor que selo falso)."""
    if not isinstance(v, str):
        return None
    v = v.strip()
    return tuple(int(p) for p in v.split(".")) if _VERSAO.match(v) else None


def ultima_do_feed(texto: str) -> str | None:
    """O feed da MikroTik é "7.25.2 1795173070": versão e data."""
    partes = (texto or "").split()
    return partes[0] if partes and versao(partes[0]) else None


def atualizacao_routeros(atual: str | None, ultimas: dict) -> str | None:
    """A versão publicada da mesma linha, se for mais nova que a instalada."""
    a = versao(atual)
    if not a:
        return None
    ult = ultimas.get(str(a[0]))
    u = versao(ult)
    return ult if u and u > a else None


def firmware_novo(atual: str | None, upgrade: str | None) -> bool:
    """RouterBOOT: a MK já traz um firmware mais novo que o gravado (falta o upgrade + reinício)."""
    a, u = versao(atual), versao(upgrade)
    return bool(a and u and u > a)


def ficha_descr(descr: str | None) -> dict:
    """sysDescr no formato "<fabricante> <modelo>, <versão>, ..." (Dell OS6, UniFi Pro); outro formato fica vazio."""
    out = {"fabricante": None, "modelo": None, "firmware": None}
    partes = [p.strip() for p in (descr or "").split(",")]
    if len(partes) < 2 or not versao(partes[1]):
        return out
    nome = partes[0]
    if nome.lower().startswith("dell"):
        out["fabricante"] = "Dell"
        nome = re.sub(r"^Dell( EMC)?( Networking)?\s*", "", nome, flags=re.I)
    out["modelo"] = nome or None
    out["firmware"] = partes[1]
    return out


async def ultimas(r) -> dict:
    """Chave corrompida ou de outro formato vale como vazia (sem selo), nunca erro na tela."""
    try:
        d = json.loads(await r.get(CHAVE) or "{}")
    except ValueError:
        return {}
    return d if isinstance(d, dict) else {}


def _vencido(lido, agora: datetime) -> bool:
    try:
        return agora - datetime.fromisoformat(lido) >= INTERVALO
    except (TypeError, ValueError):  # ausente ou inválido: lê de novo (e regrava certo)
        return True


async def atualizar_ultimas(r, client, agora: datetime) -> None:
    """Lê os feeds 1x por dia; feed fora mantém a versão anterior. Nunca levanta."""
    try:
        ant = await ultimas(r)
        if not _vencido(ant.get("lido_em"), agora):
            return
        novo = {k: v for k, v in ant.items() if k in FEEDS and versao(v)}
        for linha, url in FEEDS.items():
            try:
                resp = await client.get(url, timeout=10)
                v = ultima_do_feed(resp.text) if resp.status_code == 200 else None
            except Exception as e:
                log.warning("versão RouterOS %s: %s", linha, type(e).__name__)
                v = None
            if v:
                novo[linha] = v
        await r.set(CHAVE, json.dumps({**novo, "lido_em": agora.isoformat()}))
    except Exception as e:
        log.warning("versões RouterOS falharam: %s", type(e).__name__)
