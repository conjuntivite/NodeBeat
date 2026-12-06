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
    "cpu_alta": timedelta(hours=1), "conexoes_surto": timedelta(hours=6),
    "licenca_vencendo": timedelta(days=7), "conflito_ip": timedelta(hours=6),
}
CONFLITO_JANELA = timedelta(hours=1)
LICENCA_DIAS = 30
MUDO = timedelta(minutes=30)
CPU_ALTA, CPU_JANELA = 90, timedelta(minutes=10)
SURTO_CONEXOES, SURTO_DIAS_MIN = 3, 3
FORCA_BRUTA = 10
BRT = timedelta(hours=-3)
_IPV4 = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")


def chave(tipo: str, ip: str | None) -> str:
    return f"{tipo}:{ip or ''}"


class _Coletor:
    """Alertas novos com dedupe por chave (REGRAS); lembra o que já abriu nesta rodada."""

    def __init__(self, ultimos: dict[str, datetime], agora: datetime) -> None:
        self.ult, self.agora, self.out = dict(ultimos), agora, []

    def __call__(self, tipo: str, detalhe: str, interno: str | None = None, externo: str | None = None,
                 k: str | None = None, inicio: datetime | None = None) -> None:
        k = k or chave(tipo, interno)
        janela = REGRAS[tipo]
        if k in self.ult and (janela is None or self.agora - self.ult[k] < janela):
            return
        self.ult[k] = self.agora
        self.out.append({"tipo": tipo, "chave": k, "inicio": inicio or self.agora, "detalhe": detalhe,
                         "ip_interno": interno, "ip_externo": externo})


def ip_pppoe(ev: dict) -> str | None:
    """IP no texto de um PPPoE conectado (o último que aparecer)."""
    ips = _IPV4.findall(ev.get("texto") or "")
    return ips[-1] if ips else None


def avaliar(eventos: list[dict], ultimo_evento: datetime | None, cadastro_em: datetime,
            ultimos: dict[str, datetime], agora: datetime, contagem_7d: int, *, contagem_24h: int = 0,
            falhas_10min: int = 0, ip_publico: str | None = None, nome: Callable[[str], str] = lambda ip: ip,
            pais: Callable = geoip.pais, peers_vpn: set[str] | None = None) -> list[dict]:
    """peers_vpn: peers da tabela de SAs (SNMP); com ela, queda de túnel pelo syslog só conta para peer conhecido."""
    alerta = _Coletor(ultimos, agora)
    ult = alerta.ult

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
        elif t == "vpn_tunel" and e.get("estado") == "down" and peers_vpn is None:  # com tabela de SAs, a queda vem dela (2 min)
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
    return alerta.out


TUNEL_CONFIRMA = timedelta(minutes=2)


def tuneis_pendentes(antes: list[str] | None, sumidos: dict[str, str], agora_peers: list[str], agora: datetime,
                     fora: set[str]) -> tuple[dict[str, str], list[str]]:
    """Túnel que sumiu da tabela de SAs só cai depois de 2 min ausente; avisa uma vez.
    sumidos: peer -> ISO de quando sumiu. fora: peers de MK já fora do ar (a MK avisou). Devolve (sumidos, caidos)."""
    novos, caidos = {}, []
    for peer in (set(antes or ()) | set(sumidos)) - set(agora_peers) - fora:
        desde = sumidos.get(peer) or agora.isoformat()
        if agora - datetime.fromisoformat(desde) >= TUNEL_CONFIRMA:
            caidos.append(peer)
        else:
            novos[peer] = desde
    return novos, sorted(caidos)


def avaliar_saude(amostras: list[dict], agora: datetime, *, historico: list[dict] = (),
                  ultimos: dict[str, datetime] | None = None, tuneis_caidos: list[str] = ()) -> list[dict]:
    """amostras: SNMP recentes (as dos últimos 10 min bastam); historico: amostras da mesma hora nos dias anteriores;
    tuneis_caidos: peers fora da tabela de SAs há 2 min (tuneis_pendentes)."""
    alerta = _Coletor(ultimos or {}, agora)
    janela = [a for a in amostras if a["em"] >= agora - CPU_JANELA and a.get("cpu") is not None]
    cobre = janela and agora - min(a["em"] for a in janela) >= CPU_JANELA - timedelta(minutes=1)
    if cobre and all(a["cpu"] >= CPU_ALTA for a in janela):
        alerta("cpu_alta", f"CPU do SonicWall em {janela[-1]['cpu']}% há 10 min")
    atual = max(amostras, key=lambda a: a["em"], default=None)
    hist = [a for a in historico if a.get("conexoes") is not None]
    if atual and atual.get("conexoes") is not None and len({a["em"].date() for a in hist}) >= SURTO_DIAS_MIN:
        media = sum(a["conexoes"] for a in hist) / len(hist)
        if atual["conexoes"] > SURTO_CONEXOES * media:
            alerta("conexoes_surto", f"{atual['conexoes']} conexões simultâneas (habitual {media:.0f} neste horário)")
    for peer in sorted(tuneis_caidos):
        alerta("tunel_caiu", f"Túnel VPN com {peer} sumiu da tabela do SonicWall", None, peer,
               k=chave("tunel_caiu", peer))
    return alerta.out


def licencas_vencendo(licencas: list[dict], agora: datetime, ultimos: dict[str, datetime] | None = None) -> list[dict]:
    alerta = _Coletor(ultimos or {}, agora)
    for lic in licencas:
        vence = lic.get("vence_em")
        if vence is not None and (vence - agora.date()).days <= LICENCA_DIAS:
            dias = (vence - agora.date()).days
            quando = f"vence em {dias} dias ({vence:%d/%m/%Y})" if dias >= 0 else f"venceu em {vence:%d/%m/%Y}"
            alerta("licenca_vencendo", f"Licença {lic['servico']} do SonicWall {quando}",
                   k=chave("licenca_vencendo", lic["servico"]))
    return alerta.out


def conflitos_ip(vistos: dict[str, list[list[str]]], arp: list[dict], agora: datetime) -> tuple[dict, list[dict]]:
    """Conflito de IP pela tabela ARP: o IP voltou a um MAC que já teve na última hora (A -> B -> A), ou aparece
    com 2 MACs na mesma leitura. Uma troca só (aparelho trocado, DHCP) não é conflito.
    vistos: IP -> trocas [[mac, iso], ...] (guardado entre leituras); devolve (vistos novos, conflitos de agora)."""
    corte = (agora - CONFLITO_JANELA).isoformat()
    por_ip: dict[str, set[str]] = {}
    for e in arp:
        por_ip.setdefault(e["ip"], set()).add(e["mac"])
    novos: dict[str, list[list[str]]] = {}
    conflitos = []
    for ip in sorted(set(vistos) | set(por_ip)):
        trocas = list(vistos.get(ip, []))
        for mac in sorted(por_ip.get(ip, ())):
            if not trocas or trocas[-1][0] != mac:
                trocas.append([mac, agora.isoformat()])
        trocas = [t for t in trocas[:-1] if t[1] >= corte] + trocas[-1:]  # a última fica: é o MAC atual
        if trocas[-1][1] >= corte:
            novos[ip] = trocas
        seq = [t[0] for t in trocas]
        if len(por_ip.get(ip, ())) > 1 or len(seq) > len(set(seq)):
            conflitos.append({"ip": ip, "macs": sorted(set(seq) | por_ip.get(ip, set())), "visto_em": agora.isoformat()})
    return novos, conflitos


def alertar_conflitos(conflitos: list[dict], agora: datetime, ultimos: dict[str, datetime] | None = None) -> list[dict]:
    alerta = _Coletor(ultimos or {}, agora)
    for c in conflitos:
        alerta("conflito_ip", f"Conflito de IP: {c['ip']} usado por {' e '.join(c['macs'])}", c["ip"])
    return alerta.out
