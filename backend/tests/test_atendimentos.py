from datetime import timedelta

from nodebeat import store
from nodebeat.atendimentos import abrir_seguranca, reconciliar
from nodebeat.rules import AlertEngine, Ativo, EqObs, EqRef, Event, MkRef, MkState, Observation
from nodebeat.worker import run_cycle
from tests.test_worker import SET, T0, ciclos, db, doc, fetch_fail, r, sim_no  # noqa: F401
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
