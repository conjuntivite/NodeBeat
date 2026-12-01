"""Syslog do Dell OS6 (N1148T-ON) -> evento no formato dos switches UniFi (puro).

Linha: `<PRI> Mmm dd hh:mm:ss <ip>-<unidade> PROC[tarefa]: arquivo.c(n) seq %% mensagem\\0`.
Só fica o que interessa; ruído e as cópias do TRAPMGR (login, falha, sessão) viram None.
"""
from __future__ import annotations

import re
from datetime import datetime

_LINHA = re.compile(r"^<(?P<pri>\d{1,3})>.*?%% ?(?P<msg>.*)$", re.S)
_CLI = re.compile(r"^\[CLI:(?P<usuario>[^:\]]+):(?P<ip>[^\]]*)\] (?P<texto>.+)$")
_FALHA = re.compile(r"^User (?P<usuario>\S+) Failed to login")
_LINK = re.compile(r"^Link (?P<estado>Up|Down): (?P<iface>\S*?(?P<n>\d+))(?!\S)")
_RUIDO = ("SUPPORT-ASSIST", "DNS Client", "sshdEvent", "Application Started", "Administrative Command",
          "Configuration propagation", "Session ", "Failed User Login", "has changed", "has finished the copy",
          "logged in to enable mode")
# severidade do syslog (PRI % 8) na escala da UniFi; info/notice/debug desconhecidos são descartados
_SEV = {0: "critical", 1: "critical", 2: "critical", 3: "high", 4: "medium"}


def evento(dado: bytes, mk_id: str, recebido_em: datetime) -> dict | None:
    m = _LINHA.match(dado[:2048].decode("utf-8", errors="replace").replace("\x00", "").strip())
    if not m:
        return None
    msg = m["msg"].strip()
    if any(r in msg for r in _RUIDO):
        return None
    sev = None
    campos: dict = {"porta": None, "cliente": None, "mac": None, "ip": None}
    if c := _CLI.match(msg):
        u, ip, texto = c["usuario"], c["ip"], c["texto"]
        campos |= {"usuario": u, "ip": ip or None}
        if texto == "User has successfully logged in":
            tipo, mensagem = "login", f"{u} entrou de {ip}"
        elif texto == "User has logged out":
            tipo, mensagem = "logout", f"{u} saiu ({ip})"
        else:
            tipo, mensagem = "mudanca_admin", f"{u} executou: {texto}"
    elif f := _FALHA.match(msg):
        campos["usuario"] = f["usuario"]
        tipo, mensagem, sev = "login_falha", f"Falha de login do usuário {f['usuario']}", "medium"
    elif lk := _LINK.match(msg):
        iface = lk["iface"]
        campos["porta"] = int(lk["n"])  # shortcut: só o nº final (unidade 1); com pilha de switches, guardar o nome inteiro
        up = lk["estado"] == "Up"
        tipo, mensagem = ("cliente_conectou" if up else "cliente_desconectou"), f"{iface} {'com' if up else 'sem'} link"
    else:
        sev = _SEV.get(int(m["pri"]) % 8)
        if sev is None:
            return None
        tipo, mensagem = "outro", msg
    return {"mk_id": mk_id, "origem": "dell", "recebido_em": recebido_em, "tipo": tipo,
            "severidade": sev, "campos": campos, "mensagem": mensagem}
