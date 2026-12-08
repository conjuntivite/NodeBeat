"""Coleção mks no MongoDB. Ids são str(ObjectId); id inválido -> None/False."""
from __future__ import annotations

import ipaddress
import re
from datetime import UTC, datetime, timedelta
from statistics import median

from bson import ObjectId
from bson.errors import InvalidId
from pymongo import ReturnDocument
from pymongo.errors import BulkWriteError

from .rules import SP as _SP


def _oid(id: str) -> ObjectId | None:
    try:
        return ObjectId(id)
    except (InvalidId, TypeError):
        return None


def _out(d: dict) -> dict:
    d = dict(d)
    d["id"] = str(d.pop("_id"))
    return d


async def list_mks(db) -> list[dict]:
    return [_out(d) async for d in db.mks.find()]


async def get_mk(db, id: str) -> dict | None:
    oid = _oid(id)
    d = await db.mks.find_one({"_id": oid}) if oid else None
    return _out(d) if d else None


async def insert_mk(db, doc: dict) -> str:
    doc = {"criado_em": datetime.now(UTC), **doc}
    return str((await db.mks.insert_one(doc)).inserted_id)


async def update_mk(db, id: str, fields: dict, unset: tuple[str, ...] = ()) -> bool:
    oid = _oid(id)
    op = {"$set": fields} | ({"$unset": dict.fromkeys(unset, "")} if unset else {})
    return bool(oid) and (await db.mks.update_one({"_id": oid}, op)).matched_count > 0


async def delete_mk(db, id: str) -> bool:
    oid = _oid(id)
    return bool(oid) and (await db.mks.delete_one({"_id": oid})).deleted_count > 0


async def set_cert(db, id: str, sha: str | None) -> None:
    await update_mk(db, id, {"cert_sha256": sha})


async def get_user(db, usuario: str) -> dict | None:
    return await db.users.find_one({"usuario": usuario})


async def insert_user(db, usuario: str, senha_hash: str, admin: bool = False) -> str:
    """Usuário duplicado -> DuplicateKeyError (índice único)."""
    await db.users.create_index("usuario", unique=True)
    doc = {"usuario": usuario, "senha_hash": senha_hash, "admin": admin,
           "criado_em": datetime.now(UTC)}
    return str((await db.users.insert_one(doc)).inserted_id)


async def listar_users(db) -> list[dict]:
    """Sem hash; usuário sem o campo admin conta como admin."""
    docs = await db.users.find({}).sort("usuario", 1).to_list(None)
    return [{"usuario": u["usuario"], "admin": u.get("admin", True), "criado_em": _utc(u).get("criado_em")}
            for u in docs]


async def atualizar_user(db, usuario: str, campos: dict) -> bool:
    return (await db.users.update_one({"usuario": usuario}, {"$set": campos})).matched_count == 1


async def apagar_user(db, usuario: str) -> bool:
    return (await db.users.delete_one({"usuario": usuario})).deleted_count == 1


async def contar_admins(db) -> int:
    return await db.users.count_documents({"admin": {"$ne": False}})


def _utc(d: dict) -> dict:
    """Sem _id; datetimes do Mongo (naive, em UTC) viram aware."""
    d = {k: v for k, v in d.items() if k != "_id"}
    return {k: v.replace(tzinfo=UTC) if isinstance(v, datetime) and v.tzinfo is None else v
            for k, v in d.items()}


async def salvar_inventario(db, mk_id: str, doc: dict, lido_em: datetime) -> None:
    await db.inventario.replace_one(
        {"mk_id": mk_id}, {"mk_id": mk_id, **doc, "lido_em": lido_em, "erro": None}, upsert=True)


async def inventario_erro(db, mk_id: str, detalhe: str) -> None:
    await db.inventario.update_one({"mk_id": mk_id}, {"$set": {"erro": detalhe}}, upsert=True)


async def get_inventario(db, mk_id: str) -> dict | None:
    d = await db.inventario.find_one({"mk_id": mk_id})
    return _utc(d) if d else None


async def listar_inventarios(db) -> list[dict]:
    return [_utc(d) async for d in db.inventario.find()]


async def registrar_ips(db, mk_id: str, ips: list[dict], quando: datetime,
                        fatos: dict[str, dict] | None = None) -> None:
    await db.inventario_ips.create_index([("mk_id", 1), ("ip", 1)], unique=True)
    for i in ips:
        f = dict((fatos or {}).get(i["ip"], {}))
        if f.get("porta") is None:
            f.pop("porta", None)  # leitura sem porta não apaga a última conhecida
        await db.inventario_ips.update_one(
            {"mk_id": mk_id, "ip": i["ip"]},
            {"$set": {"mac": i.get("mac"), "host_name": i.get("host_name"),
                      "fixo": i.get("fixo", False), "ultimo_visto": quando, **f},
             "$setOnInsert": {"primeiro_visto": quando}}, upsert=True)


async def listar_ips(db, mk_id: str) -> list[dict]:
    ips = [_utc(d) async for d in db.inventario_ips.find({"mk_id": mk_id})]
    return sorted(ips, key=lambda d: ipaddress.ip_address(d["ip"]))


async def esquecer_ip(db, mk_id: str, ip: str) -> bool:
    await db.switches.delete_one({"mk_id": mk_id, "ip": ip})  # sem doc órfão de switch
    return (await db.inventario_ips.delete_one({"mk_id": mk_id, "ip": ip})).deleted_count > 0


async def editar_aparelho(db, mk_id: str, ip: str, campos: dict) -> bool:
    """Grava apelido/vigiar_manual/e_switch_manual; None limpa. False se o IP não existe."""
    permitidos = {"apelido", "vigiar_manual", "e_switch_manual"}
    sets = {k: v for k, v in campos.items() if k in permitidos and v is not None}
    unsets = {k: "" for k, v in campos.items() if k in permitidos and v is None}
    upd = ({"$set": sets} if sets else {}) | ({"$unset": unsets} if unsets else {})
    if not upd:
        return await db.inventario_ips.count_documents({"mk_id": mk_id, "ip": ip}) > 0
    return (await db.inventario_ips.update_one({"mk_id": mk_id, "ip": ip}, upd)).matched_count > 0


async def set_rotulo_porta(db, mk_id: str, porta: str, rotulo: str | None) -> None:
    # coleção própria: salvar_inventario faz replace_one e apagaria rótulos guardados no inventário
    if rotulo:
        await db.mapa_rotulos.update_one({"mk_id": mk_id, "porta": porta}, {"$set": {"rotulo": rotulo}}, upsert=True)
    else:
        await db.mapa_rotulos.delete_one({"mk_id": mk_id, "porta": porta})


async def rotulos_portas(db, mk_id: str) -> dict[str, str]:
    return {d["porta"]: d["rotulo"] async for d in db.mapa_rotulos.find({"mk_id": mk_id})}


async def marcar_gerenciavel(db, mk_id: str, ip: str, valor: bool) -> None:
    """Switch que responde SNMP passa a ser vigiado (mapa.vigiado). Só o worker grava."""
    await db.inventario_ips.update_one({"mk_id": mk_id, "ip": ip}, {"$set": {"gerenciavel": valor}})


async def registrar_ligacoes(db, mk_id: str, ligacoes: dict[str, dict]) -> None:
    """Grava (switch_ip, switch_porta) no aparelho; IP ausente mantém a última ligação conhecida
    (a tabela MAC do switch esquece aparelho desligado) e IP sem doc não é criado."""
    for ip, lig in ligacoes.items():
        await db.inventario_ips.update_one(
            {"mk_id": mk_id, "ip": ip}, {"$set": {"switch_ip": lig["switch_ip"], "switch_porta": lig["porta"]}})


async def limpar_ligacoes(db, mk_id: str, ips) -> None:
    """Tira (switch_ip, switch_porta) dos IPs da MK: switch raiz cortado no ciclo (mapa.ligacoes_e_raizes)."""
    for ip in ips:
        await db.inventario_ips.update_one({"mk_id": mk_id, "ip": ip}, {"$unset": {"switch_ip": "", "switch_porta": ""}})


async def salvar_switch(db, mk_id: str, ip: str, doc: dict) -> None:
    """Mescla os campos no doc do switch: campo ausente mantém o valor anterior."""
    await db.switches.update_one({"mk_id": mk_id, "ip": ip}, {"$set": {"mk_id": mk_id, "ip": ip, **doc}},
                                 upsert=True)


async def listar_switches(db, mk_id: str) -> list[dict]:
    return [_utc(d) async for d in db.switches.find({"mk_id": mk_id})]


async def apagar_inventario(db, mk_id: str) -> None:
    await db.inventario.delete_many({"mk_id": mk_id})
    await db.inventario_ips.delete_many({"mk_id": mk_id})
    await db.mapa_rotulos.delete_many({"mk_id": mk_id})
    await db.switches.delete_many({"mk_id": mk_id})


async def garantir_indices_eventos(db, dias: int) -> None:
    await db.eventos.create_index([("mk_id", 1), ("recebido_em", -1)])
    segundos = dias * 86400
    info = await db.eventos.index_information()
    if info.get("ttl_recebido_em", {}).get("expireAfterSeconds") not in (None, segundos):
        # ponytail: drop+create deixa a coleção alguns ms sem TTL, o que não importa
        await db.eventos.drop_index("ttl_recebido_em")
    await db.eventos.create_index("recebido_em", name="ttl_recebido_em", expireAfterSeconds=segundos)


async def garantir_indices_sonicwall(db, dias: int) -> None:
    segundos = dias * 86400
    info = await db.ataques_sonicwall.index_information()
    if info.get("ttl_quando", {}).get("expireAfterSeconds") not in (None, segundos):
        await db.ataques_sonicwall.drop_index("ttl_quando")
    await db.ataques_sonicwall.create_index("quando", name="ttl_quando", expireAfterSeconds=segundos)


async def garantir_indices_entradas(db, dias: int) -> None:
    """entradas_fw: somas por minuto das entradas da WAN (portas de entrada); TTL próprio, menor que o do syslog."""
    segundos = dias * 86400
    info = await db.entradas_fw.index_information()
    if info.get("ttl_quando", {}).get("expireAfterSeconds") not in (None, segundos):
        await db.entradas_fw.drop_index("ttl_quando")
    await db.entradas_fw.create_index("quando", name="ttl_quando", expireAfterSeconds=segundos)
    await db.entradas_fw.create_index([("fw_id", 1), ("quando", 1)])


async def inserir_entradas_fw(db, docs: list[dict]) -> None:
    if docs:
        await db.entradas_fw.insert_many(docs)


def _soma(resultado: str) -> dict:
    return {"$sum": {"$cond": [{"$eq": ["$resultado", resultado]}, "$n", 0]}}


_RESULTADOS = {r: _soma(r) for r in ("conectou", "sem_resposta", "bloqueado")}


async def somar_portas(db, fw_id: str, desde: datetime) -> list[dict]:
    """Por (proto, porta): totais por resultado, bytes, destinos [{ip_interno, porta_interna, regra, ip_publico}]
    e os IPs externos distintos."""
    pipe = [{"$match": {"fw_id": fw_id, "quando": {"$gte": desde}}},
            {"$group": {"_id": {"proto": "$proto", "porta": "$porta"}, **_RESULTADOS, "bytes": {"$sum": "$bytes"},
                        "destinos": {"$addToSet": {"ip_interno": "$ip_interno", "porta_interna": "$porta_interna",
                                                   "regra": "$regra", "ip_publico": "$ip_publico"}},
                        "ips": {"$addToSet": "$ip_externo"}}}]
    return [d["_id"] | {k: v for k, v in d.items() if k != "_id"} async for d in db.entradas_fw.aggregate(pipe)]


async def origens_porta(db, fw_id: str, proto: str, porta: int, desde: datetime, limite: int = 500) -> list[dict]:
    """IPs externos de uma porta, os mais ativos primeiro: totais por resultado e o último minuto visto."""
    pipe = [{"$match": {"fw_id": fw_id, "proto": proto, "porta": porta, "quando": {"$gte": desde}}},
            {"$group": {"_id": "$ip_externo", **_RESULTADOS, "ultimo": {"$max": "$quando"}}},
            {"$addFields": {"total": {"$add": ["$conectou", "$sem_resposta", "$bloqueado"]}}},
            {"$sort": {"total": -1, "_id": 1}}, {"$limit": limite}]
    return [_utc({"ip_externo": d["_id"], **{k: d[k] for k in ("conectou", "sem_resposta", "bloqueado", "ultimo")}})
            async for d in db.entradas_fw.aggregate(pipe)]


async def inserir_ataques_sonicwall(db, docs: list[dict]) -> None:
    if docs:
        await db.ataques_sonicwall.insert_many(docs)


async def listar_ataques_sonicwall_apos(db, cursor: ObjectId | None, limite: int) -> list[dict]:
    f = {"_id": {"$gt": cursor}} if cursor else {}
    return [{**_utc(d), "_id": d["_id"]} async for d in db.ataques_sonicwall.find(f).sort("_id", 1).limit(limite)]


async def ultimo_ataque_sonicwall_id(db) -> ObjectId | None:
    d = await db.ataques_sonicwall.find_one({}, {"_id": 1}, sort=[("_id", -1)])
    return d["_id"] if d else None


async def somar_ataques_sonicwall(db, desde: datetime) -> list[dict]:
    """[{ip, tipo, n}] somando os lotes desde `desde`."""
    pipe = [{"$match": {"quando": {"$gte": desde}}},
            {"$group": {"_id": {"ip": "$ip", "tipo": "$tipo"}, "n": {"$sum": "$n"}}}]
    return [d["_id"] | {"n": d["n"]} async for d in db.ataques_sonicwall.aggregate(pipe)]


JANELA_MS = 600_000  # 10 min = classificacao.RAJADA_JANELA


async def janelas_sonicwall(db, desde: datetime) -> list[dict]:
    """ataques_sonicwall somado no Mongo por (ip, tipo, janela de 10 min): [{ip, tipo, n, quando (início da janela),
    primeiro, ultimo}]. Um IP insistente gera um lote a cada 10 s; somar no banco evita trazer milhões de lotes."""
    inicio = {"$subtract": ["$quando", {"$mod": [{"$subtract": ["$quando", datetime(1970, 1, 1)]}, JANELA_MS]}]}
    pipe = [{"$match": {"quando": {"$gte": desde}}},
            {"$group": {"_id": {"ip": "$ip", "tipo": "$tipo", "quando": inicio}, "n": {"$sum": "$n"},
                        "primeiro": {"$min": "$quando"}, "ultimo": {"$max": "$quando"}}}]
    return [_utc(d["_id"] | {k: d[k] for k in ("n", "primeiro", "ultimo")})
            async for d in db.ataques_sonicwall.aggregate(pipe)]


async def portas_bloqueadas(db, fw_id: str, desde: datetime) -> dict[str, list[str]]:
    """{ip_externo: ["tcp/4433", ...]} das entradas bloqueadas (entradas_fw guarda só 7 dias)."""
    pipe = [{"$match": {"fw_id": fw_id, "quando": {"$gte": desde}, "resultado": "bloqueado"}},
            {"$group": {"_id": "$ip_externo", "portas": {"$addToSet": {"proto": "$proto", "porta": "$porta"}}}}]
    return {d["_id"]: [f"{p['proto']}/{p['porta']}" for p in sorted(d["portas"], key=lambda p: (p["porta"], p["proto"]))]
            async for d in db.entradas_fw.aggregate(pipe)}


async def garantir_indice_unifi(db) -> None:
    await db.eventos.create_index("unifi_id", unique=True, name="unifi_id_unico",
                                  partialFilterExpression={"unifi_id": {"$exists": True}})


HIST_TTL_S = 400 * 86400


async def garantir_indice_hist(db) -> None:
    await db.unifi_hist.create_index([("eq_id", 1), ("em", 1)])
    await db.unifi_hist.create_index("em", name="ttl_em", expireAfterSeconds=HIST_TTL_S)


async def inserir_retrato(db, doc: dict) -> None:
    await db.unifi_hist.insert_one(doc)


async def listar_retratos(db, eq_ids: list[str], desde: datetime) -> list[dict]:
    f = {"eq_id": {"$in": eq_ids}, "em": {"$gte": desde}}
    return [_utc(d) async for d in db.unifi_hist.find(f, {"portas": 0}).sort("em", 1)]


async def inserir_eventos_unifi(db, docs: list[dict]) -> int:
    """Insere ignorando os que já existem (o log é relido com sobreposição); devolve quantos entraram."""
    if not docs:
        return 0
    try:
        return len((await db.eventos.insert_many(docs, ordered=False)).inserted_ids)
    except BulkWriteError as e:
        erros = e.details.get("writeErrors", [])
        if any(x.get("code") != 11000 for x in erros):
            raise
        return len(docs) - len(erros)


async def inserir_eventos(db, docs: list[dict]) -> None:
    if docs:
        await db.eventos.insert_many(docs)


async def listar_eventos(db, mk_id: str, *, tipos: list[str] | None = None, desde: datetime | None = None,
                         ate: datetime | None = None, q: str | None = None, limite: int = 200) -> list[dict]:
    f: dict = {"mk_id": mk_id}
    if tipos:
        f["tipo"] = {"$in": tipos}
    if desde or ate:
        f["recebido_em"] = {**({"$gte": desde} if desde else {}), **({"$lt": ate} if ate else {})}
    if q:
        f["mensagem"] = {"$regex": re.escape(q), "$options": "i"}
    return [_utc(d) async for d in db.eventos.find(f).sort("recebido_em", -1).limit(limite)]


async def listar_eventos_periodo(db, desde: datetime, mk_id: str | None = None) -> list[dict]:
    # sem filtro: só MKs (o painel lê 30 dias; os eventos eq:<id> ficam no detalhe do equipamento)
    f: dict = {"recebido_em": {"$gte": desde}, "mk_id": mk_id or {"$not": {"$regex": "^eq:"}}}
    return [_utc(d) async for d in db.eventos.find(f).sort("recebido_em", 1)]


async def primeiros_eventos(db, desde: datetime, ate: datetime) -> list[dict]:
    """1.º instante em [desde, ate) de cada MK e de cada (MK, usuário) de config/login/logout.
    `usuario` é None na linha da MK. Agregado no Mongo: poupa trazer semanas de eventos para o Python."""
    f: dict = {"recebido_em": {"$gte": desde, "$lt": ate}, "mk_id": {"$not": {"$regex": "^eq:"}}}
    t = {"$min": "$recebido_em"}
    por_mk = [{"$match": f}, {"$group": {"_id": "$mk_id", "t": t}}]
    por_usuario = [{"$match": f | {"tipo": {"$in": ["config", "login", "logout"]}}},
                   {"$group": {"_id": {"mk": "$mk_id", "u": "$campos.usuario"}, "t": t}}]
    out = [{"mk_id": d["_id"], "usuario": None, "recebido_em": d["t"]} async for d in db.eventos.aggregate(por_mk)]
    out += [{"mk_id": d["_id"]["mk"], "usuario": d["_id"]["u"], "recebido_em": d["t"]}
            async for d in db.eventos.aggregate(por_usuario) if d["_id"].get("u")]
    return [_utc(d) for d in out]


async def listar_eventos_apos(db, cursor: ObjectId | None, limite: int) -> list[dict]:
    """Eventos de MK com _id > cursor (mantém _id), em ordem crescente; só os tipos do mapa de ataques."""
    f: dict = {"mk_id": {"$not": {"$regex": "^eq:"}}, "tipo": {"$in": ["login_falha", "erro", "login"]}}
    if cursor:
        f["_id"] = {"$gt": cursor}
    return [{**_utc(d), "_id": d["_id"]} async for d in db.eventos.find(f).sort("_id", 1).limit(limite)]


async def ultimo_evento_id(db) -> ObjectId | None:
    d = await db.eventos.find_one({}, {"_id": 1}, sort=[("_id", -1)])
    return d["_id"] if d else None


def _filtro_unifi(desde: datetime) -> dict:
    return {"mk_id": {"$regex": "^eq:"}, "origem": {"$in": ["unifi", "dell"]}, "recebido_em": {"$gte": desde}}  # prefixo usa o índice (mk_id, recebido_em)


async def listar_eventos_unifi(db, desde: datetime, limite: int = 100) -> list[dict]:
    return [_utc(d) async for d in db.eventos.find(_filtro_unifi(desde)).sort("recebido_em", -1).limit(limite)]


async def listar_eventos_unifi_periodo(db, desde: datetime, ate: datetime) -> list[dict]:
    """Eventos do período [desde, ate) para agregar em Python (o mongomock não tem $dateTrunc).
    ponytail: sem limite; revisitar se passar de 50 mil eventos por período."""
    f = _filtro_unifi(desde) | {"recebido_em": {"$gte": desde, "$lt": ate}}
    proj = {"tipo": 1, "recebido_em": 1, "mk_id": 1, "campos": 1}
    return [_utc(d) async for d in db.eventos.find(f, proj)]


async def contar_eventos_unifi(db, desde: datetime) -> dict[str, int]:
    """Contagem por tipo no período."""
    pipe = [{"$match": _filtro_unifi(desde)}, {"$group": {"_id": "$tipo", "n": {"$sum": 1}}}]
    return {d["_id"]: d["n"] async for d in db.eventos.aggregate(pipe)}


async def ultimo_evento(db, mk_id: str) -> datetime | None:
    d = await db.eventos.find_one({"mk_id": mk_id}, sort=[("recebido_em", -1)])
    return _utc(d)["recebido_em"] if d else None


async def apagar_eventos(db, mk_id: str) -> None:
    await db.eventos.delete_many({"mk_id": mk_id})


async def listar_equipamentos(db, tipo: str | None = None) -> list[dict]:
    f = {"tipo": tipo} if tipo else {}
    return [_out(d) async for d in db.equipamentos.find(f)]


async def get_equipamento(db, id: str) -> dict | None:
    oid = _oid(id)
    d = await db.equipamentos.find_one({"_id": oid}) if oid else None
    return _out(d) if d else None


async def inserir_equipamento(db, doc: dict) -> str:
    doc = {"criado_em": datetime.now(UTC), **doc}
    return str((await db.equipamentos.insert_one(doc)).inserted_id)


async def atualizar_equipamento(db, id: str, campos: dict) -> bool:
    oid = _oid(id)
    return bool(oid) and (await db.equipamentos.update_one({"_id": oid}, {"$set": campos})).matched_count > 0


async def apagar_equipamento(db, id: str) -> bool:
    oid = _oid(id)
    return bool(oid) and (await db.equipamentos.delete_one({"_id": oid})).deleted_count > 0


async def upsert_descoberto(db, tipo: str, mk_id: str, ip: str, nome: str) -> str:
    """Um equipamento achado por MK tem chave (tipo, local, ip, origem). O nome só entra no insert:
    o que o operador editou não é sobrescrito a cada ciclo."""
    await db.equipamentos.create_index([("tipo", 1), ("local", 1), ("ip", 1), ("origem", 1)], unique=True)
    filtro = {"tipo": tipo, "local": mk_id, "ip": ip, "origem": "descoberto"}
    await db.equipamentos.update_one(
        filtro, {"$setOnInsert": {"nome": nome, "criado_em": datetime.now(UTC)}}, upsert=True)
    return str((await db.equipamentos.find_one(filtro))["_id"])


async def listar_firewalls(db) -> list[dict]:
    return [_out(d) async for d in db.firewalls.find()]


async def get_firewall(db, id: str) -> dict | None:
    oid = _oid(id)
    d = await db.firewalls.find_one({"_id": oid}) if oid else None
    return _out(d) if d else None


async def inserir_firewall(db, doc: dict) -> str:
    doc = {"criado_em": datetime.now(UTC), **doc}
    return str((await db.firewalls.insert_one(doc)).inserted_id)


async def atualizar_firewall(db, id: str, campos: dict) -> bool:
    oid = _oid(id)
    return bool(oid) and (await db.firewalls.update_one({"_id": oid}, {"$set": campos})).matched_count > 0


async def apagar_firewall(db, id: str) -> bool:
    oid = _oid(id)
    return bool(oid) and (await db.firewalls.delete_one({"_id": oid})).deleted_count > 0


async def garantir_indices_eventos_fw(db, dias: int) -> None:
    await db.eventos_fw.create_index([("fw_id", 1), ("recebido_em", -1)])
    # contagens do worker (surto, força bruta) por tipo/direção sem ler os documentos
    await db.eventos_fw.create_index([("fw_id", 1), ("tipo", 1), ("direcao", 1), ("recebido_em", -1)])
    segundos = dias * 86400
    info = await db.eventos_fw.index_information()
    if info.get("ttl_recebido_em", {}).get("expireAfterSeconds") not in (None, segundos):
        await db.eventos_fw.drop_index("ttl_recebido_em")
    await db.eventos_fw.create_index("recebido_em", name="ttl_recebido_em", expireAfterSeconds=segundos)


async def inserir_eventos_fw(db, docs: list[dict]) -> None:
    if docs:
        await db.eventos_fw.insert_many(docs)


async def ultimo_evento_fw(db, fw_id: str) -> datetime | None:
    d = await db.eventos_fw.find_one({"fw_id": fw_id}, sort=[("recebido_em", -1)])
    return _utc(d)["recebido_em"] if d else None


async def registrar_aparelhos(db, fw_id: str, pares: list[tuple[str, str]], agora: datetime) -> list[str]:
    """Upsert por MAC; o IP fica só com o dono atual. Devolve os MACs novos (vazio na primeira leitura, a base)."""
    from .aparelhos import fabricante
    await db.aparelhos.create_index([("fw_id", 1), ("mac", 1)], unique=True)
    fw = await db.firewalls.find_one({"_id": _oid(fw_id)}) if _oid(fw_id) else None
    base = fw is not None and fw.get("arp_base") is None and bool(pares)  # ARP vazia (view restrita, reboot) não é base
    novos = []
    for ip, mac in pares:
        await db.aparelhos.update_many({"fw_id": fw_id, "ip": ip, "mac": {"$ne": mac}}, {"$set": {"ip": None}})
        res = await db.aparelhos.update_one(
            {"fw_id": fw_id, "mac": mac},
            {"$set": {"ip": ip, "fabricante": fabricante(mac), "visto_ultimo": agora},
             "$setOnInsert": {"visto_primeiro": agora, "apelido": None}}, upsert=True)
        if res.upserted_id is not None:
            novos.append(mac)
    if base:
        await db.firewalls.update_one({"_id": fw["_id"]}, {"$set": {"arp_base": agora}})
        return []
    return novos


async def gravar_aparelhos_switch(db, eq_id: str, vistos: list[dict], agora: datetime) -> None:
    """Uma linha por (switch, MAC); ip e nome guardam o último conhecido. Some quem não é visto há 30 dias."""
    await db.aparelhos_switch.create_index([("eq_id", 1), ("mac", 1)], unique=True)
    for v in vistos:
        atual = await db.aparelhos_switch.find_one({"eq_id": eq_id, "mac": v["mac"]})
        campos = {"porta": v["porta"], "visto_ultimo": agora}
        campos |= {k: v[k] for k in ("ip", "nome", "fabricante") if v.get(k)}
        if atual and atual.get("porta") != v["porta"]:
            campos |= {"porta_anterior": atual.get("porta"), "trocou_em": agora}
        await db.aparelhos_switch.update_one(
            {"eq_id": eq_id, "mac": v["mac"]},
            {"$set": campos, "$setOnInsert": {"visto_primeiro": agora}}, upsert=True)
    await db.aparelhos_switch.delete_many({"eq_id": eq_id, "visto_ultimo": {"$lt": agora - timedelta(days=30)}})


async def listar_aparelhos_switch(db, eq_id: str) -> list[dict]:
    return [_utc(d) async for d in db.aparelhos_switch.find({"eq_id": eq_id})]


async def listar_aparelhos(db, fw_id: str) -> list[dict]:
    return [_utc(d) async for d in db.aparelhos.find({"fw_id": fw_id})]


async def aparelho_por_ip(db, fw_id: str) -> dict[str, dict]:
    return {a["ip"]: a for a in await listar_aparelhos(db, fw_id) if a.get("ip")}


async def apelidar_aparelho(db, fw_id: str, mac: str, apelido: str | None) -> bool:
    res = await db.aparelhos.update_one({"fw_id": fw_id, "mac": mac}, {"$set": {"apelido": apelido}})
    return res.matched_count > 0


async def proximo_numero(db, quando: datetime) -> str:
    """"AAAA/MM/DD/NNN": sequência do dia (horário de Brasília) dos cards do quadro de atendimentos."""
    dia = quando.astimezone(_SP)
    d = await db.contadores.find_one_and_update({"_id": f"atend:{dia:%Y%m%d}"}, {"$inc": {"n": 1}},
                                                upsert=True, return_document=ReturnDocument.AFTER)
    return f"{dia:%Y/%m/%d}/{d['n']:03d}"


async def inserir_alertas_fw(db, fw_id: str, alertas: list[dict], agora: datetime) -> None:
    """`em` = quando o alerta foi aberto (base do dedupe); `inicio` = quando o fato aconteceu."""
    if alertas:
        await db.alertas_fw.insert_many([{"fw_id": fw_id, "evento": "seguranca", "em": agora, "visto": False,
                                          "fim": None, "numero": await proximo_numero(db, agora), **a}
                                         for a in alertas])


FECHAM_SOZINHOS = ("wan_caiu", "tunel_caiu", "cpu_alta")  # firewall_mudo tem dedupe próprio (alertas_fw)


async def ultimos_alertas_fw(db, fw_id: str) -> dict[str, datetime]:
    """Último alerta por chave (base do dedupe). Os que fecharam sozinhos não contam: a queda seguinte é nova."""
    out: dict[str, datetime] = {}
    async for d in db.alertas_fw.aggregate([{"$match": {"fw_id": fw_id, "$nor": [
                                                {"tipo": {"$in": FECHAM_SOZINHOS}, "fim": {"$ne": None}}]}},
                                            {"$group": {"_id": "$chave", "em": {"$max": "$em"}}}]):
        out[d["_id"]] = d["em"].replace(tzinfo=UTC) if d["em"].tzinfo is None else d["em"]
    return out


def _iso(v):
    return (v if v.tzinfo else v.replace(tzinfo=UTC)).isoformat() if isinstance(v, datetime) else v


def _alerta_out(d: dict) -> dict:
    out = {k: _iso(v) for k, v in (_utc(d) | {"id": str(d["_id"])}).items()}
    out["notas"] = [{k: _iso(v) for k, v in n.items()} for n in d.get("notas", [])]
    return out


_ABERTO = {"visto": False, "fim": None}  # "visto" = encerrado por alguém; "fim" = fechado sozinho (firewall voltou)
MOTIVOS_ALERTA = ("resolvido", "falso_positivo", "esperado", "outro")


async def listar_alertas_fw(db, fw_id: str, situacao: str | None = None) -> list[dict]:
    """situacao: None = todos; "abertos"; "encerrados" (por alguém ou sozinhos)."""
    f: dict = {"fw_id": fw_id} | {"abertos": _ABERTO,
                                  "encerrados": {"$or": [{"visto": True}, {"fim": {"$ne": None}}]}}.get(situacao, {})
    return [_alerta_out(d) async for d in db.alertas_fw.find(f).sort("em", -1).limit(200)]


async def _alerta(db, fw_id: str, alerta_id: str) -> dict | None:
    oid = _oid(alerta_id)
    return await db.alertas_fw.find_one({"_id": oid, "fw_id": fw_id}) if oid else None


async def reconhecer_alerta(db, fw_id: str, alerta_id: str, usuario: str, agora: datetime) -> bool:
    """Marca quem viu primeiro; reconhecer de novo não muda o 1º. False = alerta não existe."""
    a = await _alerta(db, fw_id, alerta_id)
    if not a:
        return False
    if not a.get("reconhecido_em"):
        await db.alertas_fw.update_one({"_id": a["_id"]}, {"$set": {"reconhecido_por": usuario, "reconhecido_em": agora}})
    return True


async def assumir_alerta(db, fw_id: str, alerta_id: str, usuario: str, assumir: bool, agora: datetime) -> bool:
    if not await reconhecer_alerta(db, fw_id, alerta_id, usuario, agora):  # assumir já é ter visto
        return False
    await db.alertas_fw.update_one({"_id": _oid(alerta_id)}, {"$set": {"responsavel": usuario if assumir else None}})
    return True


async def anotar_alerta(db, fw_id: str, alerta_id: str, usuario: str, texto: str, agora: datetime) -> bool:
    oid = _oid(alerta_id)
    return bool(oid) and (await db.alertas_fw.update_one(
        {"_id": oid, "fw_id": fw_id},
        {"$push": {"notas": {"usuario": usuario, "em": agora, "texto": texto}}})).matched_count > 0


async def encerrar_alerta(db, fw_id: str, alerta_id: str, usuario: str, motivo: str, nota: str | None,
                          agora: datetime) -> str:
    """"ok" | "nao_existe" | "ja_encerrado". Encerrar também reconhece, se ninguém tinha reconhecido."""
    if not await reconhecer_alerta(db, fw_id, alerta_id, usuario, agora):
        return "nao_existe"
    feito = await db.alertas_fw.update_one(
        {"_id": _oid(alerta_id)} | _ABERTO,
        {"$set": {"visto": True, "encerrado_por": usuario, "encerrado_em": agora, "motivo": motivo}})
    if not feito.matched_count:
        return "ja_encerrado"
    if nota:
        await anotar_alerta(db, fw_id, alerta_id, usuario, nota, agora)
    return "ok"


async def tempos_alertas(db, fw_id: str, agora: datetime, dias: int = 30) -> dict:
    """Medianas (min) de abertura -> reconhecimento e abertura -> encerramento, nos alertas abertos nos últimos `dias`."""
    rec, enc, sem, n = [], [], 0, 0
    async for d in db.alertas_fw.find({"fw_id": fw_id, "em": {"$gte": agora - timedelta(days=dias)}}):
        d = _utc(d)
        n += 1
        if d.get("reconhecido_em"):
            rec.append((d["reconhecido_em"] - d["em"]).total_seconds() / 60)
        elif not d.get("visto") and d.get("fim") is None:
            sem += 1
        if d.get("encerrado_em"):
            enc.append((d["encerrado_em"] - d["em"]).total_seconds() / 60)
    return {"dias": dias, "alertas": n, "reconhecidos": len(rec), "encerrados": len(enc), "abertos_sem_reconhecer": sem,
            "mediana_reconhecer_min": round(median(rec)) if rec else None,
            "mediana_encerrar_min": round(median(enc)) if enc else None}


async def fechar_mudo(db, fw_id: str, quando: datetime) -> None:
    await db.alertas_fw.update_many({"fw_id": fw_id, "tipo": "firewall_mudo", "fim": None, "em": {"$lt": quando}},
                                    {"$set": {"fim": quando}})


async def fechar_alertas_fw(db, fw_id: str, tipo: str, quando: datetime, *,
                            ip_externo: list[str] | None = None) -> None:
    """Fecha sozinho (fim) o alerta aberto que voltou ao normal; encerrado à mão fica como está."""
    # pelo início do fato (não pela abertura): caiu e voltou no mesmo lote de eventos também fecha
    f = {"fw_id": fw_id, "tipo": tipo, "inicio": {"$lt": quando}} | _ABERTO
    if ip_externo is not None:
        f["ip_externo"] = {"$in": ip_externo}
    await db.alertas_fw.update_many(f, {"$set": {"fim": quando}})


async def contar_alertas_abertos(db, fw_id: str | None = None) -> int:
    return await db.alertas_fw.count_documents(_ABERTO | ({"fw_id": fw_id} if fw_id else {}))


async def garantir_indices_fw_amostras(db, dias: int = 30) -> None:
    await db.fw_amostras.create_index([("fw_id", 1), ("em", -1)])
    await db.fw_amostras.create_index("em", name="ttl_em", expireAfterSeconds=dias * 86400)
    await db.alertas_fw.create_index([("fw_id", 1), ("chave", 1), ("em", -1)])  # dedupe (ultimos_alertas_fw)


async def amostras_fw(db, fw_id: str, desde: datetime, ate: datetime | None = None) -> list[dict]:
    f = {"fw_id": fw_id, "em": {"$gte": desde} | ({"$lt": ate} if ate else {})}
    return [_utc(d) async for d in db.fw_amostras.find(f).sort("em", 1)]


async def apagar_dados_fw(db, fw_id: str) -> None:
    for c in (db.alertas_fw, db.aparelhos, db.fw_amostras, db.eventos_fw, db.entradas_fw):
        await c.delete_many({"fw_id": fw_id})


async def get_conhecidos(db, mk_id: str) -> list[dict]:
    d = await db.seguranca.find_one({"_id": mk_id})
    return (d or {}).get("conhecidos", [])


async def contar_menos2(db, mk_id: str, desde: datetime) -> int:
    """Tentativas de login do usuário "-2" (sinal de SSH atacado) desde `desde`."""
    return await db.eventos.count_documents(
        {"mk_id": mk_id, "tipo": "login_falha", "campos.usuario": "-2", "recebido_em": {"$gte": desde}})


async def set_conhecido(db, mk_id: str, tipo: str, alvo: str | None, sim: bool) -> None:
    item = {"tipo": tipo, "alvo": alvo or ""}  # o diagnóstico compara (tipo, alvo or "")
    await db.seguranca.update_one({"_id": mk_id}, {"$addToSet" if sim else "$pull": {"conhecidos": item}}, upsert=True)


# anteriores: {hex(chave): anterior}; a chave tem "." e "$" possíveis, o hex vira nome de campo seguro e $set atômico
async def get_anteriores(db, mk_id: str) -> dict[str, dict]:
    d = await db.seguranca.find_one({"_id": mk_id})
    return {bytes.fromhex(k).decode(): v for k, v in (d or {}).get("anteriores", {}).items()}


async def get_anterior(db, mk_id: str, chave: str) -> dict | None:
    return (await get_anteriores(db, mk_id)).get(chave)


async def set_anterior(db, mk_id: str, chave: str, anterior: dict | None) -> None:
    campo = "anteriores." + chave.encode().hex()
    op = {"$unset": {campo: ""}} if anterior is None else {"$set": {campo: anterior}}
    await db.seguranca.update_one({"_id": mk_id}, op, upsert=True)


async def gravar_estado_backup(db, mk_id: str, situacao: str, motivo: str | None, agora: datetime, ok: bool) -> None:
    """situacao: ok | falhou | sem_permissao | device_mode | sem_tunel; ultimo_ok só anda quando ok."""
    campos = {"situacao": situacao, "motivo": motivo, "ultima_tentativa": agora} | ({"ultimo_ok": agora} if ok else {})
    await db.backup_estado.update_one({"_id": mk_id}, {"$set": campos}, upsert=True)


async def estados_backup(db) -> dict[str, dict]:
    return {d["_id"]: _utc(d) async for d in db.backup_estado.find()}


SEG_HIST_TTL_S = 400 * 86400


async def garantir_indices_seg(db) -> None:
    await db.seg_hist.create_index("em", name="ttl_em", expireAfterSeconds=SEG_HIST_TTL_S)
    await db.seg_hist.create_index([("mk_id", 1), ("em", 1)], name="mk_em")


async def gravar_seg_hist(db, mk_id: str, em: datetime, estado: str, chaves: list[str], antes: dict | None) -> bool:
    """Uma linha só quando o estado ou o conjunto de achados muda em relação à leitura anterior (seg:<id>)."""
    antigas = {a["chave"] for a in (antes or {}).get("achados", [])}
    if (antes and antes.get("estado") == estado and antigas == set(chaves)
            and await db.seg_hist.find_one({"mk_id": mk_id}, {"_id": 1})):  # sem nenhuma linha (deploy): grava
        return False
    await db.seg_hist.insert_one({"mk_id": mk_id, "em": em, "estado": estado, "chaves": sorted(chaves),
                                  "entraram": sorted(set(chaves) - antigas), "sairam": sorted(antigas - set(chaves))})
    return True


async def marcar_limpos(db, mk_id: str, chaves: list[str], por: str, em: datetime) -> None:
    for c in chaves:
        await db.seg_limpos.update_one({"_id": f"{mk_id}:{c}"},
                                       {"$set": {"mk_id": mk_id, "chave": c, "por": por, "em": em}}, upsert=True)


async def desmarcar_limpo(db, mk_id: str, chave: str) -> None:
    await db.seg_limpos.delete_one({"_id": f"{mk_id}:{chave}"})


async def limpos(db, mk_id: str) -> dict[str, datetime]:
    return {d["chave"]: _utc(d)["em"] async for d in db.seg_limpos.find({"mk_id": mk_id})}
