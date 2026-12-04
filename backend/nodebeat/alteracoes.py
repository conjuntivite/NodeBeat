"""Alteracoes nas MKs (so escrita pontual, via API-SSL com o usuario nodebeat-rw)."""
from __future__ import annotations

import ipaddress

from librouteros.exceptions import LibRouterosError, TrapError

from nodebeat import inventario
from nodebeat.routeros import RouterOsError

PEER = "/ip/ipsec/peer"
POLICY = "/ip/ipsec/policy"
NAT = "/ip/firewall/nat"
PREFIXO = "nodebeat:"
_MSG_CAIU = "Conexão caiu durante a alteração; a mudança pode ter ficado pela metade: recarregue e confira na MK"


def _por_dominio(endereco: str) -> bool:
    try:
        ipaddress.ip_interface(endereco)
        return False
    except ValueError:
        return True


def _sem_prefixo(endereco) -> str | None:
    return None if endereco is None else str(endereco).removesuffix("/32")


def _txt(v) -> str | None:  # librouteros converte palavra so de digitos em int
    return None if v is None else str(v)


def ler_peers(api) -> list[dict]:
    return [{"id": p[".id"], "nome": _txt(p.get("name")), "endereco": str(p.get("address", "")),
             "desativado": bool(p.get("disabled")), "comentario": str(p.get("comment", "")),
             "por_dominio": _por_dominio(str(p.get("address", "")))} for p in list(api(PEER + "/print"))]


def trocar_peer(api, peer_id: str, novo: str, ao_escrever=None) -> dict:
    """Troca o address do peer. Na v6 (policy sem `peer`) acompanha o sa-dst-address das policies do endereco antigo."""
    peer = next((p for p in list(api(PEER + "/print")) if p[".id"] == peer_id), None)
    if peer is None:
        raise KeyError(peer_id)
    antigo = peer.get("address", "")
    if _sem_prefixo(novo) == _sem_prefixo(antigo):
        raise ValueError("O peer já está com esse endereço")
    # lido antes do set: na v6 o sa-dst-address ainda e o antigo
    policies = [p for p in list(api(POLICY + "/print"))
                if not p.get("template") and not p.get("peer")
                and _sem_prefixo(p.get("sa-dst-address")) == _sem_prefixo(antigo)]
    if ao_escrever:
        ao_escrever()  # a partir daqui falha conta como "escrita comecou" (historico)
    try:
        list(api(PEER + "/set", **{".id": peer_id, "address": novo}))
    except TrapError:
        raise
    except (OSError, LibRouterosError):  # conexao caiu durante o set: pode ter aplicado
        return {"nome": _txt(peer.get("name")), "antigo": antigo, "novo": novo, "confirmado": False,
                "policies": [], "policies_erro": []}
    feitas: list[str] = []
    erro: list[str] = []
    try:
        for p in policies:
            try:
                list(api(POLICY + "/set", **{".id": p[".id"], "sa-dst-address": novo}))
                feitas.append(p[".id"])
            except TrapError:
                erro.append(p[".id"])
        confirmado = any(p[".id"] == peer_id and _sem_prefixo(p.get("address")) == _sem_prefixo(novo)
                         for p in list(api(PEER + "/print")))
    except (OSError, LibRouterosError):  # a conexao pode cair depois do set (ex.: o peer era o proprio tunel)
        confirmado = False
    return {"nome": _txt(peer.get("name")), "antigo": antigo, "novo": novo, "confirmado": confirmado, "policies": feitas, "policies_erro": erro}


def wan(addresses: list[dict], routes: list[dict], interfaces: set[str], ip_publico: str | None) -> str | None:
    """Interface WAN: a que tem o IP publico; senao a da rota default ativa de menor distance."""
    for a in addresses:
        if ip_publico and not a.get("disabled") and str(a.get("address", "")).split("/")[0] == ip_publico:
            return a.get("interface") if a.get("interface") in interfaces else None
    padrao = [r for r in routes if r.get("dst-address") == "0.0.0.0/0" and r.get("active") and not r.get("disabled")]
    if not padrao:
        return None
    r = min(padrao, key=lambda r: int(r.get("distance") or 255))
    gw, imm, st = str(r.get("gateway") or ""), str(r.get("immediate-gw") or ""), str(r.get("gateway-status") or "")
    for cand in (gw, imm.partition("%")[2], st.rpartition(" via ")[2].strip()):
        if cand in interfaces:
            return cand
    return None


def _grupos_nodebeat(nat_rows: list[dict]) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {}
    for n in nat_rows:
        c = str(n.get("comment") or "")
        if c.startswith(PREFIXO):
            out.setdefault(c[len(PREFIXO):], []).append(n)
    return out


def liberacoes(nat_rows: list[dict]) -> list[dict]:
    out = []
    for desc, rows in _grupos_nodebeat(nat_rows).items():
        n = rows[0]
        out.append({"descricao": desc, "protocolos": [str(x.get("protocol")) for x in rows],
                    "porta_externa": str(n.get("dst-port")), "ip_interno": n.get("to-addresses"),
                    "porta_interna": str(n.get("to-ports")), "wan": _txt(n.get("in-interface")),
                    "desativada": any(bool(x.get("disabled")) for x in rows)})
    return sorted(out, key=lambda x: x["descricao"].casefold())


def ler_liberacoes(api) -> list[dict]:
    return liberacoes(list(api(NAT + "/print")))


def _adicionar(api, protocolos, pedido, iface, ids) -> None:
    for p in protocolos:
        so_de = {"src-address": pedido["so_de"]} if pedido.get("so_de") else {}
        r = list(api(NAT + "/add", chain="dstnat", action="dst-nat", protocol=p, **{"dst-port": str(pedido["porta_externa"])},
                     **{"to-addresses": pedido["ip_interno"], "to-ports": str(pedido["porta_interna"]),
                        "in-interface": iface, "comment": PREFIXO + pedido["descricao"]}, **so_de))
        ids.append(r[0]["ret"])


def liberar_porta(api, pedido: dict, ip_publico: str | None, reservadas: set[int], ao_escrever=None) -> dict:
    ext, desc = pedido["porta_externa"], pedido["descricao"]
    nat_rows = list(api(NAT + "/print"))
    inv = inventario.montar({"nat": nat_rows, "service": list(api("/ip/service/print"))})
    if ext in reservadas | {s["porta"] for s in inv["servicos"]}:
        raise ValueError(f"A porta {ext} é reservada")
    protocolos = ["tcp", "udp"] if pedido["protocolo"] == "ambos" else [pedido["protocolo"]]
    usos = [u for p in protocolos for u in inventario.conferir_porta(ext, p, inv)["usos"]]
    if usos:
        raise ValueError(f"A porta {ext} já está em uso: " + "; ".join(dict.fromkeys(usos)))
    if desc.casefold() in {d.casefold() for d in _grupos_nodebeat(nat_rows)}:
        raise ValueError("Já existe uma liberação com essa descrição")
    iface = wan(list(api("/ip/address/print")), list(api("/ip/route/print")),
                {i["name"] for i in api("/interface/print")}, ip_publico)
    if iface is None:
        raise ValueError("Não foi possível reconhecer a WAN da MK")
    if ao_escrever:
        ao_escrever()
    ids: list[str] = []
    try:
        _adicionar(api, protocolos, pedido, iface, ids)
    except (OSError, LibRouterosError) as e:
        if isinstance(e, TrapError):
            try:
                for i in ids:
                    list(api(NAT + "/remove", **{".id": i}))
            except (OSError, LibRouterosError):
                raise RouterOsError(_MSG_CAIU)
            raise
        raise RouterOsError(_MSG_CAIU)  # RouterOsError simples: SemConexao refaria tudo por outro caminho
    return {"wan": iface, "regras": ids}


def remover_porta(api, descricao: str, ao_escrever=None) -> int:
    alvo = (PREFIXO + descricao).casefold()
    ids = [n[".id"] for n in list(api(NAT + "/print")) if str(n.get("comment") or "").casefold() == alvo]
    if ids and ao_escrever:
        ao_escrever()
    try:
        for i in ids:
            list(api(NAT + "/remove", **{".id": i}))
    except (OSError, LibRouterosError) as e:
        if isinstance(e, TrapError):
            raise
        raise RouterOsError(_MSG_CAIU)
    return len(ids)


# --- card único de portas: todas as regras dst-nat, bloquear/limitar com desfazer ---
# O estado mora na própria MK (prefixo no comentário): quem abre o Winbox vê o motivo. ASCII: acento vira lixo na v6.
BLOQ = "[bloqueado NodeBeat] "
LIM = "[limitado NodeBeat] "


class RegraMudou(Exception):
    """A regra na MK não é mais a que o usuário viu (id sumiu ou campos mudaram): nada foi escrito."""


def _partes(comentario: str) -> tuple[bool, bool, str]:
    """(bloqueada pelo NodeBeat, limitada pelo NodeBeat, comentário original)."""
    bloq = lim = False
    while True:
        if comentario.startswith(BLOQ):
            bloq, comentario = True, comentario[len(BLOQ):]
        elif comentario.startswith(LIM):
            lim, comentario = True, comentario[len(LIM):]
        else:
            return bloq, lim, comentario


def _impressao(n: dict) -> str:
    return "|".join(_txt(n.get(k)) or "" for k in ("protocol", "dst-port", "to-addresses", "to-ports"))


def regras_nat(nat_rows: list[dict]) -> list[dict]:
    """Regras dst-nat agrupadas: tcp e udp iguais (mesma porta, destino, origem e estado) viram uma linha."""
    grupos: dict[tuple, list[dict]] = {}
    for n in nat_rows:
        if n.get("action") != "dst-nat":
            continue
        chave = tuple(_txt(n.get(k)) for k in ("dst-port", "to-addresses", "to-ports", "comment", "src-address",
                                               "src-address-list", "in-interface")) + (bool(n.get("disabled")),)
        grupos.setdefault(chave, []).append(n)
    out = []
    for rows in grupos.values():
        n = rows[0]
        bloq, lim, orig = _partes(_txt(n.get("comment")) or "")
        nodebeat = orig.startswith(PREFIXO)
        so_de, lista = _txt(n.get("src-address")), _txt(n.get("src-address-list"))
        ativa = not n.get("disabled")
        out.append({
            "ids": [r[".id"] for r in rows], "impressao": [_impressao(r) for r in rows],
            "protocolos": [_txt(r.get("protocol")) or "todos" for r in rows],
            "porta_externa": _txt(n.get("dst-port")), "destino": _txt(n.get("to-addresses")),
            "porta_interna": _txt(n.get("to-ports")), "wan": _txt(n.get("in-interface")),
            "origem": "nodebeat" if nodebeat else "mk", "nome": orig[len(PREFIXO):] if nodebeat else orig,
            "so_de": so_de, "lista": lista, "aberta": ativa and not so_de and not lista, "ativa": ativa,
            # prefixo com a regra religada (ou o IP apagado) no Winbox não conta: vale o que a MK faz de fato
            "bloqueada": (bloq or nodebeat) and not ativa, "limitada": lim and bool(so_de),
        })
    return sorted(out, key=lambda r: (int(m) if (m := (r["porta_externa"] or "").split("-")[0].split(",")[0]).isdigit()
                                      else 1 << 30, r["nome"].casefold()))


def ler_portas(api) -> dict:
    """Leitura ao vivo para o card (usuário monitor): regras dst-nat e serviços."""
    inv = inventario.montar({"service": list(api("/ip/service/print"))})
    return {"regras": regras_nat(list(api(NAT + "/print"))), "servicos": inv["servicos"]}


def _no_alvo(acao: str, row: dict, ip: str | None) -> bool:
    """A regra já está como a ação a deixaria (repetir depois de cair no meio de um par só termina o resto)."""
    bloq, lim, orig = _partes(_txt(row.get("comment")) or "")
    desligada, src = bool(row.get("disabled")), _txt(row.get("src-address"))
    return {"bloquear": desligada and (bloq or orig.startswith(PREFIXO)), "desbloquear": not desligada and not bloq,
            "limitar": lim and src == ip, "deslimitar": not lim and not src}.get(acao, False)


def _novo_estado(acao: str, row: dict, ip: str | None) -> dict:
    """Campos do /set de uma regra (None = /unset do campo); ValueError se a ação não cabe nela."""
    if isinstance(row.get("comment"), bool):  # o librouteros vira "yes"/"true" em True: o original se perderia
        raise ValueError("O comentário desta regra (yes, no, true ou false) não pode ser preservado; troque-o na MK antes")
    comentario = _txt(row.get("comment")) or ""
    bloq, lim, orig = _partes(comentario)
    nodebeat = orig.startswith(PREFIXO)

    def coment(b: bool, l: bool) -> str:
        return (BLOQ if b else "") + (LIM if l else "") + orig
    if acao == "bloquear":
        if row.get("disabled"):  # desativada por alguém: o desfazer a religaria sem querer
            raise ValueError("A regra já está bloqueada" if bloq or nodebeat else "A regra já está desativada na MK")
        return {"disabled": "yes"} | ({} if nodebeat else {"comment": coment(True, lim)})
    if acao == "desbloquear":
        if bloq or (nodebeat and row.get("disabled")):
            return {"disabled": "no"} | ({} if nodebeat else {"comment": coment(False, lim)})
        raise ValueError("Esta regra não foi bloqueada pelo NodeBeat")
    if acao == "limitar":
        if nodebeat or row.get("src-address") or row.get("src-address-list"):
            raise ValueError("Só dá para limitar regra da MK aberta para todos")
        return {"src-address": ip, "comment": coment(bloq, True)}
    if acao == "deslimitar":
        if not lim:
            raise ValueError("Esta regra não foi limitada pelo NodeBeat")
        return {"src-address": None, "comment": coment(bloq, False)}
    raise ValueError(f"Ação desconhecida: {acao}")


def aplicar(api, acao: str, ids: list[str], impressao: list[str], ip: str | None = None, ao_escrever=None) -> int:
    """Confere que cada id ainda é a regra que o usuário viu e só então escreve. Devolve quantas regras mudaram."""
    atuais = {n[".id"]: n for n in list(api(NAT + "/print"))}
    if len(ids) != len(impressao) or any(i not in atuais or _impressao(atuais[i]) != imp
                                         for i, imp in zip(ids, impressao)):
        raise RegraMudou("A regra mudou na MK; recarregue as portas")
    faltam = [i for i in ids if not _no_alvo(acao, atuais[i], ip)]
    if not faltam:
        _novo_estado(acao, atuais[ids[0]], ip)  # levanta o motivo ("já está bloqueada"...)
    novos = [(i, _novo_estado(acao, atuais[i], ip)) for i in faltam]  # tudo validado antes da 1ª escrita
    if ao_escrever:
        ao_escrever()
    try:
        for i, campos in novos:
            for k in [k for k, v in campos.items() if v is None]:  # unset primeiro: se der trap, nada mudou
                list(api(NAT + "/unset", numbers=i, **{"value-name": k}))
            list(api(NAT + "/set", **{".id": i}, **{k: v for k, v in campos.items() if v is not None}))
        depois = {n[".id"]: n for n in list(api(NAT + "/print"))}
    except (OSError, LibRouterosError) as e:
        if isinstance(e, TrapError):
            raise
        raise RouterOsError(_MSG_CAIU)
    if any(i not in depois or not _no_alvo(acao, depois[i], ip) for i, _ in novos):
        raise RouterOsError("A MK não confirmou a mudança; recarregue as portas e confira")
    return len(novos)
