"""Ciclo do worker: referência -> sondas por MK -> motor de alertas -> Redis."""
from __future__ import annotations

import asyncio
import ipaddress
import json
import logging
import os
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

import httpx
import redis.asyncio
from motor.motor_asyncio import AsyncIOMotorClient

from . import alertas_fw, atendimentos, auditoria, aparelhos, backups, crypto, firmware, fw_snmp, geoip, sonicos_api, history, inventario, mapa, probes
from . import portas as portas_mod
from . import relatorio_diario, routeros, seguranca, snmp, store, switches, unifi, webhook
from .classify import classify
from .config import Settings, load_settings
from .rules import SP, AlertEngine, EqObs, EqRef, Event, MkRef, MkState

log = logging.getLogger(__name__)

PEDIDO_INVENTARIO = "inventario:pedido"
REINICIO = "reinicio:"  # + id da MK; TTL = janela sem alerta após reinício pelo painel
JANELA_REINICIO = 300
CARENCIA_RETORNO_S = 300  # MK/switch pai que acabou de voltar: o de baixo ainda está subindo (energia)
TIMEOUT_EQ_S = 20  # um switch lento não segura a rodada dos outros
TIMEOUT_FDB_S = 30  # tabela de MACs: à parte, depois do estado salvo; estourar não mexe no switch
# NODEBEAT_WEBHOOK_ATIVO=0 desliga a abertura de tickets; a queda continua no histórico/painel
WEBHOOK_ATIVO = os.environ.get("NODEBEAT_WEBHOOK_ATIVO", "1") != "0"
RECOVER_S = 600  # MK oscilando (cai/volta) dentro dessa janela é UM incidente = um ticket só
# pool próprio: o inventário (até 10 s por MK offline) não pode ocupar as threads do ciclo de 30 s
_POOL_INVENTARIO = ThreadPoolExecutor(max_workers=10, thread_name_prefix="inventario")


async def _emit(r, evs, db=None) -> None:
    for ev in evs:
        await history.record(r, ev)
        # o webhook abre ticket no sistema de chamados; o retorno fica só no histórico.
        # Erro de acesso (MK responde ping, API não) não abre ticket: só painel/histórico.
        if WEBHOOK_ATIVO and (ev.evento == "seguranca" or (ev.evento == "queda" and ev.tipo != MkState.ERRO_ACESSO.value)):
            await webhook.enqueue(r, ev.to_payload())
    if db is not None:  # alerta de segurança vira card no quadro (só fecha à mão)
        try:
            await atendimentos.abrir_seguranca(db, list(evs), datetime.now(UTC))
        except Exception as e:
            log.warning("quadro: card de segurança falhou: %s", type(e).__name__)


async def _check(db, r, engine, settings, now, mk, antes, fetch, ping) -> None:
    # nunca logar args/str da exceção: podem conter a senha
    snap, api_error, sha = None, None, ""
    try:
        senha = crypto.decrypt(mk["senha_cifrada"], settings.secret_key)
    except ValueError:
        api_error = "Senha cifrada inválida"
    else:
        try:
            snap, sha = await asyncio.to_thread(
                fetch, mk["ip_tunel"], mk["usuario"], senha, mk.get("cert_sha256"))
        except routeros.RouterOsError as e:
            api_error = e.detalhe
        except Exception as e:
            log.warning("mk %s: fetch falhou: %s", mk["id"], type(e).__name__)
            api_error = "Resposta inesperada da API"
    tunel = publico = None
    if snap is None:
        tunel = await ping(mk["ip_tunel"])
        if not tunel and mk.get("ip_publico") and not mk.get("sem_ipsec"):  # sem IPsec o "túnel" já é o público
            publico = await ping(mk["ip_publico"])
    elif sha and not mk.get("cert_sha256"):
        await store.set_cert(db, mk["id"], sha)
    obs = classify(snap, api_error, tunel, publico, mk.get("interfaces_vigiadas") or [])
    ok = obs.state == MkState.NO_AR
    status = obs.state.value
    # reinício pedido pelo painel: fora do motor (sem alerta nem ticket) até a janela expirar.
    # Não apaga a janela quando responde: logo após o pedido a MK ainda responde enquanto desliga.
    if not ok and await r.exists(REINICIO + mk["id"]):
        status = "reiniciando"
    if status != "reiniciando":
        await _emit(r, engine.observe_mk(MkRef(mk["id"], mk["nome"]), obs, now))
    ant = antes.get(mk["id"])
    if ok:
        portas = portas_mod.atualizar(
            (ant or {}).get("portas"), {n: v for n, v in snap.ifaces.items() if portas_mod.fisica_mk(n)}, now)
    else:
        portas = (ant or {}).get("portas", {})  # sem leitura não se sabe o link
    # entre tipos de queda (offline/vpn_caiu/erro_acesso) o relógio continua: conta desde que saiu do ar
    mesmo = ant and (ant["status"] == status or (ant["status"] != "no_ar" and not ok))
    desde = ant["desde"] if mesmo else now.isoformat()
    await history.save_state(r, mk["id"], {
        "status": status, "detalhe": obs.detalhe, "desde": desde,
        "cpu": obs.cpu if ok else None, "mem": obs.mem if ok else None,
        "uptime": snap.uptime if ok else None, "ifaces": obs.ifaces if ok else {},
        "tuneis": snap.tuneis if ok else [],
        "portas_link": dict(snap.ifaces) if ok else {}, "portas": portas,
        "versao": snap.version if ok else None, "atualizado_em": now.isoformat(),
        "rb": (snap.rb if ok else None) or (ant or {}).get("rb")})  # fora do ar: a ficha fica com a última leitura


async def run_cycle(db, r, engine: AlertEngine, settings: Settings, now: datetime, *,
                    fetch=routeros.fetch, ping=probes.ping,
                    reference_ok=probes.reference_ok) -> None:
    # 2 tentativas: um blip isolado da referência não congela (nem zera os pendentes)
    ok = await reference_ok(settings.reference_host) or await reference_ok(settings.reference_host)
    await _emit(r, engine.observe_reference(ok, now))
    if not engine.frozen:
        mks = await store.list_mks(db)
        antes = await history.load_states(r)
        ids = {m["id"] for m in mks}
        for id in engine.mk_ids() - ids:  # a API pode já ter apagado a linha de estado
            engine.forget_mk(id)
        for id in antes.keys() - ids:
            await history.delete_mk(r, id)
        sem = asyncio.Semaphore(10)

        async def um(mk):
            async with sem:
                try:
                    await _check(db, r, engine, settings, now, mk, antes, fetch, ping)
                except Exception as e:
                    log.warning("mk %s: %s", mk.get("id"), type(e).__name__)

        await asyncio.gather(*(um(m) for m in mks))
        try:
            aparelhos = await atendimentos.ativos_aparelhos(db, r, mks, await history.load_states(r))
            await atendimentos.reconciliar(db, engine.ativos() + aparelhos, now)
        except Exception as e:  # o quadro não pode derrubar o ciclo
            log.warning("quadro de atendimentos falhou: %s", type(e).__name__)
    await r.set("engine", json.dumps(engine.dump()))
    await r.set("worker:vivo", now.isoformat(), ex=90)  # /api/status: dados_ok


async def atualizar_mk(db, settings, mk: dict, now: datetime, fetch=routeros.fetch_inventario) -> str | None:
    """Lê o inventário da MK e grava. None se ok; senão o detalhe do erro (já gravado)."""
    # nunca logar args/str da exceção: podem conter a senha
    try:
        senha = crypto.decrypt(mk["senha_cifrada"], settings.secret_key)
    except ValueError:
        erro = "Senha cifrada inválida"
    else:
        try:
            raw = await asyncio.get_running_loop().run_in_executor(
                _POOL_INVENTARIO, fetch, mk["ip_tunel"], mk["usuario"], senha, mk.get("cert_sha256"))
            doc = inventario.montar(raw)
            vistos = inventario.ips_vistos(
                raw.get("lease", []), raw.get("arp", []), [r["rede"] for r in doc["redes"]])
            try:
                fatos = mapa.fatos_por_ip(raw, vistos)
            except Exception as e:  # o mapa não pode impedir o inventário
                log.warning("mk %s: fatos do mapa falharam: %s", mk["id"], type(e).__name__)
                fatos = {}
        except routeros.RouterOsError as e:
            erro = e.detalhe
        except Exception as e:
            log.warning("mk %s: inventário falhou: %s", mk["id"], type(e).__name__)
            erro = "Resposta inesperada da API"
        else:
            await store.salvar_inventario(db, mk["id"], doc, now)
            await store.registrar_ips(db, mk["id"], vistos, now, fatos)
            return None
    await store.inventario_erro(db, mk["id"], erro)
    return erro


async def run_inventario(db, settings, now: datetime, *, fetch=routeros.fetch_inventario) -> bool:
    """False se falhou por inteiro (ex.: Mongo fora); nunca levanta."""
    try:
        await _inventariar(db, settings, now, fetch)
    except Exception as e:
        log.warning("inventário falhou: %s", type(e).__name__)
        return False
    return True


async def _inventariar(db, settings, now, fetch) -> None:
    sem = asyncio.Semaphore(10)

    async def um(mk):
        async with sem:
            try:
                await atualizar_mk(db, settings, mk, now, fetch)
            except Exception as e:
                log.warning("mk %s: inventário: %s", mk.get("id"), type(e).__name__)

    await asyncio.gather(*(um(m) for m in await store.list_mks(db)))


async def _em_uso_no_tunel(db, mk_id: str, agora: datetime, filtro) -> list[dict]:
    """IPs da MK que passam no filtro, vistos há <= DIAS_EM_USO e numa rede de túnel."""
    inv = await store.get_inventario(db, mk_id) or {}
    tuneis = [ipaddress.ip_network(x["rede"]) for x in inv.get("redes", []) if x.get("tunel")]
    return [a for a in await store.listar_ips(db, mk_id)
            if filtro(a) and agora - a["ultimo_visto"] <= timedelta(days=inventario.DIAS_EM_USO)
            and any(ipaddress.ip_address(a["ip"]) in n for n in tuneis)]


async def _mapa_mk(db, r, mk_id: str, agora: datetime, sem, ping) -> None:
    alvos = [a["ip"] for a in await _em_uso_no_tunel(db, mk_id, agora, mapa.vigiado)]

    async def um(ip):
        async with sem:
            return ip, await ping(ip)

    resp = await asyncio.gather(*(um(ip) for ip in alvos))
    ant = await history.load_aparelhos(r, mk_id)
    # só os alvos: quem deixou de ser vigiado sai e, se voltar, começa do zero
    await history.save_aparelhos(r, mk_id, {ip: mapa.proximo_estado(ant.get(ip), ok, agora) for ip, ok in resp})


async def run_mapa(db, r, settings: Settings, now: datetime, *, ping=probes.ping) -> None:
    """Pinga os aparelhos vigiados das MKs no ar e guarda o estado; nunca levanta."""
    try:
        estados = await history.load_states(r)
        sem = asyncio.Semaphore(40)  # compartilhado: limite total de pings, não por MK

        async def um(mk):
            try:
                await _mapa_mk(db, r, mk["id"], now, sem, ping)
            except Exception as e:
                log.warning("mk %s: mapa: %s", mk.get("id"), type(e).__name__)

        await asyncio.gather(*(um(mk) for mk in await store.list_mks(db)
                               if estados.get(mk["id"], {}).get("status") == "no_ar"))  # fora: mantém estado
    except Exception as e:
        log.warning("mapa falhou: %s", type(e).__name__)


SEM_RESPOSTA_SNMP = "Sem resposta SNMP"
SEM_BRIDGE = "Sem tabela de bridge"  # responde SNMP (ex.: câmera) mas não é switch


async def _switch(db, settings, mk_id: str, ap: dict, ant: dict, agora: datetime, descobrir, ler) -> None:
    # a community é segredo: nunca no log, no erro ou em texto puro no banco
    ip = ap["ip"]
    community = None
    if ant.get("community_cifrada"):
        try:
            community = crypto.decrypt(ant["community_cifrada"], settings.secret_key)
        except ValueError:
            pass  # cifrada inválida (ex.: chave trocada): descobre de novo
    ja_descoberto = community is not None
    base = {"mac": ap.get("mac"), "tentado_em": agora}  # lido_em só quando a leitura dá certo
    dados = None
    if community is not None:
        try:
            dados = await ler(ip, community)
        except snmp.SnmpErro:
            pass  # a community pode ter mudado: tenta descobrir
    if dados is None:
        achou = await descobrir(ip, settings.snmp_communities)
        if achou is None:
            if ja_descoberto:  # timeout passageiro: mantém a árvore e o vigiado
                await store.salvar_switch(db, mk_id, ip, {**base, "erro": SEM_RESPOSTA_SNMP})
            else:
                await store.salvar_switch(db, mk_id, ip, {**base, "gerenciavel": False, "erro": SEM_RESPOSTA_SNMP})
                await store.marcar_gerenciavel(db, mk_id, ip, False)
            return
        community, descr = achou
        base |= {"community_cifrada": crypto.encrypt(community, settings.secret_key),
                 "gerenciavel": True, "descr": descr}
        try:
            dados = await ler(ip, community)
        except snmp.SnmpErro:
            await store.salvar_switch(db, mk_id, ip, {**base, "erro": SEM_RESPOSTA_SNMP})
            await store.marcar_gerenciavel(db, mk_id, ip, True)
            return
    ger = bool(dados.get("base_mac") or dados.get("portas"))  # sem BRIDGE-MIB não é switch
    await store.salvar_switch(db, mk_id, ip, {**base, **dados, "gerenciavel": ger,
                                              "erro": None if ger else SEM_BRIDGE, "lido_em": agora})
    await store.marcar_gerenciavel(db, mk_id, ip, ger)


async def _switches_mk(db, settings, mk_id: str, agora: datetime, sem, descobrir, ler) -> None:
    antes = {s["ip"]: s for s in await store.listar_switches(db, mk_id)}
    # "É um switch" desmarcado: deixa de ser candidato, então desfaz o gerenciável aqui
    for ap in await store.listar_ips(db, mk_id):
        if ap.get("e_switch_manual") is False and (antes.get(ap["ip"], {}).get("gerenciavel") or ap.get("gerenciavel")):
            await store.salvar_switch(db, mk_id, ap["ip"], {"gerenciavel": False})
            await store.marcar_gerenciavel(db, mk_id, ap["ip"], False)

    async def um(ap):
        async with sem:
            try:
                await _switch(db, settings, mk_id, ap, antes.get(ap["ip"], {}), agora, descobrir, ler)
            except Exception as e:
                log.warning("mk %s: switch: %s", mk_id, type(e).__name__)

    await asyncio.gather(*(um(a) for a in await _em_uso_no_tunel(db, mk_id, agora, switches.candidato)))
    # switch com erro ainda tem o fdb anterior: velho, mas serve para a ligação
    sws = await store.listar_switches(db, mk_id)
    if any(s.get("gerenciavel") and s.get("fdb") for s in sws):
        ligs, raizes = mapa.ligacoes_e_raizes(sws, await store.listar_ips(db, mk_id))
        await store.limpar_ligacoes(db, mk_id, raizes)  # raiz cortada: a ligação gravada antes está errada
        await store.registrar_ligacoes(db, mk_id, ligs)


async def run_switches(db, r, settings: Settings, now: datetime, *, engine: AlertEngine | None = None,
                       descobrir=switches.descobrir, ler=switches.ler_switch) -> None:
    """Descobre/lê por SNMP os switches candidatos das MKs no ar; nunca levanta."""
    try:
        estados = await history.load_states(r)
        sem = asyncio.Semaphore(10)  # compartilhado: limite total de switches lidos ao mesmo tempo

        async def um(mk):
            try:
                await _switches_mk(db, settings, mk["id"], now, sem, descobrir, ler)
            except Exception as e:
                log.warning("mk %s: switches: %s", mk.get("id"), type(e).__name__)

        await asyncio.gather(*(um(mk) for mk in await store.list_mks(db)
                               if estados.get(mk["id"], {}).get("status") == "no_ar"))  # fora: mantém o doc
        await sincronizar_descobertos(db, r, engine)
    except Exception as e:
        log.warning("switches falharam: %s", type(e).__name__)


async def sincronizar_descobertos(db, r, engine: AlertEngine | None) -> None:
    """Switch gerenciável vira equipamento descoberto; o que deixou de ser some (estado e trackers)."""
    vivos = set()
    manuais = {(e["local"], e["ip"]) for e in await store.listar_equipamentos(db) if e.get("origem") == "manual"}
    async for s in db.switches.find({"gerenciavel": True}):
        if (s["mk_id"], s["ip"]) in manuais:  # o operador já cadastrou: não duplica
            continue
        nome = (s.get("descr") or "")[:40] or s["ip"]
        vivos.add(await store.upsert_descoberto(db, "switch", s["mk_id"], s["ip"], nome))
    for eq in await store.listar_equipamentos(db):
        if eq.get("origem") == "descoberto" and eq["id"] not in vivos:
            await store.apagar_equipamento(db, eq["id"])
            await history.delete_eq(r, eq["id"])
            if engine is not None:
                engine.forget_eq(eq["id"])


SEM_LEITURA = "Resposta inesperada da API"


async def verificar_mk(db, r, settings: Settings, mk: dict, now: datetime, ler=seguranca.ler) -> dict:
    """Lê a segurança da MK (só leitura, usuário monitor), grava seg:<id> e alerta só a invasão nova."""
    # nunca logar args/str da exceção: podem conter a senha
    antes = await history.ler_seguranca(r, mk["id"]) or {}
    try:
        senha = crypto.decrypt(mk["senha_cifrada"], settings.secret_key)
        leitura, _ = await routeros.na_mk(mk, lambda host, **kw: routeros.sessao(
            host, mk["usuario"], senha, mk.get("cert_sha256"), ler, **kw))
        if not leitura["users"]:  # o proprio usuario de leitura sempre existe: lista vazia e leitura que falhou
            raise RuntimeError("leitura sem usuários")
        diag = seguranca.diagnosticar(
            leitura, await store.get_conhecidos(db, mk["id"]),
            await store.contar_menos2(db, mk["id"], now - timedelta(days=30)), mk.get("ip_publico"), mk["usuario"])
        diag["bloqueados"] = sorted(seguranca.bloqueados(leitura))
        diag["bloqueados_info"] = seguranca.bloqueados_info(leitura)  # exportação: quem bloqueou e quando
        for a in diag["achados"]:  # a tela mostra os comandos antes de aplicar
            try:
                a["comandos"] = seguranca.como_texto(seguranca.comandos(a, leitura, mk["usuario"]))
            except ValueError:  # sem correção automática (duas WANs, só informativo...)
                a["comandos"] = []
    except Exception as e:
        erro = ("Senha cifrada inválida" if isinstance(e, ValueError) else
                e.detalhe if isinstance(e, routeros.RouterOsError) else SEM_LEITURA)
        if erro == SEM_LEITURA:
            log.warning("mk %s: segurança: %s", mk["id"], type(e).__name__)
        # sem leitura: mantém os achados anteriores (não realerta quando voltar)
        res = {"verificado_em": None, "estado": "desconhecido", "achados": [], **antes, "erro": erro}
    else:
        res = {"verificado_em": now.isoformat(), "erro": None, **diag}
        vistas = {a["chave"] for a in antes.get("achados", []) if a["gravidade"] == "invasao"}
        limpos = await store.limpos(db, mk["id"])
        novos = []
        for a in diag["achados"]:
            if a["gravidade"] != "invasao":
                continue
            limpo = limpos.get(a["chave"])
            if limpo:
                a["limpo_em"] = limpo.isoformat()
            if a["chave"] in vistas:
                continue
            if limpo:  # já foi limpo pelo NodeBeat e apareceu de novo: provável persistência do invasor
                texto = f"{mk['nome']}: voltou depois da limpeza de {limpo.astimezone(SP):%d/%m}: {a['titulo']}"
                novos.append(Event("seguranca", "reinvasao", MkRef(mk["id"], mk["nome"]), texto, now, None, None))
            else:
                novos.append(Event("seguranca", a["tipo"], MkRef(mk["id"], mk["nome"]), f"{mk['nome']}: {a['titulo']}",
                                   now, None, None))
        await _emit(r, novos, db)
    await r.set(f"seg:{mk['id']}", json.dumps(res, ensure_ascii=False))
    if res["erro"] is None:
        try:
            await store.gravar_seg_hist(db, mk["id"], now, res["estado"], [a["chave"] for a in res["achados"]], antes)
        except Exception as e:  # o histórico nunca impede a vigilância
            log.warning("mk %s: seg_hist: %s", mk["id"], type(e).__name__)
    return res


async def run_seguranca(db, r, settings: Settings, now: datetime, *, ler=seguranca.ler) -> None:
    """Verifica a segurança de todas as MKs, 4 por vez; nunca levanta."""
    try:
        sem = asyncio.Semaphore(4)

        async def um(mk):
            async with sem:
                try:
                    await verificar_mk(db, r, settings, mk, now, ler)
                except Exception as e:
                    log.warning("mk %s: segurança: %s", mk.get("id"), type(e).__name__)

        await asyncio.gather(*(um(mk) for mk in await store.list_mks(db)))
    except Exception as e:
        log.warning("segurança falhou: %s", type(e).__name__)


SEM_SNMP_EQ = "Responde ping, mas não o SNMP"
SEM_PING_EQ = "Sem resposta ao ping"


def _voltou_ha_pouco(estado: dict, now: datetime) -> bool:
    try:
        desde = datetime.fromisoformat(estado["desde"])
    except (KeyError, TypeError, ValueError):
        return False
    return estado.get("status") == "no_ar" and (now - desde).total_seconds() < CARENCIA_RETORNO_S


def _ficha_vencida(ant: dict, now: datetime) -> bool:
    try:
        return now - datetime.fromisoformat(ant.get("ficha_em")) >= firmware.INTERVALO
    except (TypeError, ValueError):  # ausente ou inválido
        return True


async def _equipamento(r, engine, settings, now, eq, ctx, ping, ler_portas, ler_descr) -> str | None:
    """Devolve a community quando a leitura de portas deu certo (para a tabela de MACs)."""
    # a community é segredo: nunca no log, no erro ou em texto puro no banco
    antes, mks, mk_estados, ips, sws, por_ip = ctx
    ant = antes.get(eq["id"]) or {}
    ip, local = eq["ip"], eq["local"]
    portas = ant.get("portas", {})
    ficha, ficha_em = ant.get("ficha"), ant.get("ficha_em")
    ups = ant.get("uplinks", {})
    caidos: dict[str, str] = {}
    observar = True
    lidas = community = None
    if await ping(ip):
        falhas = 0
        cifrada = (eq.get("community_cifrada") if eq.get("origem") == "manual"
                   else sws.get(local, {}).get(ip, {}).get("community_cifrada"))
        try:
            community = crypto.decrypt(cifrada or "", settings.secret_key)
            lidas = await ler_portas(ip, community)
        except (ValueError, snmp.SnmpErro):
            pass
        except Exception as e:
            log.warning("equipamento %s: portas: %s", eq["id"], type(e).__name__)
        if lidas is not None and _ficha_vencida(ant, now):
            # sysDescr só muda com troca de firmware: 1x por dia, e falha também espera o dia seguinte
            # (relido a cada ciclo, o timeout somaria no teto do switch)
            ficha_em = now.isoformat()
            try:
                ficha = firmware.ficha_descr(await ler_descr(ip, community))
            except Exception as e:
                log.warning("equipamento %s: sysDescr: %s", eq["id"], type(e).__name__)
        if lidas is None:
            status, detalhe = "erro_acesso", SEM_SNMP_EQ
        else:
            status, detalhe = "no_ar", ""
            portas = portas_mod.atualizar(portas, {n: p["up"] for n, p in lidas.items()}, now)
            for n, p in portas.items():
                p["velocidade"] = lidas[n].get("velocidade")
            ups = switches.uplinks(ip, ips.get(local, [])) if eq.get("origem") == "descoberto" else {}
            caidos = {p: f"porta {p} sem link ({u['vigiados']} aparelhos)" for p, u in ups.items()
                      if u["filho"] is None and p in portas and not portas[p]["up"]}
    else:
        falhas = ant.get("falhas", 0) + 1
        if falhas >= 2:
            status, detalhe = "offline", SEM_PING_EQ
        else:  # 1ª falha: mantém o anterior, sem passar pelo motor (como mapa.proximo_estado)
            status, detalhe = ant.get("status", "desconhecido"), ant.get("detalhe", "")
            observar = False
    if observar:
        if local == "sede":
            local_ref, acima_fora = MkRef("sede", "Sede"), False
        else:
            local_ref = MkRef(local, mks.get(local, {}).get("nome", local))
            pai_ip = next((a.get("switch_ip") for a in ips.get(local, []) if a["ip"] == ip), None)
            pai = antes.get(por_ip.get((local, pai_ip)), {})
            mk_est = mk_estados.get(local, {})
            acima_fora = (mk_est.get("status") != "no_ar" or _voltou_ha_pouco(mk_est, now)
                          or pai.get("status") == "offline"  # pai em erro_acesso ainda responde: não silencia
                          or _voltou_ha_pouco(pai, now))
        await _emit(r, engine.observe_equipamento(EqRef(eq["id"], eq["nome"], eq["tipo"]), local_ref,
                                                  EqObs(status, detalhe, caidos), now, acima_fora=acima_fora))
    mesmo = ant and (ant.get("status") == status or (ant.get("status") != "no_ar" and status != "no_ar"))
    await history.save_eq_state(r, eq["id"], {
        "status": status, "detalhe": detalhe, "desde": ant["desde"] if mesmo else now.isoformat(),
        "falhas": falhas, "portas": portas, "uplinks": ups, "atualizado_em": now.isoformat(),
        "ficha": ficha, "ficha_em": ficha_em})
    return community if lidas is not None else None


async def _aparelhos_snmp(db, r, eq, community, ler_fdb, ctx, now) -> None:
    """Tabela de MACs -> aparelhos_switch, com IP do ARP dos firewalls (sede) ou do inventário da MK."""
    if await r.exists(f"unifi:eq:{eq['id']}"):
        return  # UniFi grava pelos clientes do controlador
    tabela = await ler_fdb(eq["ip"], community)
    portas = ((await history.load_eq_states(r)).get(eq["id"]) or {}).get("portas", {})
    if eq["local"] == "sede":
        ip_de = {str(a["mac"]).lower(): a["ip"] for fw in await store.listar_firewalls(db)
                 for a in await store.listar_aparelhos(db, fw["id"]) if a.get("ip") and a.get("mac")}
    else:
        ip_de = {str(a["mac"]).lower(): a["ip"] for a in ctx[3].get(eq["local"], []) if a.get("mac")}
    vistos = [{"mac": mac, "porta": porta, "ip": ip_de.get(mac), "nome": None, "fabricante": aparelhos.fabricante(mac)}
              for mac, porta in tabela.items() if porta in portas]  # porta fora do estado (CPU): ignora
    await store.gravar_aparelhos_switch(db, eq["id"], vistos, now)


async def run_equipamentos(db, r, engine: AlertEngine, settings: Settings, now: datetime, *,
                           ping=probes.ping, ler_portas=switches.ler_portas, ler_descr=switches.ler_descr,
                           ler_fdb=switches.ler_fdb) -> None:
    """Pinga e lê as portas de cada switch cadastrado; alerta pelo motor; nunca levanta."""
    try:
        todos = await store.listar_equipamentos(db)
        ids = {e["id"] for e in todos}  # limpeza por todos os tipos; só o switch é monitorado
        eqs = [e for e in todos if e["tipo"] == "switch"]
        for id in engine.eq_ids() - ids:
            engine.forget_eq(id)
        antes = await history.load_eq_states(r)
        for id in antes.keys() - ids:
            await history.delete_eq(r, id)
        locais = {e["local"] for e in eqs} - {"sede"}
        ctx = (antes, {m["id"]: m for m in await store.list_mks(db)}, await history.load_states(r),
               {m: await store.listar_ips(db, m) for m in locais},
               {m: {s["ip"]: s for s in await store.listar_switches(db, m)} for m in locais},
               {(e["local"], e["ip"]): e["id"] for e in eqs})
        sem = asyncio.Semaphore(10)

        async def um(eq):
            async with sem:
                community = None
                try:
                    async with asyncio.timeout(TIMEOUT_EQ_S):  # estourou: fica para a próxima rodada
                        community = await _equipamento(r, engine, settings, now, eq, ctx, ping, ler_portas, ler_descr)
                except Exception as e:
                    log.warning("equipamento %s: %s", eq.get("id"), type(e).__name__)
                if community is None:
                    return
                try:
                    async with asyncio.timeout(TIMEOUT_FDB_S):
                        await _aparelhos_snmp(db, r, eq, community, ler_fdb, ctx, now)
                except Exception as e:
                    log.warning("equipamento %s: tabela de MACs: %s", eq.get("id"), type(e).__name__)

        await asyncio.gather(*(um(e) for e in eqs))
    except Exception as e:
        log.warning("equipamentos falharam: %s", type(e).__name__)


UNIFI_CURSOR = "unifi:log:ultimo_ms"
UNIFI_API = "/proxy/network/api/s/default/stat/"
UNIFI_LOG = "/proxy/network/v2/api/site/default/system-log/"
UNIFI_SOBREPOSICAO_MS = 60_000  # o log chega com atraso: relê o último minuto (o índice único descarta repetidos)
UNIFI_PAGINA, UNIFI_PAGINAS = 500, 5


async def _log_unifi(ler, client, s: Settings, de: int, ate: int) -> list[dict]:
    out: list[dict] = []
    for rota in ("all", "device-alert"):
        for n in range(UNIFI_PAGINAS):
            pag = await ler(client, s.unifi_url, s.unifi_api_key, UNIFI_LOG + rota,
                            {"pageNumber": n, "pageSize": UNIFI_PAGINA, "timestampFrom": de, "timestampTo": ate})
            out += pag
            if len(pag) < UNIFI_PAGINA:
                break
    return out


async def run_aparelhos(db, r, settings: Settings, now: datetime, *, ler=aparelhos.ler_arp) -> None:
    """ARP de cada firewall -> coleção aparelhos; MACs novos vão para firewalls.novos_pendentes. Nunca levanta."""
    try:
        fws = await store.listar_firewalls(db)
    except Exception as e:
        log.warning("aparelhos: listar firewalls falhou: %s", type(e).__name__)
        return
    for fw in fws:
        try:
            pares = await ler(fw["ip"], crypto.decrypt(fw.get("community_cifrada") or "", settings.secret_key))
        except (ValueError, snmp.SnmpErro, OSError) as e:
            log.warning("aparelhos: SNMP do firewall %s falhou: %s", fw["id"], type(e).__name__)
            await r.set(f"fw:snmp:{fw['id']}", "0")
            continue
        try:
            novos = await store.registrar_aparelhos(db, fw["id"], pares, now)
            if novos:
                await db.firewalls.update_one({"_id": store._oid(fw["id"])},
                                              {"$addToSet": {"novos_pendentes": {"$each": novos}}})
            await r.set(f"fw:snmp:{fw['id']}", "1")
        except Exception as e:
            log.warning("aparelhos: gravar do firewall %s falhou: %s", fw["id"], type(e).__name__)


def _nome_aparelho(ap: dict | None, ip: str) -> str:
    if not ap:
        return ip
    fab = f"{ap.get('fabricante') or 'Aparelho'} · {ip}"
    return f"{ap['apelido']} ({fab})" if ap.get("apelido") else fab


async def _alertas_de_um_fw(db, fw: dict, now: datetime, r=None) -> None:
    fw_id = fw["id"]
    cursor = fw.get("avaliado_ate") or fw.get("criado_em") or now
    cursor = cursor.replace(tzinfo=UTC) if cursor.tzinfo is None else cursor
    eventos = [store._utc(d) async for d in db.eventos_fw.find(
        {"fw_id": fw_id, "recebido_em": {"$gt": cursor}, "tipo": {"$ne": None}}).sort("recebido_em", 1).limit(5000)]
    ultimo = await store.ultimo_evento_fw(db, fw_id)
    visto = await r.get(f"fw:visto:{fw_id}") if r is not None else None
    if visto:  # qualquer datagrama recebido (o syslog descarta o que não é segurança, mas viu o firewall vivo)
        visto_em = datetime.fromisoformat(visto)
        ultimo = max(ultimo, visto_em) if ultimo else visto_em
    if ultimo:
        await store.fechar_mudo(db, fw_id, ultimo)

    def contar(f: dict) -> object:
        return db.eventos_fw.count_documents({"fw_id": fw_id} | f)
    entrada = {"tipo": "ips", "direcao": "entrada"}
    c24 = await contar(entrada | {"recebido_em": {"$gte": now - timedelta(hours=24)}})
    cache = await r.get(f"fw:c7d:{fw_id}") if r is not None else None
    if cache is not None:
        c7d = int(cache)
    else:  # 7 dias de IPS é a contagem cara: recalcula no máximo de hora em hora
        c7d = await contar(entrada | {"recebido_em": {"$gte": now - timedelta(days=8), "$lt": now - timedelta(days=1)}})
        if r is not None:
            await r.set(f"fw:c7d:{fw_id}", c7d, ex=3600)
    falhas = await contar({"tipo": {"$in": ["login_admin_falha", "login_vpn_falha"]},
                           "recebido_em": {"$gte": now - timedelta(minutes=10)}})
    por_ip = await store.aparelho_por_ip(db, fw_id)
    ultimos = await store.ultimos_alertas_fw(db, fw_id)
    sas = await r.get(f"fw:tuneis:{fw_id}") if r is not None else None
    peers_vpn = ({t["peer"] for t in json.loads(sas)} if sas else None) or None  # vazia = sem tabela
    criado = fw.get("criado_em") or now
    novos = alertas_fw.avaliar(eventos, ultimo, criado.replace(tzinfo=UTC) if criado.tzinfo is None else criado,
                               ultimos, now, c7d, contagem_24h=c24, falhas_10min=falhas,
                               ip_publico=fw.get("ip_publico"), nome=lambda ip: _nome_aparelho(por_ip.get(ip), ip),
                               peers_vpn=peers_vpn)
    pendentes = list(fw.get("novos_pendentes") or [])
    por_mac = {a["mac"]: a for a in por_ip.values()}
    for mac in pendentes:
        k = alertas_fw.chave("aparelho_novo", mac)
        if k in ultimos:
            continue
        ap = por_mac.get(mac) or {}
        fab, ip = ap.get("fabricante") or "fabricante desconhecido", ap.get("ip") or "sem IP"
        novos.append({"tipo": "aparelho_novo", "chave": k, "inicio": now, "ip_interno": ap.get("ip"),
                      "ip_externo": None, "detalhe": f"Aparelho novo na rede: {fab} · {ip} ({mac})"})
    await store.inserir_alertas_fw(db, fw_id, novos, now)
    wan_up = [e["recebido_em"] for e in eventos if e["tipo"] == "wan" and e.get("estado") == "up"]
    if wan_up:
        await store.fechar_alertas_fw(db, fw_id, "wan_caiu", wan_up[-1])
    campos: dict = {}
    if eventos:
        campos["avaliado_ate"] = eventos[-1]["recebido_em"]
    ips_wan = [ip for e in eventos if e["tipo"] == "wan" and e.get("estado") == "up" and (ip := alertas_fw.ip_pppoe(e))]
    if ips_wan:
        campos["ip_publico"] = ips_wan[-1]
    upd: dict = {"$set": campos} if campos else {}
    if pendentes:
        upd["$pullAll"] = {"novos_pendentes": pendentes}
    if upd:
        await db.firewalls.update_one({"_id": store._oid(fw_id)}, upd)


async def run_alertas_fw(db, settings: Settings, now: datetime, r=None) -> None:
    """Avalia as regras de alerta de cada firewall a partir do cursor salvo no Mongo. Nunca levanta."""
    try:
        fws = await store.listar_firewalls(db)
    except Exception as e:
        log.warning("alertas do firewall: listar falhou: %s", type(e).__name__)
        return
    for fw in fws:
        try:
            await _alertas_de_um_fw(db, fw, now, r)
        except Exception as e:
            log.warning("alertas do firewall %s falharam: %s", fw["id"], type(e).__name__)


async def _snmp_de_um_fw(db, r, settings: Settings, fw: dict, now: datetime, ler) -> None:
    fw_id = fw["id"]
    try:
        d = await ler(fw["ip"], crypto.decrypt(fw.get("community_cifrada") or "", settings.secret_key))
    except (ValueError, snmp.SnmpErro, OSError, TimeoutError) as e:
        log.warning("saúde: SNMP do firewall %s falhou: %s", fw_id, type(e).__name__)
        await r.set(f"fw:snmp:{fw_id}", "0")
        return
    await r.set(f"fw:snmp:{fw_id}", "1")
    if d.get("ficha"):
        await r.set(f"fw:ficha:{fw_id}", json.dumps(d["ficha"]))
    await db.fw_amostras.insert_one({"fw_id": fw_id, "em": now, **{k: d.get(k) for k in (
        "cpu", "ram", "conexoes", "conexoes_max", "interfaces")}})
    bruto = await r.get(f"fw:tuneis:{fw_id}")
    antes = [t["peer"] for t in json.loads(bruto)] if bruto else None
    await r.set(f"fw:tuneis:{fw_id}", json.dumps(d.get("tuneis") or []))
    if d.get("cpu") is not None and d["cpu"] < alertas_fw.CPU_ALTA:
        await store.fechar_alertas_fw(db, fw_id, "cpu_alta", now)
    if d.get("tuneis"):  # tabela vazia = OID sem suporte: não dá para dizer que voltou
        await store.fechar_alertas_fw(db, fw_id, "tunel_caiu", now, ip_externo=[t["peer"] for t in d["tuneis"]])
    recentes = await store.amostras_fw(db, fw_id, now - timedelta(minutes=11))
    historico = []
    for dias in range(1, 8):  # "mesma hora" = ±30 min do horário de agora em cada um dos 7 dias anteriores
        meio = now - timedelta(days=dias)
        historico += await store.amostras_fw(db, fw_id, meio - timedelta(minutes=30), meio + timedelta(minutes=30))
    estados = await history.load_states(r)
    fora = {m["ip_publico"] for m in await store.list_mks(db)  # a MK já avisou "VPN caiu": sem aviso duplicado
            if m.get("ip_publico") and (estados.get(m["id"]) or {}).get("status") in ("offline", "vpn_caiu")}
    bruto = await r.get(f"fw:tuneis_sumidos:{fw_id}")
    sumidos, caidos = alertas_fw.tuneis_pendentes(antes, json.loads(bruto) if bruto else {},
                                                  [t["peer"] for t in d.get("tuneis") or []], now, fora)
    await r.set(f"fw:tuneis_sumidos:{fw_id}", json.dumps(sumidos))
    novos = alertas_fw.avaliar_saude(recentes, now, historico=historico,
                                     ultimos=await store.ultimos_alertas_fw(db, fw_id), tuneis_caidos=caidos)
    if "arp" in d:  # SNMP sem a tabela ARP: mantém o último estado
        bruto = await r.get(f"fw:arp:{fw_id}")
        vistos, conflitos = alertas_fw.conflitos_ip(json.loads(bruto) if bruto else {}, d["arp"], now)
        await r.set(f"fw:arp:{fw_id}", json.dumps(vistos))
        await r.set(f"fw:conflitos:{fw_id}", json.dumps(conflitos))
        novos += alertas_fw.alertar_conflitos(conflitos, now, await store.ultimos_alertas_fw(db, fw_id))
    await store.inserir_alertas_fw(db, fw_id, novos, now)


async def run_fw_snmp(db, r, settings: Settings, now: datetime, *, ler=fw_snmp.ler) -> None:
    """CPU, memória, conexões, interfaces e túneis de cada firewall; amostra no Mongo e alertas. Nunca levanta."""
    try:
        fws = await store.listar_firewalls(db)
    except Exception as e:
        log.warning("saúde do firewall: listar falhou: %s", type(e).__name__)
        return
    for fw in fws:
        try:
            await _snmp_de_um_fw(db, r, settings, fw, now, ler)
        except Exception as e:
            log.warning("saúde do firewall %s falhou: %s", fw["id"], type(e).__name__)


FW_API_S = 300  # usuários de VPN a cada 5 min; licenças e versão 1x por dia


async def _api_de_um_fw(db, r, settings: Settings, fw: dict, now: datetime, client, pais) -> None:
    fw_id = fw["id"]
    senha = crypto.decrypt(fw["api_senha_cifrada"], settings.secret_key)
    ultimo = fw.get("api_diario_em")
    diario = ultimo is None or now - (ultimo.replace(tzinfo=UTC) if ultimo.tzinfo is None else ultimo) >= timedelta(days=1)

    async def ler(sessao: sonicos_api.Sessao) -> tuple:
        vpn = await sessao.usuarios_vpn()
        if not diario:
            return vpn, None, None, None
        try:
            lic = await sessao.licencas()
        except sonicos_api.ApiIndisponivel:  # shortcut: o caminho das licenças volta 400 no 7.3.4; achar o certo
            lic = None  # mantém as gravadas
        try:
            regras = await sessao.regras_entrada()  # coluna "Liberado para" das portas do firewall
        except sonicos_api.ApiIndisponivel:
            regras = None  # mantém as da leitura anterior
        return vpn, lic, await sessao.versao(), regras
    try:
        vpn, licencas, versao, regras = await sonicos_api.consultar(fw["ip"], fw["api_usuario"], senha, client, ler,
                                                             fw.get("api_porta") or 443)
    except sonicos_api.ApiIndisponivel as e:
        await r.set(f"fw:api:{fw_id}", str(e))
        return
    await r.set(f"fw:api:{fw_id}", "ok")
    for u in vpn:
        p = pais(u["ip"]) if u.get("ip") else None
        u["pais"] = p.cc if p else None
    await r.set(f"fw:vpn:{fw_id}", json.dumps(vpn))
    if versao is not None or licencas is not None or regras is not None:  # leitura diária: só o que veio
        await db.firewalls.update_one({"_id": store._oid(fw_id)}, {"$set": {
            "api_diario_em": now, "versao": versao, **({"regras_entrada": regras} if regras is not None else {}),
            **({"licencas": [{"servico": x["servico"], "vence_em": x["vence_em"].isoformat() if x["vence_em"] else None}
                             for x in licencas]} if licencas is not None else {})}})
        if licencas is not None:
            novos = alertas_fw.licencas_vencendo(licencas, now, await store.ultimos_alertas_fw(db, fw_id))
            await store.inserir_alertas_fw(db, fw_id, novos, now)


async def run_fw_api(db, r, settings: Settings, now: datetime, *, client, pais=geoip.pais) -> None:
    """API opcional do SonicOS: só firewalls com usuário de API cadastrado. Nunca levanta."""
    try:
        fws = [f for f in await store.listar_firewalls(db) if f.get("api_usuario") and f.get("api_senha_cifrada")]
    except Exception as e:
        log.warning("API do firewall: listar falhou: %s", type(e).__name__)
        return
    for fw in fws:
        try:
            await _api_de_um_fw(db, r, settings, fw, now, client, pais)
        except Exception as e:
            log.warning("API do firewall %s falhou: %s", fw["id"], type(e).__name__)


async def run_unifi(db, r, settings: Settings, now: datetime, *, ler=unifi.ler, client=None) -> None:
    """Lê switches, clientes e log do UniFi; grava estado no Redis e eventos no Mongo; nunca levanta."""
    if not (settings.unifi_url and settings.unifi_api_key):
        return
    try:
        eqs = {e["ip"]: e for e in await store.listar_equipamentos(db, tipo="switch")}
        u, k = settings.unifi_url, settings.unifi_api_key
        devs = [d for d in await ler(client, u, k, UNIFI_API + "device") if d.get("type") == "usw"]
        com_fio = unifi.clientes_com_fio(await ler(client, u, k, UNIFI_API + "sta"))
        agora_ms = int(now.timestamp() * 1000)
        ultimo = await r.get(UNIFI_CURSOR)
        de = int(ultimo) - UNIFI_SOBREPOSICAO_MS if ultimo else agora_ms - 24 * 3600 * 1000
        log_ev = await _log_unifi(ler, client, settings, de, agora_ms)  # antes de gravar: erro não deixa estado pela metade
        sws = []
        for dev in devs:
            try:
                sw = unifi.parse_switch(dev)
                eq = eqs.get(sw["ip"])
                if not eq:
                    continue
                for idx, cli in com_fio.get((sw["mac"] or "").lower(), {}).items():
                    if str(idx) in sw["portas"]:
                        sw["portas"][str(idx)]["clientes"] = cli
                await r.set(f"unifi:eq:{eq['id']}", json.dumps(
                    {"lido_em": now.isoformat(), "sistema": sw["sistema"], "portas": sw["portas"],
                     "mac": (sw["mac"] or "").lower()}), ex=600)  # velho expira se o controlador some
                try:
                    if await r.set(f"unifi:hist:{eq['id']}", "1", nx=True, ex=300):  # 1 retrato a cada 5 min
                        await store.inserir_retrato(db, unifi.retrato(eq["id"], sw, now))
                except Exception as e:  # histórico não pode tirar o switch do estado nem dos eventos
                    log.warning("unifi: retrato ignorado: %s", type(e).__name__)
                try:
                    vistos = [{"mac": c["mac"].lower(), "porta": str(idx), "ip": c.get("ip"), "nome": c.get("nome"),
                               "fabricante": c.get("fabricante") or aparelhos.fabricante(c["mac"])}
                              for idx, cli in com_fio.get((sw["mac"] or "").lower(), {}).items()
                              for c in cli if c.get("mac")]
                    await store.gravar_aparelhos_switch(db, eq["id"], vistos, now)
                except Exception as e:  # a lista de aparelhos não pode tirar o switch do estado
                    log.warning("unifi: aparelhos ignorados: %s", type(e).__name__)
                sws.append({"id": eq["id"], "nome": sw["nome"] or "", "mac": (sw["mac"] or "").lower()})
            except Exception as e:  # um switch malformado não derruba os outros
                log.warning("unifi: switch ignorado: %s", type(e).__name__)
        docs, tops = [], []
        for e in log_ev:
            try:
                ts = unifi._num(e.get("timestamp"))
                if not e.get("id") or ts is None:
                    continue
                sw = unifi.switch_do_evento(e, sws)
                if sw:
                    docs.append(unifi.evento_unifi(e, sw["id"]))
                tops.append(int(ts))  # só depois de processar: evento malformado não move o cursor
            except Exception as ex:  # um evento malformado não trava a rodada
                log.warning("unifi: evento ignorado: %s", type(ex).__name__)
        await store.inserir_eventos_unifi(db, docs)
        if tops:
            await r.set(UNIFI_CURSOR, max(tops))
    except Exception as e:
        log.warning("unifi falhou: %s", type(e).__name__)


def inventario_devido(ultimo: float | None, agora: float, intervalo: int, pedido: bool) -> bool:
    return pedido or ultimo is None or agora - ultimo >= intervalo


def load_engine(saved: str | None) -> AlertEngine:
    engine = AlertEngine(recover_s=RECOVER_S)
    if saved:
        try:
            engine = AlertEngine.load(json.loads(saved))
        except (ValueError, KeyError, TypeError, AttributeError) as e:
            log.warning("estado do motor ilegível, começando vazio: %s", type(e).__name__)
    engine.recover_s = RECOVER_S  # o estado salvo no Redis não pode manter o valor antigo
    return engine


async def main() -> None:
    logging.basicConfig(level=logging.INFO)
    logging.getLogger("httpx").setLevel(logging.WARNING)  # INFO loga a URL (webhook pode ter segredo)
    s = load_settings()
    r = redis.asyncio.Redis.from_url(s.redis_url, decode_responses=True)
    db = AsyncIOMotorClient(s.mongo_url).get_default_database("nodebeat")
    engine = load_engine(await r.get("engine"))
    async with httpx.AsyncClient(timeout=10) as client:
        # referência guardada: o loop só tem weakref das tasks; se o envio morrer, o processo cai
        sender = asyncio.create_task(webhook.run_sender(r, client, s.webhook_url, s.webhook_token))
        loop = asyncio.get_running_loop()
        inv_task, ultimo_inv = None, None
        mapa_task, ultimo_mapa = None, None
        sw_task, ultimo_sw = None, None
        eq_task, ultimo_eq = None, None
        un_task, ultimo_un = None, None
        ap_task, ultimo_ap = None, None
        fs_task, ultimo_fs = None, None
        fa_task, ultimo_fa = None, None
        bk_task = None  # backup diário: a própria função decide se é hora (03:00) e se já rodou hoje
        rel_task = None  # relatório das 8h: idem (08:00)
        fm_task = None  # versões RouterOS publicadas: a própria função só consulta 1x por dia
        # ponytail: o SonicWall usa certificado autoassinado na LAN; verify=False só neste cliente, como no UniFi
        fa_client = httpx.AsyncClient(verify=False, timeout=15)
        try:
            await store.garantir_indices_fw_amostras(db)
            await auditoria.garantir_indices(db)
            await atendimentos.garantir_indices(db)
            await store.garantir_indices_seg(db)
            await relatorio_diario.garantir_indices(db)
        except Exception as e:
            log.warning("índices das amostras do firewall/auditoria falharam: %s", type(e).__name__)
        seg_task, ultimo_seg = None, None
        # ponytail: o controlador UniFi usa certificado autoassinado interno; verify=False só neste cliente
        un_client = httpx.AsyncClient(verify=False, timeout=15) if s.unifi_url and s.unifi_api_key else None
        if un_client:
            await store.garantir_indice_unifi(db)
            await store.garantir_indice_hist(db)

        async def _inv(s):
            nonlocal ultimo_inv
            if not await run_inventario(db, s, datetime.now(UTC)):
                ultimo_inv = loop.time() - s.inventario_s + 300  # falha total: tenta de novo em 5 min

        while True:
            if sender.done():
                raise RuntimeError("envio do webhook parou") from sender.exception()
            t0 = loop.time()
            try:
                await run_cycle(db, r, engine, s, datetime.now(UTC))
            except Exception as e:
                log.warning("ciclo falhou: %s", type(e).__name__)
            try:
                await run_alertas_fw(db, s, datetime.now(UTC), r)
            except Exception as e:
                log.warning("alertas do firewall falharam: %s", type(e).__name__)
            try:  # o inventário nunca derruba o monitoramento
                pedido = bool(await r.getdel(PEDIDO_INVENTARIO))
                livre = not engine.frozen and (inv_task is None or inv_task.done())
                if livre and inventario_devido(ultimo_inv, loop.time(), s.inventario_s, pedido):
                    inv_task = asyncio.create_task(_inv(s))
                    ultimo_inv = loop.time()
                elif pedido:  # não perder o pedido enquanto roda ou congelado
                    await r.set(PEDIDO_INVENTARIO, "1")
            except Exception as e:
                log.warning("agendamento do inventário falhou: %s", type(e).__name__)
            try:  # idem o mapa: tarefa própria, nunca derruba o laço
                if (not engine.frozen and (mapa_task is None or mapa_task.done())
                        and (ultimo_mapa is None or loop.time() - ultimo_mapa >= s.mapa_s)):
                    mapa_task = asyncio.create_task(run_mapa(db, r, s, datetime.now(UTC)))
                    ultimo_mapa = loop.time()
            except Exception as e:
                log.warning("agendamento do mapa falhou: %s", type(e).__name__)
            try:  # tarefa própria como o mapa; os métodos do motor são síncronos (sem corrida), o run_cycle persiste
                if (not engine.frozen and (eq_task is None or eq_task.done())
                        and (ultimo_eq is None or loop.time() - ultimo_eq >= s.mapa_s)):
                    eq_task = asyncio.create_task(run_equipamentos(db, r, engine, s, datetime.now(UTC)))
                    ultimo_eq = loop.time()
            except Exception as e:
                log.warning("agendamento dos equipamentos falhou: %s", type(e).__name__)
            try:  # idem os switches (SNMP)
                if (not engine.frozen and (sw_task is None or sw_task.done())
                        and (ultimo_sw is None or loop.time() - ultimo_sw >= s.switch_s)):
                    sw_task = asyncio.create_task(run_switches(db, r, s, datetime.now(UTC), engine=engine))
                    ultimo_sw = loop.time()
            except Exception as e:
                log.warning("agendamento dos switches falhou: %s", type(e).__name__)
            try:  # idem os aparelhos do firewall (ARP por SNMP)
                if ((ap_task is None or ap_task.done())
                        and (ultimo_ap is None or loop.time() - ultimo_ap >= s.switch_s)):
                    ap_task = asyncio.create_task(run_aparelhos(db, r, s, datetime.now(UTC)))
                    ultimo_ap = loop.time()
            except Exception as e:
                log.warning("agendamento dos aparelhos falhou: %s", type(e).__name__)
            try:  # idem a saúde do firewall (SNMP)
                if ((fs_task is None or fs_task.done())
                        and (ultimo_fs is None or loop.time() - ultimo_fs >= s.mapa_s)):
                    fs_task = asyncio.create_task(run_fw_snmp(db, r, s, datetime.now(UTC)))
                    ultimo_fs = loop.time()
            except Exception as e:
                log.warning("agendamento da saúde do firewall falhou: %s", type(e).__name__)
            try:  # idem a API do SonicOS (só firewall com usuário de API)
                if ((fa_task is None or fa_task.done())
                        and (ultimo_fa is None or loop.time() - ultimo_fa >= FW_API_S)):
                    fa_task = asyncio.create_task(run_fw_api(db, r, s, datetime.now(UTC), client=fa_client))
                    ultimo_fa = loop.time()
            except Exception as e:
                log.warning("agendamento da API do firewall falhou: %s", type(e).__name__)
            try:  # idem as versões RouterOS publicadas (selo de atualização)
                if fm_task is None or fm_task.done():
                    fm_task = asyncio.create_task(firmware.atualizar_ultimas(r, client, datetime.now(UTC)))
            except Exception as e:
                log.warning("agendamento das versões RouterOS falhou: %s", type(e).__name__)
            try:  # idem o UniFi (só com URL e chave)
                if (un_client and (un_task is None or un_task.done())
                        and (ultimo_un is None or loop.time() - ultimo_un >= s.mapa_s)):
                    un_task = asyncio.create_task(run_unifi(db, r, s, datetime.now(UTC), client=un_client))
                    ultimo_un = loop.time()
            except Exception as e:
                log.warning("agendamento do UniFi falhou: %s", type(e).__name__)
            try:  # idem a segurança das MKs (só leitura)
                if (not engine.frozen and (seg_task is None or seg_task.done())
                        and (ultimo_seg is None or loop.time() - ultimo_seg >= s.seguranca_s)):
                    seg_task = asyncio.create_task(run_seguranca(db, r, s, datetime.now(UTC)))
                    ultimo_seg = loop.time()
            except Exception as e:
                log.warning("agendamento da segurança falhou: %s", type(e).__name__)
            try:  # idem o backup diário das MKs
                if bk_task is None or bk_task.done():
                    bk_task = asyncio.create_task(backups.run_backups(db, r, s, datetime.now(UTC)))
            except Exception as e:
                log.warning("agendamento do backup falhou: %s", type(e).__name__)
            try:  # idem o relatório diário das 8h
                if rel_task is None or rel_task.done():
                    rel_task = asyncio.create_task(relatorio_diario.run_relatorio(db, r, s, datetime.now(UTC)))
            except Exception as e:
                log.warning("agendamento do relatório falhou: %s", type(e).__name__)
            await asyncio.sleep(max(0, s.interval_s - (loop.time() - t0)))


if __name__ == "__main__":
    asyncio.run(main())
