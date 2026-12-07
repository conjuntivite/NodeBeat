"""Quadro de atendimentos: um card por problema de MK (Novo -> Em atendimento -> Finalizado).

Os cards de MK são reconciliados a cada ciclo com os problemas ativos do motor de alertas: a identidade é
(chave do motor, início). O que saiu do motor (voltou, MK caiu inteira, MK apagada) fecha sozinho; o que foi
fechado à mão não reabre enquanto o mesmo problema seguir ativo. Alertas de segurança só fecham à mão.
"""
from __future__ import annotations

from datetime import UTC, datetime

from . import store
from .rules import Ativo, Event

PRIORIDADE_ALTA_MK = {"offline", "vpn_caiu"}
SEG = "seg:"  # prefixo da chave dos cards de segurança: fora da reconciliação
SISTEMA = "sistema"


def _utc(d: datetime) -> datetime:
    return d if d.tzinfo else d.replace(tzinfo=UTC)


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
    vivos = {(a.chave, _utc(a.inicio)) for a in ativos}
    for a in ativos:
        prioridade = "alta" if a.tipo in PRIORIDADE_ALTA_MK else "normal"
        c = await db.atendimentos.find_one({"chave": a.chave, "aberto_em": a.inicio})
        if c is None:
            await _criar(db, mk_id=a.mk.id, mk_nome=a.mk.nome, chave=a.chave, tipo=a.tipo, detalhe=a.detalhe,
                         prioridade=prioridade, aberto_em=a.inicio, agora=agora)
        elif c["coluna"] != "finalizado":
            await db.atendimentos.update_one({"_id": c["_id"]}, {"$set": {
                "tipo": a.tipo, "detalhe": a.detalhe, "prioridade": prioridade, "mk_nome": a.mk.nome}})
    caidas = {a.mk.id for a in ativos if a.chave == f"{a.mk.id}|mk"}
    async for c in db.atendimentos.find({"coluna": {"$ne": "finalizado"}, "chave": {"$not": {"$regex": f"^{SEG}"}}}):
        if (c["chave"], _utc(c["aberto_em"])) in vivos:
            continue
        upd: dict = {"$set": {"coluna": "finalizado", "fechamento": "auto", "finalizado_em": agora}}
        if c["mk_id"] in caidas:  # CPU, interface, túnel: o card da queda da MK cobre o caso
            upd["$push"] = {"notas": {"usuario": SISTEMA, "em": agora, "texto": "a MK inteira caiu"}}
        await db.atendimentos.update_one({"_id": c["_id"], "coluna": {"$ne": "finalizado"}}, upd)


async def abrir_seguranca(db, evs: list[Event], agora: datetime) -> None:
    for ev in evs:
        if ev.evento != "seguranca" or ev.mk is None:
            continue
        await _criar(db, mk_id=ev.mk.id, mk_nome=ev.mk.nome, chave=f"{SEG}{ev.mk.id}:{ev.tipo}:{ev.inicio.isoformat()}",
                     tipo=ev.tipo, detalhe=ev.detalhe, prioridade="alta", aberto_em=ev.inicio, agora=agora)
