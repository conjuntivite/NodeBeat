from bson import ObjectId
"""Rotas de segurança: leitura para todo logado, escrita só para admin (MK falsa em memória, IPs de documentação)."""
import json
from datetime import UTC, datetime, timedelta
from urllib.parse import quote

import fakeredis
import pytest
from httpx import ASGITransport, AsyncClient
from librouteros.exceptions import MultiTrapError, TrapError
from mongomock_motor import AsyncMongoMockClient

from nodebeat import api, auth, crypto, history, routeros, seguranca, store, worker
from nodebeat.api import create_app
from tests.test_api_alteracoes import MSG_SEM_RW, SENHA, SET

MSG_POLICY = "Rode de novo o script 'permitir alterações' nesta MK"
MSG_WINBOX = "Esse IP já entrou pelo Winbox com sucesso. É você?"
WAN = "pppoe-out1"
TUNEL, PUBLICO = "10.8.0.2", "198.51.100.20"
MK = {"nome": "MK Norte", "ip_tunel": TUNEL, "ip_publico": PUBLICO, "usuario": "monitor", "senha": "segredo-mk"}
RW_OK = {"name": "nodebeat-rw", "policy": "read,write,policy,api,ftp"}


class MkFalsa:
    """MK em memória: print devolve a lista do menu; add/remove/set mexem nela; `fixos` sobrevivem ao remove."""

    def __init__(self, **menus):
        self.menus = {"/system/clock/print": [{"time": "10:00:00", "date": "dec/02/2026"}], **menus}
        self.chamadas, self.fixos, self.n = [], set(), 100

    def __call__(self, cmd, **kw):
        menu, verbo = cmd.rsplit("/", 1)
        lista = self.menus.setdefault(menu + "/print", [])
        if verbo != "print":
            self.chamadas.append((cmd, kw))
        if verbo == "add":
            self.n += 1
            lista.append({".id": f"*{self.n}", **{k: v for k, v in kw.items() if k != "place-before"}})
        elif verbo == "remove":
            lista[:] = [i for i in lista if i.get(".id") != kw[".id"] or i.get("name") in self.fixos]
        elif verbo == "set":
            for i in lista:
                if i.get(".id") == kw[".id"]:
                    i.update({k: v for k, v in kw.items() if k != ".id"})
        yield from [dict(i) for i in lista] if verbo == "print" else []

    def escritas(self, verbo=""):
        return [c for c, _ in self.chamadas if c.endswith(verbo)]


def mk_rede(**menus) -> MkFalsa:
    """MK com uma WAN, Winbox fora da porta padrão e o grupo nodebeat-rw com policy; sem drop final."""
    base = {"/ip/route/print": [{"dst-address": "0.0.0.0/0", "active": True, "disabled": False, "gateway": WAN}],
            "/interface/print": [{"name": WAN}],
            "/ip/service/print": [{".id": "*w", "name": "winbox", "disabled": False, "address": "", "port": 18291}],
            "/user/group/print": [RW_OK],
            "/user/print": [{".id": "*1", "name": "admin", "group": "full"}, {".id": "*2", "name": "nodebeat-rw", "group": "nodebeat-rw"}],
            "/ip/firewall/address-list/print": [{".id": "*s", "list": "nodebeat-sede", "address": "203.0.113.1"}]}
    return MkFalsa(**{**base, **menus})


@pytest.fixture
def db():
    return AsyncMongoMockClient()["nodebeat"]


@pytest.fixture
def r():
    return fakeredis.FakeAsyncRedis(decode_responses=True)


@pytest.fixture
async def app(db, r):
    await store.insert_user(db, "ana", auth.hash_password(SENHA), admin=True)
    await store.insert_user(db, "bia", auth.hash_password(SENHA))
    return create_app(db, r, SET)


async def _logado(app, usuario):
    async with AsyncClient(transport=ASGITransport(app=app), base_url="https://test") as c:
        await c.post("/api/auth/login", json={"usuario": usuario, "senha": SENHA})
        yield c


@pytest.fixture
async def client(app):
    async for c in _logado(app, "ana"):
        yield c


@pytest.fixture
async def bia(app):
    async for c in _logado(app, "bia"):
        yield c


@pytest.fixture
def sessao(monkeypatch):
    """`cair`: números das chamadas (1, 2, ...) que dão SemConexao; `mk`: a MK falsa usada."""
    visto = {"logins": [], "mk": mk_rede(), "cair": set()}

    def fake(host, user, password, pin, usar, porta=8729, timeout=10.0):
        visto["logins"].append((host, user, porta))
        if len(visto["logins"]) in visto["cair"]:
            raise routeros.SemConexao("API sem resposta (timeout)")
        return usar(visto["mk"])
    monkeypatch.setattr(routeros, "sessao", fake)
    monkeypatch.setattr(api, "_espera", lambda s: None)
    return visto


def rw(sessao):
    return [(h, p) for h, u, p in sessao["logins"] if u == "nodebeat-rw"]


async def criar(c, senha_rw="rw-segredo-1", **kw):
    """Direto no banco: o cadastro recusa IP de documentação como ip_publico."""
    db = c._transport.app.state.db
    doc = {**MK, **kw, "senha_cifrada": crypto.encrypt(MK["senha"], SET.secret_key), "cert_sha256": None,
           "interfaces_vigiadas": []}
    del doc["senha"]
    if senha_rw:
        doc["senha_rw_cifrada"] = crypto.encrypt(senha_rw, SET.secret_key)
    return await store.insert_mk(db, doc)


async def registros(r, id):
    return [h["detalhe"] for h in await history.history(r, id) if h["evento"] == "alteracao"]


def login_ok(mk_id, ip, via="winbox", dias=1):
    return {"mk_id": mk_id, "recebido_em": datetime.now(UTC) - timedelta(days=dias), "severidade": "info",
            "topicos": ["system", "info", "account"], "tipo": "login",
            "campos": {"usuario": "admin", "ip": ip, "via": via}, "mensagem": f"user admin logged in from {ip} via {via}"}


async def test_lista_seguranca_ordem_por_gravidade(client, r):
    ids = {}
    for nome, estado in (("MK Alfa", "ok"), ("MK Beta", "invadida"), ("MK Gama", "exposta"), ("MK Delta", None)):
        ids[nome] = await criar(client, nome=nome, ip_tunel=f"10.8.0.{len(ids) + 2}")
        if estado:
            achados = [] if estado == "ok" else [{"chave": "ssh", "titulo": "SSH aberto para a internet", "gravidade": "exposicao"}]
            await r.set(f"seg:{ids[nome]}", json.dumps({"estado": estado, "achados": achados, "pendencias": [],
                                                         "verificado_em": "2026-12-02T10:00:00+00:00", "erro": None}))
    lista = (await client.get("/api/seguranca")).json()
    assert [(x["nome"], x["estado"]) for x in lista] == [
        ("MK Beta", "invadida"), ("MK Gama", "exposta"), ("MK Delta", "desconhecido"), ("MK Alfa", "ok")]
    assert lista[0] == {"mk_id": ids["MK Beta"], "nome": "MK Beta", "estado": "invadida",
                        "resumo": ["SSH aberto para a internet"], "pendencias": [],
                        "verificado_em": "2026-12-02T10:00:00+00:00", "erro": None}


async def test_escrita_so_admin(client, bia, sessao):
    id = await criar(client)
    escritas = [("post", "/api/seguranca/verificar", {"mk_id": None}),
                ("post", f"/api/mks/{id}/bloqueios", {"ips": ["198.51.100.7"]}),
                ("delete", f"/api/mks/{id}/bloqueios/198.51.100.7", None),
                ("post", f"/api/mks/{id}/correcoes/drop_final", None),
                ("delete", f"/api/mks/{id}/correcoes/drop_final", None),
                ("post", f"/api/mks/{id}/limpar", {"chaves": ["usuario:svc"]}),
                ("put", f"/api/mks/{id}/conhecidos", {"tipo": "usuario", "alvo": "svc", "nosso": True})]
    for metodo, url, corpo in escritas:
        kw = {"json": corpo} if corpo is not None else {}
        resp = await bia.request(metodo.upper(), url, **kw)
        assert resp.status_code == 403, (metodo, url)
    assert sessao["logins"] == []
    assert (await bia.get("/api/seguranca")).status_code == 200
    assert (await bia.get(f"/api/mks/{id}/seguranca")).status_code == 200


async def test_bloquear_recusa_protegidos(client, r, sessao):
    id = await criar(client)
    ips = ["198.51.100.7", "203.0.113.1", PUBLICO, "192.168.0.5", "2001:db8::1", "lixo"]
    resp = await client.post(f"/api/mks/{id}/bloqueios", json={"ips": ips})
    assert resp.status_code == 200, resp.text
    assert resp.json() == {"bloqueados": ["198.51.100.7"], "recusados": [
        {"ip": "203.0.113.1", "motivo": "IP protegido (sede/NodeBeat/MK)"},
        {"ip": PUBLICO, "motivo": "IP protegido (sede/NodeBeat/MK)"},
        {"ip": "192.168.0.5", "motivo": "IP privado"},
        {"ip": "2001:db8::1", "motivo": "IP inválido"},
        {"ip": "lixo", "motivo": "IP inválido"}]}
    lista = sessao["mk"].menus["/ip/firewall/address-list/print"]
    assert [e["address"] for e in lista if e["list"] == seguranca.LISTA] == ["198.51.100.7"]
    assert rw(sessao)[0] == (TUNEL, 8729)
    assert await registros(r, id) == ["Bloqueado 198.51.100.7, por ana"]
    # desbloquear: tira da lista, 404 se não estiver
    assert (await client.delete(f"/api/mks/{id}/bloqueios/198.51.100.7")).status_code == 204
    assert not [e for e in lista if e["list"] == seguranca.LISTA]
    assert (await client.delete(f"/api/mks/{id}/bloqueios/198.51.100.7")).status_code == 404
    assert (await registros(r, id))[0] == "Desbloqueado 198.51.100.7, por ana"


async def test_bloquear_ip_que_entrou_pelo_winbox_pede_confirmacao(client, db, sessao):
    id = await criar(client)
    await db.eventos.insert_one(login_ok(id, "198.51.100.7"))
    resp = await client.post(f"/api/mks/{id}/bloqueios", json={"ips": ["198.51.100.7"]})
    assert resp.status_code == 409 and resp.json() == {"detalhe": MSG_WINBOX}
    assert sessao["logins"] == []
    resp = await client.post(f"/api/mks/{id}/bloqueios", json={"ips": ["198.51.100.7"], "confirmar_winbox": True})
    assert resp.status_code == 200 and resp.json()["bloqueados"] == ["198.51.100.7"]


async def test_correcao_rede_reconecta_e_desarma(client, r, db, sessao):
    id = await criar(client)
    sessao["cair"] = {1}  # o túnel cai na 1ª tentativa: a correção vai pelo IP público
    resp = await client.post(f"/api/mks/{id}/correcoes/drop_final")
    assert resp.status_code == 200, resp.text
    assert resp.json() == {"ok": True, "revert": "desarmado"}
    assert rw(sessao)[:3] == [(TUNEL, 8729), (PUBLICO, 8729), (PUBLICO, 8729)]  # desarma pelo mesmo caminho
    mk = sessao["mk"]
    assert mk.escritas()[0] == "/system/scheduler/add" and mk.escritas()[-1] == "/system/scheduler/remove"
    assert mk.menus["/system/scheduler/print"] == []
    assert await store.get_anterior(db, id, "drop_final") == {}
    assert await registros(r, id) == ["Correção drop_final aplicada, por ana"]
    seg = (await client.get(f"/api/mks/{id}/seguranca")).json()  # seg: atualizado depois da escrita
    assert "drop_final" not in {a["chave"] for a in seg["achados"]}


async def test_correcao_rede_sem_reconectar_fica_pendente(client, db, sessao):
    id = await criar(client)
    sessao["cair"] = {2}  # a 2ª sessão (desarmar) não conecta
    resp = await client.post(f"/api/mks/{id}/correcoes/drop_final")
    assert resp.status_code == 200 and resp.json() == {"ok": True, "revert": "pendente"}
    assert [s["name"] for s in sessao["mk"].menus["/system/scheduler/print"]] == ["nodebeat-sec-revert-drop_final"]
    # desfazer tira as regras e desarma o revert: um novo aplicar não fica travado por 5 min
    assert (await client.delete(f"/api/mks/{id}/correcoes/drop_final")).status_code == 204
    assert sessao["mk"].menus["/system/scheduler/print"] == []
    assert not [f for f in sessao["mk"].menus["/ip/firewall/filter/print"] if f.get("comment") == "nodebeat-sec:drop_final"]
    assert await store.get_anterior(db, id, "drop_final") is None
    assert (await client.post(f"/api/mks/{id}/correcoes/drop_final")).json()["revert"] == "desarmado"


async def test_desfazer_sem_anterior_ou_sem_desfazer_409(client, sessao):
    sessao["mk"].menus["/user/print"].append({".id": "*9", "name": "svc", "group": "full"})
    id = await criar(client)
    resp = await client.delete(f"/api/mks/{id}/correcoes/drop_final")
    assert resp.status_code == 409 and "não foi aplicada pelo NodeBeat" in resp.json()["detail"]
    assert (await client.post(f"/api/mks/{id}/correcoes/usuario:svc")).status_code == 200
    resp = await client.delete(f"/api/mks/{id}/correcoes/usuario:svc")
    assert resp.status_code == 409 and resp.json()["detail"] == "usuario não tem desfazer"


async def test_correcao_usuario_sem_policy_409(client, r, sessao):
    mk = sessao["mk"]
    mk.menus["/user/print"].append({".id": "*9", "name": "svc", "group": "full"})
    mk.menus["/user/group/print"] = [{"name": "nodebeat-rw", "policy": "read,write,api"}]
    id = await criar(client)
    resp = await client.post(f"/api/mks/{id}/correcoes/usuario:svc")
    assert resp.status_code == 409 and resp.json()["detail"] == MSG_POLICY
    assert mk.escritas() == []
    mk.menus["/user/group/print"] = [RW_OK]
    assert (await client.post(f"/api/mks/{id}/correcoes/usuario:svc")).json() == {"ok": True, "revert": None}
    assert mk.escritas() == ["/user/remove"]
    assert await registros(r, id) == ["Removido usuário svc, por ana"]


async def test_correcao_chave_com_barra_e_dois_pontos(client, sessao):
    mk = sessao["mk"]
    mk.menus["/user/ssh-keys/print"] = [{".id": "*k", "user": "admin", "key-owner": "i49-builtin-test", "bits": "2048"}]
    mk.menus["/file/print"] = [{".id": "*f", "name": "flash/bckp_x.rsc"}]
    id = await criar(client)
    for chave in ("chave_ssh:admin|i49-builtin-test|2048", "arquivo_export:flash/bckp_x.rsc"):
        resp = await client.post(f"/api/mks/{id}/correcoes/{quote(chave, safe='')}")
        assert resp.status_code == 200, (chave, resp.text)
    assert mk.escritas() == ["/user/ssh-keys/remove", "/file/remove"]
    assert (await client.post(f"/api/mks/{id}/correcoes/{quote('usuario:ninguem', safe='')}")).status_code == 404


async def test_correcao_arquivo_sem_ftp_409(client, sessao):
    mk = sessao["mk"]
    mk.menus["/file/print"] = [{".id": "*f", "name": "flash/auto-before-reset.backup"}]
    mk.menus["/user/group/print"] = [{"name": "nodebeat-rw", "policy": "read,write,policy,api,!ftp"}]
    id = await criar(client)
    resp = await client.post(f"/api/mks/{id}/correcoes/{quote('arquivo_export:flash/auto-before-reset.backup', safe='')}")
    assert resp.status_code == 409 and "policy=read,write,api,policy,ftp,sensitive" in resp.json()["detail"]
    assert mk.escritas() == []


async def test_correcao_backup_sem_sensitive_409_e_rsc_so_precisa_ftp(client, sessao):
    mk = sessao["mk"]
    mk.menus["/file/print"] = [{".id": "*f", "name": "flash/x.backup"}, {".id": "*g", "name": "flash/x.rsc"}]
    mk.menus["/user/group/print"] = [{"name": "nodebeat-rw", "policy": "read,write,policy,api,ftp,!sensitive"}]
    id = await criar(client)
    resp = await client.post(f"/api/mks/{id}/correcoes/{quote('arquivo_export:flash/x.backup', safe='')}")
    assert resp.status_code == 409 and "sensitive" in resp.json()["detail"]
    assert mk.escritas() == []
    assert (await client.post(f"/api/mks/{id}/correcoes/{quote('arquivo_export:flash/x.rsc', safe='')}")).status_code == 200


async def test_limpar_registra_e_bloqueia_quem_entrou(client, r, db, sessao):
    mk = sessao["mk"]
    mk.menus["/system/scheduler/print"] = [{".id": "*3", "name": "sched_log", "on-event": "/user add name=usr_x group=full",
                                            "interval": "1s"}]
    mk.menus["/user/print"] += [{".id": "*5", "name": "usr_x", "group": "full"}, {".id": "*6", "name": "svc", "group": "full"}]
    mk.fixos = {"usr_x"}  # a persistência recria o usr_x
    id = await criar(client)
    await db.eventos.insert_many([login_ok(id, "198.51.100.7", via="ssh"), login_ok(id, "203.0.113.1", via="ssh"),
                                  login_ok(id, "198.51.100.8", via="ssh", dias=40)])
    chaves = ["agendamento:sched_log", "usuario:usr_x", "usuario:svc"]
    resp = await client.post(f"/api/mks/{id}/limpar", json={"chaves": chaves})
    assert resp.status_code == 200, resp.text
    j = resp.json()
    assert j["feitos"] == chaves and j["voltaram"] == ["usuario:usr_x"] and j["falhas"] == []
    assert j["bloqueados"] == ["198.51.100.7"]  # o da sede é protegido; o de 40 dias fica de fora
    assert j["recusados"] == [{"ip": "203.0.113.1", "motivo": "IP protegido (sede/NodeBeat/MK)"}]
    assert (await store.get_anterior(db, id, "agendamento:sched_log"))["itens"][0]["name"] == "sched_log"
    assert sorted(await registros(r, id)) == ["Bloqueado 198.51.100.7, por ana",
                                              "Limpeza de invasão: 3 itens, 1 voltou (usuario:usr_x), por ana"]
    assert (await client.delete(f"/api/mks/{id}/correcoes/agendamento:sched_log")).status_code == 204
    assert [s["name"] for s in mk.menus["/system/scheduler/print"]] == ["sched_log"]


async def test_limpar_sem_releitura_devolve_voltaram_none(client, r, sessao, monkeypatch):
    sessao["mk"].menus["/user/print"].append({".id": "*6", "name": "svc", "group": "full"})
    id = await criar(client)
    ler, n = seguranca.ler, []

    def ler_uma_vez(api):
        n.append(1)
        if len(n) > 1:
            raise OSError("caiu")
        return ler(api)
    monkeypatch.setattr(seguranca, "ler", ler_uma_vez)
    j = (await client.post(f"/api/mks/{id}/limpar", json={"chaves": ["usuario:svc"]})).json()
    assert j["feitos"] == ["usuario:svc"] and j["voltaram"] is None
    assert (await registros(r, id)) == ["Limpeza de invasão: 1 item, não foi possível reler, por ana"]


async def test_conhecido_some_do_diagnostico(client, r, db, sessao):
    sessao["mk"].menus["/user/print"].append({".id": "*9", "name": "SystemISP", "group": "full"})
    sessao["mk"].menus["/ip/service/print"].append({".id": "*s", "name": "ssh", "disabled": False, "address": ""})
    id = await criar(client)
    assert (await client.post("/api/seguranca/verificar", json={"mk_id": id})).status_code == 200
    chaves = {a["chave"] for a in (await client.get(f"/api/mks/{id}/seguranca")).json()["achados"]}
    assert {"usuario:SystemISP", "ssh"} <= chaves
    for corpo in ({"tipo": "usuario", "alvo": "SystemISP", "nosso": True}, {"tipo": "ssh", "alvo": None, "nosso": True}):
        assert (await client.put(f"/api/mks/{id}/conhecidos", json=corpo)).status_code == 204
    assert {"tipo": "ssh", "alvo": ""} in await store.get_conhecidos(db, id)
    chaves = {a["chave"] for a in (await client.get(f"/api/mks/{id}/seguranca")).json()["achados"]}
    assert not {"usuario:SystemISP", "ssh"} & chaves
    assert (await registros(r, id))[-1] == "Marcado como nosso: usuario SystemISP, por ana"
    corpo = {"tipo": "usuario", "alvo": "SystemISP", "nosso": False}
    assert (await client.put(f"/api/mks/{id}/conhecidos", json=corpo)).status_code == 204
    assert {"tipo": "usuario", "alvo": "SystemISP"} not in await store.get_conhecidos(db, id)


async def test_detalhe_traz_comandos_aplicada_atacantes_bloqueados(client, db, sessao):
    sessao["mk"].menus["/ip/firewall/address-list/print"].append({".id": "*b", "list": seguranca.LISTA, "address": "198.51.100.9"})
    id = await criar(client)
    await db.eventos.insert_one(login_ok(id, "198.51.100.7", via="ssh", dias=0))
    await client.post("/api/seguranca/verificar", json={"mk_id": None})
    seg = (await client.get(f"/api/mks/{id}/seguranca")).json()
    drop = next(a for a in seg["achados"] if a["chave"] == "drop_final")
    assert "aplicada" not in drop and drop["comandos"][0].startswith("/ip firewall filter add")
    assert seg["corrigidas"] == []
    assert seg["bloqueados"] == ["198.51.100.9"]
    assert [(a["ip"], a["sucesso"]) for a in seg["atacantes"]] == [("198.51.100.7", True)]


async def test_sem_rw_409(client, sessao):
    id = await criar(client, senha_rw="")
    for metodo, url, corpo in (("POST", f"/api/mks/{id}/bloqueios", {"ips": ["198.51.100.7"]}),
                               ("DELETE", f"/api/mks/{id}/bloqueios/198.51.100.7", None),
                               ("POST", f"/api/mks/{id}/correcoes/drop_final", None),
                               ("POST", f"/api/mks/{id}/limpar", {"chaves": []})):
        resp = await client.request(metodo, url, **({"json": corpo} if corpo else {}))
        assert resp.status_code == 409 and resp.json() == {"detail": MSG_SEM_RW}, url
    assert sessao["logins"] == []


async def test_erros_502_sem_ecoar_e_refresh_que_falha_nao_derruba(client, sessao, monkeypatch):
    id = await criar(client)

    async def quebra(*a, **kw):
        raise RuntimeError("segredo")
    monkeypatch.setattr(worker, "verificar_mk", quebra)
    assert (await client.post(f"/api/mks/{id}/bloqueios", json={"ips": ["198.51.100.7"]})).status_code == 200
    for erro, detalhe in ((routeros.RouterOsError("Usuário nodebeat-rw sem permissão de escrita"),
                           "Usuário nodebeat-rw sem permissão de escrita"),
                          (RuntimeError("segredo"), "Resposta inesperada da API")):
        def falha(*a, _e=erro, **kw):
            raise _e
        monkeypatch.setattr(routeros, "sessao", falha)
        resp = await client.post(f"/api/mks/{id}/bloqueios", json={"ips": ["198.51.100.8"]})
        assert resp.status_code == 502 and resp.json() == {"detalhe": detalhe}


async def test_feed_ataques_tem_mk_id_e_tv_nao(client, db):
    id = await criar(client)
    c = (await client.get("/api/eventos/ataques")).json()["cursor"]
    c_tv = (await client.get("/api/tv/ataques")).json()["cursor"]
    await db.eventos.insert_one(login_ok(id, "198.51.100.7", via="ssh", dias=0))
    [a] = (await client.get("/api/eventos/ataques", params={"desde": c})).json()["ataques"]
    assert a["mk_id"] == id
    [t] = (await client.get("/api/tv/ataques", params={"desde": c_tv or "000000000000000000000000"})).json()["ataques"]
    assert "mk_id" not in t


async def test_queda_no_meio_da_escrita_nao_refaz_por_outro_caminho(client, sessao, monkeypatch):
    id = await criar(client)
    chamadas = []

    def cai_depois_de_entrar(host, user, password, pin, usar, porta=8729, timeout=10.0):
        chamadas.append(host)
        usar(sessao["mk"])
        raise routeros.SemConexao("Conexão com a API recusada")
    monkeypatch.setattr(routeros, "sessao", cai_depois_de_entrar)
    resp = await client.post(f"/api/mks/{id}/bloqueios", json={"ips": ["198.51.100.7"]})
    assert resp.status_code == 502 and "caiu no meio da alteração" in resp.json()["detalhe"]
    assert chamadas == [TUNEL]


async def test_limpar_nao_bloqueia_quem_entrou_pelo_winbox(client, db, sessao):
    sessao["mk"].menus["/user/print"].append({".id": "*6", "name": "svc", "group": "full"})
    id = await criar(client)
    await db.eventos.insert_many([login_ok(id, "198.51.100.7", via="ssh"), login_ok(id, "198.51.100.8", via="winbox"),
                                  login_ok(id, "203.0.113.1", via="winbox")])  # o da sede: protegido, nem pede
    j = (await client.post(f"/api/mks/{id}/limpar", json={"chaves": ["usuario:svc"]})).json()
    assert j["bloqueados"] == ["198.51.100.7"] and j["pedem_confirmacao"] == ["198.51.100.8"]
    lista = sessao["mk"].menus["/ip/firewall/address-list/print"]
    assert [e["address"] for e in lista if e["list"] == seguranca.LISTA] == ["198.51.100.7"]


async def test_usuario_recriado_volta_como_achado_sem_desfazer(client, db, sessao):
    sessao["mk"].menus["/user/print"].append({".id": "*9", "name": "svc", "group": "full"})
    sessao["mk"].fixos = {"svc"}  # a persistência recria o usuário
    id = await criar(client)
    assert (await client.post(f"/api/mks/{id}/correcoes/usuario:svc")).status_code == 200
    assert await store.get_anterior(db, id, "usuario:svc") is None  # sem desfazer: nada guardado
    seg = (await client.get(f"/api/mks/{id}/seguranca")).json()
    svc = next(a for a in seg["achados"] if a["chave"] == "usuario:svc")
    assert "aplicada" not in svc and seg["corrigidas"] == []


async def test_servicos_corrigido_aparece_para_desfazer(client, sessao):
    sessao["mk"].menus["/ip/service/print"].append({".id": "*t", "name": "telnet", "disabled": False, "address": ""})
    id = await criar(client)
    assert (await client.post(f"/api/mks/{id}/correcoes/servicos")).status_code == 200
    seg = (await client.get(f"/api/mks/{id}/seguranca")).json()
    assert "servicos" not in {a["chave"] for a in seg["achados"]}
    assert seg["corrigidas"] == [{"chave": "servicos"}]
    assert (await client.delete(f"/api/mks/{id}/correcoes/servicos")).status_code == 204
    assert (await client.get(f"/api/mks/{id}/seguranca")).json()["corrigidas"] == []


async def test_set_anterior_substitui_e_apaga(db):
    chave = "arquivo_export:flash/bckp_$x.rsc"  # "." e "$" na chave
    await store.set_anterior(db, "m1", chave, {"itens": [1]})
    await store.set_anterior(db, "m1", chave, {"itens": [2]})
    await store.set_anterior(db, "m1", "ssh", {"servicos": ["ssh"]})
    assert await store.get_anteriores(db, "m1") == {chave: {"itens": [2]}, "ssh": {"servicos": ["ssh"]}}
    await store.set_anterior(db, "m1", chave, None)
    assert await store.get_anterior(db, "m1", chave) is None and await store.get_anterior(db, "m1", "ssh")


async def test_winbox_antigo_ou_interno_nao_pede_confirmacao(client, db, sessao):
    id = await criar(client)
    await db.eventos.insert_many([login_ok(id, "198.51.100.7", dias=40),  # fora da janela de 30 dias
                                  login_ok(id, "192.168.0.9")])  # login de dentro, não é externo
    resp = await client.post(f"/api/mks/{id}/bloqueios", json={"ips": ["198.51.100.7"]})
    assert resp.status_code == 200 and resp.json()["bloqueados"] == ["198.51.100.7"]


@pytest.mark.parametrize("trap,detalhe", [
    (TrapError("failure: item to place before is dynamic"), "failure: item to place before is dynamic"),
    (MultiTrapError(TrapError("a"), TrapError("b")), "a, b")])
async def test_trap_na_escrita_502_com_o_texto_da_mk(client, monkeypatch, trap, detalhe):
    id = await criar(client)
    mk, conexoes = mk_rede(), []

    class Api:
        def __call__(self, cmd, **kw):
            if cmd == "/ip/firewall/filter/add":
                raise trap
            return mk(cmd, **kw)

        def close(self):
            pass

    def connect(host, user, password, **kw):
        conexoes.append((host, kw["port"]))
        return Api()
    monkeypatch.setattr(routeros.librouteros, "connect", connect)
    resp = await client.post(f"/api/mks/{id}/bloqueios", json={"ips": ["198.51.100.7"]})
    assert resp.status_code == 502 and resp.json() == {"detalhe": detalhe}
    assert conexoes == [(TUNEL, 8729)]  # erro da MK: não tenta outro caminho


async def test_dns_corrigido_some_e_aparece_para_desfazer(client, sessao):
    sessao["mk"].menus["/ip/dns/print"] = [{"allow-remote-requests": True}]
    sessao["mk"].menus["/snmp/community/print"] = [{".id": "*c", "name": "public", "addresses": "0.0.0.0/0"}]
    id = await criar(client)
    for chave in ("dns_aberto", "snmp"):
        assert (await client.post(f"/api/mks/{id}/correcoes/{chave}")).status_code == 200
    seg = (await client.get(f"/api/mks/{id}/seguranca")).json()
    assert not {"dns_aberto", "snmp"} & {a["chave"] for a in seg["achados"]}
    assert {"chave": "dns_aberto"} in seg["corrigidas"] and {"chave": "snmp"} in seg["corrigidas"]


async def test_usuario_de_leitura_da_mk_nunca_e_achado(client, sessao):
    sessao["mk"].menus["/user/print"].append({".id": "*9", "name": "leitor", "group": "full"})
    id = await criar(client, usuario="leitor")
    assert (await client.post("/api/seguranca/verificar", json={"mk_id": id})).status_code == 200
    assert "usuario:leitor" not in {a["chave"] for a in (await client.get(f"/api/mks/{id}/seguranca")).json()["achados"]}
    assert (await client.post(f"/api/mks/{id}/correcoes/usuario:leitor")).status_code == 404
    assert not sessao["mk"].escritas("/remove")


async def test_exportar_bloqueados_mks(client, r, bia):
    a = await criar(client, nome="MK Beta", ip_tunel="10.8.0.3")
    b = await criar(client, nome="MK Alfa", ip_tunel="10.8.0.2")
    base = {"estado": "ok", "achados": [], "pendencias": [], "verificado_em": "2026-12-03T13:00:00+00:00", "erro": None}
    await r.set(f"seg:{a}", json.dumps(base | {"bloqueados": ["77.91.71.30"], "bloqueados_info": [
        {"ip": "77.91.71.30", "comentario": "NodeBeat (ana)", "criado": "2026-12-03 10:00:00"}]}))
    await r.set(f"seg:{b}", json.dumps(base | {"bloqueados": ["179.238.105.35"]}))  # leitura antiga, sem info
    resp = await bia.get("/api/seguranca/bloqueados.csv")  # não-admin também exporta
    assert resp.status_code == 200, resp.text
    linhas = [l.split(";") for l in resp.content.decode("utf-8-sig").splitlines()]
    assert linhas[0] == ["IP", "País", "MK", "Bloqueado por", "Bloqueado em", "Lido em"]
    assert [(l[0], l[2]) for l in linhas[1:]] == [("179.238.105.35", "MK Alfa"), ("77.91.71.30", "MK Beta")]
    assert linhas[1][3:] == ["", "", "03/12/2026 10:00"]
    assert linhas[2][3:] == ["ana", "2026-12-03 10:00:00", "03/12/2026 10:00"]
    pdf = await client.get("/api/seguranca/bloqueados.pdf")
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")


async def test_limpar_e_corrigir_marcam_limpos(client, db, sessao):
    mk = sessao["mk"]
    mk.menus["/user/print"] += [{".id": "*5", "name": "usr_x", "group": "full"}, {".id": "*6", "name": "svc", "group": "full"}]
    id = await criar(client)
    resp = await client.post(f"/api/mks/{id}/limpar", json={"chaves": ["usuario:usr_x"]})
    assert resp.status_code == 200, resp.text
    assert (await client.post(f"/api/mks/{id}/correcoes/usuario:svc")).status_code == 200
    limpos = await store.limpos(db, id)
    assert set(limpos) == {"usuario:usr_x", "usuario:svc"}
    assert (await db.seg_limpos.find_one({"_id": f"{id}:usuario:svc"}))["por"] == "ana"


async def test_evolucao_e_linha_do_tempo(client, bia, db):
    id = await criar(client)
    agora = datetime.now(UTC)
    await db.seg_hist.insert_many([
        {"mk_id": id, "em": agora - timedelta(days=60), "estado": "invadida", "chaves": ["usuario:svc"],
         "entraram": ["usuario:svc"], "sairam": []},
        {"mk_id": id, "em": agora - timedelta(minutes=5), "estado": "ok", "chaves": [], "entraram": [],
         "sairam": ["usuario:svc"]}])
    dias = (await bia.get("/api/seguranca/evolucao?dias=7")).json()["dias"]  # leitura: todo logado
    assert len(dias) == 7 and dias[0]["invadida"] == 1 and dias[-1]["ok"] == 1
    assert (await client.get("/api/seguranca/evolucao?dias=3")).status_code == 422
    linhas = (await bia.get(f"/api/mks/{id}/seguranca/linha-do-tempo")).json()
    assert [l["estado"] for l in linhas] == ["ok", "invadida"] and linhas[0]["sairam"] == ["usuario:svc"]
    assert (await client.get("/api/mks/nao-existe/seguranca/linha-do-tempo")).status_code == 404


async def test_desfazer_correcao_tira_dos_limpos(client, db, sessao):
    id = await criar(client)
    await store.marcar_limpos(db, id, ["agendamento:x"], "ana", datetime.now(UTC))
    await store.set_anterior(db, id, "agendamento:x", {"itens": []})
    sessao["mk"].menus.setdefault("/system/scheduler/print", [])
    await client.delete(f"/api/mks/{id}/correcoes/agendamento:x")
    assert "agendamento:x" not in await store.limpos(db, id)


def falha_ext(mk_id, ip, horas=1, via="ssh"):
    return {"mk_id": mk_id, "recebido_em": datetime.now(UTC) - timedelta(hours=horas), "severidade": "crit",
            "topicos": ["system", "error", "critical"], "tipo": "login_falha", "campos": {},
            "mensagem": f"login failure for user root from {ip} via {via}"}


async def test_atacantes_da_frota_junta_mks_e_soma_sede(client, db):
    a, b = await criar(client, nome="MK A"), await criar(client, nome="MK B", ip_tunel="10.8.0.9")
    await db.eventos.insert_many([falha_ext(a, "203.0.113.5"), falha_ext(b, "203.0.113.5", 2),
                                  falha_ext(a, "203.0.113.6", 30),  # fora das 24 h
                                  falha_ext("eq:x", "203.0.113.5")])  # equipamento, não MK
    agora = datetime.now(UTC)
    await db.ataques_sonicwall.insert_many([
        {"ip": "203.0.113.5", "tipo": "geoip", "n": 3, "quando": agora - timedelta(hours=1)},
        {"ip": "203.0.113.5", "tipo": "geoip", "n": 2, "quando": agora - timedelta(hours=40)}])
    d = (await client.get("/api/seguranca/atacantes")).json()
    assert d["horas"] == 24 and d["truncado"] is False and d["total"] == 1
    [x] = d["linhas"]
    assert x["ip"] == "203.0.113.5" and x["tentativas"] == 2 and x["sede"] == 3
    assert [m["nome"] for m in x["mks"]] == ["MK A", "MK B"]
    d = (await client.get("/api/seguranca/atacantes?horas=168")).json()
    assert {x["ip"]: x["sede"] for x in d["linhas"]} == {"203.0.113.5": 5, "203.0.113.6": 0}


async def test_atacantes_classifica_cliente_e_botnet(client, db):
    a = await criar(client, nome="MK A")
    await db.mks.update_one({"_id": ObjectId(a)}, {"$set": {"ip_publico": "203.0.113.7"}})
    await db.eventos.insert_many([falha_ext(a, "203.0.113.7"), falha_ext(a, "203.0.113.8")])
    await db.ataques_sonicwall.insert_one({"ip": "203.0.113.8", "tipo": "botnet", "n": 1,
                                           "quando": datetime.now(UTC) - timedelta(hours=1)})
    d = (await client.get("/api/seguranca/atacantes")).json()
    c = {x["ip"]: x["classificacao"]["comportamento"] for x in d["linhas"]}
    assert c == {"203.0.113.7": "Cliente validado", "203.0.113.8": "Botnet"}


async def test_atacantes_horas_invalidas_422(client):
    assert (await client.get("/api/seguranca/atacantes?horas=48")).status_code == 422
    assert (await client.get("/api/seguranca/atacantes.csv?horas=720")).status_code == 422


async def test_atacantes_leitura_para_todo_logado_e_csv(bia, client, db):
    a = await criar(client, nome="MK A")
    await db.eventos.insert_many([falha_ext(a, "203.0.113.5"), login_ok(a, "203.0.113.5", dias=0)])
    assert (await bia.get("/api/seguranca/atacantes")).status_code == 200
    resp = await client.get("/api/seguranca/atacantes.csv")
    assert resp.status_code == 200 and resp.headers["content-type"].startswith("text/csv")
    texto = resp.content.decode("utf-8-sig")
    assert "IP;País;Provedor;MKs;Tentativas;Entrou;Usuários;Serviços;Sede;Último" in texto
    assert "203.0.113.5;" in texto and ";MK A;1;sim;admin;ssh, winbox;0;" in texto
