from datetime import UTC, datetime

import fakeredis
import pytest
from cryptography.fernet import Fernet
from httpx import ASGITransport, AsyncClient
from mongomock_motor import AsyncMongoMockClient

from nodebeat import auth, backups, history, routeros, store
from nodebeat.api import create_app
from nodebeat.config import Settings

KEY = Fernet.generate_key().decode()
SENHA = "senha-bem-longa-123"
MK = {"nome": "PLAZA", "ip_tunel": "10.8.0.2", "ip_publico": "8.8.4.4", "usuario": "admin", "senha": "segredo-mk",
      "senha_rw": "rw-segredo"}
T = datetime(2026, 12, 5, 6, tzinfo=UTC)


@pytest.fixture
def db():
    return AsyncMongoMockClient()["nodebeat"]


@pytest.fixture
def r():
    return fakeredis.FakeAsyncRedis(decode_responses=True)


@pytest.fixture
def raiz(tmp_path):
    return tmp_path


async def _cliente(db, r, raiz, usuario, admin):
    await store.insert_user(db, usuario, auth.hash_password(SENHA), admin=admin)
    s = Settings("m", "r", KEY, "https://hook.example", None, "ref.example", backup_host="192.168.1.253",
                 backup_dir=str(raiz))
    return AsyncClient(transport=ASGITransport(app=create_app(db, r, s)), base_url="https://test")


@pytest.fixture
async def admin(db, r, raiz):
    async with await _cliente(db, r, raiz, "ana", True) as c:
        await c.post("/api/auth/login", json={"usuario": "ana", "senha": SENHA})
        yield c


@pytest.fixture
async def comum(db, r, raiz, admin):
    async with await _cliente(db, r, raiz, "bia", False) as c:
        await c.post("/api/auth/login", json={"usuario": "bia", "senha": SENHA})
        yield c


async def _mk_com_backups(admin, db, raiz):
    id = (await admin.post("/api/mks", json=MK)).json()["id"]
    await backups.guardar(db, raiz, KEY, id, "2026-12-04", {"backup": b"B4", "rsc": b"# h\n/ip\nadd a=1\n"}, T)
    await backups.guardar(db, raiz, KEY, id, "2026-12-05", {"backup": b"B5", "rsc": b"# h2\n/ip\nadd a=1\nadd b=2\n"}, T)
    await store.gravar_estado_backup(db, id, "ok", None, T, ok=True)
    return id


async def test_lista_visivel_para_todos(admin, comum, db, raiz):
    id = await _mk_com_backups(admin, db, raiz)
    resp = await comum.get(f"/api/mks/{id}/backups")
    assert resp.status_code == 200
    d = resp.json()
    assert d["situacao"] == "ok" and [b["dia"] for b in d["backups"]] == ["2026-12-05", "2026-12-04"]
    assert d["backups"][0]["tamanhos"] == {"backup": 2, "rsc": len(b"# h2\n/ip\nadd a=1\nadd b=2\n")}
    assert d["proximo"] and d["admin_pode_adicionar_test"] is False


async def test_restritos_dao_403_ao_nao_admin(admin, comum, db, raiz):
    id = await _mk_com_backups(admin, db, raiz)
    for metodo, url in (("get", f"/api/mks/{id}/backups/2026-12-05/rsc"),
                        ("get", f"/api/mks/{id}/backups/2026-12-05/mudancas"),
                        ("post", f"/api/mks/{id}/backups"),
                        ("post", f"/api/mks/{id}/backups/permissao")):
        assert (await getattr(comum, metodo)(url)).status_code == 403, url


async def test_download_decifra_e_registra(admin, db, r, raiz):
    id = await _mk_com_backups(admin, db, raiz)
    resp = await admin.get(f"/api/mks/{id}/backups/2026-12-05/backup")
    assert resp.status_code == 200 and resp.content == b"B5"
    assert 'filename="PLAZA-2026-12-05.backup"' in resp.headers["content-disposition"]
    hist = [h["detalhe"] for h in await history.history(r, id)]
    assert any("2026-12-05" in h and "ana" in h for h in hist)


async def test_dia_ou_formato_invalido(admin, db, raiz):
    id = await _mk_com_backups(admin, db, raiz)
    assert (await admin.get(f"/api/mks/{id}/backups/..%2F..%2Fx/rsc")).status_code in (404, 422)
    assert (await admin.get(f"/api/mks/{id}/backups/2026-12-05/exe")).status_code == 422
    assert (await admin.get(f"/api/mks/{id}/backups/2026-12-01/rsc")).status_code == 404


async def test_mudancas_contra_o_anterior(admin, db, raiz):
    id = await _mk_com_backups(admin, db, raiz)
    d = (await admin.get(f"/api/mks/{id}/backups/2026-12-05/mudancas")).json()
    assert d == {"anterior": "2026-12-04",
                 "linhas": [{"tipo": "+", "secao": "/ip", "texto": "add b=2", "suspeita": False}]}
    d = (await admin.get(f"/api/mks/{id}/backups/2026-12-04/mudancas")).json()
    assert d == {"anterior": None, "linhas": []}


async def test_referencia_marca_lista_e_compara(admin, comum, db, raiz):
    id = await _mk_com_backups(admin, db, raiz)
    url = f"/api/mks/{id}/backups/2026-12-05/mudancas?contra=referencia"
    assert (await admin.get(url)).status_code == 409
    assert (await comum.post(f"/api/mks/{id}/backups/2026-12-04/referencia")).status_code == 403
    assert (await admin.post(f"/api/mks/{id}/backups/2026-12-01/referencia")).status_code == 404
    assert (await admin.post(f"/api/mks/{id}/backups/2026-12-04/referencia")).status_code == 204
    lista = (await admin.get(f"/api/mks/{id}/backups")).json()["backups"]
    assert [(b["dia"], b["referencia"]) for b in lista] == [("2026-12-05", False), ("2026-12-04", True)]
    d = (await admin.get(url)).json()
    assert d["anterior"] == "2026-12-04" and [l["texto"] for l in d["linhas"]] == ["add b=2"]
    assert (await admin.get(f"/api/mks/{id}/backups/2026-12-05/mudancas?contra=xx")).status_code == 422


async def test_backup_agora_roda_em_segundo_plano(admin, db, r, raiz, monkeypatch):
    """A resposta sai na hora (202): o backup pode passar do tempo do nginx."""
    import asyncio
    id = (await admin.post("/api/mks", json=MK)).json()["id"]
    chamados, libera = [], asyncio.Event()

    async def fazer(db_, r_, s, mk, agora, **kw):
        chamados.append(mk["id"])
        await libera.wait()
        return "ok"
    monkeypatch.setattr(backups, "fazer_backup", fazer)
    resp = await admin.post(f"/api/mks/{id}/backups")
    assert resp.status_code == 202
    await asyncio.sleep(0)
    assert chamados == [id]
    libera.set()
    for _ in range(20):
        await asyncio.sleep(0)
    assert any("ana" in h["detalhe"] for h in await history.history(r, id))


async def test_lista_diz_quando_esta_em_andamento(admin, db, r, raiz):
    id = (await admin.post("/api/mks", json=MK)).json()["id"]
    await r.set(f"backup:lock:{id}", "1", ex=600)
    assert (await admin.get(f"/api/mks/{id}/backups")).json()["em_andamento"] is True


async def test_permissao_adiciona_test(admin, db, r, monkeypatch):
    id = (await admin.post("/api/mks", json=MK)).json()["id"]
    chamadas = []

    def api(cmd, **kw):
        chamadas.append((cmd, kw))
        if cmd == "/user/group/print":
            yield {".id": "*9", "name": "nodebeat-rw", "policy": "read,write,api"}

    monkeypatch.setattr(routeros, "sessao", lambda host, user, pw, pin, usar, **kw: usar(api))
    resp = await admin.post(f"/api/mks/{id}/backups/permissao")
    assert resp.status_code == 204
    assert any(c == "/user/group/set" and "test" in kw["policy"] for c, kw in chamadas)
    assert any("test" in h["detalhe"] for h in await history.history(r, id))


async def test_status_marca_backup_falhou(admin, db):
    a = (await admin.post("/api/mks", json=MK)).json()["id"]
    b = (await admin.post("/api/mks", json={**MK, "nome": "VOGUE", "ip_tunel": "10.8.0.3"})).json()["id"]
    await store.gravar_estado_backup(db, a, "sem_permissao", "x", T, ok=False)
    await store.gravar_estado_backup(db, b, "device_mode", "x", T, ok=False)
    linhas = {m["id"]: m for m in (await admin.get("/api/status")).json()["mks"]}
    assert linhas[a]["backup_falhou"] is True and linhas[b]["backup_falhou"] is False


async def test_pedido_ja_aparece_em_andamento_antes_do_backup_comecar(admin, db, r, raiz, monkeypatch):
    """O card relê logo após o 202: se a tarefa ainda não pegou a trava, não pode parecer parado."""
    import asyncio
    id = (await admin.post("/api/mks", json=MK)).json()["id"]
    libera, recebido = asyncio.Event(), {}

    async def fazer(db_, r_, s, mk, agora, **kw):
        recebido.update(kw)
        await libera.wait()
        return "ok"
    monkeypatch.setattr(backups, "fazer_backup", fazer)
    await admin.post(f"/api/mks/{id}/backups")
    assert (await admin.get(f"/api/mks/{id}/backups")).json()["em_andamento"] is True
    libera.set()
    for _ in range(20):
        await asyncio.sleep(0)
    assert (await admin.get(f"/api/mks/{id}/backups")).json()["em_andamento"] is False
    assert recebido == {"manual": True}


async def test_lista_diz_se_o_backup_foi_manual(admin, db, raiz):
    id = (await admin.post("/api/mks", json=MK)).json()["id"]
    await backups.guardar(db, raiz, KEY, id, "2026-12-04", {"backup": b"B", "rsc": b"R"}, T)
    await backups.guardar(db, raiz, KEY, id, "2026-12-05", {"backup": b"B", "rsc": b"R"}, T, manual=True)
    assert [b["manual"] for b in (await admin.get(f"/api/mks/{id}/backups")).json()["backups"]] == [True, False]


async def test_horarios_saem_com_fuso(admin, db, raiz):
    """Mongo devolve datas sem fuso (UTC): sem o +00:00 a tela lê como hora local e mostra 3 h a mais."""
    id = await _mk_com_backups(admin, db, raiz)
    d = (await admin.get(f"/api/mks/{id}/backups")).json()
    for v in (d["ultimo_ok"], d["backups"][0]["em"]):
        assert datetime.fromisoformat(v) == T
