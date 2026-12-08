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
    assert body.items() >= {"id": id, "nome": "SonicWall sede", "ip": "192.168.88.1",
                            "ultimo_evento": None, "snmp_ok": None, "alertas_abertos": 0}.items()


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
    assert hik["eventos_24h"] == 1 and por_mac["02:00:00:00:00:01"]["nome"] == "MAC aleatório · 192.168.88.53"
    assert (hik["tipo"], hik["tipo_provavel"]) == ("Câmera", False)
    assert por_mac["02:00:00:00:00:01"]["tipo"] == "MAC aleatório"
    assert hik["visto_primeiro"] == hik["visto_ultimo"]
    url = f"/api/firewalls/{id}/aparelhos/00:bc:99:12:34:56"
    assert (await client.put(url, json={"apelido": "DVR recepção"})).status_code == 204
    assert (await client.put(url, json={"apelido": "x" * 41})).status_code == 422
    assert (await client.put(f"/api/firewalls/{id}/aparelhos/aa:aa:aa:aa:aa:aa", json={"apelido": "x"})).status_code == 404
    lista = (await client.get(f"/api/firewalls/{id}/aparelhos")).json()
    assert {a["nome"] for a in lista} >= {"DVR recepção"}
    await r.set(f"fw:snmp:{id}", "1")
    assert (await client.get(f"/api/firewalls/{id}")).json()["snmp_ok"] is True


async def _alertas(client, db, *tipos):
    from datetime import UTC, datetime
    id = await _novo(client)
    agora = datetime.now(UTC).replace(microsecond=0)  # o BSON guarda milissegundos
    await store.inserir_alertas_fw(db, id, [{"tipo": t, "chave": f"{t}:", "inicio": agora, "detalhe": "x",
                                             "ip_interno": None, "ip_externo": None} for t in tipos], agora)
    return id, (await client.get(f"/api/firewalls/{id}/alertas?abertos=1")).json(), agora


async def test_alertas_encerrar_e_status(client, db):
    id, abertos, agora = await _alertas(client, db, "botnet", "malware", "config_alterada")
    assert len(abertos) == 3 and abertos[0]["inicio"] == agora.isoformat()
    base = f"/api/firewalls/{id}/alertas/{abertos[0]['id']}"
    assert (await client.post(f"{base}/encerrar", json={"motivo": "resolvido"})).status_code == 204
    assert len((await client.get(f"/api/firewalls/{id}/alertas?abertos=1")).json()) == 2
    assert len((await client.get(f"/api/firewalls/{id}/alertas")).json()) == 3
    [enc] = (await client.get(f"/api/firewalls/{id}/alertas?situacao=encerrados")).json()
    assert enc["id"] == abertos[0]["id"] and enc["encerrado_por"] == "ana" and enc["motivo"] == "resolvido"
    assert enc["encerrado_em"] and enc["visto"] is True
    assert len((await client.get(f"/api/firewalls/{id}/alertas?situacao=abertos")).json()) == 2
    assert (await client.get("/api/status")).json()["alertas_fw"] == 2
    assert (await client.get(f"/api/firewalls/{id}")).json()["alertas_abertos"] == 2
    # encerrado não reabre nem encerra de novo
    assert (await client.post(f"{base}/encerrar", json={"motivo": "esperado"})).status_code == 409


async def test_reconhecer_assumir_e_anotar(client, db):
    id, [a], _ = await _alertas(client, db, "botnet")
    base = f"/api/firewalls/{id}/alertas/{a['id']}"
    assert (await client.post(f"{base}/reconhecer")).status_code == 204
    [x] = (await client.get(f"/api/firewalls/{id}/alertas?abertos=1")).json()
    assert x["reconhecido_por"] == "ana" and x["reconhecido_em"]
    primeiro = x["reconhecido_em"]
    assert (await client.post(f"{base}/reconhecer")).status_code == 204  # o 1º reconhecimento fica
    assert (await client.put(f"{base}/responsavel", json={"assumir": True})).status_code == 204
    assert (await client.post(f"{base}/notas", json={"texto": "  é a câmera do 2º andar  "})).status_code == 204
    [x] = (await client.get(f"/api/firewalls/{id}/alertas?abertos=1")).json()
    assert x["reconhecido_em"] == primeiro and x["responsavel"] == "ana"
    assert [(n["usuario"], n["texto"]) for n in x["notas"]] == [("ana", "é a câmera do 2º andar")]
    assert (await client.put(f"{base}/responsavel", json={"assumir": False})).status_code == 204
    [x] = (await client.get(f"/api/firewalls/{id}/alertas?abertos=1")).json()
    assert x["responsavel"] is None


async def test_assumir_encerrar_reconhece_junto(client, db):
    id, [a, b], _ = await _alertas(client, db, "botnet", "malware")
    assert (await client.put(f"/api/firewalls/{id}/alertas/{a['id']}/responsavel", json={"assumir": True})).status_code == 204
    assert (await client.post(f"/api/firewalls/{id}/alertas/{b['id']}/encerrar",
                              json={"motivo": "falso_positivo"})).status_code == 204
    todos = {x["id"]: x for x in (await client.get(f"/api/firewalls/{id}/alertas")).json()}
    assert todos[a["id"]]["reconhecido_por"] == "ana" and todos[b["id"]]["reconhecido_por"] == "ana"


async def test_encerrar_valida_motivo_e_nota(client, db):
    id, [a], _ = await _alertas(client, db, "botnet")
    base = f"/api/firewalls/{id}/alertas/{a['id']}"
    assert (await client.post(f"{base}/encerrar", json={"motivo": "sei_la"})).status_code == 422
    assert (await client.post(f"{base}/encerrar", json={"motivo": "outro"})).status_code == 422
    assert (await client.post(f"{base}/encerrar", json={"motivo": "outro", "nota": "   "})).status_code == 422
    assert (await client.post(f"{base}/notas", json={"texto": "x" * 501})).status_code == 422
    assert (await client.post(f"{base}/notas", json={"texto": " "})).status_code == 422
    assert (await client.post(f"{base}/encerrar", json={"motivo": "outro", "nota": "teste do técnico"})).status_code == 204
    [x] = (await client.get(f"/api/firewalls/{id}/alertas?situacao=encerrados")).json()
    assert x["motivo"] == "outro" and [n["texto"] for n in x["notas"]] == ["teste do técnico"]


async def test_acoes_404(client):
    id = await _novo(client)
    for metodo, rota, corpo in (("post", "reconhecer", None), ("put", "responsavel", {"assumir": True}),
                                ("post", "notas", {"texto": "x"}), ("post", "encerrar", {"motivo": "resolvido"})):
        for aid in (OUTRO, "nao-e-id"):
            resp = await getattr(client, metodo)(f"/api/firewalls/{id}/alertas/{aid}/{rota}",
                                                 **({"json": corpo} if corpo else {}))
            assert resp.status_code == 404, (rota, aid)


async def test_tempos_mediana_ate_reconhecer_e_encerrar(client, db):
    from datetime import UTC, datetime, timedelta
    id = await _novo(client)
    agora = datetime.now(UTC)
    base = {"fw_id": id, "evento": "seguranca", "tipo": "botnet", "chave": "botnet:", "detalhe": "x", "fim": None}
    await db.alertas_fw.insert_many([
        base | {"em": agora - timedelta(hours=5), "visto": True, "reconhecido_em": agora - timedelta(hours=5) + timedelta(minutes=10),
                "encerrado_em": agora - timedelta(hours=3)},
        base | {"em": agora - timedelta(hours=4), "visto": True, "reconhecido_em": agora - timedelta(hours=4) + timedelta(minutes=30),
                "encerrado_em": agora - timedelta(hours=3)},
        base | {"em": agora - timedelta(hours=2), "visto": False, "reconhecido_em": agora - timedelta(hours=2) + timedelta(minutes=20)},
        base | {"em": agora - timedelta(hours=1), "visto": False},  # nem reconhecido
        base | {"em": agora - timedelta(days=40), "visto": True, "reconhecido_em": agora - timedelta(days=39),
                "encerrado_em": agora - timedelta(days=39)},  # fora dos 30 dias
    ])
    d = (await client.get(f"/api/firewalls/{id}/alertas/tempos")).json()
    assert d == {"dias": 30, "alertas": 4, "reconhecidos": 3, "encerrados": 2, "abertos_sem_reconhecer": 1,
                 "mediana_reconhecer_min": 20, "mediana_encerrar_min": 90}


async def test_eventos_filtra_por_tipo_e_ip(client, db):
    from datetime import UTC, datetime, timedelta
    id = await _novo(client)
    agora = datetime.now(UTC).replace(microsecond=0)
    await store.registrar_aparelhos(db, id, [("192.168.88.52", "00:bc:99:12:34:56")], agora)
    await store.apelidar_aparelho(db, id, "00:bc:99:12:34:56", "DVR recepção")
    await store.inserir_eventos_fw(db, [
        {"fw_id": id, "recebido_em": agora - timedelta(minutes=2), "tipo": "botnet", "interno_ip": "192.168.88.52"},
        {"fw_id": id, "recebido_em": agora - timedelta(minutes=1), "tipo": "ips", "interno_ip": "192.168.88.31"},
        {"fw_id": id, "recebido_em": agora, "tipo": None, "interno_ip": "192.168.88.52", "bruto": "x"}])
    todos = (await client.get(f"/api/firewalls/{id}/eventos")).json()
    assert [e["tipo"] for e in todos] == ["ips", "botnet"]  # mais recente primeiro; sem os não classificados
    assert todos[1]["nome"] == "DVR recepção" and todos[0]["nome"] == "192.168.88.31"
    assert [e["tipo"] for e in (await client.get(f"/api/firewalls/{id}/eventos?tipo=botnet")).json()] == ["botnet"]
    assert [e["tipo"] for e in (await client.get(f"/api/firewalls/{id}/eventos?ip=192.168.88.31")).json()] == ["ips"]


async def test_saude(client, db, r):
    import json as _json
    from datetime import UTC, datetime, timedelta
    id = await _novo(client)
    agora = datetime.now(UTC).replace(microsecond=0)
    for i, rx in enumerate((1000, 61000)):
        await db.fw_amostras.insert_one({"fw_id": id, "em": agora - timedelta(minutes=1 - i), "cpu": 20 + i,
                                         "ram": 40, "conexoes": 500, "conexoes_max": 1000,
                                         "interfaces": [{"nome": "X1", "up": True, "rx_bytes": rx, "tx_bytes": 0}]})
    await r.set(f"fw:tuneis:{id}", _json.dumps([{"peer": "198.51.100.7", "nome": "Filial"}]))
    conflito = {"ip": "192.168.1.9", "macs": ["00:00:00:00:00:0a", "00:00:00:00:00:0b"], "visto_em": agora.isoformat()}
    await r.set(f"fw:conflitos:{id}", _json.dumps([conflito]))
    s = (await client.get(f"/api/firewalls/{id}/saude?horas=24")).json()
    assert s["atual"]["cpu"] == 21 and len(s["serie"]) == 2
    assert s["interfaces"][0]["nome"] == "X1" and s["interfaces"][0]["serie"][0]["rx_bps"] == 8000.0
    assert s["tuneis"] == [{"peer": "198.51.100.7", "nome": "Filial"}]
    assert s["conflitos_ip"] == [conflito]
    vazio = (await client.get(f"/api/firewalls/{await _novo(client, ip='192.168.88.9')}/saude")).json()
    assert vazio == {"atual": None, "serie": [], "interfaces": [], "tuneis": [], "conflitos_ip": []}


async def test_get_nunca_devolve_senha_api(client, db, r):
    import json as _json
    id = await _novo(client, api_usuario="nodebeat", api_senha="SenhaApi123")
    d = await store.get_firewall(db, id)
    assert crypto.decrypt(d["api_senha_cifrada"], client._transport.app.state.settings.secret_key) == "SenhaApi123"
    for url in ("/api/firewalls", f"/api/firewalls/{id}"):
        txt = _json.dumps((await client.get(url)).json())
        assert "SenhaApi123" not in txt and "api_senha" not in txt
    body = (await client.get(f"/api/firewalls/{id}")).json()
    assert body["api_usuario"] == "nodebeat" and body["api"] is None and body["licencas"] == []
    await r.set(f"fw:api:{id}", "Login recusado")
    assert (await client.get(f"/api/firewalls/{id}")).json()["api"] == "Login recusado"
    # PUT com senha vazia mantém; remover_api apaga
    assert (await client.put(f"/api/firewalls/{id}", json=NOVO | {"api_usuario": "nodebeat"})).status_code == 204
    assert (await store.get_firewall(db, id))["api_senha_cifrada"] == d["api_senha_cifrada"]
    assert (await client.put(f"/api/firewalls/{id}", json=NOVO | {"remover_api": True})).status_code == 204
    d2 = await store.get_firewall(db, id)
    assert not d2.get("api_usuario") and not d2.get("api_senha_cifrada")


async def test_porta_da_api(client, db):
    id = await _novo(client)
    assert (await client.get(f"/api/firewalls/{id}")).json()["api_porta"] == 443
    assert (await client.put(f"/api/firewalls/{id}", json=NOVO | {"api_porta": 10075})).status_code == 204
    assert (await client.get(f"/api/firewalls/{id}")).json()["api_porta"] == 10075
    assert (await client.put(f"/api/firewalls/{id}", json=NOVO | {"api_porta": 70000})).status_code == 422


async def test_vpn(client, r):
    import json as _json
    id = await _novo(client)
    assert (await client.get(f"/api/firewalls/{id}/vpn")).json() == []
    await r.set(f"fw:vpn:{id}", _json.dumps([{"usuario": "joao", "ip": "203.0.113.9", "desde": None, "pais": "US"}]))
    assert (await client.get(f"/api/firewalls/{id}/vpn")).json()[0]["usuario"] == "joao"


async def test_apagar_firewall_limpa_alertas_e_dados(client, db, r):
    from datetime import UTC, datetime
    id = await _novo(client)
    agora = datetime.now(UTC)
    await store.inserir_alertas_fw(db, id, [{"tipo": "botnet", "chave": "botnet:", "inicio": agora, "detalhe": "x",
                                             "ip_interno": None, "ip_externo": None}], agora)
    await store.registrar_aparelhos(db, id, [("192.168.88.52", "aa:bb:cc:01:02:03")], agora)
    await r.set(f"fw:snmp:{id}", "1")
    assert (await client.delete(f"/api/firewalls/{id}")).status_code == 204
    assert (await client.get("/api/status")).json()["alertas_fw"] == 0
    assert await db.aparelhos.count_documents({"fw_id": id}) == 0 and await r.get(f"fw:snmp:{id}") is None


# --- portas de entrada ---
def _ent(fw, porta, resultado, ip_ext, n, *, ip_int="192.168.1.104", regra="RECPÇÃO DE ALARMES", horas=0.02,
         ip_pub="203.0.113.150"):
    from datetime import UTC, datetime, timedelta
    return {"fw_id": fw, "quando": datetime.now(UTC) - timedelta(hours=horas), "proto": "tcp", "porta": porta,
            "ip_publico": ip_pub, "ip_interno": ip_int, "porta_interna": porta, "ip_externo": ip_ext,
            "regra": regra, "resultado": resultado, "n": n, "bytes": n * 10}


async def test_portas_resumo_e_ordem(client, db):
    fw = await _novo(client)
    await db.entradas_fw.insert_many([
        _ent(fw, 9009, "conectou", "179.238.105.35", 20), _ent(fw, 9009, "conectou", "179.238.105.36", 10),
        *[_ent(fw, 9009, "bloqueado", f"179.238.106.{i}", n) for i, n in enumerate((20, 20, 10))],
        _ent(fw, 8811, "conectou", "8.8.4.4", 45, ip_int="192.168.60.11", regra="My Rule"),
        _ent(fw, 9009, "conectou", "8.8.8.8", 99, horas=30),  # fora das 24 h
    ])
    j = (await client.get(f"/api/firewalls/{fw}/portas")).json()
    assert [p["porta"] for p in j["portas"]] == [9009, 8811]
    assert j["resumo"] == {"portas": 2, "conectou": 75, "sem_resposta": 0, "bloqueado": 50, "origens": 6}
    p = j["portas"][0]
    assert (p["proto"], p["conectou"], p["bloqueado"], p["origens"], p["bytes"]) == ("tcp", 30, 50, 5, 800)
    assert p["destinos"] == [{"ip_interno": "192.168.1.104", "porta_interna": 9009, "regra": "RECPÇÃO DE ALARMES",
                              "proprio_fw": False}]
    assert p["liberado_para"] is None and isinstance(p["paises"], list) and len(p["paises"]) <= 3


async def test_portas_proprio_firewall(client, db):
    fw = await _novo(client)
    await db.entradas_fw.insert_one(_ent(fw, 4433, "bloqueado", "77.91.71.30", 3, ip_int="203.0.113.123",
                                         ip_pub="203.0.113.123", regra="Default Access Rule"))
    [p] = (await client.get(f"/api/firewalls/{fw}/portas")).json()["portas"]
    assert p["destinos"][0]["proprio_fw"] is True


async def test_origens_da_porta(client, db):
    fw = await _novo(client)
    outro = await _novo(client, ip="192.168.88.9")
    await db.entradas_fw.insert_many([
        _ent(fw, 9009, "conectou", "179.238.105.35", 2, horas=2), _ent(fw, 9009, "bloqueado", "179.238.105.35", 5),
        _ent(fw, 9009, "conectou", "8.8.4.4", 1), _ent(outro, 9009, "conectou", "8.8.8.8", 9),
    ])
    j = (await client.get(f"/api/firewalls/{fw}/portas/tcp/9009")).json()
    assert [o["ip_externo"] for o in j] == ["179.238.105.35", "8.8.4.4"]
    assert (j[0]["conectou"], j[0]["bloqueado"], j[0]["sem_resposta"]) == (2, 5, 0)
    assert j[0]["ultimo"] > j[1]["ultimo"] or j[0]["ultimo"]  # ISO presente
    assert "pais" in j[0]
    assert (await client.get(f"/api/firewalls/{fw}/portas/tcp/9009?horas=169")).status_code == 422
    assert (await client.get(f"/api/firewalls/{fw}/portas?horas=0")).status_code == 422


async def test_origens_limite_500(client, db):
    fw = await _novo(client)
    await db.entradas_fw.insert_many([_ent(fw, 9009, "bloqueado", f"179.{238 + i // 250}.{i % 250}.1", 1)
                                      for i in range(501)])
    assert len((await client.get(f"/api/firewalls/{fw}/portas/tcp/9009")).json()) == 500


async def test_apagar_fw_apaga_entradas(client, db):
    fw = await _novo(client)
    await db.entradas_fw.insert_one(_ent(fw, 9009, "conectou", "8.8.4.4", 1))
    assert (await client.delete(f"/api/firewalls/{fw}")).status_code == 204
    assert await db.entradas_fw.count_documents({}) == 0


async def test_portas_liberado_para(client, db):
    from bson import ObjectId
    fw = await _novo(client)
    await db.entradas_fw.insert_many([_ent(fw, 8811, "conectou", "8.8.4.4", 1, regra="My Rule"),
                                      _ent(fw, 9009, "conectou", "8.8.4.4", 1),
                                      _ent(fw, 3000, "conectou", "8.8.4.4", 1, regra="Sem leitura")])
    await db.firewalls.update_one({"_id": ObjectId(fw)}, {"$set": {"regras_entrada": [
        {"nome": "My Rule", "origens": ["198.51.100.9"]}, {"nome": "RECPÇÃO DE ALARMES", "origens": None}]}})
    lib = {p["porta"]: p["liberado_para"] for p in (await client.get(f"/api/firewalls/{fw}/portas")).json()["portas"]}
    assert lib == {8811: ["198.51.100.9"], 9009: ["qualquer"], 3000: None}


async def test_exportar_bloqueados_fw(client, db):
    from datetime import UTC, datetime, timedelta
    fw = await _novo(client)
    agora = datetime.now(UTC)
    await db.ataques_sonicwall.insert_many([
        {"ip": "179.238.105.35", "tipo": "geoip", "n": 3, "quando": agora - timedelta(hours=2)},
        {"ip": "179.238.105.35", "tipo": "geoip", "n": 2, "quando": agora - timedelta(minutes=5)},
        {"ip": "77.91.71.30", "tipo": "botnet", "n": 1, "quando": agora - timedelta(minutes=1)},
        {"ip": "77.91.71.31", "tipo": "botnet", "n": 9, "quando": agora - timedelta(hours=30)}])  # fora das 24 h
    await db.entradas_fw.insert_many([
        _ent(fw, 9009, "bloqueado", "179.238.105.35", 1), _ent(fw, 4433, "bloqueado", "179.238.105.35", 4),
        _ent(fw, 8811, "conectou", "77.91.71.30", 1)])  # conectou não é porta atacada
    resp = await client.get(f"/api/firewalls/{fw}/bloqueados.csv?horas=24")
    assert resp.status_code == 200, resp.text
    assert resp.headers["content-type"].startswith("text/csv")
    assert "attachment" in resp.headers["content-disposition"]
    linhas = [l.split(";") for l in resp.content.decode("utf-8-sig").splitlines()]
    assert linhas[0] == ["IP", "País", "Tipo", "Tentativas", "Primeira vez", "Última vez", "Portas atacadas",
                         "Ação sugerida"]
    assert [l[0] for l in linhas[1:]] == ["179.238.105.35", "77.91.71.30"]  # mais tentativas primeiro
    assert linhas[1][2:4] == ["GEO-IP", "5"] and linhas[1][6] == "tcp/4433, tcp/9009"
    assert linhas[2][2:4] == ["BOTNET", "1"] and linhas[2][6] == "" and linhas[2][7] == "Bloqueio pelo SonicWall"
    assert len(linhas[1][4]) == len("03/12/2026 14:00")
    pdf = await client.get(f"/api/firewalls/{fw}/bloqueados.pdf?horas=720")
    assert pdf.status_code == 200 and pdf.headers["content-type"] == "application/pdf"
    assert pdf.content.startswith(b"%PDF")
    assert (await client.get(f"/api/firewalls/{fw}/bloqueados.csv?horas=721")).status_code == 422
    assert (await client.get(f"/api/firewalls/{fw}/bloqueados.xls")).status_code in (404, 422)


async def test_exportar_bloqueados_fw_exige_login(anon):
    assert (await anon.get(f"/api/firewalls/{OUTRO}/bloqueados.csv")).status_code == 401
    assert (await anon.get(f"/api/firewalls/{OUTRO}/barrados")).status_code == 401


async def test_barrados_classifica_cada_ip(client, db):
    from datetime import UTC, datetime, timedelta
    fw = await _novo(client)
    await db.mks.insert_one({"nome": "MK C", "ip_publico": "203.0.113.70"})
    agora = datetime.now(UTC)
    await db.ataques_sonicwall.insert_many([
        {"ip": "77.91.71.30", "tipo": "botnet", "n": 1, "quando": agora - timedelta(minutes=1)},
        {"ip": "45.0.0.1", "tipo": "geoip", "n": 1, "quando": agora - timedelta(minutes=3)},
        {"ip": "45.0.0.2", "tipo": "geoip", "n": 2, "quando": agora - timedelta(minutes=4)},
        {"ip": "203.0.113.70", "tipo": "botnet", "n": 1, "quando": agora - timedelta(minutes=2)}])
    await db.entradas_fw.insert_many([_ent(fw, p, "bloqueado", "45.0.0.1", 1) for p in range(1000, 1010)])
    resp = await client.get(f"/api/firewalls/{fw}/barrados?horas=24")
    assert resp.status_code == 200, resp.text
    d = resp.json()
    c = {x["ip"]: x["classificacao"] and x["classificacao"]["comportamento"] for x in d["ips"]}
    assert c == {"77.91.71.30": "Botnet", "45.0.0.1": "Possível port scan", "45.0.0.2": None,
                 "203.0.113.70": "Cliente validado"}  # 45.0.0.2 sem portas: nem port scan nem mesma porta
    x = next(x for x in d["ips"] if x["ip"] == "45.0.0.1")
    assert len(x["portas"]) == 10 and x["n"] == 1 and x["tipos"] == ["geoip"]
    janelas = await store.janelas_sonicwall(db, agora - timedelta(hours=1))
    assert sorted((j["ip"], j["n"]) for j in janelas) == [("203.0.113.70", 1), ("45.0.0.1", 1), ("45.0.0.2", 2),
                                                          ("77.91.71.30", 1)]
    assert all(j["quando"].minute % 10 == 0 and j["quando"].tzinfo for j in janelas)
    assert (await client.get(f"/api/firewalls/{fw}/barrados?horas=48")).status_code == 422


async def test_lista_traz_a_ficha_do_snmp(client, r):
    id = await _novo(client)
    assert (await client.get("/api/firewalls")).json()[0]["ficha"] is None
    await r.set(f"fw:ficha:{id}", json.dumps({"fabricante": "SonicWall", "modelo": "TZ 370"}))
    assert (await client.get("/api/firewalls")).json()[0]["ficha"] == {"fabricante": "SonicWall", "modelo": "TZ 370"}


async def test_ficha_corrompida_no_redis_nao_quebra_a_lista(client, r):
    id = await _novo(client)
    await r.set(f"fw:ficha:{id}", "{nao json")
    resp = await client.get("/api/firewalls")
    assert resp.status_code == 200 and resp.json()[0]["ficha"] is None
