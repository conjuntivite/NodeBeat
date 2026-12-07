from dataclasses import replace
from datetime import UTC, datetime, timedelta

from nodebeat import relatorio_diario, store
from tests.test_api_alteracoes import SET
from tests.test_worker import db, r  # noqa: F401  (fixtures)

S = replace(SET, sede_redes=["10.1.0.0/16"])
OITO = datetime(2026, 12, 7, 11, 0, tzinfo=UTC)  # 08:00 em São Paulo


def login(mk, ip, quando, usuario="admin", via="ssh"):
    return {"mk_id": mk, "recebido_em": quando, "tipo": "login", "severidade": "info",
            "campos": {"usuario": usuario, "ip": ip, "via": via}, "mensagem": f"user {usuario} logged in from {ip} via {via}"}


def config(mk, quando, usuario="ana"):
    return {"mk_id": mk, "recebido_em": quando, "tipo": "config", "severidade": "info",
            "campos": {"usuario": usuario, "objeto": "firewall rule", "acao": "added"}, "mensagem": "x"}


async def _cenario(db):
    a = await store.insert_mk(db, {"nome": "MK Alfa", "ip_tunel": "10.8.0.2", "senha_rw_cifrada": "x"})
    b = await store.insert_mk(db, {"nome": "MK Beta", "ip_tunel": "10.8.0.3"})
    await store.insert_mk(db, {"nome": "MK Caju", "ip_tunel": "10.8.0.4"})  # nunca mandou log
    await db.eventos.insert_many([
        login(a, "203.0.113.5", OITO - timedelta(hours=2)),                # de fora: entra
        login(a, "10.1.2.3", OITO - timedelta(hours=2)),                   # da sede: não entra
        login(a, "203.0.113.6", OITO - timedelta(hours=30)),               # fora das 24 h
        config(a, OITO - timedelta(hours=8)),                              # 00:00 SP: fora do horário
        config(a, OITO - timedelta(hours=20)),                             # 12:00 SP do dia anterior: no horário
        {"mk_id": b, "recebido_em": OITO - timedelta(hours=1), "tipo": "outro", "severidade": "info", "campos": {},
         "mensagem": "x"},
    ])
    await db.seg_hist.insert_many([
        {"mk_id": b, "em": OITO - timedelta(hours=3), "estado": "invadida", "chaves": ["usuario:svc"],
         "entraram": ["usuario:svc"], "sairam": []},
        {"mk_id": a, "em": OITO - timedelta(hours=3), "estado": "exposta", "chaves": ["drop_final"],
         "entraram": ["drop_final"], "sairam": []},
    ])
    await store.gravar_estado_backup(db, b, "falhou", "MK fora do ar", OITO - timedelta(hours=5), ok=False)
    return a, b


async def test_gera_as_secoes_das_24_h_anteriores(db, r):
    a, b = await _cenario(db)
    rel = await relatorio_diario.gerar(db, r, S, OITO)
    assert rel["_id"] == "2026-12-07" and rel["ate"] == OITO and rel["desde"] == OITO - timedelta(hours=24)
    s = rel["secoes"]
    assert [(x["nome"], x["detalhe"]) for x in s["invasoes"]] == [("MK Beta", "usuario:svc")]
    assert [(x["nome"], x["detalhe"]) for x in s["logins_fora"]] == [("MK Alfa", "admin de 203.0.113.5 via ssh")]
    assert [x["nome"] for x in s["fora_horario"]] == ["MK Alfa"]
    assert s["fora_horario"][0]["detalhe"] == "ana: added firewall rule"
    assert [(x["nome"], x["detalhe"]) for x in s["backups_falharam"]] == [("MK Beta", "MK fora do ar")]
    assert [(x["nome"], x["detalhe"]) for x in s["sem_log"]] == [("MK Caju", "Nunca chegou log")]
    assert s["alertas_fw"] == []
    assert rel["contagens"] == {k: len(v) for k, v in s.items()}


async def test_run_so_depois_das_8_e_uma_vez_por_dia(db, r):
    await _cenario(db)
    await relatorio_diario.run_relatorio(db, r, S, OITO - timedelta(minutes=1))
    assert await db.relatorios_diarios.count_documents({}) == 0
    await relatorio_diario.run_relatorio(db, r, S, OITO + timedelta(minutes=5))
    [d] = [x async for x in db.relatorios_diarios.find()]
    assert d["_id"] == "2026-12-07" and d["ate"].replace(tzinfo=UTC) == OITO  # janela fecha às 08:00, não na hora em que rodou
    await db.relatorios_diarios.update_one({"_id": "2026-12-07"}, {"$set": {"marca": 1}})
    await relatorio_diario.run_relatorio(db, r, S, OITO + timedelta(hours=3))  # worker reiniciou: não refaz
    assert (await db.relatorios_diarios.find_one({"_id": "2026-12-07"}))["marca"] == 1


async def test_manual_antes_das_8_nao_impede_o_das_8(db, r):
    await _cenario(db)
    await relatorio_diario.gerar(db, r, S, OITO - timedelta(hours=2), manual=True)
    assert (await db.relatorios_diarios.find_one({"_id": "2026-12-07"}))["manual"] is True
    await relatorio_diario.run_relatorio(db, r, S, OITO + timedelta(minutes=1))
    d = await db.relatorios_diarios.find_one({"_id": "2026-12-07"})
    assert d["manual"] is False and d["ate"].replace(tzinfo=UTC) == OITO


async def test_run_nunca_levanta_e_espera_depois_de_falhar(db, r, monkeypatch):
    chamadas = []

    async def quebra(*a, **kw):
        chamadas.append(1)
        raise RuntimeError("x")
    monkeypatch.setattr(relatorio_diario, "gerar", quebra)
    await relatorio_diario.run_relatorio(db, r, S, OITO + timedelta(minutes=1))
    await relatorio_diario.run_relatorio(db, r, S, OITO + timedelta(minutes=2))
    assert len(chamadas) == 1 and 0 < await r.ttl(relatorio_diario.ESPERA) <= relatorio_diario.ESPERA_S


async def test_gerar_agora_depois_das_8_refaz_o_do_dia_em_vez_de_sobrescrever(db, r):
    await _cenario(db)
    antes = await relatorio_diario.gerar(db, r, S, OITO - timedelta(hours=1), manual=None)
    assert antes["manual"] is True and antes["ate"] == OITO - timedelta(hours=1)
    depois = await relatorio_diario.gerar(db, r, S, OITO + timedelta(hours=4), manual=None)
    assert depois["manual"] is False and depois["ate"] == OITO
