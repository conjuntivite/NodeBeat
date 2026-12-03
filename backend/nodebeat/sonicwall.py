"""Leitor do Enhanced Syslog do SonicWall (puro, sem I/O): linha -> evento de segurança ou None."""
from __future__ import annotations

import ipaddress
import re
from datetime import datetime

from .painel import _externo_c

MAX_LINHA = 2048
_PRI = re.compile(rb"^<\d{1,3}>")
_PAR = re.compile(r'(\w+)=(?:"([^"]*)"|(\S*))')

TIPOS = ("ips", "malware", "botnet", "geoip", "login_admin", "login_admin_falha", "login_vpn", "login_vpn_falha",
         "config", "vpn_tunel", "wan")
# shortcut: m= da documentação do SonicOS e da amostra provisória; conferir com a amostra real (Task 3) antes do deploy
_POR_MSG_ID: dict[int, str] = {
    29: "login_admin", 30: "login_admin_falha", 82: "ips", 608: "ips", 609: "ips", 809: "malware",
    1199: "botnet", 1382: "config", 1198: "geoip", 1200: "botnet",
}
# ataques de fora que a TV mostra agregados por (tipo, IP), sem virar evento um a um (centenas por minuto na sede)
AGREGADOS: dict[int, str] = {1198: "geoip", 1200: "botnet"}
RUIDO = frozenset({97, 98, 537})  # Web site hit, Connection Opened/Closed: ~600/s na sede, nunca gravados
_M = re.compile(rb" m=(\d+) ")
_SRC = re.compile(rb" src=([\d.]+):")
_PALAVRAS: list[tuple[str, re.Pattern]] = [(t, re.compile(p, re.I)) for t, p in (
    ("botnet", r"botnet|command and control"),
    ("malware", r"virus|malware|spyware|capture atp"),
    ("ips", r"ips detection|ips prevention|intrusion"),
    ("geoip", r"geo[ -]ip"),
    ("login_admin", r"administrator login allowed"),
    ("login_admin_falha", r"administrator login denied|admin login failed"),
    ("login_vpn_falha", r"vpn.*(login|authentication).*(fail|denied)|(login|authentication).*(fail|denied).*vpn"),
    ("login_vpn", r"vpn.*(login|authentication).*(success|allowed|connected)"),
    ("vpn_tunel", r"\bike\b|ipsec|tunnel"),
    ("wan", r"pppoe|wan failover|\bwan\b.*link (down|up)|link (down|up).*\bwan\b"),
    ("config", r"configuration.*(change|modified)"),
)]
_DOWN = re.compile(r"down|disconnect|fail|lost|dead|time ?out|not responding", re.I)
_UP = re.compile(r"\bup\b|connected|established|succe", re.I)


def codigo(dado: bytes) -> int | None:
    """O m= da linha, sem o parse completo (o receptor decide o descarte com isto)."""
    m = _M.search(dado[:MAX_LINHA])
    return int(m[1]) if m else None


def ataque(dado: bytes) -> tuple[str, str] | None:
    """(tipo, IP de origem) de um ataque agregável vindo de IP público; None para o resto."""
    tipo = AGREGADOS.get(codigo(dado))
    src = _SRC.search(dado[:MAX_LINHA]) if tipo else None
    try:
        ip = ipaddress.ip_address(src[1].decode()) if src else None
    except ValueError:
        return None
    return (tipo, str(ip)) if ip and ip.is_global else None


def parse(dado: bytes) -> dict[str, str]:
    texto = _PRI.sub(b"", dado[:MAX_LINHA], count=1).decode(errors="replace")
    return {m.group(1): m.group(2) if m.group(2) is not None else m.group(3) for m in _PAR.finditer(texto)}


def endereco(v: str | None) -> tuple[str | None, int | None, str | None]:
    if not v:
        return None, None, None
    ip, porta, iface = (v.split(":") + ["", ""])[:3]
    return ip or None, int(porta) if porta.isdigit() else None, iface or None


def classificar(campos: dict) -> str | None:
    m = _int(campos.get("m"))
    if m in _POR_MSG_ID:
        return _POR_MSG_ID[m]
    msg = campos.get("msg") or ""
    return next((t for t, p in _PALAVRAS if p.search(msg)), None)


def _estado(msg: str) -> str | None:
    return "down" if _DOWN.search(msg) else "up" if _UP.search(msg) else None


def _int(v: str | None) -> int | None:
    return int(v) if v and v.isdigit() else None


def _interno(ip: str | None, redes: list[str], ips_sede: list[str]) -> bool | None:
    """Da sede = faixa privada, sede_redes ou IP público da sede (a WAN do próprio SonicWall), como no painel."""
    try:
        ipaddress.ip_address(ip) if ip else None
    except ValueError:
        return None
    return None if not ip else not _externo_c(ip, tuple(redes), tuple(ips_sede))


def evento(dado: bytes, fw_id: str, recebido_em: datetime, redes: list[str], captura: bool,
           ips_sede: list[str] = ()) -> dict | None:
    campos = parse(dado)
    tipo = classificar(campos)
    if tipo is None and not captura:
        return None
    src_ip, src_porta, _ = endereco(campos.get("src"))
    dst_ip, dst_porta, _ = endereco(campos.get("dst"))
    si, di = _interno(src_ip, redes, ips_sede), _interno(dst_ip, redes, ips_sede)
    direcao, interno, externo = None, None, None
    if si and di:
        direcao, interno = "interna", src_ip
    elif si and di is False:
        direcao, interno, externo = "saida", src_ip, dst_ip
    elif si is False and di:
        direcao, interno, externo = "entrada", dst_ip, src_ip
    elif si is False:  # destino público sem ser da sede: é a WAN do SonicWall (ips_publicos_sede não cadastrado)
        direcao, externo = "entrada", src_ip
    return {"fw_id": fw_id, "recebido_em": recebido_em, "tipo": tipo, "msg_id": _int(campos.get("m")),
            "categoria": campos.get("c"), "prioridade": _int(campos.get("pri")),
            "src_ip": src_ip, "src_porta": src_porta, "dst_ip": dst_ip, "dst_porta": dst_porta,
            "interno_ip": interno, "externo_ip": externo, "direcao": direcao,
            "usuario": campos.get("usr") or campos.get("user"), "texto": campos.get("msg", ""),
            "estado": _estado(campos.get("msg", "")) if tipo in ("vpn_tunel", "wan") else None,
            "motivo": (campos.get("msg") or None) if tipo in ("vpn_tunel", "wan") else None,
            "bruto": dado[:MAX_LINHA].decode(errors="replace") if captura else None}


# Entradas pela internet (srcZone=WAN): 537 = conexão fechada (com totais), 1198/1200 = bloqueio GEO-IP/BOTNET.
ENTRADA = frozenset({537, 1198, 1200})
_SUFIXO_REGRA = re.compile(r"_\d+$")  # nos bloqueios o SonicWall põe o id da regra: "RECEPÇÃO_256"


def entrada(dado: bytes) -> dict | None:
    """Uma linha de entrada da WAN traduzida; None para o resto (o filtro em bytes vem antes do parse)."""
    m = codigo(dado)
    if m not in ENTRADA or b"srcZone=WAN" not in dado[:MAX_LINHA]:
        return None
    c = parse(dado)
    ip_ext, src_porta, _ = endereco(c.get("src"))
    ip_int, porta_int, _ = endereco(c.get("dst"))
    ip_pub, porta, _ = endereco(c.get("natDst")) if c.get("natDst") else (ip_int, porta_int, None)
    try:
        if not (ip_ext and ip_int and ip_pub and porta) or not ipaddress.ip_address(ip_ext).is_global:
            return None
        ipaddress.ip_address(ip_int), ipaddress.ip_address(ip_pub)
    except ValueError:
        return None
    if m == 537:
        resultado = "conectou" if (_int(c.get("rpkt")) or 0) > 0 else "sem_resposta"
    else:
        resultado = "bloqueado"
    regra = c.get("rule")
    return {"proto": (c.get("proto") or "").split("/")[0] or "?", "porta": porta, "ip_publico": ip_pub,
            "ip_interno": ip_int, "porta_interna": porta_int, "ip_externo": ip_ext, "src_porta": src_porta,
            "regra": _SUFIXO_REGRA.sub("", regra) if regra else None, "resultado": resultado,
            "bytes": (_int(c.get("sent")) or 0) + (_int(c.get("rcvd")) or 0)}
