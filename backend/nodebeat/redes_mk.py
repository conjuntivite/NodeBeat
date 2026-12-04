"""Rede nova na MK (lote 4): porta livre, VLAN ou mesmo cabo/bridge; separada ou não; alcançável pela sede.

Tudo que é criado leva o comentário `nodebeat-rede:<nome>`, e "Remover rede" desfaz só o que tem esse comentário.
Validação inteira antes da 1ª escrita. O caminho da sede (policy IPsec) nasce desligado: liga depois que a rede
entra na VPN do SonicWall (passo manual), para a fase 2 não ficar falhando em loop.
"""
from __future__ import annotations

import ipaddress
import re

from librouteros.exceptions import LibRouterosError, TrapError

from nodebeat.routeros import RouterOsError

TAG = "nodebeat-rede:"
POLICY = "/ip/ipsec/policy"
FILTRO = "/ip/firewall/filter"
NAT = "/ip/firewall/nat"
MODOS = ("porta", "vlan", "bridge")
NOME = re.compile(r"^[A-Za-z0-9_-]{1,20}$")
# sa-src/sa-dst ficam de fora: só leitura na v7 (o peer já leva os endereços)
_COPIAR = ("peer", "proposal", "protocol", "ipsec-protocols")
_TABELAS = (POLICY, NAT, FILTRO, "/ip/dhcp-server", "/ip/dhcp-server/network", "/ip/pool", "/ip/address",
            "/interface/list/member", "/interface/vlan")  # também a ordem de remover


def _l(api, caminho: str) -> list[dict]:
    return list(api(caminho + "/print"))


def _sim(v) -> str:
    return "yes" if v is True else "no" if v is False else str(v)


def _rede(endereco) -> ipaddress.IPv4Network | None:
    try:
        return ipaddress.ip_interface(str(endereco)).network
    except ValueError:
        return None


def _estado(api) -> dict:
    ifaces = _l(api, "/interface")
    enderecos = _l(api, "/ip/address")
    vlans = _l(api, "/interface/vlan")
    ocupadas = (
        {str(p.get("interface")) for p in _l(api, "/interface/bridge/port")}
        | {str(a.get("interface")) for a in enderecos}
        | {str(v.get("interface")) for v in vlans}
        | {str(p.get("interface")) for p in _l(api, "/interface/pppoe-client")}
        | {str(d.get("interface")) for d in _l(api, "/ip/dhcp-client")}  # WAN por DHCP, mesmo sem lease agora
        | {str(m.get("interface")) for m in _l(api, "/interface/list/member") if m.get("list") == "WAN"}
    )
    return {
        "interfaces": [{"nome": str(i["name"]), "tipo": str(i.get("type", "")),
                        "livre": i.get("type") == "ether" and not i.get("slave") and str(i["name"]) not in ocupadas}
                       for i in ifaces if i.get("name")],
        "vlans": [{"id": int(v.get("vlan-id", 0)), "interface": str(v.get("interface"))} for v in vlans],
        "enderecos": enderecos,
    }


def ler_opcoes(api) -> dict:
    """Leitura (usuário monitor): interfaces para escolher e as redes já criadas pelo NodeBeat (até as pela metade)."""
    e = _estado(api)
    tabelas = {c: _l(api, c) for c in _TABELAS}
    nomes = list(dict.fromkeys(str(r["comment"])[len(TAG):] for rows in tabelas.values() for r in rows
                               if str(r.get("comment") or "").startswith(TAG)))
    criadas = []
    for nome in nomes:
        tag = TAG + nome
        com = {c: [r for r in rows if r.get("comment") == tag] for c, rows in tabelas.items()}
        end = next(iter(com["/ip/address"]), None)
        pols = com[POLICY]
        criadas.append({
            "nome": nome, "cidr": str(_rede(end["address"])) if end else None,
            "interface": str(end.get("interface")) if end else None,
            "separada": bool(com[FILTRO]), "dhcp": bool(com["/ip/dhcp-server"]),
            "sede": None if not pols else "desligada" if all(p.get("disabled") in (True, "yes", "true") for p in pols)
            else "ligada",
        })
    return {"interfaces": e["interfaces"], "vlans": e["vlans"], "criadas": criadas}


def _locais(enderecos: list[dict], menos: ipaddress.IPv4Network) -> list[str]:
    """Outras redes privadas da MK (as que a separação bloqueia)."""
    out = []
    for a in enderecos:
        r = _rede(a.get("address", ""))
        if r and r.is_private and r != menos and str(r) not in out:
            out.append(str(r))
    return out


def _validar(api, p: dict, bloqueadas: list[tuple[str, str]]) -> dict:
    nome = str(p.get("nome") or "")
    if not NOME.match(nome):
        raise ValueError("Nome: use até 20 letras sem acento, números, - ou _")
    try:
        rede = ipaddress.IPv4Network(str(p.get("cidr", "")).strip(), strict=False)
    except ValueError:
        raise ValueError("Faixa inválida (ex.: 192.168.70.0/24)") from None
    if not rede.is_private:
        raise ValueError("Use uma faixa privada (10.x, 172.16-31.x ou 192.168.x)")
    if not 16 <= rede.prefixlen <= 29:
        raise ValueError("Use uma máscara entre /16 e /29")
    modo = p.get("modo")
    if modo not in MODOS:
        raise ValueError("Forma de ligar inválida: porta, vlan ou bridge")
    e = _estado(api)
    tag = TAG + nome
    if any(r.get("comment") == tag for c in _TABELAS for r in _l(api, c)) or any(
            str(s.get("name")) == f"nb-{nome}" for c in ("/ip/pool", "/ip/dhcp-server") for s in _l(api, c)):
        raise ValueError(f"A rede '{nome}' já existe nesta MK (ou o nome nb-{nome} já está em uso)")
    for a in e["enderecos"]:
        r = _rede(a.get("address", ""))
        if r and r.overlaps(rede):
            raise ValueError(f"{rede} sobrepõe {r} desta MK ({a.get('interface')})")
    for quem, outra in bloqueadas:
        if rede.overlaps(ipaddress.ip_network(outra, strict=False)):
            raise ValueError(f"{rede} sobrepõe {outra} de {quem}, que passa pelo túnel")
    ifaces = {i["nome"]: i for i in e["interfaces"]}
    iface = str(p.get("interface") or "")
    if iface not in ifaces:
        raise ValueError(f"A interface {iface or '(vazia)'} não existe nesta MK")
    if modo == "porta" and not ifaces[iface]["livre"]:
        raise ValueError(f"{iface} não está livre (tem IP, é WAN, está numa bridge ou bond, ou é usada por outra interface)")
    if modo == "bridge" and ifaces[iface]["tipo"] != "bridge":
        raise ValueError(f"{iface} não é uma bridge")
    vlan = None
    if modo == "vlan":
        try:
            vlan = int(p.get("vlan_id"))
        except (TypeError, ValueError):
            vlan = 0
        if not 2 <= vlan <= 4094:
            raise ValueError("VLAN: use um número de 2 a 4094")
        if any(v["id"] == vlan and v["interface"] == iface for v in e["vlans"]):
            raise ValueError(f"A VLAN {vlan} já existe em {iface}")
        if f"vlan{vlan}" in ifaces:
            raise ValueError(f"Já existe uma interface vlan{vlan}")
    return {"nome": nome, "tag": tag, "rede": rede, "modo": modo, "iface": iface, "vlan": vlan,
            "separada": bool(p.get("separada")), "locais": _locais(e["enderecos"], rede)}


def _drops(rede: str, locais: list[str], tag: str, antes: str | None) -> list[dict]:
    base = {"chain": "forward", "action": "drop", "comment": tag} | ({"place-before": antes} if antes else {})
    return [base | {"src-address": a, "dst-address": b} for o in locais for a, b in ((rede, o), (o, rede))]


def _topo_forward(api) -> str | None:
    """1ª regra estática da forward (a v7 põe uma dinâmica do fasttrack no topo, que não aceita place-before)."""
    return next((r[".id"] for r in _l(api, FILTRO) if r.get("chain") == "forward" and not r.get("dynamic")), None)


def _na_sede(dst, sede: list[ipaddress.IPv4Network]) -> bool:
    d = _rede(dst)
    return bool(d and d.prefixlen > 0 and any(d.subnet_of(s) for s in sede))


def criar_rede(api, pedido: dict, bloqueadas: list[tuple[str, str]] = (), ao_escrever=None,
               sede: list[str] = ()) -> dict:
    """Cria a rede; ValueError (nada escrito) se não cabe.
    bloqueadas: (dono, rede) do túnel de outras MKs e da sede; sede: redes da sede (o caminho da VPN só vai para elas)."""
    v = _validar(api, pedido, list(bloqueadas))
    rede, tag, nome = v["rede"], v["tag"], v["nome"]
    redes_sede = [ipaddress.ip_network(s, strict=False) for s in sede]
    hosts = list(rede.hosts())
    gw = str(hosts[0])
    dhcp = v["modo"] != "bridge"  # dois DHCP na mesma bridge brigam
    locais = [ipaddress.ip_network(x) for x in v["locais"]]
    # só túnel estático para a sede: encrypt, com peer, saindo de uma rede local desta MK
    tuneis = [p for p in _l(api, POLICY)
              if not p.get("template") and not p.get("dynamic") and not p.get("disabled") and p.get("peer")
              and str(p.get("action", "encrypt")) == "encrypt" and _na_sede(p.get("dst-address"), redes_sede)
              and (src := _rede(p.get("src-address", ""))) and any(src.overlaps(x) for x in locais)]
    destinos = {str(p["dst-address"]): p for p in tuneis}
    nats = [n for n in _l(api, NAT) if n.get("chain") == "srcnat" and n.get("action") == "accept" and not n.get("dynamic")
            and _na_sede(n.get("dst-address"), redes_sede)
            and (src := _rede(n.get("src-address", ""))) and any(src.overlaps(x) for x in locais)]

    passos: list[tuple[str, dict]] = []
    iface = v["iface"]
    if v["modo"] == "vlan":
        passos.append(("/interface/vlan/add", {"name": f"vlan{v['vlan']}", "vlan-id": v["vlan"], "interface": iface,
                                               "comment": tag}))
        iface = f"vlan{v['vlan']}"
    passos.append(("/ip/address/add", {"address": f"{gw}/{rede.prefixlen}", "interface": iface, "comment": tag}))
    if v["modo"] != "bridge" and any(str(x.get("name")) == "LAN" for x in _l(api, "/interface/list")):
        # defconf: input drop in-interface-list=!LAN; fora da lista o DHCP e o ping no gateway não passam
        passos.append(("/interface/list/member/add", {"list": "LAN", "interface": iface, "comment": tag}))
    if dhcp:
        ini = hosts[9] if len(hosts) > 20 else hosts[1]
        passos += [
            ("/ip/pool/add", {"name": f"nb-{nome}", "ranges": f"{ini}-{hosts[-1]}", "comment": tag}),
            ("/ip/dhcp-server/network/add", {"address": str(rede), "gateway": gw, "dns-server": gw, "comment": tag}),
            ("/ip/dhcp-server/add", {"name": f"nb-{nome}", "interface": iface, "address-pool": f"nb-{nome}",
                                     "disabled": "no", "comment": tag}),
        ]
    if v["separada"]:
        passos += [(FILTRO + "/add", d) for d in _drops(str(rede), v["locais"], tag, _topo_forward(api))]
    for n in {str(n["dst-address"]): n for n in nats}.values():  # sem NAT no caminho da sede, como as redes antigas
        passos.append((NAT + "/add", {"chain": "srcnat", "action": "accept", "src-address": str(rede),
                                      "dst-address": str(n["dst-address"]), "comment": tag, "place-before": n[".id"]}))
    for dst, orig in destinos.items():
        passos.append((POLICY + "/add", {"src-address": str(rede), "dst-address": dst, "tunnel": "yes",
                                         "action": "encrypt", "level": "unique", "disabled": "yes", "comment": tag,
                                         **{k: _sim(orig[k]) for k in _COPIAR if orig.get(k) not in (None, "")}}))
    if ao_escrever:
        ao_escrever()
    try:
        for cmd, campos in passos:
            list(api(cmd, **campos))
    except (OSError, LibRouterosError) as e:
        motivo = f"a MK recusou: {e}" if isinstance(e, TrapError) else "a conexão caiu"
        raise RouterOsError(f"A criação ficou pela metade ({motivo}); use Remover rede para limpar") from None
    avisos = []
    if v["modo"] == "bridge":
        avisos.append("Mesmo cabo: um aparelho pode trocar o próprio IP e entrar na outra rede; a separação é frágil")
    if v["modo"] == "vlan":
        avisos.append(f"Configure a VLAN {v['vlan']} nos switches entre a MK e os aparelhos")
    if destinos:
        avisos.append(f"No SonicWall da sede, inclua {rede} na rede remota da VPN desta MK; depois use "
                      "'Ligar acesso da sede' (o NodeBeat não altera o firewall)")
    elif not redes_sede:
        avisos.append("Redes da sede não cadastradas no NodeBeat: a sede não alcança esta rede")
    else:
        avisos.append("MK sem túnel IPsec para a sede: a sede não alcança esta rede")
    return {"gateway": gw, "interface": iface, "dhcp": dhcp, "sede": len(destinos), "avisos": avisos}


def remover_rede(api, nome: str) -> int:
    """Apaga só o que tem a etiqueta; devolve quantos itens saíram."""
    tag = TAG + nome
    n = 0
    for caminho in _TABELAS:
        for r in _l(api, caminho):
            if r.get("comment") == tag:
                list(api(caminho + "/remove", **{".id": r[".id"]}))
                n += 1
    if not n:
        raise ValueError(f"A rede '{nome}' não existe nesta MK")
    return n


def separar(api, nome: str, separada: bool) -> None:
    """Liga ou desliga o bloqueio entre a rede e as outras redes locais da MK."""
    tag = TAG + nome
    enderecos = _l(api, "/ip/address")
    a = next((x for x in enderecos if x.get("comment") == tag), None)
    if a is None:
        raise ValueError(f"A rede '{nome}' não existe nesta MK")
    rede = _rede(a["address"])
    for r in _l(api, FILTRO):
        if r.get("comment") == tag:
            list(api(FILTRO + "/remove", **{".id": r[".id"]}))
    if separada:
        for d in _drops(str(rede), _locais(enderecos, rede), tag, _topo_forward(api)):
            list(api(FILTRO + "/add", **d))


def ligar_sede(api, nome: str, ligada: bool) -> int:
    """Liga (depois do passo no SonicWall) ou desliga as policies da sede desta rede."""
    pols = [p for p in _l(api, POLICY) if p.get("comment") == TAG + nome]
    if not pols:
        raise ValueError(f"A rede '{nome}' não tem caminho pelo túnel para a sede")
    for p in pols:
        list(api(POLICY + "/set", **{".id": p[".id"], "disabled": "no" if ligada else "yes"}))
    return len(pols)
