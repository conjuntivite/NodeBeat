"""Seguranca das MKs: leitura do estado (so leitura, usuario monitor) e diagnostico puro de invasao/exposicao."""
from __future__ import annotations

import ipaddress
import re

from librouteros.exceptions import LibRouterosError

from nodebeat import alteracoes

SUSPEITO = re.compile(r"user add|ssh-keys|export|fetch|/file", re.I)
GRUPO_RW = "nodebeat-rw"
NOSSOS = {"admin", "monitor", GRUPO_RW}
NOTA_2WAN = "faça manualmente (duas WANs)"
PENDENCIAS = ["Trocar a senha do admin pelo Winbox",
              "Trocar a chave do IPsec com a sede (a configuração pode ter sido exportada)",
              "Atualizar o RouterOS (ou reinstalar, se a invasão for antiga)"]
_COMANDOS = {"users": "/user", "groups": "/user/group", "ssh_keys": "/user/ssh-keys", "scheduler": "/system/scheduler",
             "scripts": "/system/script", "files": "/file", "services": "/ip/service", "filter": "/ip/firewall/filter",
             "address_lists": "/ip/firewall/address-list", "dns": "/ip/dns", "dns_static": "/ip/dns/static",
             "snmp": "/snmp/community", "routes": "/ip/route", "addresses": "/ip/address", "interfaces": "/interface",
             "ipsec_peers": "/ip/ipsec/peer", "resource": "/system/resource"}
_NAO_PUBLICAS = [ipaddress.ip_network(n) for n in
                 ("0.0.0.0/8", "10.0.0.0/8", "100.64.0.0/10", "127.0.0.0/8", "169.254.0.0/16", "172.16.0.0/12", "192.168.0.0/16")]


def ler(api) -> dict:
    def pegar(cmd):
        try:
            return list(api(cmd + "/print"))
        except (OSError, LibRouterosError):  # sem permissao ou conexao: vira vazio, nao derruba a leitura
            return []
    out = {k: pegar(c) for k, c in _COMANDOS.items()}
    out["dns"] = (out["dns"] or [{}])[0]
    out["resource"] = (out["resource"] or [{}])[0]
    out["log_chaves"] = [r for r in pegar("/log") if re.search(r"key imported|publickey accepted", str(r.get("message", "")), re.I)]
    return out


def wan_unica(leitura: dict) -> str | None:
    """Interface WAN, ou None se houver mais de uma rota default ativa (ou nenhuma reconhecivel)."""
    ativas = [r for r in leitura["routes"] if r.get("dst-address") == "0.0.0.0/0" and r.get("active") and not r.get("disabled")]
    if len(ativas) != 1:
        return None
    return alteracoes.wan(leitura["addresses"], leitura["routes"], {i["name"] for i in leitura["interfaces"]}, None)


def porta_winbox(leitura: dict) -> int:
    return next((int(s["port"]) for s in leitura["services"] if s.get("name") == "winbox" and s.get("port")), 8291)


def _publico(ip) -> bool:
    try:
        a = ipaddress.ip_address(str(ip))
    except ValueError:
        return False
    return not any(a in n for n in _NAO_PUBLICAS)


def _politicas(grupo: dict) -> set[str]:
    return {p for p in str(grupo.get("policy", "")).split(",") if p and not p.startswith("!")}


def _achado(tipo, gravidade, titulo, detalhe="", alvo=None, corrigivel=True, nota=None) -> dict:
    return {"chave": tipo if alvo is None else f"{tipo}:{alvo}", "tipo": tipo, "gravidade": gravidade, "titulo": titulo,
            "detalhe": detalhe, "alvo": alvo or "", "corrigivel": corrigivel, "nota": nota}


def _drop_geral(r: dict, wan: str | None) -> bool:
    return (r.get("chain") == "input" and r.get("action") == "drop" and not r.get("disabled")
            and not r.get("src-address") and not r.get("src-address-list") and not r.get("dst-port")
            and r.get("in-interface") in (None, "", wan))


def diagnosticar(leitura: dict, conhecidos: list[dict], tentativas_menos2: int, ip_publico: str | None) -> dict:
    nosso = {(c["tipo"], c["alvo"]) for c in conhecidos}
    achados: list[dict] = []

    def add(tipo, gravidade, titulo, detalhe="", alvo=None, **kw):
        if (tipo, alvo or "") not in nosso:
            achados.append(_achado(tipo, gravidade, titulo, detalhe, alvo, **kw))

    grupos = {g.get("name"): g for g in leitura["groups"]}
    for u in leitura["users"]:
        nome, grupo = str(u.get("name")), str(u.get("group"))
        if nome in NOSSOS:
            continue
        forte = grupo in ("full", "write") or bool({"write", "full"} & _politicas(grupos.get(grupo, {})))
        add("usuario", "invasao" if forte else "exposicao", f"Usuário desconhecido: {nome} ({grupo})",
            f"Usuário {nome} no grupo {grupo}", nome)
    for k in leitura["ssh_keys"]:
        alvo = f"{k.get('user')}|{k.get('key-owner')}|{k.get('bits')}"
        add("chave_ssh", "invasao", f"Chave SSH desconhecida: {alvo}", f"Chave de {k.get('key-owner')} em {k.get('user')}", alvo)
    for tipo, itens, campo in (("agendamento", leitura["scheduler"], "on-event"), ("script", leitura["scripts"], "source")):
        for i in itens:
            nome, corpo = str(i.get("name")), str(i.get(campo, ""))
            if SUSPEITO.search(corpo):
                add(tipo, "invasao", f"{tipo.capitalize()} suspeito: {nome}", corpo[:200], nome)
            else:
                add(tipo, "exposicao", f"Revisar {tipo}: {nome}", corpo[:200], nome)
    for f in leitura["files"]:
        nome = str(f.get("name"))
        base = nome.rsplit("/", 1)[-1]
        if base.startswith("bckp_"):
            add("arquivo_export", "invasao", f"Arquivo de exportação do invasor: {nome}", alvo=nome)
        elif nome.endswith((".rsc", ".backup")):
            add("arquivo_export", "exposicao", f"Revisar arquivo: {nome}", alvo=nome)
    for d in leitura["dns_static"]:
        if _publico(d.get("address")):
            add("dns_estatico", "invasao", f"DNS estático com IP público: {d.get('name')}", str(d.get("address")), str(d.get("name")))
    if any("key imported" in str(r.get("message", "")).lower() for r in leitura["log_chaves"]):
        add("chave_importada", "invasao", "Chave SSH importada (log)", "Corrija removendo a chave SSH e desligando o SSH",
            corrigivel=False)  # so informativo: a correcao e chave_ssh + ssh

    abertos = {s.get("name"): s for s in leitura["services"] if not s.get("disabled") and not s.get("address")}
    if "ssh" in abertos:
        add("ssh", "invasao" if tentativas_menos2 > 0 else "exposicao", "SSH aberto para a internet",
            f"{tentativas_menos2} tentativa(s) do usuário -2" if tentativas_menos2 else "")
    if abertos.keys() & {"telnet", "ftp", "api"}:
        add("servicos", "exposicao", "Serviços inseguros abertos", ", ".join(sorted(abertos.keys() & {"telnet", "ftp", "api"})))
    if "www" in abertos:
        add("www", "exposicao", "Web (www) aberto para a internet")

    wan = wan_unica(leitura)
    cor = {"corrigivel": wan is not None, "nota": None if wan else NOTA_2WAN}
    if leitura["dns"].get("allow-remote-requests"):
        add("dns_aberto", "exposicao", "DNS aberto para a internet", **cor)
    if any(str(s.get("addresses") or "") in ("", "::/0", "0.0.0.0/0") for s in leitura["snmp"]):
        add("snmp", "exposicao", "SNMP aberto para a internet", **cor)
    if not any(_drop_geral(r, wan) for r in leitura["filter"]):
        add("drop_final", "exposicao", "Sem drop final no input vindo da WAN", **cor)
    if "winbox" in abertos and porta_winbox(leitura) == 8291:
        add("winbox_porta", "exposicao", "Opcional: Winbox na porta padrão 8291")

    invadida = any(a["gravidade"] == "invasao" for a in achados)
    return {"estado": "invadida" if invadida else "exposta" if achados else "ok", "achados": achados,
            "pendencias": list(PENDENCIAS) if invadida else [],
            "rw_policy": "policy" in _politicas(grupos.get(GRUPO_RW, {}))}
