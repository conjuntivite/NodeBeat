from datetime import UTC, datetime, timedelta

from nodebeat import history, store
from nodebeat.atendimentos import abrir_seguranca, ativos_aparelhos, listar, reconciliar
from nodebeat.rules import AlertEngine, Ativo, EqObs, EqRef, Event, MkRef, MkState, Observation
from nodebeat.worker import run_cycle
from tests.test_worker import SET, T0, ciclos, db, doc, fetch_fail, fetch_ok, r, sim_no  # noqa: F401
from tests.test_worker_backups import SUSPEITO, _enviar_que_escreve, _fazer, _ontem


def ativo(chave, tipo, inicio=T0):
    return Ativo(chave, MkRef(chave.split("|")[0], "MK 1"), tipo, "det", inicio)


async def test_ativo_novo_abre_card_em_novo(db):
    await reconciliar(db, [ativo("m1|mk", "offline")], T0)
    c = await db.atendimentos.find_one()
    assert (c["coluna"], c["prioridade"], c["numero"]) == ("novo", "alta", "2026/01/01/001")
    assert (c["mk_id"], c["mk_nome"], c["tipo"], c["detalhe"]) == ("m1", "MK 1", "offline", "det")


async def test_numero_segue_a_sequencia_do_dia(db):
    await reconciliar(db, [ativo("m1|mk", "offline"), ativo("m2|mk", "vpn_caiu")], T0)
    assert sorted([c["numero"] async for c in db.atendimentos.find()]) == ["2026/01/01/001", "2026/01/01/002"]


async def test_erro_de_acesso_e_alerta_amarelo_sao_prioridade_normal(db):
    await reconciliar(db, [ativo("m1|mk", "erro_acesso"), ativo("m1|cpu_alta", "cpu_alta")], T0)
    assert {c["prioridade"] async for c in db.atendimentos.find()} == {"normal"}


async def test_mesmo_ativo_nao_duplica_e_troca_de_tipo_atualiza_sem_mudar_coluna(db):
    await reconciliar(db, [ativo("m1|mk", "vpn_caiu")], T0)
    await db.atendimentos.update_one({}, {"$set": {"coluna": "atendimento", "atendente": "ana"}})
    await reconciliar(db, [ativo("m1|mk", "erro_acesso")], T0 + timedelta(minutes=1))
    assert await db.atendimentos.count_documents({}) == 1
    c = await db.atendimentos.find_one()
    assert (c["tipo"], c["prioridade"], c["coluna"], c["atendente"]) == ("erro_acesso", "normal", "atendimento", "ana")


async def test_ativo_que_sumiu_fecha_auto_em_qualquer_coluna(db):
    await reconciliar(db, [ativo("m1|mk", "offline"), ativo("m2|cpu_alta", "cpu_alta")], T0)
    await db.atendimentos.update_one({"chave": "m1|mk"}, {"$set": {"coluna": "atendimento"}})
    await reconciliar(db, [], T0 + timedelta(minutes=5))
    assert {(c["coluna"], c["fechamento"]) async for c in db.atendimentos.find()} == {("finalizado", "auto")}
    assert all([c["finalizado_em"] async for c in db.atendimentos.find()])


async def test_paralela_fechada_pela_queda_da_mk_ganha_nota(db):
    await reconciliar(db, [ativo("m1|cpu_alta", "cpu_alta")], T0)
    await reconciliar(db, [ativo("m1|mk", "offline", T0 + timedelta(minutes=3))], T0 + timedelta(minutes=3))
    cpu = await db.atendimentos.find_one({"chave": "m1|cpu_alta"})
    assert cpu["coluna"] == "finalizado"
    assert [n["texto"] for n in cpu["notas"]] == ["a MK inteira caiu"]


async def test_fechado_a_mao_com_erro_ativo_nao_reabre(db):
    a = ativo("m1|mk", "offline")
    await reconciliar(db, [a], T0)
    await db.atendimentos.update_one({}, {"$set": {"coluna": "finalizado", "fechamento": "manual"}})
    await reconciliar(db, [a], T0 + timedelta(minutes=5))
    assert await db.atendimentos.count_documents({}) == 1
    assert (await db.atendimentos.find_one())["fechamento"] == "manual"


async def test_nova_queda_depois_do_retorno_abre_outro(db):
    await reconciliar(db, [ativo("m1|mk", "offline")], T0)
    await reconciliar(db, [], T0 + timedelta(minutes=5))
    await reconciliar(db, [ativo("m1|mk", "offline", T0 + timedelta(minutes=9))], T0 + timedelta(minutes=9))
    assert await db.atendimentos.count_documents({}) == 2
    assert await db.atendimentos.count_documents({"coluna": "novo"}) == 1


async def test_alerta_de_seguranca_abre_card_alto_que_nao_fecha_sozinho(db):
    ev = Event("seguranca", "config_suspeita", MkRef("m1", "MK 1"), "MK 1: usuário novo", T0, None, None)
    await abrir_seguranca(db, [ev], T0)
    await reconciliar(db, [], T0 + timedelta(minutes=5))
    c = await db.atendimentos.find_one()
    assert (c["coluna"], c["prioridade"], c["tipo"], c["detalhe"]) == ("novo", "alta", "config_suspeita", "MK 1: usuário novo")


async def test_abrir_seguranca_ignora_queda_e_evento_sem_mk(db):
    await abrir_seguranca(db, [Event("queda", "offline", MkRef("m1", "MK 1"), "", T0, None, None),
                               Event("seguranca", "x", None, "", T0, None, None)], T0)
    assert await db.atendimentos.count_documents({}) == 0


async def test_backup_com_config_suspeita_abre_card(db, r, tmp_path):
    await _ontem(db, tmp_path)
    enviar = _enviar_que_escreve(tmp_path, r, {"backup": b"B", "rsc": SUSPEITO})
    assert await _fazer(db, r, tmp_path, enviar=enviar) == "ok"
    c = await db.atendimentos.find_one()
    assert (c["tipo"], c["prioridade"], c["coluna"]) == ("config_suspeita", "alta", "novo")


def test_engine_ativos_so_mk_confirmadas():
    e = AlertEngine(confirm_s=120)
    off = Observation(MkState.OFFLINE, "sem resposta")
    m1, m2 = MkRef("m1", "MK 1"), MkRef("m2", "MK 2")
    e.observe_mk(m1, off, T0)
    e.observe_mk(m2, off, T0 + timedelta(seconds=100))  # ainda pendente
    e.observe_equipamento(EqRef("e1", "SW", "switch"), m1, EqObs("offline"), T0, acima_fora=False)
    e.observe_equipamento(EqRef("e1", "SW", "switch"), m1, EqObs("offline"), T0 + timedelta(seconds=130),
                          acima_fora=False)
    e.observe_mk(m1, off, T0 + timedelta(seconds=130))
    e.observe_mk(m2, off, T0 + timedelta(seconds=130))
    [a] = e.ativos()
    assert (a.chave, a.mk, a.tipo, a.inicio) == ("m1|mk", m1, "offline", T0)
    e.observe_mk(m1, Observation(MkState.NO_AR), T0 + timedelta(seconds=160))  # voltando: ainda ativo
    assert [x.chave for x in e.ativos()] == ["m1|mk"]


async def test_run_cycle_abre_card_e_congelado_nao_fecha(db, r):
    await store.insert_mk(db, doc())
    eng = AlertEngine()
    await ciclos(db, r, eng, range(0, 121, 30), fetch=fetch_fail)
    assert await db.atendimentos.count_documents({"coluna": "novo"}) == 1
    await run_cycle(db, r, eng, SET, T0 + timedelta(seconds=150), ping=sim_no, reference_ok=sim_no,
                    fetch=fetch_fail)
    assert await db.atendimentos.count_documents({"coluna": "novo"}) == 1


async def test_mk_apagada_fecha_o_card(db, r):
    id = await store.insert_mk(db, doc())
    eng = AlertEngine()
    await ciclos(db, r, eng, range(0, 121, 30), fetch=fetch_fail)
    await db.mks.delete_many({})
    await ciclos(db, r, eng, [150], fetch=fetch_fail)
    c = await db.atendimentos.find_one({"mk_id": id})
    assert (c["coluna"], c["fechamento"]) == ("finalizado", "auto")


# ---- firewall: número no alerta e fechamento automático ----

def _alerta(tipo, ext=None, em=T0):
    return {"tipo": tipo, "chave": f"{tipo}:{ext or ''}", "inicio": em, "detalhe": "x", "ip_interno": None,
            "ip_externo": ext}


async def _fw(db):
    from nodebeat import crypto
    from tests.test_worker import KEY
    return await store.inserir_firewall(db, {"nome": "fw", "ip": "192.168.88.1",
                                             "community_cifrada": crypto.encrypt("seg", KEY)})


async def test_alerta_fw_novo_ganha_numero(db):
    await store.inserir_alertas_fw(db, "f1", [_alerta("botnet"), _alerta("malware")], T0)
    assert sorted([a["numero"] async for a in db.alertas_fw.find()]) == ["2026/01/01/001", "2026/01/01/002"]


async def test_tunel_que_voltou_fecha_so_o_dele(db):
    await store.inserir_alertas_fw(db, "f1", [_alerta("tunel_caiu", "198.51.100.7"),
                                              _alerta("tunel_caiu", "198.51.100.8")], T0)
    await store.fechar_alertas_fw(db, "f1", "tunel_caiu", T0 + timedelta(minutes=5), ip_externo=["198.51.100.7"])
    assert {a["ip_externo"]: a["fim"] is not None async for a in db.alertas_fw.find()} == {
        "198.51.100.7": True, "198.51.100.8": False}


async def test_fechar_nao_mexe_em_alerta_encerrado_a_mao_nem_em_outro_firewall(db):
    await store.inserir_alertas_fw(db, "f1", [_alerta("cpu_alta")], T0)
    await store.inserir_alertas_fw(db, "f2", [_alerta("cpu_alta")], T0)
    await db.alertas_fw.update_one({"fw_id": "f1"}, {"$set": {"visto": True}})
    await store.fechar_alertas_fw(db, "f1", "cpu_alta", T0 + timedelta(minutes=5))
    assert await db.alertas_fw.count_documents({"fim": {"$ne": None}}) == 0


async def test_snmp_cpu_normal_e_tunel_de_volta_fecham_os_alertas(db, r):
    from tests.test_worker import SET as S
    from nodebeat.worker import run_fw_snmp
    fw = await _fw(db)
    agora = datetime.now(UTC)
    await store.inserir_alertas_fw(db, fw, [_alerta("cpu_alta", em=agora), _alerta("tunel_caiu", "198.51.100.7", agora),
                                            _alerta("tunel_caiu", "198.51.100.9", agora)], agora)

    async def ler(ip, community):
        return {"cpu": 20, "ram": 50, "conexoes": 900, "conexoes_max": 1000, "interfaces": [],
                "tuneis": [{"peer": "198.51.100.7", "nome": None}]}
    await run_fw_snmp(db, r, S, agora + timedelta(minutes=1), ler=ler)
    fechados = {(a["tipo"], a["ip_externo"]) async for a in db.alertas_fw.find({"fim": {"$ne": None}})}
    assert fechados == {("cpu_alta", None), ("tunel_caiu", "198.51.100.7")}


async def test_evento_wan_up_fecha_wan_caiu(db):
    from tests.test_worker import SET as S
    from nodebeat.worker import run_alertas_fw
    agora = datetime.now(UTC)
    fw = await store.inserir_firewall(db, {"nome": "fw", "ip": "192.168.88.1", "criado_em": agora - timedelta(minutes=1)})
    await store.inserir_eventos_fw(db, [{"fw_id": fw, "tipo": "wan", "estado": "down", "texto": "X1 down",
                                         "recebido_em": agora}])
    await run_alertas_fw(db, S, agora)
    assert await db.alertas_fw.count_documents({"tipo": "wan_caiu", "fim": None}) == 1
    await store.inserir_eventos_fw(db, [{"fw_id": fw, "tipo": "wan", "estado": "up", "texto": "X1 up",
                                         "recebido_em": agora + timedelta(minutes=2)}])
    await run_alertas_fw(db, S, agora + timedelta(minutes=3))
    assert await db.alertas_fw.count_documents({"tipo": "wan_caiu", "fim": None}) == 0


async def test_wan_que_caiu_e_voltou_no_mesmo_lote_fecha(db):
    from tests.test_worker import SET as S
    from nodebeat.worker import run_alertas_fw
    agora = datetime.now(UTC)
    fw = await store.inserir_firewall(db, {"nome": "fw", "ip": "192.168.88.1", "criado_em": agora - timedelta(minutes=5)})
    await store.inserir_eventos_fw(db, [
        {"fw_id": fw, "tipo": "wan", "estado": "down", "texto": "X1 down", "recebido_em": agora - timedelta(minutes=3)},
        {"fw_id": fw, "tipo": "wan", "estado": "up", "texto": "X1 up", "recebido_em": agora - timedelta(minutes=1)}])
    await run_alertas_fw(db, S, agora)
    assert await db.alertas_fw.count_documents({"tipo": "wan_caiu", "fim": None}) == 0


async def test_inicio_com_microssegundos_nao_duplica_card(db):
    # o Mongo guarda só milissegundos: o card gravado tem que bater com o início do motor no ciclo seguinte
    a = ativo("m1|mk", "offline", T0 + timedelta(microseconds=123456))
    await reconciliar(db, [a], T0 + timedelta(seconds=30))
    await reconciliar(db, [a], T0 + timedelta(seconds=60))
    assert await db.atendimentos.count_documents({}) == 1
    assert (await db.atendimentos.find_one())["coluna"] == "novo"


async def test_wan_que_volta_e_cai_de_novo_na_janela_abre_outro_alerta(db):
    # o dedupe só pode contar alerta ainda aberto: fechado sozinho, a queda seguinte é um problema novo
    from tests.test_worker import SET as S
    from nodebeat.worker import run_alertas_fw
    agora = datetime.now(UTC)
    fw = await store.inserir_firewall(db, {"nome": "fw", "ip": "192.168.88.1", "criado_em": agora - timedelta(minutes=1)})

    async def wan(estado, m):
        await store.inserir_eventos_fw(db, [{"fw_id": fw, "tipo": "wan", "estado": estado, "texto": f"X1 {estado}",
                                             "recebido_em": agora + timedelta(minutes=m)}])
        await run_alertas_fw(db, S, agora + timedelta(minutes=m, seconds=30))
    await wan("down", 0)
    await wan("up", 3)
    await wan("down", 6)
    assert await db.alertas_fw.count_documents({"tipo": "wan_caiu"}) == 2
    assert await db.alertas_fw.count_documents({"tipo": "wan_caiu", "fim": None}) == 1


async def test_cpu_alta_fechada_sozinha_pode_alertar_de_novo(db):
    from nodebeat import alertas_fw
    await store.inserir_alertas_fw(db, "f1", [_alerta("cpu_alta")], T0)
    await store.fechar_alertas_fw(db, "f1", "cpu_alta", T0 + timedelta(minutes=5))
    assert alertas_fw.chave("cpu_alta", None) not in await store.ultimos_alertas_fw(db, "f1")
    await store.inserir_alertas_fw(db, "f1", [_alerta("botnet")], T0)
    await db.alertas_fw.update_one({"tipo": "botnet"}, {"$set": {"visto": True}})  # encerrado à mão segue valendo
    assert alertas_fw.chave("botnet", None) in await store.ultimos_alertas_fw(db, "f1")


# ---- aparelho vigiado do mapa (ping) e contagem de quedas ----

async def _aparelho(db, r, mk_id, ip, online, desde=T0, apelido=None):
    await db.inventario_ips.insert_one({"mk_id": mk_id, "ip": ip, "apelido": apelido, "ultimo_visto": desde})
    await history.save_aparelhos(r, mk_id, {ip: {"online": online, "falhas": 0 if online else 2, "desde": desde.isoformat()}})


async def test_aparelho_vigiado_sem_ping_vira_ativo_so_com_a_mk_no_ar(db, r):
    await _aparelho(db, r, "m1", "10.1.1.5", False, apelido="Câmera portaria")
    await db.inventario_ips.insert_one({"mk_id": "m1", "ip": "10.1.1.6", "ultimo_visto": T0})
    await history.save_aparelhos(r, "m1", {**await history.load_aparelhos(r, "m1"),
                                           "10.1.1.6": {"online": True, "falhas": 0, "desde": T0.isoformat()}})
    mks = [{"id": "m1", "nome": "MK 1"}]
    [a] = await ativos_aparelhos(db, r, mks, {"m1": {"status": "no_ar"}})
    assert (a.chave, a.mk, a.tipo, a.inicio) == ("m1|aparelho:10.1.1.5", MkRef("m1", "MK 1"), "aparelho_caiu", T0)
    assert a.detalhe == "Câmera portaria (10.1.1.5) sem resposta ao ping"
    assert await ativos_aparelhos(db, r, mks, {"m1": {"status": "offline"}}) == []


async def test_aparelho_sem_nome_usa_o_ip(db, r):
    await _aparelho(db, r, "m1", "10.1.1.5", False)
    [a] = await ativos_aparelhos(db, r, [{"id": "m1", "nome": "MK 1"}], {"m1": {"status": "no_ar"}})
    assert a.detalhe == "Aparelho 10.1.1.5 sem resposta ao ping"


async def test_run_cycle_abre_card_do_aparelho_e_fecha_quando_volta(db, r):
    id = await store.insert_mk(db, doc())
    eng = AlertEngine()
    await _aparelho(db, r, id, "10.1.1.5", False)
    await ciclos(db, r, eng, [0], fetch=fetch_ok)
    c = await db.atendimentos.find_one({"chave": f"{id}|aparelho:10.1.1.5"})
    assert (c["coluna"], c["tipo"], c["prioridade"], c["aberto_em"].replace(tzinfo=UTC)) == ("novo", "aparelho_caiu", "normal", T0)
    await history.save_aparelhos(r, id, {"10.1.1.5": {"online": True, "falhas": 0, "desde": T0.isoformat()}})
    await ciclos(db, r, eng, [30], fetch=fetch_ok)
    c = await db.atendimentos.find_one({"chave": f"{id}|aparelho:10.1.1.5"})
    assert (c["coluna"], c["fechamento"]) == ("finalizado", "auto")


async def test_card_de_interface_e_aparelho_mostra_quedas_em_24h(db):
    for h in (30, 20, 5, 1):  # a de 30 h atrás fica fora da janela
        await reconciliar(db, [ativo("m1|interface_caida:ether2", "interface_caida", T0 - timedelta(hours=h))], T0 - timedelta(hours=h))
        await reconciliar(db, [], T0 - timedelta(hours=h) + timedelta(minutes=5))
    await reconciliar(db, [ativo("m1|interface_caida:ether2", "interface_caida"), ativo("m1|cpu_alta", "cpu_alta"),
                           ativo("m1|aparelho:10.1.1.5", "aparelho_caiu")], T0)
    cards = {c["tipo"]: c for c in await listar(db, T0) if c["coluna"] != "finalizado"}
    assert cards["interface_caida"]["quedas_24h"] == 4  # 3 anteriores na janela + a atual
    assert cards["aparelho_caiu"]["quedas_24h"] == 1
    assert cards["cpu_alta"]["quedas_24h"] is None
