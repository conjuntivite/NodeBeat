from datetime import UTC, datetime, timedelta

import pytest
from mongomock_motor import AsyncMongoMockClient

from nodebeat import auditoria


@pytest.fixture
def db():
    return AsyncMongoMockClient()["nodebeat"]


def ontem():
    return datetime.now(UTC) - timedelta(days=1)


async def test_registrar_e_listar_mais_nova_primeiro(db):
    await auditoria.registrar(db, usuario="ana", acao="A", ip="10.0.0.1", metodo="POST", rota="/x", status=204)
    await auditoria.registrar(db, usuario="bia", acao="B", ip=None, metodo="DELETE", rota="/y", status=409)
    linhas = await auditoria.listar(db, ontem())
    assert [l["acao"] for l in linhas] == ["B", "A"]
    assert linhas[0]["ok"] is False and linhas[1]["ok"] is True
    assert "_id" not in linhas[0] and linhas[0]["em"].tzinfo is not None
    assert linhas[1]["ip"] == "10.0.0.1" and linhas[1]["detalhes"] == []


async def test_listar_filtra_usuario_mk_e_falhas(db):
    det = [{"mk_id": "m1", "mk_nome": "MK 1", "texto": "x"}]
    await auditoria.registrar(db, usuario="ana", acao="A", ip=None, metodo="POST", rota="/x", status=204, detalhes=det)
    await auditoria.registrar(db, usuario="bia", acao="B", ip=None, metodo="POST", rota="/x", status=500)
    await auditoria.registrar(db, usuario="ana", acao="C", ip=None, metodo="POST", rota="/x", status=409)
    assert [l["acao"] for l in await auditoria.listar(db, ontem(), usuario="ana")] == ["C", "A"]
    assert [l["acao"] for l in await auditoria.listar(db, ontem(), mk_id="m1")] == ["A"]
    assert [l["acao"] for l in await auditoria.listar(db, ontem(), so_falhas=True)] == ["C", "B"]


async def test_listar_respeita_desde_e_limite(db):
    for i in range(3):
        await auditoria.registrar(db, usuario="ana", acao=str(i), ip=None, metodo="POST", rota="/x", status=204)
    assert len(await auditoria.listar(db, ontem(), limite=2)) == 2
    assert await auditoria.listar(db, datetime.now(UTC) + timedelta(minutes=1)) == []


def test_anexar_fora_de_requisicao_nao_quebra():
    auditoria.anexar("m1", "MK", "x")


def test_anexar_dentro_de_requisicao_acumula():
    token = auditoria.detalhes_atuais.set([])
    try:
        auditoria.anexar("m1", "MK 1", "feito")
        assert auditoria.detalhes_atuais.get() == [{"mk_id": "m1", "mk_nome": "MK 1", "texto": "feito"}]
    finally:
        auditoria.detalhes_atuais.reset(token)


async def test_ultimos_logins(db):
    await auditoria.registrar(db, usuario="ana", acao="Login", ip=None, metodo="POST", rota="/l", status=204)
    await auditoria.registrar(db, usuario="ana", acao="Login", ip=None, metodo="POST", rota="/l", status=204)
    await auditoria.registrar(db, usuario="bia", acao="Login falhou", ip=None, metodo="POST", rota="/l", status=401)
    linhas = await auditoria.listar(db, ontem(), usuario="ana")
    assert await auditoria.ultimos_logins(db) == {"ana": linhas[0]["em"]}


async def test_garantir_indices(db):
    await auditoria.garantir_indices(db)
    info = await db.auditoria.index_information()
    assert info["ttl_em"]["expireAfterSeconds"] == auditoria.TTL_S


def test_rotulo_desconhecido_cai_no_metodo_e_rota():
    assert auditoria.rotulo("POST", "/api/zzz") == "POST /api/zzz"
    assert auditoria.rotulo("POST", "/api/usuarios") == "Criar usuário"
