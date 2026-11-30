"""Leitor do Enhanced Syslog do SonicWall (puro, sem I/O): linha -> evento de segurança ou None."""
from __future__ import annotations

import ipaddress
import re
from datetime import datetime

MAX_LINHA = 2048
_PRI = re.compile(rb"^<\d{1,3}>")
_PAR = re.compile(r'(\w+)=(?:"([^"]*)"|(\S*))')


def parse(dado: bytes) -> dict[str, str]:
    texto = _PRI.sub(b"", dado[:MAX_LINHA], count=1).decode(errors="replace")
    return {m.group(1): m.group(2) if m.group(2) is not None else m.group(3) for m in _PAR.finditer(texto)}


def endereco(v: str | None) -> tuple[str | None, int | None, str | None]:
    if not v:
        return None, None, None
    ip, porta, iface = (v.split(":") + ["", ""])[:3]
    return ip or None, int(porta) if porta.isdigit() else None, iface or None


def classificar(campos: dict) -> str | None:
    return None


def _int(v: str | None) -> int | None:
    return int(v) if v and v.isdigit() else None


def _interno(ip: str | None, redes: list[str]) -> bool | None:
    try:
        a = ipaddress.ip_address(ip) if ip else None
    except ValueError:
        return None
    return None if a is None else any(a in ipaddress.ip_network(r, strict=False) for r in redes)


def evento(dado: bytes, fw_id: str, recebido_em: datetime, redes: list[str], captura: bool) -> dict | None:
    campos = parse(dado)
    tipo = classificar(campos)
    if tipo is None and not captura:
        return None
    src_ip, src_porta, _ = endereco(campos.get("src"))
    dst_ip, dst_porta, _ = endereco(campos.get("dst"))
    si, di = _interno(src_ip, redes), _interno(dst_ip, redes)
    direcao, interno, externo = None, None, None
    if si and di:
        direcao, interno = "interna", src_ip
    elif si and di is False:
        direcao, interno, externo = "saida", src_ip, dst_ip
    elif si is False and di:
        direcao, interno, externo = "entrada", dst_ip, src_ip
    return {"fw_id": fw_id, "recebido_em": recebido_em, "tipo": tipo, "msg_id": _int(campos.get("m")),
            "categoria": campos.get("c"), "prioridade": _int(campos.get("pri")),
            "src_ip": src_ip, "src_porta": src_porta, "dst_ip": dst_ip, "dst_porta": dst_porta,
            "interno_ip": interno, "externo_ip": externo, "direcao": direcao, "usuario": campos.get("usr"),
            "texto": campos.get("msg", ""), "bruto": dado[:MAX_LINHA].decode(errors="replace") if captura else None}
