import json
from datetime import UTC, date, datetime, timedelta

import fakeredis
import httpx
import pytest
from cryptography.fernet import Fernet
from mongomock_motor import AsyncMongoMockClient

from nodebeat import alertas_fw, crypto, sonicos_api, store
from nodebeat.config import Settings

KEY = Fernet.generate_key().decode()
SET = Settings("m", "r", KEY, "https://hook.example", None, "ref.example")
AGORA = datetime(2026, 11, 30, 17, tzinfo=UTC)
A = sonicos_api.CAMINHOS


def transporte(respostas: dict, chamadas: list):
    def h(req: httpx.Request) -> httpx.Response:
        chamadas.append((req.method, req.url.path))
        r = respostas.get((req.method, req.url.path))
        if isinstance(r, Exception):
            raise r
        return r if r is not None else httpx.Response(404)
    return httpx.MockTransport(h)


def base(chamadas, extra=None):
    resp = {("POST", A["auth"]): httpx.Response(200, json={"status": {"success": True}}),
            ("DELETE", A["auth"]): httpx.Response(200, json={}),
            ("GET", A["versao"]): httpx.Response(200, json={"firmware_version": "SonicOS 7.0.1-5145"}),
            ("GET", A["licencas"]): httpx.Response(200, json={"licenses": [
                {"name": "Gateway Anti-Virus", "expiration": "2026-12-29"},
                {"name": "Capture ATP", "expiration": "Never"}]}),
            ("GET", A["usuarios_vpn"]): httpx.Response(200, json={"sessions": [
                {"user_name": "joao", "client_ip": "203.0.113.9", "login_time": "2026-11-30 08:00:00"}]})}
    return transporte(resp | (extra or {}), chamadas)


async def test_consultas_e_formato():
    chamadas = []
    async with httpx.AsyncClient(transport=base(chamadas)) as c:
        s = sonicos_api.Sessao("192.168.88.1", "nodebeat", "x", c)
        await s.entrar()
        try:
            assert await s.versao() == "SonicOS 7.0.1-5145"
            assert await s.licencas() == [{"servico": "Gateway Anti-Virus", "vence_em": date(2026, 12, 29)},
                                          {"servico": "Capture ATP", "vence_em": None}]
            assert await s.usuarios_vpn() == [{"usuario": "joao", "ip": "203.0.113.9", "desde": "2026-11-30 08:00:00"}]
        finally:
            await s.sair()
    assert chamadas[0] == ("POST", A["auth"]) and chamadas[-1] == ("DELETE", A["auth"])


async def test_sessao_sempre_sai():
    chamadas = []
    erro = {("GET", A["licencas"]): httpx.ConnectError("caiu")}
    async with httpx.AsyncClient(transport=base(chamadas, erro)) as c:
        with pytest.raises(sonicos_api.ApiIndisponivel):
            await sonicos_api.consultar("192.168.88.1", "nodebeat", "x", c, lambda s: s.licencas())
    assert chamadas[-1] == ("DELETE", A["auth"])


async def test_401_vira_indisponivel():
    chamadas = []
    async with httpx.AsyncClient(transport=base(chamadas, {("POST", A["auth"]): httpx.Response(401)})) as c:
        with pytest.raises(sonicos_api.ApiIndisponivel, match="Login recusado"):
            await sonicos_api.consultar("192.168.88.1", "nodebeat", "x", c, lambda s: s.versao())
    assert ("DELETE", A["auth"]) not in chamadas


def test_licenca_vencendo_30d():
    agora = AGORA
    lic = [{"servico": "GAV", "vence_em": (agora + timedelta(days=29)).date()},
           {"servico": "IPS", "vence_em": (agora + timedelta(days=40)).date()},
           {"servico": "ATP", "vence_em": None}]
    out = alertas_fw.licencas_vencendo(lic, agora)
    assert [(a["tipo"], a["chave"]) for a in out] == [("licenca_vencendo", "licenca_vencendo:GAV")]
    assert alertas_fw.licencas_vencendo([{"servico": "IPS", "vence_em": (agora + timedelta(days=31)).date()}],
                                        agora) == []
    assert alertas_fw.licencas_vencendo(lic, agora + timedelta(days=1), {"licenca_vencendo:GAV": agora}) == []


@pytest.fixture
def db():
    return AsyncMongoMockClient()["nodebeat"]


@pytest.fixture
def r():
    return fakeredis.FakeAsyncRedis(decode_responses=True)


async def _fw(db, **kw):
    return await store.inserir_firewall(db, {"nome": "fw", "ip": "192.168.88.1",
                                             "community_cifrada": crypto.encrypt("seg", KEY), **kw})


async def test_sem_api_cadastrada_nao_chama(db, r):
    from nodebeat.worker import run_fw_api
    fw = await _fw(db)
    chamadas = []
    async with httpx.AsyncClient(transport=base(chamadas)) as c:
        await run_fw_api(db, r, SET, AGORA, client=c)
    assert chamadas == [] and await r.get(f"fw:api:{fw}") is None


async def test_worker_grava_vpn_licencas_e_motivo(db, r):
    from nodebeat.worker import run_fw_api
    fw = await _fw(db, api_usuario="nodebeat", api_senha_cifrada=crypto.encrypt("x", KEY))
    chamadas = []
    async with httpx.AsyncClient(transport=base(chamadas)) as c:
        await run_fw_api(db, r, SET, AGORA, client=c)
        await run_fw_api(db, r, SET, AGORA + timedelta(minutes=5), client=c)  # licenças só 1x por dia
    assert await r.get(f"fw:api:{fw}") == "ok"
    (u,) = json.loads(await r.get(f"fw:vpn:{fw}"))
    assert u["usuario"] == "joao" and "pais" in u
    d = await store.get_firewall(db, fw)
    assert d["versao"] == "SonicOS 7.0.1-5145" and d["licencas"][0]["vence_em"] == "2026-12-29"
    assert sum(1 for c in chamadas if c == ("GET", A["licencas"])) == 1
    assert await db.alertas_fw.count_documents({"tipo": "licenca_vencendo"}) == 1


async def test_worker_401_grava_motivo(db, r):
    from nodebeat.worker import run_fw_api
    fw = await _fw(db, api_usuario="nodebeat", api_senha_cifrada=crypto.encrypt("x", KEY))
    async with httpx.AsyncClient(transport=base([], {("POST", A["auth"]): httpx.Response(401)})) as c:
        await run_fw_api(db, r, SET, AGORA, client=c)
    assert await r.get(f"fw:api:{fw}") == "Login recusado"


async def test_sessao_usa_a_porta_da_gerencia():
    urls = []
    def h(req: httpx.Request) -> httpx.Response:
        urls.append(str(req.url))
        return httpx.Response(200, json={"status": {"success": True}, "firmware_version": "7.3.4"})
    async with httpx.AsyncClient(transport=httpx.MockTransport(h)) as c:
        await sonicos_api.consultar("192.168.1.1", "nodebeat", "x", c, lambda s: s.versao(), porta=10075)
    assert urls and all(u.startswith("https://192.168.1.1:10075/api/sonicos/") for u in urls)


REGRAS = {"access_rules": [
    {"ipv4": {"name": "My Rule", "from": "WAN", "to": "LAN", "source": {"address": {"host": "198.51.100.9"}}}},
    {"ipv4": {"name": "RECPÇÃO DE ALARMES", "from": "WAN", "source": {"address": {"any": True}}}},
    {"ipv4": {"name": "Saída", "from": "LAN", "source": {"address": {"any": True}}}},
]}


def test_regras_entrada_traduz():
    assert sonicos_api.regras_entrada(REGRAS) == [{"nome": "My Rule", "origens": ["198.51.100.9"]},
                                                  {"nome": "RECPÇÃO DE ALARMES", "origens": None}]


def test_regras_entrada_formatos_estranhos():
    assert sonicos_api.regras_entrada({}) == [] and sonicos_api.regras_entrada([]) == []
    assert sonicos_api.regras_entrada({"access_rules": [
        {"ipv4": {"name": "Sem origem", "from": "WAN"}},
        {"ipv4": {"name": "Objeto", "from": "WAN", "source": {"address": {"name": "Parceiros"}}}},
        {"ipv4": {"name": "Grupo", "from": "WAN", "source": {"address": {"group": "Clientes VPN"}}}},
        "lixo", {"ipv4": None},
    ]}) == [{"nome": "Objeto", "origens": ["Parceiros"]}, {"nome": "Grupo", "origens": ["Clientes VPN"]}]


async def test_sessao_regras_entrada():
    chamadas = []
    extra = {("GET", A["regras"]): httpx.Response(200, json=REGRAS)}
    async with httpx.AsyncClient(transport=base(chamadas, extra)) as c:
        s = sonicos_api.Sessao("192.168.88.1", "nodebeat", "x", c)
        assert [x["nome"] for x in await s.regras_entrada()] == ["My Rule", "RECPÇÃO DE ALARMES"]


async def test_sonicos7_token_e_modo_de_gerenciamento():
    """Como o TZ370 da sede (7.3.4): o login devolve um token e entra "como usuário"; sem start-management
    e sem o token no cabeçalho, toda leitura volta 401."""
    estado = {"gerencia": False}
    chamadas = []

    def h(req: httpx.Request) -> httpx.Response:
        chamadas.append((req.method, req.url.path))
        if (req.method, req.url.path) == ("POST", A["auth"]):
            return httpx.Response(200, json={"status": {"success": True, "info": [
                {"code": "E_OK", "auth_code": "API_AUTH_USER_CAN_MGMT", "bearer_token": "tok1",
                 "message": "Login as a user."}]}})
        if req.headers.get("authorization") != "Bearer tok1":
            return httpx.Response(401)
        if (req.method, req.url.path) == ("POST", A["gerencia"]):
            estado["gerencia"] = True
            return httpx.Response(200, json={"status": {"success": True}})
        if req.method == "DELETE":
            return httpx.Response(200, json={})
        if not estado["gerencia"]:
            return httpx.Response(401)
        return httpx.Response(200, json={"firmware_version": "SonicOS 7.3.4-7015"})
    async with httpx.AsyncClient(transport=httpx.MockTransport(h)) as c:
        assert await sonicos_api.consultar("192.168.1.1", "nodebeat", "x", c, lambda s: s.versao()) == "SonicOS 7.3.4-7015"
    assert chamadas[-1] == ("DELETE", A["auth"])  # sai com o token (senão a sessão fica presa até expirar)


async def test_licencas_com_caminho_que_o_sonicos_recusa_nao_derruba_vpn_e_versao(db, r):
    """No 7.3.4 o caminho das licenças volta 400 ("endpoint incompleto"): VPN e versão seguem gravadas."""
    from nodebeat.worker import run_fw_api
    fw = await _fw(db, api_usuario="nodebeat", api_senha_cifrada=crypto.encrypt("x", KEY))
    ruim = {("GET", A["licencas"]): httpx.Response(400, json={"status": {"success": False}})}
    async with httpx.AsyncClient(transport=base([], ruim)) as c:
        await run_fw_api(db, r, SET, AGORA, client=c)
    assert await r.get(f"fw:api:{fw}") == "ok"
    assert json.loads(await r.get(f"fw:vpn:{fw}"))[0]["usuario"] == "joao"
    assert (await store.get_firewall(db, fw))["versao"] == "SonicOS 7.0.1-5145"


async def test_worker_grava_regras_de_entrada_1x_por_dia_e_falha_nao_derruba(db, r):
    from nodebeat.worker import run_fw_api
    fw = await _fw(db, api_usuario="nodebeat", api_senha_cifrada=crypto.encrypt("x", KEY))
    regras = {("GET", A["regras"]): httpx.Response(200, json={"access_rules": [
        {"ipv4": {"name": "DVR", "from": "WAN", "source": {"address": {"host": "200.1.2.3"}}}}]})}
    chamadas = []
    async with httpx.AsyncClient(transport=base(chamadas, regras)) as c:
        await run_fw_api(db, r, SET, AGORA, client=c)
        await run_fw_api(db, r, SET, AGORA + timedelta(minutes=5), client=c)
    assert (await store.get_firewall(db, fw))["regras_entrada"] == [{"nome": "DVR", "origens": ["200.1.2.3"]}]
    assert sum(1 for x in chamadas if x == ("GET", A["regras"])) == 1
    fw2 = await _fw(db, nome="fw2", api_usuario="nodebeat", api_senha_cifrada=crypto.encrypt("x", KEY))
    async with httpx.AsyncClient(transport=base([], {("GET", A["regras"]): httpx.Response(500)})) as c:
        await run_fw_api(db, r, SET, AGORA, client=c)
    d = await store.get_firewall(db, fw2)
    assert d["versao"] == "SonicOS 7.0.1-5145" and "regras_entrada" not in d  # falhou: não apaga nem inventa


async def test_falha_passageira_nas_licencas_nao_apaga_as_gravadas(db, r):
    from nodebeat.worker import run_fw_api
    fw = await _fw(db, api_usuario="nodebeat", api_senha_cifrada=crypto.encrypt("x", KEY),
                   licencas=[{"servico": "GAV", "vence_em": "2026-12-29"}])
    async with httpx.AsyncClient(transport=base([], {("GET", A["licencas"]): httpx.Response(400)})) as c:
        await run_fw_api(db, r, SET, AGORA, client=c)
    d = await store.get_firewall(db, fw)
    assert d["licencas"] == [{"servico": "GAV", "vence_em": "2026-12-29"}] and d["versao"] == "SonicOS 7.0.1-5145"


async def test_modo_de_gerenciamento_recusado_fecha_a_sessao():
    chamadas = []

    def h(req: httpx.Request) -> httpx.Response:
        chamadas.append((req.method, req.url.path, req.headers.get("authorization")))
        if req.url.path == A["auth"] and req.method == "POST":
            return httpx.Response(200, json={"status": {"info": [{"auth_code": "API_AUTH_USER_CAN_MGMT", "bearer_token": "t"}]}})
        if req.url.path == A["gerencia"]:
            return httpx.Response(403)
        return httpx.Response(200, json={})
    async with httpx.AsyncClient(transport=httpx.MockTransport(h)) as c:
        with pytest.raises(sonicos_api.ApiIndisponivel):
            await sonicos_api.consultar("192.168.1.1", "nodebeat", "x", c, lambda s: s.versao())
    assert chamadas[-1] == ("DELETE", A["auth"], "Bearer t")
