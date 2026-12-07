import pytest

from tests.test_api_firewalls import NOVO
from tests.test_api_mks import criar
from nodebeat import auth
from nodebeat.api import create_app
from tests.test_api_mks import SENHA, SET
from tests.test_api_usuarios import comum, db, entrar, novo, r  # noqa: F401


@pytest.fixture
def app(db, r):
    return create_app(db, r, SET)  # chave Fernet válida: o cadastro de MK cifra a senha


@pytest.fixture
async def client(db, app):
    # usuário legado (sem o campo admin) conta como admin
    await db.users.insert_one({"usuario": "ana", "senha_hash": auth.hash_password(SENHA)})
    async with novo(app) as c:
        assert (await entrar(c)).status_code == 204
        yield c


@pytest.fixture
async def anon(app):
    async with novo(app) as c:
        yield c


async def test_mk_nasce_predio_e_firewall_barracao(client):
    mk = await criar(client)
    assert (await client.get(f"/api/mks/{mk}")).json()["desenho"] == "predio"
    fw = (await client.post("/api/firewalls", json=NOVO)).json()["id"]
    assert (await client.get(f"/api/firewalls/{fw}")).json()["desenho"] == "barracao"


async def test_admin_troca_desenho_e_fica_no_historico(client, db):
    mk = await criar(client)
    assert (await client.put(f"/api/mks/{mk}/desenho", json={"desenho": "escola"})).status_code == 204
    assert (await client.get(f"/api/mks/{mk}")).json()["desenho"] == "escola"
    hist = (await client.get(f"/api/mks/{mk}/historico")).json()
    assert any("Desenho da cidade 3D: predio → escola" in str(h) for h in hist)


async def test_firewall_troca_desenho(client):
    fw = (await client.post("/api/firewalls", json=NOVO)).json()["id"]
    assert (await client.put(f"/api/firewalls/{fw}/desenho", json={"desenho": "sede", "letreiro": "X"})).status_code == 204
    j = (await client.get(f"/api/firewalls/{fw}")).json()
    assert (j["desenho"], j["letreiro"]) == ("sede", "X")


async def test_desenho_fora_do_catalogo_e_422(client):
    mk = await criar(client)
    assert (await client.put(f"/api/mks/{mk}/desenho", json={"desenho": "castelo"})).status_code == 422


async def test_comum_e_anonimo_nao_trocam_desenho(client, app, db, anon):
    mk = await criar(client)
    c = await comum(app, db)
    assert (await c.put(f"/api/mks/{mk}/desenho", json={"desenho": "casa"})).status_code == 403
    assert (await anon.put(f"/api/mks/{mk}/desenho", json={"desenho": "casa"})).status_code == 401


async def test_sede_com_letreiro(client):
    mk = await criar(client)
    assert (await client.put(f"/api/mks/{mk}/desenho", json={"desenho": "sede", "letreiro": "  INVIOLÁVEL  "})).status_code == 204
    j = (await client.get(f"/api/mks/{mk}")).json()
    assert (j["desenho"], j["letreiro"]) == ("sede", "INVIOLÁVEL")


async def test_sem_letreiro_mantem_e_vazio_limpa(client):
    mk = await criar(client)
    await client.put(f"/api/mks/{mk}/desenho", json={"desenho": "sede", "letreiro": "ABC"})
    await client.put(f"/api/mks/{mk}/desenho", json={"desenho": "sede"})
    assert (await client.get(f"/api/mks/{mk}")).json()["letreiro"] == "ABC"
    await client.put(f"/api/mks/{mk}/desenho", json={"desenho": "sede", "letreiro": ""})
    assert (await client.get(f"/api/mks/{mk}")).json()["letreiro"] == ""


async def test_letreiro_longo_ou_com_controle_e_422(client):
    mk = await criar(client)
    assert (await client.put(f"/api/mks/{mk}/desenho", json={"desenho": "sede", "letreiro": "x" * 25})).status_code == 422
    assert (await client.put(f"/api/mks/{mk}/desenho", json={"desenho": "sede", "letreiro": "a\nb"})).status_code == 422


async def test_desenho_de_id_inexistente_e_404(client):
    assert (await client.put("/api/firewalls/000000000000000000000000/desenho", json={"desenho": "casa"})).status_code == 404
