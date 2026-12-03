import asyncio
from datetime import UTC, datetime, timedelta

from nodebeat import api, painel, tv
from tests.test_api_mks import criar
from tests.test_api_painel import anon, client, db, r, falha  # noqa: F401


def login_ok(mk_id, ip):
    return {"mk_id": mk_id, "recebido_em": datetime.now(UTC) - timedelta(minutes=5), "severidade": "info",
            "topicos": ["system", "info", "account"], "tipo": "login",
            "campos": {"usuario": "admin", "ip": ip, "via": "ssh"},
            "mensagem": f"user admin logged in from {ip} via ssh"}


async def test_tv_ataques_so_campos_publicos(anon, client, db):
    mk = await criar(client)
    await db.eventos.insert_one(falha(mk, "203.0.113.1"))  # cursor vazio é recusado: precisa de um evento antes
    c = (await anon.get("/api/tv/ataques")).json()["cursor"]
    await db.eventos.insert_many([falha(mk, "203.0.113.5"), login_ok(mk, "203.0.113.9")])
    j = (await anon.get("/api/tv/ataques", params={"desde": c})).json()
    assert len(j["ataques"]) == 2
    for a in j["ataques"]:
        assert set(a) == set(tv.CAMPOS_ATAQUE)
        assert "usuario" not in a


async def test_tv_ataques_cursor_vazio_refixa(anon, client, db):
    mk = await criar(client)
    await db.eventos.insert_many([falha(mk, "203.0.113.1"), falha(mk, "203.0.113.2")])
    ultimo = await db.eventos.find_one(sort=[("_id", -1)])
    r_ = await anon.get("/api/tv/ataques", params={"desde": ""})
    assert r_.status_code == 200
    assert r_.json() == {"cursor": str(ultimo["_id"]), "ataques": [], "descartados": 0}
    assert (await anon.get("/api/tv/ataques", params={"desde": "xyz"})).status_code == 400
    j = (await anon.get("/api/tv/ataques")).json()
    assert j["ataques"] == [] and "cursor" in j


async def test_tv_tops_campos_publicos(anon, client, db):
    mk = await criar(client)
    await db.eventos.insert_many([falha(mk, "203.0.113.5"), login_ok(mk, "203.0.113.9")])
    assert (await client.get("/api/eventos/painel")).status_code == 200
    j = (await anon.get("/api/tv/tops")).json()
    assert set(j) == {"total", "top_ips", "top_paises", "por_via", "logins_externos", "por_mk"}
    assert j["por_mk"] and all(set(m) == {"nome", "n"} for m in j["por_mk"])
    assert j["logins_externos"]
    for lg in j["logins_externos"]:
        assert set(lg) == set(tv.CAMPOS_LOGIN)
    assert all(set(i) == {"ip", "n", "pais", "pais_nome"} for i in j["top_ips"])


async def test_tv_tops_nao_espera_calculo(anon, monkeypatch):
    chamadas = []
    orig = painel.montar

    def espia(*a, **k):
        chamadas.append(1)
        return orig(*a, **k)

    monkeypatch.setattr(api.painel, "montar", espia)
    rs = await asyncio.gather(*[anon.get("/api/tv/tops") for _ in range(20)])
    assert all(x.status_code == 200 and x.json()["total"] == 0 for x in rs)
    for _ in range(100):  # espera a tarefa em segundo plano terminar
        if chamadas:
            break
        await asyncio.sleep(0.05)
    assert len(chamadas) == 1


async def test_tv_sem_sessao(anon, client):
    assert (await anon.get("/api/tv/ataques")).status_code == 200
    anonimo = (await anon.get("/api/tv/tops"))
    assert anonimo.status_code == 200
    assert (await client.get("/api/tv/tops")).json() == anonimo.json()


def test_tops_publicos_none():
    assert tv.tops_publicos(None) == {"total": 0, "top_ips": [], "top_paises": [], "por_via": {}, "logins_externos": [], "por_mk": []}


def test_juntar_publicos_soma_por_usuario():
    base = {"ip": "203.0.113.9", "mk_nome": "MK", "via": "ssh", "sucesso": True}
    out = tv.juntar_publicos([{**base, "usuario": "a", "n": 2, "quando": "2026-01-01T10:00:00"},
                              {**base, "usuario": "b", "n": 3, "quando": "2026-01-01T11:00:00"},
                              {**base, "sucesso": False, "n": 1, "quando": "2026-01-01T09:00:00"}])
    assert [(g["n"], g["quando"], g["sucesso"]) for g in out] == [
        (1, "2026-01-01T09:00:00", False), (5, "2026-01-01T11:00:00", True)]  # mais antigo primeiro
    assert all("usuario" not in g for g in out)


async def test_tv_ataques_cursor_antigo_limitado(anon, client, db):
    from bson import ObjectId
    mk = await criar(client)
    agora = datetime.now(UTC)
    velho = {**falha(mk, "203.0.113.1"), "_id": ObjectId.from_datetime(agora - timedelta(hours=1))}
    novo = {**falha(mk, "203.0.113.2"), "_id": ObjectId.from_datetime(agora)}
    await db.eventos.insert_many([velho, novo])
    j = (await anon.get("/api/tv/ataques", params={"desde": "0" * 24})).json()
    assert [a["ip"] for a in j["ataques"]] == ["203.0.113.2"]


T1 = datetime(2026, 12, 2, 17, tzinfo=UTC)


def test_ataques_sonicwall_campos_e_juntar():
    docs = [{"ip": "77.91.71.30", "tipo": "botnet", "n": 2, "quando": T1},
            {"ip": "77.91.71.30", "tipo": "botnet", "n": 3, "quando": T1 + timedelta(seconds=10)},
            {"ip": "179.238.105.246", "tipo": "geoip", "n": 1, "quando": T1 - timedelta(seconds=10)}]
    a, b = tv.ataques_sonicwall(docs, pais_de=lambda ip: None)
    assert set(b) == set(tv.CAMPOS_ATAQUE) and b["n"] == 5 and b["mk_nome"] == "Sede" and b["via"] == "botnet"
    assert b["sucesso"] is False and b["quando"] == (T1 + timedelta(seconds=10)).isoformat()
    assert a["ip"] == "179.238.105.246"  # mais antigo primeiro


def test_tops_sonicwall_mesmas_chaves_da_tv():
    assert set(tv.tops_sonicwall([], pais_de=lambda ip: None)) == set(tv.tops_publicos(None))
    t = tv.tops_sonicwall([{"ip": "77.91.71.30", "tipo": "botnet", "n": 4},
                           {"ip": "179.238.105.246", "tipo": "geoip", "n": 6}], pais_de=lambda ip: None)
    assert t["total"] == 10 and t["top_ips"][0] == {"ip": "179.238.105.246", "n": 6, "pais": None,
                                                    "pais_nome": "Desconhecido"}
    assert t["por_via"] == {"geoip": 6, "botnet": 4} and t["por_mk"] == [{"nome": "Sede", "n": 10}]
    assert t["top_paises"] == [{"pais": None, "pais_nome": "Desconhecido", "n": 10}]


def _sw(ip, n=1, quando=None):
    return {"ip": ip, "tipo": "geoip", "n": n, "quando": quando or datetime.now(UTC)}


async def test_tv_sonicwall_ataques_publico_e_cursor(anon, db):
    await db.ataques_sonicwall.insert_one(_sw("179.238.105.246"))
    j = (await anon.get("/api/tv/sonicwall/ataques")).json()
    assert j["ataques"] == [] and j["cursor"]
    await db.ataques_sonicwall.insert_one(_sw("77.91.71.30", 3))
    j2 = (await anon.get("/api/tv/sonicwall/ataques", params={"desde": j["cursor"]})).json()
    [a] = j2["ataques"]
    assert set(a) == set(tv.CAMPOS_ATAQUE) and a["ip"] == "77.91.71.30" and a["n"] == 3
    assert j2["cursor"] != j["cursor"] and j2["descartados"] == 0
    assert (await anon.get("/api/tv/sonicwall/ataques", params={"desde": "xyz"})).status_code == 400


async def test_tv_sonicwall_tops_24h(anon, db):
    await db.ataques_sonicwall.insert_many([_sw("77.91.71.30", 2), _sw("77.91.71.30", 3),
                                            _sw("179.238.105.246", 9, datetime.now(UTC) - timedelta(hours=25))])
    j = (await anon.get("/api/tv/sonicwall/tops")).json()
    assert j["total"] == 5 and j["top_ips"][0]["ip"] == "77.91.71.30"
