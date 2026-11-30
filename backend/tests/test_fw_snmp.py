from datetime import UTC, datetime, timedelta

import fakeredis
import pytest
from cryptography.fernet import Fernet
from mongomock_motor import AsyncMongoMockClient

from nodebeat import alertas_fw, crypto, fw_snmp, snmp, store
from nodebeat.config import Settings

AGORA = datetime(2026, 11, 30, 17, tzinfo=UTC)
KEY = Fernet.generate_key().decode()
SET = Settings("m", "r", KEY, "https://hook.example", None, "ref.example")
O = fw_snmp.OIDS


def falsos(sem=(), tuneis=("198.51.100.7", "198.51.100.8")):
    escalares = {O["cpu"]: 35, O["ram"]: 60, O["conexoes"]: 1200, O["conexoes_max"]: 500000}
    tabelas = {
        O["if_nome"]: [(f"{O['if_nome']}.1", b"X0"), (f"{O['if_nome']}.2", b"X1")],
        O["if_status"]: [(f"{O['if_status']}.1", 1), (f"{O['if_status']}.2", 2)],
        O["if_rx"]: [(f"{O['if_rx']}.1", 1000), (f"{O['if_rx']}.2", 50)],
        O["if_tx"]: [(f"{O['if_tx']}.1", 2000), (f"{O['if_tx']}.2", 70)],
        O["sa_peer"]: [(f"{O['sa_peer']}.{i}", p) for i, p in enumerate(tuneis, 1)],
        O["sa_nome"]: [(f"{O['sa_nome']}.{i}", f"Tunel {i}".encode()) for i in range(1, len(tuneis) + 1)],
    }

    async def get(ip, community, oid, timeout=2.0):
        return None if oid in sem else escalares[oid]

    async def walk(ip, community, oid, timeout=2.0):
        return [] if oid in sem else tabelas[oid]
    return get, walk


async def test_ler_monta_dict():
    get, walk = falsos(sem={O["ram"], O["sa_nome"]})
    d = await fw_snmp.ler("192.168.88.1", "seg", get=get, walk=walk)
    assert (d["cpu"], d["ram"], d["conexoes"], d["conexoes_max"]) == (35, None, 1200, 500000)
    assert d["interfaces"] == [{"nome": "X0", "up": True, "rx_bytes": 1000, "tx_bytes": 2000},
                               {"nome": "X1", "up": False, "rx_bytes": 50, "tx_bytes": 70}]
    assert d["tuneis"] == [{"peer": "198.51.100.7", "nome": None}, {"peer": "198.51.100.8", "nome": None}]


def _amostra(em, rx, tx=0, cpu=10, conexoes=100):
    return {"em": em, "cpu": cpu, "conexoes": conexoes, "interfaces": [{"nome": "X1", "up": True, "rx_bytes": rx,
                                                                        "tx_bytes": tx}]}


def test_banda_descarta_contador_zerado():
    a = [_amostra(AGORA, 1000), _amostra(AGORA + timedelta(seconds=60), 5000),
         _amostra(AGORA + timedelta(seconds=120), 200)]
    (x1,) = fw_snmp.banda(a)
    assert x1["nome"] == "X1" and x1["up"] is True
    assert x1["serie"] == [{"em": AGORA + timedelta(seconds=60), "rx_bps": 4000 * 8 / 60, "tx_bps": 0.0}]


def _cpu(valores):
    return [_amostra(AGORA - timedelta(seconds=30 * (len(valores) - 1 - i)), 0, cpu=v) for i, v in enumerate(valores)]


def test_cpu_alta_10min():
    assert [a["tipo"] for a in alertas_fw.avaliar_saude(_cpu([95] * 20), AGORA)] == ["cpu_alta"]
    assert alertas_fw.avaliar_saude(_cpu([95] * 9 + [80] + [95] * 10), AGORA) == []
    assert alertas_fw.avaliar_saude(_cpu([95] * 4), AGORA) == []  # só 1,5 min de amostras
    assert alertas_fw.avaliar_saude(_cpu([95] * 20), AGORA, ultimos={"cpu_alta:": AGORA - timedelta(minutes=30)}) == []


def _hist(dias, conexoes):
    return [_amostra(AGORA - timedelta(days=d), 0, conexoes=conexoes) for d in range(1, dias + 1)]


def test_conexoes_surto_precisa_historico():
    atual = [_amostra(AGORA, 0, conexoes=3500)]
    assert alertas_fw.avaliar_saude(atual, AGORA, historico=_hist(2, 1000)) == []
    out = alertas_fw.avaliar_saude(atual, AGORA, historico=_hist(7, 1000))
    assert [a["tipo"] for a in out] == ["conexoes_surto"] and "3500" in out[0]["detalhe"]
    assert alertas_fw.avaliar_saude([_amostra(AGORA, 0, conexoes=2900)], AGORA, historico=_hist(7, 1000)) == []


def test_tunel_some_da_tabela():
    antes, agora = ["198.51.100.7", "198.51.100.8"], ["198.51.100.8"]
    out = alertas_fw.avaliar_saude([], AGORA, tuneis_antes=antes, tuneis_agora=agora)
    assert [(a["tipo"], a["chave"]) for a in out] == [("tunel_caiu", "tunel_caiu:198.51.100.7")]
    syslog_ja_abriu = {"tunel_caiu:198.51.100.7": AGORA - timedelta(minutes=5)}
    assert alertas_fw.avaliar_saude([], AGORA, tuneis_antes=antes, tuneis_agora=agora, ultimos=syslog_ja_abriu) == []
    assert alertas_fw.avaliar_saude([], AGORA, tuneis_antes=None, tuneis_agora=agora) == []  # primeira leitura


@pytest.fixture
def db():
    return AsyncMongoMockClient()["nodebeat"]


async def test_run_fw_snmp_grava_amostra_e_tunel(db):
    from nodebeat.worker import run_fw_snmp
    r = fakeredis.FakeAsyncRedis(decode_responses=True)
    fw = await store.inserir_firewall(db, {"nome": "fw", "ip": "192.168.88.1",
                                           "community_cifrada": crypto.encrypt("seg", KEY)})
    agora = datetime.now(UTC)

    async def ler(ip, community):
        assert community == "seg"
        return {"cpu": 30, "ram": 50, "conexoes": 900, "conexoes_max": 1000, "interfaces": [],
                "tuneis": [{"peer": p, "nome": None} for p in ler.tuneis]}
    ler.tuneis = ["198.51.100.7", "198.51.100.8"]
    await run_fw_snmp(db, r, SET, agora, ler=ler)
    ler.tuneis = ["198.51.100.8"]
    await run_fw_snmp(db, r, SET, agora + timedelta(minutes=1), ler=ler)
    assert await db.fw_amostras.count_documents({"fw_id": fw}) == 2
    assert await db.alertas_fw.count_documents({"tipo": "tunel_caiu", "ip_externo": "198.51.100.7"}) == 1


async def test_run_fw_snmp_falha_nao_levanta(db):
    from nodebeat.worker import run_fw_snmp
    r = fakeredis.FakeAsyncRedis(decode_responses=True)
    fw = await store.inserir_firewall(db, {"nome": "fw", "ip": "192.168.88.1",
                                           "community_cifrada": crypto.encrypt("seg", KEY)})

    async def ler(ip, community):
        raise snmp.SnmpErro("timeout")
    await run_fw_snmp(db, r, SET, AGORA, ler=ler)
    assert await r.get(f"fw:snmp:{fw}") == "0"
