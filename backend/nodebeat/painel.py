"""Painel de eventos: categoria de cada evento e agregações (puro, sem banco)."""
from __future__ import annotations

import ipaddress
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from functools import lru_cache

from nodebeat.geoip import Pais

SILENCIO_H, REBOOTS_24H = 24, 2
FLAP_N, VPN_FALHAS_N, PPPOE_MASSA_N, INCIDENTE_MKS = 3, 3, 10, 3
HABITUAL_FATOR, HABITUAL_MIN = 3, 20
HORA_INI, HORA_FIM = 7, 19
BRT = timezone(timedelta(hours=-3))  # sem zoneinfo: a imagem não tem tzdata
PERIODOS = {"24h": 24, "7d": 168, "30d": 720}
CATEGORIAS = ("acesso", "autenticacao", "vpn", "erros")
NORMAIS = {"login_ok", "ok"}  # subtipos que aparecem nos blocos mas não entram nas contagens de problema

_FALHA_LOGIN = re.compile(r"login failure for user (\S*) from ([\d.]+) via (\S+)")
_VPN_FALHA = re.compile(r"fail|error|invalid|no suitable|timed? ?out|mismatch|not found", re.I)
_LINK_FISICO = re.compile(r"collision|duplex mismatch", re.I)
_IPV4 = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")
OCORRENCIAS_MAX = 20  # por motivo, as mais recentes: o total vai à parte

# O que fazer em cada motivo do semáforo (texto para o operador, mostrado no detalhe do "Atenção agora").
COMO_CORRIGIR = {
    "login_externo": "Confirme com o dono do usuário se o acesso foi dele. Se não foi: troque a senha, desative o "
                     "usuário e restrinja o serviço (IP > Services > Available From) à rede da sede e à VPN.",
    "reboot": "Veja a energia (fonte, nobreak), a temperatura e o uptime em System > Resources. Confira também se "
              "algum script ou o watchdog está reiniciando a MK (System > Scheduler e System > Watchdog).",
    "oscilacao": "Cabo, conector ou porta com defeito, ou falha na negociação: troque o cabo, teste outra porta e, "
                 "se continuar, fixe velocidade e duplex nos dois lados.",
    "vpn": "Confira se o outro lado está no ar e se o IP público dele mudou. Compare as propostas das fases 1 e 2 "
           "(criptografia, hash, grupo DH) e a chave nos dois lados.",
    "pppoe": "Quedas de vários PPPoE ao mesmo tempo costumam vir do link ou do concentrador: fale com a operadora "
             "e veja a energia do equipamento de acesso.",
    "nunca": "Ligue o envio de logs da MK para o NodeBeat (botão \"Ligar eventos\" no detalhe da MK).",
    "silencio": "Veja se a MK está no ar e se ela alcança o NodeBeat pelo túnel. Confira o envio remoto em "
                "System > Logging (action remote).",
    "usuario_novo": "Confirme se alguém da equipe criou este usuário. Se não: remova-o e troque as senhas de admin.",
    "habitual": "Veja os eventos abaixo: o tipo que mais aparece aponta o serviço ou a porta com problema.",
}


@dataclass
class Ctx:
    sede_redes: list[str] = field(default_factory=list)
    ips_sede: list[str] = field(default_factory=list)
    pais_de: Callable[[str], Pais | None] = lambda ip: None  # geolocalização do IP (geoip.pais)


_INTERNAS = [ipaddress.ip_network(n) for n in
             ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "100.64.0.0/10", "127.0.0.0/8", "169.254.0.0/16")]


@lru_cache(maxsize=8192)  # o parsing de IP dominava (~5 s com 64 mil eventos); os IPs distintos são poucos
def _externo_c(ip: str, sede_redes: tuple, ips_sede: tuple) -> bool:
    # Não usa is_global: faixas de documentação (203.0.113.0/24) contam como internet.
    try:
        a = ipaddress.ip_address(ip)
    except ValueError:
        return False
    if ip in ips_sede or any(a in n for n in _INTERNAS):
        return False
    return not any(a in ipaddress.ip_network(r) for r in sede_redes)


def _externo(ip: str, ctx: Ctx) -> bool:
    return _externo_c(ip, tuple(ctx.sede_redes), tuple(ctx.ips_sede))


def falha_login(ev: dict) -> tuple[str, str, str] | None:
    """(usuário, ip, via) de uma falha de login, mesmo com usuário vazio (que o classificador deixa em `erro`)."""
    m = _FALHA_LOGIN.search(ev["mensagem"])
    return (m.group(1), m.group(2), m.group(3)) if m else None


def categoria(ev: dict, ctx: Ctx) -> tuple[str, str] | None:
    tipo, msg = ev["tipo"], ev["mensagem"]
    if tipo in ("login_falha", "erro"):
        f = falha_login(ev)
        if f:
            return ("acesso", "falha_externa") if _externo(f[1], ctx) else ("autenticacao", "falha_interna")
    if tipo == "login":
        c = ev["campos"]
        if c.get("usuario") != "monitor" and _externo(c.get("ip", ""), ctx):
            return "acesso", "login_externo_ok"
        return "autenticacao", "login_ok"
    if tipo == "pppoe":
        if "authentication failed" in msg:
            return "autenticacao", "pppoe_auth"
        return ("erros", "pppoe") if ev["severidade"] in ("err", "crit") else None
    if tipo == "ipsec":
        return ("vpn", "falha") if ev["severidade"] in ("err", "crit") or _VPN_FALHA.search(msg) else ("vpn", "ok")
    if tipo == "interface":
        return ("erros", "interface_down") if " link down" in msg else None
    if tipo == "reboot":
        return "erros", "reboot"
    if tipo == "erro":
        return "erros", "erro"
    if _LINK_FISICO.search(msg):
        return "erros", "link_fisico"
    return None


def _nome(p: Pais | None) -> str:
    return p.nome if p else "Desconhecido"


def _por_mk(contagem: Counter, nomes: dict) -> list[dict]:
    return [{"mk_id": k, "nome": nomes[k], "n": n} for k, n in contagem.most_common()]


def resumo_estado(contagem: dict[str, int], comparavel: dict | None, dias_periodo: float, login_externo_ok: int,
                  vpn_falhas: dict[str, list[datetime]]) -> dict[str, dict]:
    """Estado (esperado/normal/atencao/critico) e variação % contra a média diária da base, por categoria.

    `comparavel` = {"periodo": {cat: n}, "base_dia": {cat: n/dia}} só com as MKs que têm >= 1 dia de histórico
    antes do período (nos dois lados da conta); None quando nenhuma tem."""
    out = {}
    for c in CATEGORIAS:
        taxa_cmp = comparavel["periodo"][c] / dias_periodo if comparavel else 0
        base_dia = comparavel["base_dia"][c] if comparavel else 0
        delta = round((taxa_cmp / base_dia - 1) * 100) if comparavel and base_dia > 0 else None
        acima = comparavel is not None and taxa_cmp >= HABITUAL_MIN and taxa_cmp > HABITUAL_FATOR * base_dia
        if c == "acesso":  # varredura da internet é ruído constante; só login de fora aceito preocupa
            estado = "critico" if login_externo_ok else "esperado"
        elif c == "vpn":  # rajada numa mesma MK (como no semáforo), não falhas espalhadas entre MKs
            rajada = any(_rajada(sorted(ts), VPN_FALHAS_N, timedelta(hours=1)) for ts in vpn_falhas.values())
            estado = "atencao" if rajada else "normal"
        else:
            estado = "atencao" if acima else "normal"
        out[c] = {"estado": estado, "delta_pct": delta}
    return out


def montar(eventos: list[dict], mks: list[dict], ctx: Ctx, agora: datetime, periodo: str,
           mk_id: str | None = None) -> dict:
    if periodo not in PERIODOS:
        raise ValueError(periodo)
    nomes = {m["id"]: m["nome"] for m in mks if not mk_id or m["id"] == mk_id}
    fim = agora.replace(minute=0, second=0, microsecond=0)
    inicio = fim - timedelta(hours=PERIODOS[periodo] - 1)
    serie = {inicio + timedelta(hours=i): dict.fromkeys(CATEGORIAS, 0) for i in range(PERIODOS[periodo])}
    resumo = dict.fromkeys(CATEGORIAS, 0)
    contagens: dict[str, Counter] = defaultdict(Counter)  # mk -> categoria -> n
    por_mk_cat: dict[str, Counter] = {c: Counter() for c in CATEGORIAS}
    sub: dict[str, Counter] = {c: Counter() for c in CATEGORIAS}
    ips, vias = Counter(), Counter()
    logins, vpn_falhas, ifaces = [], [], Counter()

    base_ini = inicio - timedelta(days=7)
    primeiro: dict[str, datetime] = {}  # 1.º evento de cada MK: o syslog entrou MK a MK, então a base é por MK
    for e in eventos:
        if e["mk_id"] not in primeiro or e["recebido_em"] < primeiro[e["mk_id"]]:
            primeiro[e["mk_id"]] = e["recebido_em"]
    dias_base = {m: min(7.0, (inicio - primeiro.get(m, inicio)).total_seconds() / 86400) for m in nomes}
    base: dict[str, Counter] = defaultdict(Counter)  # mk -> categoria -> n na janela dos 7 dias anteriores
    vpn_tempos: dict[str, list[datetime]] = defaultdict(list)
    for ev in eventos:
        if ev["mk_id"] not in nomes:
            continue
        if base_ini <= ev["recebido_em"] < inicio:
            bc = categoria(ev, ctx)
            if bc and bc[1] not in NORMAIS:
                base[ev["mk_id"]][bc[0]] += 1
            continue
        if not inicio <= ev["recebido_em"] <= agora:  # depois de agora: chegou durante a leitura
            continue
        cat = categoria(ev, ctx)
        if not cat:
            continue
        c, st = cat
        sub[c][st] += 1
        if st in NORMAIS:
            continue
        resumo[c] += 1
        por_mk_cat[c][ev["mk_id"]] += 1
        contagens[ev["mk_id"]][c] += 1
        serie[ev["recebido_em"].replace(minute=0, second=0, microsecond=0)][c] += 1
        if st == "falha_externa":
            _, ip, via = falha_login(ev)
            ips[ip] += 1
            vias[via] += 1
        elif st == "login_externo_ok":
            cp = ev["campos"]
            logins.append({"mk_id": ev["mk_id"], "nome": nomes[ev["mk_id"]], "usuario": cp.get("usuario"),
                           "ip": cp.get("ip"), "pais_nome": _nome(ctx.pais_de(cp.get("ip") or "")), "via": cp.get("via"), "quando": ev["recebido_em"].isoformat()})
        elif st == "falha" and c == "vpn":
            vpn_tempos[ev["mk_id"]].append(ev["recebido_em"])
            vpn_falhas.append({"mk_id": ev["mk_id"], "nome": nomes[ev["mk_id"]],
                               "quando": ev["recebido_em"].isoformat(), "mensagem": ev["mensagem"]})
        elif st == "link_fisico":
            ifaces[(ev["mk_id"], ev["mensagem"].split(" ", 1)[0])] += 1

    paises = Counter()  # por IP, não por evento: os IPs distintos são poucos
    for ip, n in ips.items():
        paises[ctx.pais_de(ip)] += n

    def bloco(c: str, **extra) -> dict:
        return {"total": resumo[c], "por_mk": _por_mk(por_mk_cat[c], nomes), **extra}

    todas = {m["id"]: m["nome"] for m in mks}
    por_ev: dict[str, list[dict]] = defaultdict(list)
    for ev in sorted(eventos, key=lambda x: x["recebido_em"]):
        por_ev[ev["mk_id"]].append(ev)
    ip_mk = {m["id"]: m.get("ip_tunel") for m in mks}
    semaforo, novos_por_mk, detalhes = {}, {}, {}
    for i in nomes:
        verm, amar, novos = _regras(por_ev[i], ctx, agora, ip_mk.get(i))
        detalhes[i] = [{**m, "semaforo": "vermelho"} for m in verm] + [{**m, "semaforo": "amarelo"} for m in amar]
        semaforo[i] = ("vermelho" if verm else "amarelo" if amar else "verde", [m["motivo"] for m in detalhes[i]])
        novos_por_mk[i] = novos
    atencao = sorted(({"mk_id": i, "nome": nomes[i], "semaforo": c, "motivo": "; ".join(m), "detalhes": detalhes[i]}
                      for i, (c, m) in semaforo.items() if c != "verde"),
                     key=lambda a: a["semaforo"] != "vermelho")
    incidentes = [{"inicio": x["inicio"].isoformat(), "fim": x["fim"].isoformat(), "sintoma": x["sintoma"],
                   "mks": sorted(todas[m] for m in x["ids"] if m in todas)}
                  for x in _incidentes([e for e in eventos if e["mk_id"] in todas], ctx)
                  if x["inicio"] >= inicio and (not mk_id or mk_id in x["ids"])]
    config = [{"mk_id": e["mk_id"], "nome": nomes[e["mk_id"]], "quando": e["recebido_em"].isoformat(),
               "usuario": e["campos"].get("usuario"), "objeto": e["campos"].get("objeto"),
               "acao": e["campos"].get("acao"),
               "fora_horario": not HORA_INI <= e["recebido_em"].astimezone(BRT).hour < HORA_FIM,
               "usuario_novo": e["campos"].get("usuario") in novos_por_mk[e["mk_id"]]}
              for e in reversed(sorted(eventos, key=lambda x: x["recebido_em"]))
              if e["tipo"] == "config" and e["mk_id"] in nomes and e["recebido_em"] >= inicio]

    cmp_mks = [m for m in nomes if dias_base[m] >= 1]
    comparavel = {
        "periodo": {c: sum(contagens[m][c] for m in cmp_mks) for c in CATEGORIAS},
        "base_dia": {c: sum(base[m][c] / dias_base[m] for m in cmp_mks) for c in CATEGORIAS},
    } if cmp_mks else None

    return {
        "periodo": periodo, "gerado_em": agora.isoformat(), "resumo": resumo,
        "resumo_estado": resumo_estado(resumo, comparavel, PERIODOS[periodo] / 24,
                                       sub["acesso"]["login_externo_ok"], vpn_tempos),
        "serie_hora": [{"hora": h.isoformat(), **v} for h, v in serie.items()],
        "blocos": {
            "acesso": bloco("acesso", top_ips=[{"ip": i, "n": n, "pais": (p := ctx.pais_de(i)) and p.cc, "pais_nome": _nome(p)}
                                     for i, n in ips.most_common(10)],
                            top_paises=[{"pais": p and p.cc, "pais_nome": _nome(p), "n": n}
                                        for p, n in paises.most_common(5)],
                            por_via=dict(vias.most_common()), logins_externos=logins[::-1]),
            "autenticacao": bloco("autenticacao", por_subtipo=dict(sub["autenticacao"])),
            "vpn": bloco("vpn", por_subtipo=dict(sub["vpn"]), ultimos=vpn_falhas[::-1][:20]),
            "erros": bloco("erros", por_subtipo=dict(sub["erros"]),
                           interfaces=[{"mk_id": m, "nome": nomes[m], "interface": i, "n": n}
                                       for (m, i), n in ifaces.most_common()]),
        },
        "por_mk": [{"mk_id": i, "nome": n, "semaforo": semaforo[i][0], "motivos": semaforo[i][1],
                    "contagens": {c: contagens[i][c] for c in CATEGORIAS}} for i, n in nomes.items()],
        "atencao": atencao, "incidentes": incidentes, "config": config,
    }


def janela(agora: datetime, periodo: str) -> datetime:
    """Início do que `montar` olha: período + 7 dias de base + 1 h (o `_regras` volta 24 h + 7 dias de `agora`,
    e o período começa na hora cheia). Nunca além dos 30 dias de retenção."""
    return max(agora - timedelta(hours=PERIODOS[periodo] + 168 + 1), agora - timedelta(days=30))


def marcos(primeiros: list[dict]) -> list[dict]:
    """Eventos sintéticos com o 1.º instante de cada MK / (MK, usuário) anterior à janela (store.primeiros_eventos).
    Dão a `montar` o mesmo `primeiro`, silêncio e usuários novos que os 30 dias dariam, sem entrar em nenhuma
    contagem: o tipo "logout" não tem categoria e eles ficam antes da base e do `_regras`."""
    return [{"mk_id": p["mk_id"], "recebido_em": p["recebido_em"], "tipo": "logout", "severidade": "info",
             "topicos": [], "mensagem": "", "campos": {"usuario": p["usuario"]} if p["usuario"] else {}}
            for p in primeiros]


def _rajada(tempos: list[datetime], n: int, janela: timedelta) -> bool:
    return any(tempos[i + n - 1] - tempos[i] <= janela for i in range(len(tempos) - n + 1))


def _sintoma(c: str, st: str) -> str | None:
    return {"interface_down": "interface_down", "reboot": "reboot", "pppoe": "pppoe"}.get(st) or (
        "vpn_falha" if (c, st) == ("vpn", "falha") else None)


def _ocorrencia(ev: dict, ip_mk: str | None) -> dict:
    f = falha_login(ev)
    origem = ev["campos"].get("ip") or (f and f[1]) or next(
        (ip for ip in _IPV4.findall(ev["mensagem"]) if ip != ip_mk), None)
    return {"quando": ev["recebido_em"].isoformat(), "tipo": ev["tipo"], "evento": ev["mensagem"],
            "ip_origem": origem, "ip_destino": ip_mk}


def _motivo(texto: str, tipo: str, evs: list[dict], ip_mk: str | None) -> dict:
    """Motivo do semáforo com os eventos que o dispararam (`evs` em ordem crescente) e o que fazer."""
    return {"motivo": texto, "tipo": tipo, "como_corrigir": COMO_CORRIGIR[tipo], "total": len(evs),
            "ocorrencias": [_ocorrencia(e, ip_mk) for e in evs[::-1][:OCORRENCIAS_MAX]]}


def _usuario(ev: dict) -> str | None:
    return ev["campos"].get("usuario") if ev["tipo"] in ("config", "login", "logout") else None


def _regras(evs: list[dict], ctx: Ctx, agora: datetime,
            ip_mk: str | None = None) -> tuple[list[dict], list[dict], set[str]]:
    """(motivos vermelhos, motivos amarelos, usuários novos) de uma MK; `evs` em ordem crescente.

    Cada motivo é um dict de `_motivo`: texto, tipo, como corrigir e os eventos que o dispararam."""
    d24, d15, h1 = agora - timedelta(hours=24), timedelta(minutes=15), timedelta(hours=1)
    verm, amar = [], []
    rec = [(e, categoria(e, ctx)) for e in evs if e["recebido_em"] >= d24]
    so = lambda alvo: [e for e, c in rec if c == alvo]  # noqa: E731
    logins = so(("acesso", "login_externo_ok"))
    if logins:
        cp = logins[0]["campos"]
        verm.append(_motivo(f"Login de fora: {cp.get('usuario')} de {cp.get('ip')} via {cp.get('via')}",
                            "login_externo", logins, ip_mk))
    reboots = so(("erros", "reboot"))
    if len(reboots) >= REBOOTS_24H:
        verm.append(_motivo(f"Reinícios repetidos ({len(reboots)} em 24 h)", "reboot", reboots, ip_mk))
    downs: dict[str, list[dict]] = defaultdict(list)
    for e in so(("erros", "interface_down")):
        downs[e["mensagem"].split(" ", 1)[0]].append(e)
    verm += [_motivo(f"Oscilação em {i}", "oscilacao", d, ip_mk)
             for i, d in downs.items() if _rajada([e["recebido_em"] for e in d], FLAP_N, h1)]
    vpn = so(("vpn", "falha"))
    if _rajada([e["recebido_em"] for e in vpn], VPN_FALHAS_N, h1):
        verm.append(_motivo("Falhas de VPN repetidas", "vpn", vpn, ip_mk))
    pppoe = so(("erros", "pppoe"))
    if _rajada([e["recebido_em"] for e in pppoe], PPPOE_MASSA_N, d15):
        verm.append(_motivo("Queda em massa de PPPoE", "pppoe", pppoe, ip_mk))
    if not evs:
        amar.append(_motivo("Nunca mandou eventos", "nunca", [], ip_mk))
    elif evs[-1]["recebido_em"] < agora - timedelta(hours=SILENCIO_H):
        amar.append(_motivo("Sem eventos há mais de 24 h", "silencio", evs[-1:], ip_mk))  # o último que chegou
    primeira: dict[str, datetime] = {}
    for e in evs:
        u = _usuario(e)
        if u:
            primeira.setdefault(u, e["recebido_em"])
    antigo = any(t < d24 for t in primeira.values())
    novos = {u for u, t in primeira.items() if antigo and t >= d24}
    amar += [_motivo(f"Usuário novo: {u}", "usuario_novo", [e for e, _ in rec if _usuario(e) == u], ip_mk)
             for u in sorted(novos)]
    # Acesso externo e PPPoE-auth ficam de fora: são ruído constante da internet/sondas.
    conta = lambda e, c: c and c[0] in ("vpn", "erros") or c == ("autenticacao", "falha_interna")  # noqa: E731
    contados = [e for e, c in rec if conta(e, c)]
    n24 = len(contados)
    antes = sum(1 for e in evs if agora - timedelta(hours=24 + 168) <= e["recebido_em"] < d24
                and conta(e, categoria(e, ctx)))
    if n24 >= HABITUAL_MIN and n24 > HABITUAL_FATOR * antes / 7:
        amar.append(_motivo(f"Acima do habitual ({n24} em 24 h, média {antes / 7:.0f}/dia)", "habitual", contados, ip_mk))
    return verm, amar, novos


def _incidentes(todos: list[dict], ctx: Ctx) -> list[dict]:
    por_sintoma: dict[str, list[tuple[datetime, str]]] = defaultdict(list)
    for e in todos:
        c = categoria(e, ctx)
        if c and (sin := _sintoma(*c)):
            por_sintoma[sin].append((e["recebido_em"], e["mk_id"]))
    out = []
    for sin, lista in por_sintoma.items():
        lista.sort()
        i = 0
        while i < len(lista):
            j = i
            while j + 1 < len(lista) and lista[j + 1][0] - lista[i][0] <= timedelta(minutes=15):
                j += 1
            ids = {m for _, m in lista[i:j + 1]}
            if len(ids) >= INCIDENTE_MKS:
                out.append({"inicio": lista[i][0], "fim": lista[j][0], "sintoma": sin, "ids": ids})
                i = j + 1
            else:
                i += 1
    return sorted(out, key=lambda x: x["inicio"], reverse=True)
