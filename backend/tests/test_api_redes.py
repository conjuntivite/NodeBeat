from datetime import UTC, datetime

import fakeredis
import pytest
from cryptography.fernet import Fernet
from httpx import ASGITransport, AsyncClient
from mongomock_motor import AsyncMongoMockClient

from nodebeat import auth, history, routeros, store
from nodebeat.api import create_app
from nodebeat.config import Settings
from test_redes_mk import TAG, mk

KEY = Fernet.generate_key().decode()
SENHA = "senha-bem-longa-123"
MK = {"nome": "MK Norte", "ip_tunel": "10.8.0.2", "ip_publico": "8.8.4.4", "usuario": "admin", "senha": "segredo-mk"}
PED = {"nome": "gerencia", "cidr": "192.168.70.0/24", "modo": "porta", "interface": "ether5", "separada": True}


@pytest.fixture
def db():
    return AsyncMongoMockClient()["nodebeat"]


@pytest.fixture
def r():
    return fakeredis.FakeAsyncRedis(decode_responses=True)


@pytest.fixture
async def client(db, r):
    await store.insert_user(db, "ana", auth.hash_password(SENHA))
    s = Settings("m", "r", KEY, "https://hook.example", None, "ref.example", sede_redes=["192.168.0.0/24"])
    app = create_app(db, r, s)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="https://test") as c:
        await c.post("/api/auth/login", json={"usuario": "ana", "senha": SENHA})
        yield c


@pytest.fixture
def fake(monkeypatch):
    api, logins = mk(), []

    def sessao(host, user, password, pin, usar, porta=8729, timeout=10.0, encoding="ASCII"):
        logins.append(user)
        return usar(api)
    monkeypatch.setattr(routeros, "sessao", sessao)
    api.logins = logins
    return api


async def criar(c, **kw):
    resp = await c.post("/api/mks", json={**MK, **kw})
    assert resp.status_code == 201, resp.text
    return resp.json()["id"]


async def test_get_redes_com_o_monitor(client, fake):
    id = await criar(client)
    body = (await client.get(f"/api/mks/{id}/redes")).json()
    assert [i["nome"] for i in body["interfaces"] if i["livre"]] == ["ether5"] and body["via"] == "tunel"
    assert fake.logins == ["admin"]


async def test_criar_separar_remover_com_historico(client, r, fake):
    id = await criar(client, senha_rw="senha-rw-123")
    resp = await client.post(f"/api/mks/{id}/redes", json=PED)
    assert resp.status_code == 201, resp.text
    assert resp.json()["gateway"] == "192.168.70.1" and "nodebeat-rw" in fake.logins
    assert fake.com_tag("/ip/address")
    assert (await client.put(f"/api/mks/{id}/redes/gerencia/separada", json={"separada": False})).status_code == 200
    assert fake.com_tag("/ip/firewall/filter") == []
    assert (await client.delete(f"/api/mks/{id}/redes/gerencia")).status_code == 200
    assert fake.com_tag("/ip/address") == []
    hist = [h["detalhe"] for h in await history.history(r, id)]
    assert any("192.168.70.0/24" in m and "criada" in m and "ana" in m for m in hist)
    assert any("removida" in m for m in hist) and any("se enxergam" in m for m in hist)


async def test_faixa_no_tunel_de_outra_mk_ou_da_sede_422(client, db, fake):
    outra = await criar(client, nome="MK Sul", ip_tunel="10.8.0.3")
    await store.salvar_inventario(db, outra, {"redes": [{"rede": "192.168.70.0/24", "tunel": True}]}, datetime.now(UTC))
    id = await criar(client, senha_rw="senha-rw-123")
    resp = await client.post(f"/api/mks/{id}/redes", json=PED)
    assert resp.status_code == 422 and "MK Sul" in resp.json()["detail"]
    resp = await client.post(f"/api/mks/{id}/redes", json=PED | {"cidr": "192.168.0.0/25"})
    assert resp.status_code == 422 and "Sede" in resp.json()["detail"]
    assert fake.adds() == []


async def test_sem_rw_409_e_inexistente_422(client, fake):
    sem = await criar(client)
    assert (await client.post(f"/api/mks/{sem}/redes", json=PED)).status_code == 409
    id = await criar(client, nome="MK Sul", ip_tunel="10.8.0.3", senha_rw="senha-rw-123")
    assert (await client.delete(f"/api/mks/{id}/redes/nada")).status_code == 422
    assert (await client.post(f"/api/mks/{id}/redes", json=PED | {"modo": "wifi"})).status_code == 422


async def test_queda_no_meio_502_e_historico(client, r, fake):
    id = await criar(client, senha_rw="senha-rw-123")
    fake.cair_em = "/ip/dhcp-server/add"
    resp = await client.post(f"/api/mks/{id}/redes", json=PED)
    assert resp.status_code == 502 and "Remover rede" in resp.json()["detalhe"]
    assert any("Falhou" in h["detalhe"] for h in await history.history(r, id))


async def test_ligar_acesso_da_sede_e_nome_invalido(client, r, fake):
    id = await criar(client, senha_rw="senha-rw-123")
    assert (await client.post(f"/api/mks/{id}/redes", json=PED)).status_code == 201
    assert fake.com_tag("/ip/ipsec/policy")[0]["disabled"] == "yes"
    resp = await client.put(f"/api/mks/{id}/redes/gerencia/sede", json={"ligada": True})
    assert resp.status_code == 200 and fake.com_tag("/ip/ipsec/policy")[0]["disabled"] == "no"
    assert any("sede" in h["detalhe"] and "ligado" in h["detalhe"] for h in await history.history(r, id))
    assert (await client.delete(f"/api/mks/{id}/redes/a%20b")).status_code == 422
