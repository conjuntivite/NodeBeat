"""Trilha de auditoria pela API: o middleware grava as escritas; o login grava o próprio registro."""
from datetime import UTC, datetime, timedelta

import fakeredis
import pytest
from httpx import ASGITransport, AsyncClient
from mongomock_motor import AsyncMongoMockClient

from nodebeat import auditoria, auth, store, worker
from nodebeat.api import create_app
from nodebeat.config import Settings

SET = Settings("m", "r", "k", "https://hook.example", None, "ref.example")
SENHA = "senha-bem-longa-123"


def ontem():
    return datetime.now(UTC) - timedelta(days=1)


@pytest.fixture
def db():
    return AsyncMongoMockClient()["nodebeat"]


@pytest.fixture
def r():
    return fakeredis.FakeAsyncRedis(decode_responses=True)


@pytest.fixture
async def app(db, r):
    await store.insert_user(db, "ana", auth.hash_password(SENHA), admin=True)
    return create_app(db, r, SET)


def novo(app):
    return AsyncClient(transport=ASGITransport(app=app), base_url="https://test")


def entrar(c, usuario="ana", senha=SENHA):
    return c.post("/api/auth/login", json={"usuario": usuario, "senha": senha})


@pytest.fixture
async def client(app):
    async with novo(app) as c:
        yield c


async def acoes(db):
    return [(l["acao"], l["usuario"]) for l in await auditoria.listar(db, ontem())]


async def test_login_ok_falho_e_bloqueado_ficam_na_auditoria(client, db):
    assert (await entrar(client, senha="errada-mas-longa-1")).status_code == 401
    assert (await entrar(client, " ANA ")).status_code == 204
    assert await acoes(db) == [("Login", "ana"), ("Login falhou", "ana")]
    for _ in range(6):
        await entrar(client, "bia", "errada-mas-longa-1")
    l = (await auditoria.listar(db, ontem()))[0]
    assert (l["acao"], l["usuario"], l["status"], l["ok"]) == ("Login bloqueado", "bia", 429, False)
    assert "senha" not in str(l) and SENHA not in str(l)


async def test_logout_grava_o_usuario_mesmo_apagando_a_sessao(client, db):
    await entrar(client)
    assert (await client.post("/api/auth/logout")).status_code == 204
    l = (await auditoria.listar(db, ontem()))[0]
    assert (l["acao"], l["usuario"], l["ok"], l["rota"]) == ("Logout", "ana", True, "/api/auth/logout")


async def test_escrita_grava_rota_modelo_status_e_ip(client, db):
    await entrar(client)
    resp = await client.post("/api/usuarios", json={"usuario": "cadu", "senha": SENHA, "admin": False})
    assert resp.status_code == 201
    l = (await auditoria.listar(db, ontem()))[0]
    assert (l["acao"], l["rota"], l["metodo"], l["status"], l["usuario"]) == (
        "Criar usuário", "/api/usuarios", "POST", 201, "ana")
    assert l["ip"] == "127.0.0.1"
    assert SENHA not in str(l)


async def test_rota_com_parametro_guarda_o_modelo_e_os_parametros(client, db):
    await entrar(client)
    assert (await client.delete("/api/usuarios/ninguem")).status_code == 404
    l = (await auditoria.listar(db, ontem()))[0]
    assert (l["acao"], l["rota"], l["ok"], l["parametros"]) == (
        "Remover usuário", "/api/usuarios/{u}", False, {"u": "ninguem"})


async def test_get_sem_detalhe_e_preferencias_nao_gravam(client, db):
    await entrar(client)
    assert (await client.get("/api/usuarios")).status_code == 200
    assert (await client.put("/api/auth/tema", json={"tema": "escuro"})).status_code == 204
    assert await acoes(db) == [("Login", "ana")]


async def test_post_sem_sessao_nao_grava(client, db):
    assert (await client.post("/api/usuarios", json={"usuario": "x", "senha": SENHA})).status_code == 401
    assert await acoes(db) == []


async def test_detalhe_de_registrar_alteracao_vai_junto_com_a_mk(client, db, monkeypatch):
    async def nada(*a, **kw):
        return {}
    monkeypatch.setattr(worker, "verificar_mk", nada)
    id = await store.insert_mk(db, {"nome": "MK Norte", "ip_tunel": "10.8.0.2", "usuario": "monitor",
                                    "senha_cifrada": "x", "cert_sha256": None, "interfaces_vigiadas": []})
    await entrar(client)
    corpo = {"tipo": "usuario", "alvo": "svc", "nosso": True}
    assert (await client.put(f"/api/mks/{id}/conhecidos", json=corpo)).status_code == 204
    l = (await auditoria.listar(db, ontem(), mk_id=id))[0]
    assert l["acao"] == "Marcar como nosso" and l["mk_id"] == id
    assert l["detalhes"] == [{"mk_id": id, "mk_nome": "MK Norte", "texto": "Marcado como nosso: usuario svc, por ana"}]


async def test_excecao_na_rota_grava_falha_e_relanca(app, db, monkeypatch):
    async def quebra(*a, **kw):
        raise RuntimeError("x")
    monkeypatch.setattr(store, "insert_user", quebra)
    async with AsyncClient(transport=ASGITransport(app=app, raise_app_exceptions=False), base_url="https://test") as c:
        await entrar(c)
        assert (await c.post("/api/usuarios", json={"usuario": "cadu", "senha": SENHA})).status_code == 500
    l = (await auditoria.listar(db, ontem()))[0]
    assert (l["acao"], l["status"], l["ok"]) == ("Criar usuário", 500, False)


async def test_falha_ao_gravar_nao_quebra_a_resposta(client, db, monkeypatch):
    await entrar(client)

    async def quebra(*a, **kw):
        raise RuntimeError("mongo fora")
    monkeypatch.setattr(auditoria, "registrar", quebra)
    assert (await client.post("/api/usuarios", json={"usuario": "cadu", "senha": SENHA})).status_code == 201
    assert (await entrar(client)).status_code == 204


def _todas(rotas):
    for rota in rotas:
        if hasattr(rota, "original_router"):  # FastAPI 0.16x: router incluído fica aninhado
            yield from _todas(rota.original_router.routes)
        else:
            yield rota


def test_toda_rota_de_escrita_tem_rotulo(app):
    faltam = [(m, rota.path) for rota in _todas(app.routes)
              for m in getattr(rota, "methods", set()) & {"POST", "PUT", "PATCH", "DELETE"}
              if rota.path not in auditoria.IGNORADAS and (m, rota.path) not in auditoria.ROTULOS]
    assert faltam == []


async def logado(app, usuario="ana"):
    c = novo(app)
    assert (await entrar(c, usuario)).status_code == 204
    return c


async def test_auditoria_so_admin(app, db, client):
    await store.insert_user(db, "bia", auth.hash_password(SENHA))
    bia = await logado(app, "bia")
    assert (await bia.get("/api/auditoria")).status_code == 403
    await entrar(client)
    j = (await client.get("/api/auditoria")).json()
    assert j["truncado"] is False and [l["acao"] for l in j["linhas"]][:2] == ["Login", "Login"]


async def test_auditoria_filtra_por_horas_falhas_e_usuario(client, db):
    await entrar(client, senha="errada-mas-longa-1")
    await entrar(client)
    await db.auditoria.insert_one({"em": datetime.now(UTC) - timedelta(hours=30), "usuario": "ana", "acao": "Velha",
                                   "ok": True, "detalhes": []})
    j = (await client.get("/api/auditoria?horas=24")).json()
    assert [l["acao"] for l in j["linhas"]] == ["Login", "Login falhou"]
    assert [l["acao"] for l in (await client.get("/api/auditoria?falhas=true")).json()["linhas"]] == ["Login falhou"]
    assert "Velha" in [l["acao"] for l in (await client.get("/api/auditoria?horas=48&usuario=ana")).json()["linhas"]]
    assert (await client.get("/api/auditoria?horas=0")).status_code == 422
    assert (await client.get("/api/auditoria?horas=2161")).status_code == 422


async def test_auditoria_csv_tem_colunas(client):
    await entrar(client)
    resp = await client.get("/api/auditoria.csv?horas=24")
    assert resp.status_code == 200 and resp.headers["content-type"].startswith("text/csv")
    texto = resp.content.decode("utf-8-sig")
    assert texto.startswith("Quando;Usuário;Ação;Resultado;MK;Detalhe;IP")
    assert ";ana;Login;ok;" in texto
    assert (await client.get("/api/auditoria.xls")).status_code == 422


async def test_usuarios_traz_ultimo_login_e_sessoes(client):
    await entrar(client)
    ana = (await client.get("/api/usuarios")).json()[0]
    assert ana["sessoes"] == 1 and ana["ultimo_login"]


async def test_encerrar_sessoes_de_outro_derruba_o_login_dele(app, db, client):
    await store.insert_user(db, "cadu", auth.hash_password(SENHA))
    cadu = await logado(app, "cadu")
    await entrar(client)
    assert (await client.post("/api/usuarios/cadu/encerrar-sessoes")).status_code == 204
    assert (await cadu.get("/api/auth/me")).status_code == 401
    assert (await client.post("/api/usuarios/ninguem/encerrar-sessoes")).status_code == 404
    acoes_ = [l["acao"] for l in await auditoria.listar(db, ontem(), usuario="ana")]
    assert acoes_[0] == "Encerrar sessões"


async def test_encerrar_as_proprias_mantem_a_atual(app, client):
    outra = await logado(app)
    await entrar(client)
    assert (await client.post("/api/usuarios/ana/encerrar-sessoes")).status_code == 204
    assert (await client.get("/api/auth/me")).status_code == 200
    assert (await outra.get("/api/auth/me")).status_code == 401


async def test_login_com_usuario_gigante_e_recusado_sem_gravar(client, db):
    assert (await entrar(client, "x" * 65)).status_code == 422
    assert (await entrar(client, "y" * 64)).status_code == 401
    assert [len(l["usuario"]) for l in await auditoria.listar(db, ontem())] == [64]


async def mk_norte(db):
    return await store.insert_mk(db, {"nome": "MK Norte", "ip_tunel": "10.8.0.2", "usuario": "monitor",
                                      "senha_cifrada": "x", "cert_sha256": None, "interfaces_vigiadas": []})


async def test_baixar_backup_um_get_fica_na_auditoria(client, db, monkeypatch):
    from nodebeat import backups
    monkeypatch.setattr(backups, "ler", lambda *a: b"/user\nadd name=x")
    id = await mk_norte(db)
    await entrar(client)
    assert (await client.get(f"/api/mks/{id}/backups/2026-12-06/rsc")).status_code == 200
    l = (await auditoria.listar(db, ontem()))[0]
    assert (l["acao"], l["metodo"], l["mk_id"]) == ("Baixar backup", "GET", id)
    assert l["detalhes"][0]["texto"] == "Backup de 2026-12-06 (.rsc) baixado por ana"


async def test_linha_sem_detalhe_traz_o_nome_da_mk(client, db):
    id = await mk_norte(db)
    await entrar(client)
    assert (await client.put(f"/api/mks/{id}/interfaces-vigiadas", json={"interfaces": []})).status_code == 204
    await db.auditoria.insert_one({"em": datetime.now(UTC), "usuario": "ana", "acao": "Remover MK", "ok": True,
                                   "detalhes": [], "mk_id": "apagada"})
    linhas = (await client.get("/api/auditoria")).json()["linhas"]
    assert [(l["acao"], l["mk_nome"]) for l in linhas[:2]] == [("Remover MK", None), ("Escolher interfaces vigiadas", "MK Norte")]
    texto = (await client.get("/api/auditoria.csv")).content.decode("utf-8-sig")
    assert ";ana;Escolher interfaces vigiadas;ok;MK Norte;" in texto


async def test_senha_gigante_e_recusada_antes_do_hash(client, db, monkeypatch):
    chamadas = []
    monkeypatch.setattr(auth, "verify_password", lambda h, p: chamadas.append(1) or False)
    assert (await entrar(client, senha="x" * 257)).status_code == 422
    assert chamadas == [] and await acoes(db) == []
    assert (await entrar(client, senha="x" * 256)).status_code == 401


async def test_cadastro_e_troca_de_senha_tambem_tem_teto(client):
    await entrar(client)
    gigante = "x" * 257
    assert (await client.post("/api/usuarios", json={"usuario": "bia", "senha": gigante})).status_code == 422
    assert (await client.put("/api/usuarios/ana", json={"senha": gigante})).status_code == 422
    assert (await client.put("/api/auth/senha", json={"atual": gigante, "nova": SENHA})).status_code == 422
    assert (await client.put("/api/auth/senha", json={"atual": SENHA, "nova": gigante})).status_code == 422


async def test_get_sem_detalhe_nao_le_a_sessao(client, r, monkeypatch):
    await entrar(client)
    lidas = []
    original = r.get

    async def espia(k):
        lidas.append(k)
        return await original(k)
    monkeypatch.setattr(r, "get", espia)
    assert (await client.get("/api/auditoria")).status_code == 200
    assert len([k for k in lidas if k.startswith("sess:")]) == 1  # só a do current_user; o middleware não leu


async def test_sessao_antiga_fora_de_sess_u_nao_vira_linha(client, db, r):
    await r.set("sess:velho", "ana", ex=60)  # sessão de antes de sess_u existir
    client.cookies.set(auth.COOKIE, "velho")
    assert (await client.post("/api/usuarios", json={"usuario": "bia", "senha": SENHA})).status_code == 401
    assert await acoes(db) == []
