"""Quadro de atendimentos: um card por problema de MK (Novo -> Em atendimento -> Finalizado).

Os cards de MK são reconciliados a cada ciclo com os problemas ativos do motor de alertas: a identidade é
(chave do motor, início). O que saiu do motor (voltou, MK caiu inteira, MK apagada) fecha sozinho; o que foi
fechado à mão não reabre enquanto o mesmo problema seguir ativo. Alertas de segurança só fecham à mão.
"""
from __future__ import annotations

from datetime import UTC, datetime, timedelta

from . import history, store
from .rules import Ativo, Event, MkRef

PRIORIDADE_ALTA_MK = {"offline", "vpn_caiu"}
SEG = "seg:"  # prefixo da chave dos cards de segurança: fora da reconciliação
SISTEMA = "sistema"


def _utc(d: datetime) -> datetime:
    return d if d.tzinfo else d.replace(tzinfo=UTC)


def _ms(d: datetime) -> datetime:
    """O Mongo guarda só milissegundos: sem cortar, o início do motor nunca bateria com o card gravado."""
    return _utc(d).replace(microsecond=d.microsecond // 1000 * 1000)


async def garantir_indices(db) -> None:
    await db.atendimentos.create_index([("chave", 1), ("aberto_em", 1)])
    await db.atendimentos.create_index([("coluna", 1), ("finalizado_em", -1)])


async def _criar(db, *, mk_id: str, mk_nome: str, chave: str, tipo: str, detalhe: str, prioridade: str,
                 aberto_em: datetime, agora: datetime) -> None:
    await db.atendimentos.insert_one({
        "numero": await store.proximo_numero(db, agora), "mk_id": mk_id, "mk_nome": mk_nome, "chave": chave,
        "tipo": tipo, "detalhe": detalhe, "prioridade": prioridade, "aberto_em": aberto_em, "coluna": "novo",
        "atendente": None, "atendido_em": None, "finalizado_em": None, "fechamento": None,
        "finalizado_por": None, "motivo": None, "notas": []})


async def reconciliar(db, ativos: list[Ativo], agora: datetime) -> None:
    vivos = {(a.chave, _ms(a.inicio)) for a in ativos}
    for a in ativos:
        prioridade = "alta" if a.tipo in PRIORIDADE_ALTA_MK else "normal"
        c = await db.atendimentos.find_one({"chave": a.chave, "aberto_em": _ms(a.inicio)})
        if c is None:
            await _criar(db, mk_id=a.mk.id, mk_nome=a.mk.nome, chave=a.chave, tipo=a.tipo, detalhe=a.detalhe,
                         prioridade=prioridade, aberto_em=_ms(a.inicio), agora=agora)
        elif c["coluna"] != "finalizado":
            await db.atendimentos.update_one({"_id": c["_id"]}, {"$set": {
                "tipo": a.tipo, "detalhe": a.detalhe, "prioridade": prioridade, "mk_nome": a.mk.nome}})
    caidas = {a.mk.id for a in ativos if a.chave == f"{a.mk.id}|mk"}
    async for c in db.atendimentos.find({"coluna": {"$ne": "finalizado"}, "chave": {"$not": {"$regex": f"^{SEG}"}}}):
        if (c["chave"], _ms(c["aberto_em"])) in vivos:
            continue
        upd: dict = {"$set": {"coluna": "finalizado", "fechamento": "auto", "finalizado_em": agora}}
        if c["mk_id"] in caidas:  # CPU, interface, túnel: o card da queda da MK cobre o caso
            upd["$push"] = {"notas": {"usuario": SISTEMA, "em": agora, "texto": "a MK inteira caiu"}}
        await db.atendimentos.update_one({"_id": c["_id"], "coluna": {"$ne": "finalizado"}}, upd)


async def ativos_aparelhos(db, r, mks: list[dict], estados: dict) -> list[Ativo]:
    """Aparelhos vigiados do mapa sem resposta ao ping, só das MKs no ar (MK fora: o card da queda cobre)."""
    out = []
    for mk in mks:
        if estados.get(mk["id"], {}).get("status") != "no_ar":
            continue
        caidos = {ip: e for ip, e in (await history.load_aparelhos(r, mk["id"])).items()
                  if e.get("online") is False and e.get("desde")}
        if not caidos:
            continue
        nomes = {a["ip"]: a.get("apelido") or a.get("identidade") or a.get("host_name")
                 for a in await store.listar_ips(db, mk["id"])}
        for ip, e in caidos.items():
            nome = nomes.get(ip)
            out.append(Ativo(f"{mk['id']}|aparelho:{ip}", MkRef(mk["id"], mk["nome"]), "aparelho_caiu",
                             f"{nome} ({ip}) sem resposta ao ping" if nome else f"Aparelho {ip} sem resposta ao ping",
                             datetime.fromisoformat(e["desde"])))
    return out


async def abrir_seguranca(db, evs: list[Event], agora: datetime) -> None:
    for ev in evs:
        if ev.evento != "seguranca" or ev.mk is None:
            continue
        await _criar(db, mk_id=ev.mk.id, mk_nome=ev.mk.nome, chave=f"{SEG}{ev.mk.id}:{ev.tipo}:{ev.inicio.isoformat()}",
                     tipo=ev.tipo, detalhe=ev.detalhe, prioridade="alta", aberto_em=ev.inicio, agora=agora)


# ---- quadro: lista e ações (MK na coleção própria; firewall é o próprio alerta) ----

COLUNAS = ("novo", "atendimento", "finalizado")
PRIORIDADE_ALTA_FW = {"wan_caiu", "firewall_mudo", "botnet", "malware", "ataque_interno", "admin_externo",
                      "admin_forca_bruta"}
JANELA_FINALIZADOS = timedelta(hours=24)


def _iso(d: datetime | None) -> str | None:
    return _utc(d).isoformat() if d else None


def _notas(d: dict) -> list[dict]:
    return [{"usuario": n["usuario"], "em": _iso(n["em"]), "texto": n["texto"]} for n in d.get("notas") or []]


def _duracao(ini: datetime | None, fim: datetime | None) -> int | None:
    return int((_utc(fim) - _utc(ini)).total_seconds()) if ini and fim else None


COM_QUEDAS = {"interface_caida", "aparelho_caiu"}


def _card_mk(d: dict, quedas: dict[str, int]) -> dict:
    return {"quedas_24h": max(quedas.get(d["chave"], 0), 1) if d["tipo"] in COM_QUEDAS else None,"origem": "mk", "id": str(d["_id"]), "numero": d.get("numero"), "titulo": d["mk_nome"], "tipo": d["tipo"],
            "detalhe": d["detalhe"], "prioridade": d["prioridade"], "coluna": d["coluna"],
            "aberto_em": _iso(d["aberto_em"]), "atendente": d.get("atendente"), "fechamento": d.get("fechamento"),
            "finalizado_por": d.get("finalizado_por"), "finalizado_em": _iso(d.get("finalizado_em")),
            "duracao_s": _duracao(d["aberto_em"], d.get("finalizado_em")), "notas": _notas(d),
            "link": f"/mk/{d['mk_id']}"}


def _card_fw(d: dict, nomes: dict[str, str]) -> dict:
    fim = d.get("encerrado_em") if d.get("visto") else d.get("fim")
    coluna = "finalizado" if d.get("visto") or d.get("fim") else ("atendimento" if d.get("responsavel") else "novo")
    ini = d.get("inicio") or d["em"]
    return {"origem": "firewall", "id": str(d["_id"]), "numero": d.get("numero"),
            "titulo": nomes.get(d["fw_id"], "Firewall"), "tipo": d["tipo"], "detalhe": d.get("detalhe") or "",
            "prioridade": "alta" if d["tipo"] in PRIORIDADE_ALTA_FW else "normal", "coluna": coluna,
            "aberto_em": _iso(ini), "atendente": d.get("responsavel"),
            "fechamento": "manual" if d.get("visto") else ("auto" if d.get("fim") else None),
            "finalizado_por": d.get("encerrado_por") if d.get("visto") else None, "finalizado_em": _iso(fim),
            "duracao_s": _duracao(ini, fim), "notas": _notas(d), "link": "/firewall"}


async def listar(db, agora: datetime) -> list[dict]:
    desde = agora - JANELA_FINALIZADOS
    # quantas vezes o mesmo alvo (interface ou aparelho) caiu em 24 h: um card por queda
    quedas = {x["_id"]: x["n"] async for x in db.atendimentos.aggregate([
        {"$match": {"aberto_em": {"$gte": agora - timedelta(hours=24)}}}, {"$group": {"_id": "$chave", "n": {"$sum": 1}}}])}
    cards = [_card_mk(d, quedas) async for d in db.atendimentos.find(
        {"$or": [{"coluna": {"$ne": "finalizado"}}, {"finalizado_em": {"$gte": desde}}]})]
    nomes = {f["id"]: f["nome"] for f in await store.listar_firewalls(db)}
    cards += [_card_fw(d, nomes) async for d in db.alertas_fw.find({"$or": [
        store._ABERTO, {"visto": True, "encerrado_em": {"$gte": desde}}, {"visto": False, "fim": {"$gte": desde}}]})]
    return sorted(cards, key=lambda c: (c["prioridade"] != "alta", c["aberto_em"] or ""))


async def contar_abertos(db) -> int:
    return (await db.atendimentos.count_documents({"coluna": {"$ne": "finalizado"}})
            + await store.contar_alertas_abertos(db))


async def mover(db, origem: str, id: str, coluna: str, usuario: str, agora: datetime,
                motivo: str | None = None, nota: str | None = None) -> str:
    """"ok" | "nao_existe" | "ja_finalizado". Finalizado não reabre; o filtro atômico garante o 409 na corrida."""
    oid = store._oid(id)
    if origem == "firewall":
        a = await db.alertas_fw.find_one({"_id": oid}) if oid else None
        if not a:
            return "nao_existe"
        if a.get("visto") or a.get("fim"):
            return "ja_finalizado"
        if coluna == "finalizado":
            res = await store.encerrar_alerta(db, a["fw_id"], id, usuario, motivo, nota, agora)
            return "ja_finalizado" if res == "ja_encerrado" else res
        await store.assumir_alerta(db, a["fw_id"], id, usuario, coluna == "atendimento", agora)
        return "ok"
    if not oid or not await db.atendimentos.find_one({"_id": oid}):
        return "nao_existe"
    campos = {"novo": {"atendente": None, "atendido_em": None},
              "atendimento": {"atendente": usuario, "atendido_em": agora},
              "finalizado": {"fechamento": "manual", "finalizado_por": usuario, "finalizado_em": agora,
                             "motivo": motivo}}[coluna]
    upd: dict = {"$set": {"coluna": coluna, **campos}}
    if nota:
        upd["$push"] = {"notas": {"usuario": usuario, "em": agora, "texto": nota}}
    feito = await db.atendimentos.update_one({"_id": oid, "coluna": {"$ne": "finalizado"}}, upd)
    return "ok" if feito.matched_count else "ja_finalizado"


async def anotar(db, origem: str, id: str, usuario: str, texto: str, agora: datetime) -> bool:
    oid = store._oid(id)
    if not oid:
        return False
    if origem == "firewall":
        a = await db.alertas_fw.find_one({"_id": oid})
        return bool(a) and await store.anotar_alerta(db, a["fw_id"], id, usuario, texto, agora)
    feito = await db.atendimentos.update_one(
        {"_id": oid}, {"$push": {"notas": {"usuario": usuario, "em": agora, "texto": texto}}})
    return feito.matched_count > 0
