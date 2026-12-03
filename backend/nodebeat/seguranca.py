"""Seguranca das MKs: leitura (usuario monitor), diagnostico puro, correcoes e rede de seguranca (nodebeat-rw)."""
from __future__ import annotations

import ipaddress
import re
import time
from datetime import datetime, timedelta

from librouteros.exceptions import MultiTrapError, TrapError

from nodebeat import alteracoes

SUSPEITO = re.compile(r"user add|ssh-keys|export|fetch|/file", re.I)
GRUPO_RW = "nodebeat-rw"
LISTA = "nodebeat-bloqueio"
NOSSOS = {"admin", "monitor", GRUPO_RW}
NOTA_2WAN = "faça manualmente (duas WANs)"
NOTA_NAT = "O NodeBeat já redireciona a 18291 para o Winbox (NAT winbox-alt); trocar a porta trancaria o acesso."
NOTA_VPN = "A MK tem servidor de VPN ligado; faça o drop final manualmente."
PENDENCIAS = ["Trocar a senha do admin pelo Winbox",
              "Trocar a chave do IPsec com a sede (a configuração pode ter sido exportada)",
              "Atualizar o RouterOS (ou reinstalar, se a invasão for antiga)"]
_COMANDOS = {"users": "/user", "groups": "/user/group", "ssh_keys": "/user/ssh-keys", "scheduler": "/system/scheduler",
             "scripts": "/system/script", "files": "/file", "services": "/ip/service", "filter": "/ip/firewall/filter",
             "address_lists": "/ip/firewall/address-list", "dns": "/ip/dns", "dns_static": "/ip/dns/static",
             "snmp": "/snmp/community", "routes": "/ip/route", "addresses": "/ip/address", "interfaces": "/interface",
             "ipsec_peers": "/ip/ipsec/peer", "resource": "/system/resource", "nat": "/ip/firewall/nat"}
_VPN = ("/interface/pptp-server/server", "/interface/l2tp-server/server", "/interface/sstp-server/server",
        "/interface/ovpn-server/server")  # o drop final cortaria esses servidores na WAN
_NAO_PUBLICAS = [ipaddress.ip_network(n) for n in
                 ("0.0.0.0/8", "10.0.0.0/8", "100.64.0.0/10", "127.0.0.0/8", "169.254.0.0/16", "172.16.0.0/12", "192.168.0.0/16")]


def ler(api) -> dict:
    def pegar(cmd):
        try:
            return list(api(cmd + "/print"))
        except (TrapError, MultiTrapError):  # menu ausente (v6) ou sem permissao: vira vazio; conexao caida propaga
            return []
    out = {k: pegar(c) for k, c in _COMANDOS.items()}
    out["vpn"] = [c for c in _VPN if any(s.get("enabled") for s in pegar(c))]
    if any(not w.get("disabled") for w in pegar("/interface/wireguard")):
        out["vpn"].append("/interface/wireguard")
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


def _alvo_chave(k: dict) -> str:
    return f"{k.get('user')}|{k.get('key-owner')}|{k.get('bits')}"


def _drop_geral(r: dict, wan: str | None) -> bool:
    lista = str(r.get("in-interface-list") or "")
    return (r.get("chain") == "input" and r.get("action") == "drop" and not r.get("disabled")
            and not r.get("src-address") and not r.get("src-address-list") and not r.get("dst-port")
            and not r.get("connection-state") and not r.get("protocol")
            and (not lista or lista.startswith("!"))  # defconf: in-interface-list=!LAN
            and r.get("in-interface") in (None, "", wan))


def _nat_winbox_alt(leitura: dict) -> bool:
    """NAT do Preparar (18291 da WAN -> 8291): mudar o Winbox para a 18291 deixaria a 8291 morta e o NAT apontando para ela."""
    return any(r.get("chain") == "dstnat" and (r.get("comment") == "winbox-alt"
               or str(PORTA_WINBOX_NOVA) in str(r.get("dst-port") or "").split(",")) for r in leitura["nat"])


def _nossa_regra(leitura: dict, chave: str) -> bool:
    return any(r.get("comment") == _comentario(chave) and not r.get("disabled") for r in leitura["filter"])


def _nota_drop_final(leitura: dict) -> str | None:
    return NOTA_2WAN if wan_unica(leitura) is None else NOTA_VPN if leitura["vpn"] else None


def _topo_input(regras) -> str | None:
    """Primeira regra input nao dinamica: place-before numa dinamica (hotspot...) e recusado."""
    return next((r[".id"] for r in regras if r.get("chain") == "input" and not r.get("dynamic") and r.get(".id")), None)


def diagnosticar(leitura: dict, conhecidos: list[dict], tentativas_menos2: int, ip_publico: str | None,
                 leitor: str = "monitor") -> dict:
    """`leitor`: usuario de leitura da MK (mk["usuario"]), sempre nosso."""
    nosso = {(c["tipo"], c["alvo"]) for c in conhecidos}
    achados: list[dict] = []

    def add(tipo, gravidade, titulo, detalhe="", alvo=None, **kw):
        if (tipo, alvo or "") not in nosso:
            achados.append(_achado(tipo, gravidade, titulo, detalhe, alvo, **kw))

    grupos = {g.get("name"): g for g in leitura["groups"]}
    for u in leitura["users"]:
        nome, grupo = str(u.get("name")), str(u.get("group"))
        if nome in NOSSOS or nome == leitor:
            continue
        forte = grupo in ("full", "write") or bool({"write", "full"} & _politicas(grupos.get(grupo, {})))
        add("usuario", "invasao" if forte else "exposicao", f"Usuário desconhecido: {nome} ({grupo})",
            f"Usuário {nome} no grupo {grupo}", nome)
    for k in leitura["ssh_keys"]:
        alvo = _alvo_chave(k)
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
    if leitura["dns"].get("allow-remote-requests") and not _nossa_regra(leitura, "dns_aberto"):
        add("dns_aberto", "exposicao", "DNS aberto para a internet", **cor)
    if (any(str(s.get("addresses") or "") in ("", "::/0", "0.0.0.0/0") for s in leitura["snmp"])
            and not _nossa_regra(leitura, "snmp")):
        add("snmp", "exposicao", "SNMP aberto para a internet", **cor)
    if not any(_drop_geral(r, wan) for r in leitura["filter"]):
        nota = _nota_drop_final(leitura)
        add("drop_final", "exposicao", "Sem drop final no input vindo da WAN", corrigivel=nota is None, nota=nota)
    if "winbox" in abertos and porta_winbox(leitura) == 8291:
        nat = _nat_winbox_alt(leitura)
        add("winbox_porta", "exposicao", "Opcional: Winbox na porta padrão 8291", corrigivel=not nat,
            nota=NOTA_NAT if nat else None)

    invadida = any(a["gravidade"] == "invasao" for a in achados)
    return {"estado": "invadida" if invadida else "exposta" if achados else "ok", "achados": achados,
            "pendencias": list(PENDENCIAS) if invadida else [],
            "rw_policy": "policy" in _politicas(grupos.get(GRUPO_RW, {})),
            "rw_ftp": "ftp" in _politicas(grupos.get(GRUPO_RW, {})),  # o RouterOS so apaga arquivo com a policy ftp
            "rw_sensitive": "sensitive" in _politicas(grupos.get(GRUPO_RW, {}))}  # ...e .backup tambem com sensitive


def bloqueados(leitura: dict) -> set[str]:
    return {str(e["address"]) for e in leitura["address_lists"] if e.get("list") == LISTA and e.get("address")}


def bloqueados_info(leitura: dict) -> list[dict]:
    """[{ip, comentario, criado}] da lista de bloqueio, por IP; o comentário diz quem bloqueou ("NodeBeat (ana)")."""
    return sorted(({"ip": str(e["address"]), "comentario": e.get("comment"), "criado": e.get("creation-time")}
                   for e in leitura["address_lists"] if e.get("list") == LISTA and e.get("address")),
                  key=lambda x: x["ip"])


def _expandir(entrada) -> list[str]:
    """Entrada de address-list/address do usuario ("ip", "ip/prefixo" ou "a-b") em prefixos; invalida vira []."""
    entrada = str(entrada or "").strip().removesuffix("/32")
    try:
        if "-" in entrada:
            a, b = (ipaddress.ip_address(x.strip()) for x in entrada.split("-", 1))
            return [str(n) for n in ipaddress.summarize_address_range(*sorted((a, b)))]  # faixa invertida: troca as pontas
        ipaddress.ip_network(entrada, strict=False)
    except (ValueError, TypeError):  # malformada (ou faixa v4-v6 misturada) (RouterOS nao a aceitaria): nao da para saber o que cobre, ignora
        return []
    return [entrada]


def protegidos(leitura: dict, settings, ip_publico: str | None) -> set[str]:
    """IPs/prefixos que o servidor recusa bloquear (sede, NodeBeat, IP da MK, lista nodebeat-sede, address do monitor)."""
    brutos = [*settings.ips_publicos_sede, settings.ip_origem, ip_publico]
    brutos += [e.get("address") for e in leitura["address_lists"] if e.get("list") == "nodebeat-sede"]
    for u in leitura["users"]:
        if u.get("name") == "monitor":
            brutos += str(u.get("address") or "").split(",")
    return {p for e in brutos for p in _expandir(e)}


def motivo_recusa(ip: str, protegidos: set[str]) -> str | None:
    try:
        a = ipaddress.ip_address(ip)
    except ValueError:
        return "IP inválido"
    if not _publico(ip) or a.is_multicast or a.is_unspecified:
        return "IP privado"
    for p in protegidos:  # prefixo mais largo protege todo IP dentro dele
        try:
            if a in ipaddress.ip_network(p, strict=False):
                return "IP protegido (sede/NodeBeat/MK)"
        except ValueError:
            continue
    return None


def _grava(api, cmd: str, **kw) -> None:
    list(api(cmd, **kw))


def bloquear(api, ips: list[str], comentario: str) -> list[str]:
    ja = bloqueados({"address_lists": list(api("/ip/firewall/address-list/print"))})
    novos = [ip for ip in dict.fromkeys(ips) if ip not in ja]
    for ip in novos:
        _grava(api, "/ip/firewall/address-list/add", **{"list": LISTA, "address": ip, "comment": comentario})
    regras = [r for r in api("/ip/firewall/filter/print") if r.get("chain") == "input"]
    if not any(r.get("src-address-list") == LISTA for r in regras):
        topo = _topo_input(regras)
        extra = {"place-before": topo} if topo else {}
        _grava(api, "/ip/firewall/filter/add", **{"chain": "input", "src-address-list": LISTA, "action": "drop",
                                                  "comment": LISTA, **extra})
    return novos


def desbloquear(api, ip: str) -> bool:
    ids = [e[".id"] for e in api("/ip/firewall/address-list/print") if e.get("list") == LISTA and e.get("address") == ip]
    for i in ids:
        _grava(api, "/ip/firewall/address-list/remove", **{".id": i})
    return bool(ids)


# --- Correcoes (escrita com nodebeat-rw) ---

REDE = {"dns_aberto", "snmp", "drop_final", "winbox_porta"}  # mexem na rede: so com o agendamento de desfazer armado
ORDEM_LIMPEZA = ("agendamento", "script", "ssh", "usuario", "chave_ssh", "arquivo_export", "dns_estatico")
PORTA_WINBOX_NOVA = 18291
_REMOVE = {"usuario": "/user", "chave_ssh": "/user/ssh-keys", "agendamento": "/system/scheduler",
           "script": "/system/script", "arquivo_export": "/file", "dns_estatico": "/ip/dns/static"}
_GUARDA = {"agendamento": ("name", "start-date", "start-time", "interval", "policy", "on-event", "disabled", "comment"),
           "script": ("name", "policy", "dont-require-permissions", "source", "comment"),
           "dns_estatico": ("name", "address", "ttl", "disabled", "comment")}  # o que o desfazer recria
SEM_DESFAZER = set(_REMOVE) - set(_GUARDA)  # usuario, chave_ssh, arquivo_export: removidos de vez
_MESES = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")


def _tag(chave: str) -> str:
    """Chave segura para nome de agendamento e para [find comment="..."] (sem aspas, barra, $, colchete, nao-ASCII)."""
    return re.sub(r"[^A-Za-z0-9_.:-]", "_", chave)


def _comentario(chave: str) -> str:
    return "nodebeat-sec:" + _tag(chave)


def _nome_revert(chave: str) -> str:
    return "nodebeat-sec-revert-" + _tag(chave)


def _peers_ipsec(leitura: dict) -> list[str | None]:
    """Origem do IKE/ESP de cada peer ativo; None = qualquer origem (peer por dominio ou 0.0.0.0/0: nao corta o tunel)."""
    out: list[str | None] = []
    for p in leitura["ipsec_peers"]:
        if p.get("disabled"):
            continue
        try:
            rede = ipaddress.ip_network(str(p.get("address", "")).strip(), strict=False)
        except ValueError:
            rede = None
        if rede is not None and rede.version == 6:
            continue  # IPv6 nao passa pelo /ip firewall
        src = None if rede is None or rede.prefixlen == 0 else str(rede.network_address) if rede.prefixlen == 32 else str(rede)
        if src not in out:
            out.append(src)
    return out


def _regras_drop_final(leitura: dict, wan: str, chave: str) -> list[dict]:
    c = _comentario(chave)
    # 8291, 18291 e a atual: desfazer o winbox_porta depois do drop_final nao pode trancar o Winbox
    winbox = ",".join(str(p) for p in dict.fromkeys((8291, PORTA_WINBOX_NOVA, porta_winbox(leitura))))
    ok = {"chain": "input", "action": "accept"}
    ipsec = []
    for src in _peers_ipsec(leitura):
        de = {"src-address": src} if src else {}
        ipsec += [{**ok, "protocol": "udp", "dst-port": "500,4500", **de, "comment": c},
                  {**ok, "protocol": "ipsec-esp", **de, "comment": c}]
    return [{**ok, "connection-state": "established,related", "comment": c},  # sem untracked: v6
            {**ok, "in-interface": "!" + wan, "comment": c},
            *ipsec,
            {**ok, "ipsec-policy": "in,ipsec", "comment": c},  # trafego decifrado do tunel chega com in-interface=WAN
            {**ok, "protocol": "tcp", "dst-port": winbox, "comment": c},  # Winbox de qualquer origem
            {**ok, "protocol": "tcp", "dst-port": "8729", "src-address-list": "nodebeat-sede", "comment": c},
            {**ok, "protocol": "udp", "dst-port": "68", "in-interface": wan, "comment": c},
            {**ok, "protocol": "icmp", "comment": c},
            {"chain": "input", "action": "drop", "in-interface": wan, "comment": c}]


def comandos(achado: dict, leitura: dict, leitor: str = "monitor") -> list[tuple[str, dict]]:
    """Fonte unica do que e escrito: (comando, argumentos). `find` = seletor resolvido na hora de aplicar."""
    tipo, alvo = achado["tipo"], achado.get("alvo") or ""
    if tipo in _REMOVE:
        if not alvo:
            raise ValueError("Achado sem alvo")  # find vazio casaria todos os itens
        if tipo == "usuario" and (alvo in NOSSOS or alvo == leitor):
            raise ValueError(f"O usuário {alvo} nunca é removido")
        menu = _REMOVE[tipo] + "/remove"
        if tipo == "chave_ssh":
            return [(menu, {"find": {"user": k.get("user"), "key-owner": k.get("key-owner"), "bits": k.get("bits")}})
                    for k in leitura["ssh_keys"] if _alvo_chave(k) == alvo]
        if tipo == "dns_estatico":
            return [(menu, {"find": {"name": alvo, "address": d.get("address")}})
                    for d in leitura["dns_static"] if str(d.get("name")) == alvo and _publico(d.get("address"))]
        return [(menu, {"find": {"name": alvo}})]
    if tipo == "ssh":
        return [("/ip/service/set", {"find": {"name": "ssh"}, "disabled": True})]
    if tipo == "servicos":
        return [("/ip/service/set", {"find": {"name": s["name"]}, "disabled": True}) for s in leitura["services"]
                if s.get("name") in ("telnet", "ftp", "api") and not s.get("disabled") and not s.get("address")]
    if tipo == "www":
        addr = next((u.get("address") for u in leitura["users"] if u.get("name") == "monitor"), None)
        if not addr:
            raise ValueError("O usuário monitor não tem address para restringir o www")
        return [("/ip/service/set", {"find": {"name": "www"}, "address": addr})]
    if tipo == "winbox_porta":  # abre a porta nova no topo antes de trocar: nenhuma regra existente fecha o Winbox
        if _nat_winbox_alt(leitura):
            raise ValueError(NOTA_NAT)
        topo = _topo_input(leitura["filter"])
        return [("/ip/firewall/filter/add", {"chain": "input", "action": "accept", "protocol": "tcp",
                                             "dst-port": str(PORTA_WINBOX_NOVA), "comment": _comentario(achado["chave"]),
                                             **({"place-before": topo} if topo else {})}),
                ("/ip/service/set", {"find": {"name": "winbox"}, "port": PORTA_WINBOX_NOVA})]
    if tipo in ("dns_aberto", "snmp", "drop_final"):
        wan = wan_unica(leitura)
        if wan is None:
            raise ValueError(NOTA_2WAN)  # nunca adivinhar a WAN
        if tipo == "drop_final":
            if leitura["vpn"]:
                raise ValueError(NOTA_VPN)
            regras = _regras_drop_final(leitura, wan, achado["chave"])
        else:  # fora do tunel: o IPsec decifrado tambem chega com in-interface=WAN
            drop = {"chain": "input", "action": "drop", "in-interface": wan, "ipsec-policy": "in,none"}
            portas = [("udp", "53"), ("tcp", "53")] if tipo == "dns_aberto" else [("udp", "161")]
            regras = [{**drop, "protocol": p, "dst-port": n, "comment": _comentario(achado["chave"])} for p, n in portas]
        return [("/ip/firewall/filter/add", r) for r in regras]
    raise ValueError(f"Sem correção para {tipo}")


def _valor(v) -> str:
    if isinstance(v, bool):
        return "yes" if v else "no"
    s = str(v)
    return s if re.fullmatch(r"[\w.,:/!*|-]+", s) else f'"{_esc(s)}"'


def _esc(v) -> str:
    return re.sub(r'(["\\$])', r"\\\1", str(v))


def como_texto(pares) -> list[str]:
    out = []
    for cmd, kw in pares:
        menu, verbo = cmd.rsplit("/", 1)
        partes = ["/" + menu[1:].replace("/", " "), verbo]
        if "find" in kw:
            partes.append("[find " + " ".join(f'{k}="{_esc(v)}"' for k, v in kw["find"].items()) + "]")
        partes += [f"{k}={_valor(v)}" for k, v in kw.items() if k != "find"]
        out.append(" ".join(partes))
    return out


def _executar(api, cmd: str, kw: dict) -> list[dict]:
    """Executa um par de `comandos`; com `find`, aplica em cada item que casa e devolve os itens como estavam."""
    kw = dict(kw)
    filtro = kw.pop("find", None)
    if filtro is None:
        _grava(api, cmd, **kw)
        return []
    if not filtro:
        raise ValueError("find vazio")
    itens = [i for i in api(cmd.rsplit("/", 1)[0] + "/print") if all(str(i.get(k)) == str(v) for k, v in filtro.items())]
    for i in itens:
        _grava(api, cmd, **{".id": i[".id"], **kw})
    return itens


def _mais_5min(data: str, hora: str) -> tuple[str, str]:
    """Relogio da MK + 5 min, devolvendo a data no formato lido (v6 "dec/02/2026", v7.10+ "2026-12-02")."""
    v6 = "/" in data
    if v6:
        mes, dia, ano = data.split("/")
        d = datetime(int(ano), _MESES.index(mes.lower()) + 1, int(dia))
    else:
        d = datetime.strptime(data, "%Y-%m-%d")
    h = datetime.strptime(hora, "%H:%M:%S")
    t = d.replace(hour=h.hour, minute=h.minute, second=h.second) + timedelta(minutes=5)
    nova = f"{_MESES[t.month - 1]}/{t.day:02d}/{t.year}" if v6 else t.strftime("%Y-%m-%d")
    return nova, t.strftime("%H:%M:%S")


def armar_revert(api, chave: str) -> None:
    """Agendamento que desfaz a correcao de rede em 5 min e se remove; so o NodeBeat, voltando a falar com a MK, desarma."""
    nome = _nome_revert(chave)
    if any(s.get("name") == nome for s in api("/system/scheduler/print")):
        raise ValueError("Já há um desfazer pendente para essa correção; aguarde 5 minutos")
    relogio = (list(api("/system/clock/print")) or [{}])[0]
    if not relogio.get("date") or not relogio.get("time"):
        raise ValueError("Não consegui ler o relógio da MK")
    data, hora = _mais_5min(str(relogio["date"]), str(relogio["time"]))  # start-time explicito: nao roda na criacao
    script = []  # porta antes das regras: se o set falhar, o accept da porta nova continua
    if chave == "winbox_porta":
        script.append(f'/ip service set [find name="winbox"] port={porta_winbox({"services": list(api("/ip/service/print"))})}')
    script += [f'/ip firewall filter remove [find comment="{_comentario(chave)}"]', f'/system scheduler remove [find name="{nome}"]']
    try:
        _grava(api, "/system/scheduler/add", **{"name": nome, "start-date": data, "start-time": hora, "interval": "5m",
                                                "policy": "read,write", "on-event": "; ".join(script)})
    except TrapError as e:
        if "device-mode" not in str(e):
            raise
        raise ValueError("O device-mode da MK bloqueia o agendamento do desfazer automático; nada foi alterado. "
                         "Para liberar: /system device-mode update scheduler=yes (pede confirmação física na MK)") from None


def desarmar_revert(api, chave: str) -> None:
    _executar(api, "/system/scheduler/remove", {"find": {"name": _nome_revert(chave)}})


def aplicar(api, achado: dict, leitura: dict, leitor: str = "monitor") -> dict:
    """Aplica a correcao; em REDE arma o desfazer antes da primeira escrita e nunca desarma (isso e da API)."""
    tipo = achado["tipo"]
    pares = comandos(achado, leitura, leitor)
    if tipo in REDE:
        armar_revert(api, achado["chave"])
    itens = [i for cmd, kw in pares for i in _executar(api, cmd, kw)]
    if tipo in _GUARDA:
        return {"anterior": {"itens": [{k: i[k] for k in _GUARDA[tipo] if k in i} for i in itens]}}
    if tipo in ("ssh", "servicos"):
        return {"anterior": {"servicos": [str(i["name"]) for i in itens]}}
    if tipo == "www":
        return {"anterior": {"address": str(itens[0].get("address") or "") if itens else ""}}
    if tipo == "winbox_porta":
        return {"anterior": {"port": int(itens[0].get("port") or 8291) if itens else 8291}}
    return {"anterior": {}}


def desfazer(api, achado_chave: str, anterior: dict) -> None:
    tipo = achado_chave.split(":", 1)[0]
    if tipo in _GUARDA:
        for i in anterior.get("itens", []):
            _grava(api, _REMOVE[tipo] + "/add", **i)
    elif tipo in ("ssh", "servicos"):
        for nome in anterior.get("servicos", []):
            _executar(api, "/ip/service/set", {"find": {"name": nome}, "disabled": False})
    elif tipo == "www":
        _executar(api, "/ip/service/set", {"find": {"name": "www"}, "address": anterior.get("address", "")})
    elif tipo in REDE:
        if tipo == "winbox_porta":  # porta antes das regras, como no agendamento de desfazer
            _executar(api, "/ip/service/set", {"find": {"name": "winbox"}, "port": int(anterior["port"])})
        _executar(api, "/ip/firewall/filter/remove", {"find": {"comment": _comentario(achado_chave)}})
    else:
        raise ValueError(f"{tipo} não tem desfazer")


def limpar(api, achados: list[dict], leitura: dict, conhecidos: list[dict], tentativas_menos2: int, ip_publico,
           espera=time.sleep, leitor: str = "monitor") -> dict:
    """"Limpar invasao": aplica na ORDEM_LIMPEZA, espera 5 s e rele para ver se a persistencia recriou algo."""
    nosso = {(c["tipo"], c["alvo"]) for c in conhecidos}
    # o SSH sai sempre (porta de entrada do ataque, spec 5 passo 2); as demais exposicoes ficam de fora
    fila = sorted((a for a in achados if a["tipo"] in ORDEM_LIMPEZA and a["corrigivel"]
                   and (a["gravidade"] == "invasao" or a["tipo"] == "ssh") and (a["tipo"], a.get("alvo") or "") not in nosso),
                  key=lambda a: ORDEM_LIMPEZA.index(a["tipo"]))
    feitos, falhas, anteriores = [], [], {}
    for a in fila:
        try:
            anteriores[a["chave"]] = aplicar(api, a, leitura, leitor)["anterior"]
            feitos.append(a["chave"])
        except Exception as e:  # uma falha nao interrompe o resto da limpeza
            falhas.append({"chave": a["chave"], "detalhe": str(e)})
    espera(5)
    voltaram = None  # None = nao deu para reler: a tela nao pode dizer "limpo"
    try:
        nova = ler(api)
        if not nova["users"]:  # o nodebeat-rw sempre existe: lista vazia e leitura que falhou
            raise ValueError("releitura sem usuários")
        agora = {a["chave"] for a in diagnosticar(nova, conhecidos, tentativas_menos2, ip_publico, leitor)["achados"]}
        voltaram = [c for c in feitos if c in agora]
    except Exception as e:  # feitos/anteriores (unica copia para o desfazer) nao podem se perder
        falhas.append({"chave": "releitura", "detalhe": str(e)})
    return {"feitos": feitos, "voltaram": voltaram, "falhas": falhas, "anteriores": anteriores}
