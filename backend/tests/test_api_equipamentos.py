import json

from nodebeat import crypto, store
from tests.test_api_inventario import anon, client, db, doc, r  # noqa: F401  (fixtures)
from tests.test_api_mks import criar

OUTRO = "aaaaaaaaaaaaaaaaaaaaaaaa"
NOVO = {"tipo": "switch", "nome": "SW1", "ip": "10.0.0.5", "local": "sede"}


async def _novo(client, **extra):
    resp = await client.post("/api/equipamentos", json=NOVO | extra)
    assert resp.status_code == 201, resp.text
    return resp.json()["id"]


async def test_exige_login(anon):
    assert (await anon.get("/api/equipamentos")).status_code == 401
    assert (await anon.post("/api/equipamentos", json=NOVO)).status_code == 401
    assert (await anon.get(f"/api/equipamentos/{OUTRO}")).status_code == 401
    assert (await anon.delete(f"/api/equipamentos/{OUTRO}")).status_code == 401


async def test_criar_manual_com_community_padrao_cifrada(client, db):
    id = await _novo(client)
    d = await store.get_equipamento(db, id)
    assert d["origem"] == "manual" and d["local"] == "sede"
    assert crypto.decrypt(d["community_cifrada"], client._transport.app.state.settings.secret_key) == "public"


async def test_get_nunca_devolve_community(client):
    id = await _novo(client, community="segredo123")
    for url in ("/api/equipamentos", f"/api/equipamentos/{id}"):
        txt = json.dumps((await client.get(url)).json())
        assert "community" not in txt and "segredo123" not in txt
    body = (await client.get(f"/api/equipamentos/{id}")).json()
    assert body["local_nome"] == "Sede" and body["uplinks"] == {} and body["estado"] is None


async def test_409_local_ip_repetido(client):
    await _novo(client)
    assert (await client.post("/api/equipamentos", json=NOVO | {"nome": "outro"})).status_code == 409


async def test_422(client):
    for extra in ({"tipo": "router"}, {"ip": "nao-ip"}, {"local": OUTRO}):
        assert (await client.post("/api/equipamentos", json=NOVO | extra)).status_code == 422


async def test_local_mk(client):
    mk = await criar(client)
    id = await _novo(client, local=mk)
    assert (await client.get(f"/api/equipamentos/{id}")).json()["local_nome"] != "Sede"


async def test_lista_com_estado_e_portas(client, r):
    id = await _novo(client)
    await r.set(f"state:eq:{id}", json.dumps({"status": "no_ar", "portas": {"1": {"up": True}, "2": {"up": False}}}))
    (linha,) = (await client.get("/api/equipamentos?tipo=switch")).json()
    assert linha["estado"]["status"] == "no_ar" and (linha["portas_total"], linha["portas_up"]) == (2, 1)


async def test_put_manual_e_409(client):
    a = await _novo(client)
    b = await _novo(client, ip="10.0.0.6")
    assert (await client.put(f"/api/equipamentos/{b}", json={"ip": "10.0.0.5"})).status_code == 409
    assert (await client.put(f"/api/equipamentos/{a}", json={"nome": "X", "ip": "10.0.0.5"})).status_code == 204
    assert (await client.get(f"/api/equipamentos/{a}")).json()["nome"] == "X"


async def test_descoberto_so_nome_e_nao_apaga(client, db, r):
    mk = await criar(client)
    id = await store.upsert_descoberto(db, "switch", mk, "10.9.9.9", "auto")
    assert (await client.put(f"/api/equipamentos/{id}", json={"ip": "10.9.9.8"})).status_code == 422
    assert (await client.put(f"/api/equipamentos/{id}", json={"nome": "Novo"})).status_code == 204
    resp = await client.delete(f"/api/equipamentos/{id}")
    assert resp.status_code == 409 and "some sozinho" in resp.text


async def test_apagar_manual_limpa_historico(client, r):
    id = await _novo(client)
    await r.set(f"state:eq:{id}", "{}")
    assert (await client.delete(f"/api/equipamentos/{id}")).status_code == 204
    assert await r.get(f"state:eq:{id}") is None
    assert (await client.get(f"/api/equipamentos/{id}")).status_code == 404


async def test_eventos_e_historico(client):
    id = await _novo(client)
    assert (await client.get(f"/api/equipamentos/{id}/eventos")).json() == []
    assert (await client.get(f"/api/equipamentos/{id}/historico")).json() == []
    assert (await client.get(f"/api/equipamentos/{OUTRO}/eventos")).status_code == 404


async def test_provedor_herdado_do_local(client, monkeypatch):
    from nodebeat import geoip
    monkeypatch.setattr(geoip, "provedor", {"8.8.4.4": "EXEMPLO NET", "1.1.1.1": "SEDE A", "9.9.9.9": "SEDE B"}.get)
    monkeypatch.setattr(client._transport.app.state.settings, "ips_publicos_sede", ["1.1.1.1", "9.9.9.9", "1.1.1.1"])
    na_mk = await _novo(client, local=await criar(client))
    na_sede = await _novo(client, ip="10.0.0.6")
    assert (await client.get(f"/api/equipamentos/{na_mk}")).json()["provedor"] == "EXEMPLO NET"
    lista = {l["id"]: l["provedor"] for l in (await client.get("/api/equipamentos")).json()}
    assert lista == {na_mk: "EXEMPLO NET", na_sede: "SEDE A / SEDE B"}


async def test_descoberto_fica_sem_provedor(client, db, monkeypatch):
    from nodebeat import geoip
    monkeypatch.setattr(geoip, "provedor", {"8.8.4.4": "EXEMPLO NET"}.get)
    id = await store.upsert_descoberto(db, "switch", await criar(client), "10.0.0.9", "achado")
    assert (await client.get(f"/api/equipamentos/{id}")).json()["provedor"] is None


async def test_ficha_do_switch_pelo_snmp_ou_pelo_unifi(client, r):
    from nodebeat import history
    id = await _novo(client)
    assert (await client.get(f"/api/equipamentos/{id}")).json()["ficha"] is None
    await history.save_eq_state(r, id, {"status": "no_ar", "ficha": {
        "fabricante": "Dell", "modelo": "N1148T-ON", "firmware": "6.4.2.8"}})
    f = (await client.get(f"/api/equipamentos/{id}")).json()["ficha"]
    assert f == {"fabricante": "Dell", "modelo": "N1148T-ON", "firmware": "6.4.2.8", "atualizacao": False}
    # UniFi: o controlador manda (modelo, firmware e o "upgradable")
    await r.set(f"unifi:eq:{id}", json.dumps({"lido_em": "2026-12-03T10:00:00+00:00", "portas": {}, "sistema": {
        "modelo": "US48PRO", "firmware": "7.6.11.17272", "atualizacao": True}}))
    f = (await client.get(f"/api/equipamentos/{id}")).json()["ficha"]
    assert f == {"fabricante": "Ubiquiti", "modelo": "US48PRO", "firmware": "7.6.11.17272", "atualizacao": True}


async def test_aparelhos_do_switch_sem_leitura(client):
    id = await _novo(client)
    resp = await client.get(f"/api/equipamentos/{id}/aparelhos")
    assert resp.status_code == 200
    body = resp.json()
    assert body["lido"] is False and body["aparelhos"] == [] and body["ips_livres"]["motivo"]


async def test_aparelhos_do_switch_monta_e_calcula_ips_livres(client, db):
    redes = client._transport.app.state.settings.sede_redes
    redes.append("192.168.1.0/29")
    try:
        await _monta_e_calcula(client, db)
    finally:
        redes.remove("192.168.1.0/29")


async def _monta_e_calcula(client, db):
    from datetime import UTC, datetime
    id = await _novo(client, ip="192.168.1.1")
    agora = datetime.now(UTC)
    mac = "44:19:b6:00:00:01"
    await store.gravar_aparelhos_switch(db, id, [{"mac": mac, "porta": "0/1", "ip": "192.168.1.4",
                                                 "nome": None, "fabricante": None}], agora)
    fw = await store.inserir_firewall(db, {"nome": "fw", "ip": "192.168.1.6", "arp_base": agora})  # gateway: nunca livre
    await store.registrar_aparelhos(db, fw, [("192.168.1.2", mac)], agora)
    await store.apelidar_aparelho(db, fw, mac, "DVR")
    body = (await client.get(f"/api/equipamentos/{id}/aparelhos")).json()
    assert body["lido"] is True
    [ap] = body["aparelhos"]
    assert ap["nome"] == "DVR" and ap["porta"] == "0/1"
    assert body["ips_livres"]["faixas"] == [{"de": "192.168.1.3", "ate": "192.168.1.3", "n": 1},
                                            {"de": "192.168.1.5", "ate": "192.168.1.5", "n": 1}]


async def test_aparelhos_equipamento_inexistente_404(client):
    assert (await client.get(f"/api/equipamentos/{OUTRO}/aparelhos")).status_code == 404


async def test_aparelhos_uplink_pelo_mac_do_unifi_vizinho(client, db, r):
    from datetime import UTC, datetime
    id = await _novo(client)
    vizinho = await _novo(client, ip="10.0.0.6", nome="Unifi")
    await r.set(f"unifi:eq:{vizinho}", json.dumps({"mac": "02:00:00:00:00:09", "portas": {}}))
    await store.gravar_aparelhos_switch(db, id, [{"mac": "02:00:00:00:00:09", "porta": "0/24", "ip": None,
                                                 "nome": None, "fabricante": None}], datetime.now(UTC))
    body = (await client.get(f"/api/equipamentos/{id}/aparelhos")).json()
    assert body["aparelhos"] == [] and body["uplinks"] == [{"porta": "0/24", "n": 1}]


async def test_aparelhos_switch_de_mk_nao_oferece_o_ip_da_mk(client, db):
    from datetime import UTC, datetime
    mk = await criar(client)
    id = await _novo(client, local=mk, ip="10.9.0.2")
    await store.salvar_inventario(db, mk, {"redes": [{"rede": "10.9.0.0/29", "ip": "10.9.0.1"}]}, datetime.now(UTC))
    body = (await client.get(f"/api/equipamentos/{id}/aparelhos")).json()
    assert body["ips_livres"]["faixas"] == [{"de": "10.9.0.3", "ate": "10.9.0.6", "n": 4}]
