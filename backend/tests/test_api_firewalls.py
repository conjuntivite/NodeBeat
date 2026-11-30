import json

from nodebeat import crypto, store
from tests.test_api_inventario import anon, client, db, doc, r  # noqa: F401  (fixtures)

OUTRO = "aaaaaaaaaaaaaaaaaaaaaaaa"
NOVO = {"nome": "SonicWall sede", "ip": "192.168.88.1", "community": "seg123"}


async def _novo(client, **extra):
    resp = await client.post("/api/firewalls", json=NOVO | extra)
    assert resp.status_code == 201, resp.text
    return resp.json()["id"]


def _community(client, d) -> str:
    return crypto.decrypt(d["community_cifrada"], client._transport.app.state.settings.secret_key)


async def test_exige_login(anon):
    assert (await anon.get("/api/firewalls")).status_code == 401
    assert (await anon.post("/api/firewalls", json=NOVO)).status_code == 401
    assert (await anon.get(f"/api/firewalls/{OUTRO}")).status_code == 401
    assert (await anon.put(f"/api/firewalls/{OUTRO}", json=NOVO)).status_code == 401
    assert (await anon.delete(f"/api/firewalls/{OUTRO}")).status_code == 401


async def test_criar_com_community_cifrada(client, db):
    id = await _novo(client)
    assert _community(client, await store.get_firewall(db, id)) == "seg123"
    id2 = await _novo(client, ip="192.168.88.2", community="")
    assert _community(client, await store.get_firewall(db, id2)) == "public"


async def test_get_nunca_devolve_community(client):
    id = await _novo(client)
    for url in ("/api/firewalls", f"/api/firewalls/{id}"):
        txt = json.dumps((await client.get(url)).json())
        assert "community" not in txt and "seg123" not in txt
    body = (await client.get(f"/api/firewalls/{id}")).json()
    assert body == {"id": id, "nome": "SonicWall sede", "ip": "192.168.88.1",
                    "ultimo_evento": None, "snmp_ok": None, "alertas_abertos": 0}


async def test_put_sem_community_mantem(client, db):
    id = await _novo(client)
    antes = (await store.get_firewall(db, id))["community_cifrada"]
    resp = await client.put(f"/api/firewalls/{id}", json=NOVO | {"nome": "Sede", "community": ""})
    assert resp.status_code == 204
    d = await store.get_firewall(db, id)
    assert d["community_cifrada"] == antes and d["nome"] == "Sede"


async def test_422_ip_invalido(client):
    assert (await client.post("/api/firewalls", json=NOVO | {"ip": "999.1.1.1"})).status_code == 422


async def test_409_ip_repetido(client):
    await _novo(client)
    assert (await client.post("/api/firewalls", json=NOVO | {"nome": "outro"})).status_code == 409


async def test_delete_404(client):
    assert (await client.delete(f"/api/firewalls/{OUTRO}")).status_code == 404
    id = await _novo(client)
    assert (await client.delete(f"/api/firewalls/{id}")).status_code == 204
    assert (await client.get(f"/api/firewalls/{id}")).status_code == 404


async def test_ultimo_evento(client, db):
    from datetime import UTC, datetime
    id = await _novo(client)
    quando = datetime.now(UTC).replace(microsecond=0)
    await store.inserir_eventos_fw(db, [{"fw_id": id, "recebido_em": quando}])
    assert (await client.get(f"/api/firewalls/{id}")).json()["ultimo_evento"] == quando.isoformat()


async def test_api_aparelhos_nome(client, db, r):
    from datetime import UTC, datetime
    id = await _novo(client)
    agora = datetime.now(UTC)
    await store.registrar_aparelhos(db, id, [("192.168.88.52", "00:bc:99:12:34:56"), ("192.168.88.53", "02:00:00:00:00:01")], agora)
    await store.inserir_eventos_fw(db, [{"fw_id": id, "recebido_em": agora, "interno_ip": "192.168.88.52"}])
    por_mac = {a["mac"]: a for a in (await client.get(f"/api/firewalls/{id}/aparelhos")).json()}
    hik = por_mac["00:bc:99:12:34:56"]
    assert hik["nome"].startswith("Hangzhou Hikvision") and hik["nome"].endswith(" · 192.168.88.52")
    assert hik["eventos_24h"] == 1 and por_mac["02:00:00:00:00:01"]["nome"] == "Aparelho · 192.168.88.53"
    url = f"/api/firewalls/{id}/aparelhos/00:bc:99:12:34:56"
    assert (await client.put(url, json={"apelido": "DVR recepção"})).status_code == 204
    assert (await client.put(url, json={"apelido": "x" * 41})).status_code == 422
    assert (await client.put(f"/api/firewalls/{id}/aparelhos/aa:aa:aa:aa:aa:aa", json={"apelido": "x"})).status_code == 404
    lista = (await client.get(f"/api/firewalls/{id}/aparelhos")).json()
    assert {a["nome"] for a in lista} >= {"DVR recepção"}
    await r.set(f"fw:snmp:{id}", "1")
    assert (await client.get(f"/api/firewalls/{id}")).json()["snmp_ok"] is True
