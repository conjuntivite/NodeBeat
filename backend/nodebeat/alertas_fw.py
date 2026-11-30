"""Regras de alerta do firewall (puras): eventos de segurança + contagens -> alertas novos, com dedupe por chave."""
from __future__ import annotations

import re
from collections.abc import Callable
from datetime import datetime, timedelta

from . import geoip
from .painel import HABITUAL_FATOR, HABITUAL_MIN

# janela de dedupe por chave: timedelta(0) = sempre alerta; None = uma vez para sempre
REGRAS: dict[str, timedelta | None] = {
    "botnet": timedelta(hours=6), "malware": timedelta(hours=6), "ataque_interno": timedelta(hours=6),
    "admin_externo": timedelta(0), "admin_forca_bruta": timedelta(hours=1), "config_alterada": timedelta(minutes=30),
    "surto_ataques": timedelta(hours=6), "firewall_mudo": None, "aparelho_novo": None,
    "tunel_caiu": timedelta(minutes=30), "vpn_login_estranho": timedelta(0), "wan_caiu": timedelta(minutes=10),
    "ip_publico_mudou": timedelta(0), "failover": timedelta(minutes=10),
}
MUDO = timedelta(minutes=30)
FORCA_BRUTA = 10
BRT = timedelta(hours=-3)
_IPV4 = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")


def chave(tipo: str, ip: str | None) -> str:
    return f"{tipo}:{ip or ''}"


def ip_pppoe(ev: dict) -> str | None:
    """IP no texto de um PPPoE conectado (o último que aparecer)."""
    ips = _IPV4.findall(ev.get("texto") or "")
    return ips[-1] if ips else None


def avaliar(eventos: list[dict], ultimo_evento: datetime | None, cadastro_em: datetime,
            ultimos: dict[str, datetime], agora: datetime, contagem_7d: int, *, contagem_24h: int = 0,
            falhas_10min: int = 0, ip_publico: str | None = None, nome: Callable[[str], str] = lambda ip: ip,
            pais: Callable = geoip.pais) -> list[dict]:
    ult = dict(ultimos)
    out: list[dict] = []

    def alerta(tipo: str, detalhe: str, interno: str | None = None, externo: str | None = None,
               k: str | None = None, inicio: datetime | None = None) -> None:
        k = k or chave(tipo, interno)
        janela = REGRAS[tipo]
        if k in ult and (janela is None or agora - ult[k] < janela):
            return
        ult[k] = agora
        out.append({"tipo": tipo, "chave": k, "inicio": inicio or agora, "detalhe": detalhe,
                    "ip_interno": interno, "ip_externo": externo})

    for e in eventos:
        t, i, x, quando = e.get("tipo"), e.get("interno_ip"), e.get("externo_ip"), e.get("recebido_em")
        texto, usuario = e.get("texto") or "", e.get("usuario")
        if t == "botnet" and i:
            alerta("botnet", f"{nome(i)} contatou botnet em {x or 'destino desconhecido'}", i, x, inicio=quando)
        elif t == "malware" and i:
            alerta("malware", f"Ameaça barrada em {nome(i)}: {texto}", i, x, inicio=quando)
        elif t == "ips" and i and e.get("direcao") in ("saida", "interna"):
            alvo = f" contra {x}" if x else ""
            alerta("ataque_interno", f"{nome(i)} disparou o IPS{alvo}: {texto}", i, x, inicio=quando)
        elif t == "login_admin" and x:
            alerta("admin_externo", f"Login de admin ({usuario or '?'}) no SonicWall vindo de {x}", i, x,
                   inicio=quando)
        elif t == "config":
            alerta("config_alterada", f"Configuração do SonicWall alterada{f' por {usuario}' if usuario else ''}",
                   inicio=quando)
        elif t == "vpn_tunel" and e.get("estado") == "down":
            alerta("tunel_caiu", f"Túnel VPN com {x or '?'} caiu: {e.get('motivo') or texto}", None, x,
                   k=chave("tunel_caiu", x), inicio=quando)
        elif t == "login_vpn":
            p = pais(x) if x else None
            fora = p is not None and p.cc != "BR"
            madrugada = quando is not None and (quando + BRT).hour < 5
            if fora or madrugada:
                motivo = f"de fora do Brasil ({p.nome})" if fora else "de madrugada"
                alerta("vpn_login_estranho", f"Login de VPN de {usuario or '?'} {motivo}, IP {x or '?'}", i, x,
                       inicio=quando)
        elif t == "wan":
            if "failover" in texto.lower():
                alerta("failover", f"Failover de WAN: {texto}", inicio=quando)
            elif e.get("estado") == "down":
                alerta("wan_caiu", f"Link de internet caiu: {texto}", inicio=quando)
            elif e.get("estado") == "up" and ip_publico and (novo := ip_pppoe(e)) and novo != ip_publico:
                alerta("ip_publico_mudou", f"IP público mudou de {ip_publico} para {novo}", inicio=quando)
                ip_publico = novo

    if falhas_10min >= FORCA_BRUTA:
        alerta("admin_forca_bruta", f"{falhas_10min} falhas de login (admin ou VPN) em 10 min")
    habitual = contagem_7d / 7
    if contagem_24h >= HABITUAL_MIN and contagem_24h > HABITUAL_FATOR * habitual:
        alerta("surto_ataques", f"{contagem_24h} ataques recebidos em 24 h (habitual {habitual:.0f} por dia)")
    base = ultimo_evento or cadastro_em
    k = chave("firewall_mudo", None)
    if agora - base >= MUDO and not (k in ult and ult[k] >= base):
        ult.pop(k, None)  # silêncio novo: o alerta do silêncio anterior não conta
        alerta("firewall_mudo", f"Nenhum evento do SonicWall há {int((agora - base).total_seconds() // 60)} min")
    return out
