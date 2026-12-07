from datetime import UTC, datetime, timedelta

from nodebeat import store
from nodebeat.atendimentos import PRIORIDADE_ALTA_MK, _criar, reconciliar
from tests.test_api_inventario import anon, client, db, doc, r  # noqa: F401  (fixtures)

AGORA = datetime.now(UTC).replace(microsecond=0)


async def _mk_card(db, chave="m1|mk", tipo="offline", inicio=AGORA - timedelta(minutes=10)):
    """Cria o card como o worker criaria, sem reconciliar (reconciliar fecharia os outros cards do teste)."""
    await _criar(db, mk_id=chave.split("|")[0], mk_nome="BASE - XANXERE", chave=chave, tipo=tipo,
                 detalhe="sem resposta", prioridade="alta" if tipo in PRIORIDADE_ALTA_MK else "normal",
                 aberto_em=inicio, agora=AGORA)
    return str((await db.atendimentos.find_one({"chave": chave}))["_id"])


async def _fw_alerta(db, tipo="botnet", inicio=AGORA - timedelta(minutes=5), numero=True):
    fw = await store.inserir_firewall(db, {"nome": "SonicWall sede", "ip": "192.168.88.1"})
    await store.inserir_alertas_fw(db, fw, [{"tipo": tipo, "chave": f"{tipo}:", "inicio": inicio, "detalhe": "x",
                                             "ip_interno": None, "ip_externo": None}], AGORA)
    a = await db.alertas_fw.find_one({"fw_id": fw})
    if not numero:
        await db.alertas_fw.update_one({"_id": a["_id"]}, {"$unset": {"numero": ""}})
    return fw, str(a["_id"])


async def _lista(client):
    resp = await client.get("/api/atendimentos")
    assert resp.status_code == 200, resp.text
    return resp.json()


async def test_rotas_exigem_login(anon):
    assert (await anon.get("/api/atendimentos")).status_code == 401
    assert (await anon.get("/api/atendimentos/abertos")).status_code == 401
    assert (await anon.post("/api/atendimentos/mk/x/mover", json={"coluna": "atendimento"})).status_code == 401
    assert (await anon.post("/api/atendimentos/mk/x/notas", json={"texto": "a"})).status_code == 401


async def test_lista_junta_mk_e_firewall_alta_primeiro(client, db):
    await _mk_card(db, "m1|cpu_alta", "cpu_alta", AGORA - timedelta(hours=1))
    await _mk_card(db, "m2|mk", "offline")
    fw, aid = await _fw_alerta(db, "config_alterada")
    cards = await _lista(client)
    assert [(c["origem"], c["tipo"], c["prioridade"]) for c in cards] == [
        ("mk", "offline", "alta"), ("mk", "cpu_alta", "normal"), ("firewall", "config_alterada", "normal")]
    f = cards[2]
    assert f.items() >= {"id": aid, "titulo": "SonicWall sede", "coluna": "novo", "atendente": None,
                         "link": "/firewall", "detalhe": "x"}.items()
    assert f["numero"]
    m = cards[0]
    assert m["titulo"] == "BASE - XANXERE" and m["link"] == "/mk/m2" and m["numero"]
    assert (await client.get("/api/atendimentos/abertos")).json() == {"total": 3}


async def test_finalizado_so_ultimas_24h(client, db):
    id = await _mk_card(db)
    await _mk_card(db, "m9|mk")
    await db.atendimentos.update_one({"chave": "m9|mk"}, {"$set": {"coluna": "finalizado",
                                                                    "finalizado_em": AGORA - timedelta(hours=25)}})
    await reconciliar(db, [], AGORA)  # m1 volta: fecha auto agora (m9 já estava finalizado há 25 h)
    cards = await _lista(client)
    assert [(c["id"], c["coluna"], c["fechamento"]) for c in cards] == [(id, "finalizado", "auto")]
    assert cards[0]["duracao_s"] == 600


async def test_mover_para_atendimento_grava_usuario_logado_e_devolver_limpa(client, db):
    id = await _mk_card(db)
    assert (await client.post(f"/api/atendimentos/mk/{id}/mover", json={"coluna": "atendimento"})).status_code == 204
    [c] = await _lista(client)
    assert (c["coluna"], c["atendente"]) == ("atendimento", "ana")
    assert (await client.post(f"/api/atendimentos/mk/{id}/mover", json={"coluna": "novo"})).status_code == 204
    [c] = await _lista(client)
    assert (c["coluna"], c["atendente"]) == ("novo", None)


async def test_finalizar_exige_motivo_e_nota(client, db):
    id = await _mk_card(db)
    url = f"/api/atendimentos/mk/{id}/mover"
    assert (await client.post(url, json={"coluna": "finalizado", "motivo": "esperado"})).status_code == 422
    assert (await client.post(url, json={"coluna": "finalizado", "motivo": "esperado", "nota": "  "})).status_code == 422
    assert (await client.post(url, json={"coluna": "finalizado", "nota": "x"})).status_code == 422
    resp = await client.post(url, json={"coluna": "finalizado", "motivo": "esperado", "nota": "aguardando operadora"})
    assert resp.status_code == 204
    [c] = await _lista(client)
    assert (c["coluna"], c["fechamento"], c["finalizado_por"]) == ("finalizado", "manual", "ana")
    assert [n["texto"] for n in c["notas"]] == ["aguardando operadora"]


async def test_finalizar_duas_vezes_da_409_e_nao_reabre(client, db):
    id = await _mk_card(db)
    url = f"/api/atendimentos/mk/{id}/mover"
    fim = {"coluna": "finalizado", "motivo": "resolvido", "nota": "ok"}
    assert (await client.post(url, json=fim)).status_code == 204
    await db.atendimentos.update_one({}, {"$set": {"finalizado_por": "bia"}})
    assert (await client.post(url, json=fim)).status_code == 409
    assert (await client.post(url, json={"coluna": "atendimento"})).status_code == 409
    assert (await db.atendimentos.find_one())["finalizado_por"] == "bia"


async def test_card_inexistente_404(client):
    url = "/api/atendimentos/{}/aaaaaaaaaaaaaaaaaaaaaaaa/mover"
    for origem in ("mk", "firewall"):
        assert (await client.post(url.format(origem), json={"coluna": "atendimento"})).status_code == 404
    assert (await client.post("/api/atendimentos/mk/xyz/mover", json={"coluna": "atendimento"})).status_code == 404


async def test_mover_card_firewall_usa_o_alerta(client, db):
    fw, aid = await _fw_alerta(db)
    url = f"/api/atendimentos/firewall/{aid}/mover"
    assert (await client.post(url, json={"coluna": "atendimento"})).status_code == 204
    a = await db.alertas_fw.find_one()
    assert a["responsavel"] == "ana"
    [c] = await _lista(client)
    assert (c["coluna"], c["atendente"], c["prioridade"]) == ("atendimento", "ana", "alta")
    resp = await client.post(url, json={"coluna": "finalizado", "motivo": "falso_positivo", "nota": "câmera de teste"})
    assert resp.status_code == 204
    a = await db.alertas_fw.find_one()
    assert a["visto"] is True and a["motivo"] == "falso_positivo" and a["notas"][-1]["texto"] == "câmera de teste"
    [c] = await _lista(client)
    assert (c["coluna"], c["fechamento"], c["finalizado_por"]) == ("finalizado", "manual", "ana")
    assert (await client.post(url, json={"coluna": "atendimento"})).status_code == 409


async def test_alerta_fw_fechado_sozinho_aparece_como_auto(client, db):
    fw, aid = await _fw_alerta(db, "tunel_caiu")
    await store.fechar_alertas_fw(db, fw, "tunel_caiu", AGORA)
    [c] = await _lista(client)
    assert (c["coluna"], c["fechamento"]) == ("finalizado", "auto")


async def test_alerta_fw_antigo_sem_numero(client, db):
    await _fw_alerta(db, numero=False)
    [c] = await _lista(client)
    assert c["numero"] is None


async def test_notas_em_card_mk_e_firewall(client, db):
    id = await _mk_card(db)
    fw, aid = await _fw_alerta(db)
    assert (await client.post(f"/api/atendimentos/mk/{id}/notas", json={"texto": "liguei no síndico"})).status_code == 204
    assert (await client.post(f"/api/atendimentos/firewall/{aid}/notas", json={"texto": "vendo"})).status_code == 204
    notas = {c["origem"]: [n["texto"] for n in c["notas"]] for c in await _lista(client)}
    assert notas == {"mk": ["liguei no síndico"], "firewall": ["vendo"]}
    assert (await client.post("/api/atendimentos/mk/aaaaaaaaaaaaaaaaaaaaaaaa/notas", json={"texto": "x"})).status_code == 404


async def test_status_traz_o_total_de_atendimentos_abertos(client, db):
    await _mk_card(db)
    await _fw_alerta(db)
    assert (await client.get("/api/status")).json()["atendimentos"] == 2
