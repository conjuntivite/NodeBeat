from datetime import UTC, datetime, timedelta

import fakeredis
import pytest
from cryptography.fernet import Fernet
from mongomock_motor import AsyncMongoMockClient

from nodebeat import aparelhos, crypto, snmp, store
from nodebeat.config import Settings
from nodebeat.worker import run_aparelhos

T0 = datetime(2026, 11, 30, 12, tzinfo=UTC)
KEY = Fernet.generate_key().decode()
SET = Settings("m", "r", KEY, "https://hook.example", None, "ref.example")
MAC1, MAC2 = "aa:bb:cc:01:02:03", "aa:bb:cc:01:02:04"


@pytest.fixture
def db():
    return AsyncMongoMockClient()["nodebeat"]


@pytest.fixture
def r():
    return fakeredis.FakeAsyncRedis(decode_responses=True)


async def _fw(db, base=True) -> str:
    doc = {"nome": "fw", "ip": "192.168.88.1", "community_cifrada": crypto.encrypt("seg", KEY)}
    return await store.inserir_firewall(db, doc | ({"arp_base": T0} if base else {}))


async def test_ler_arp_normaliza():
    async def walk(ip, community, oid, timeout=2.0):
        assert (ip, community, oid) == ("192.168.88.1", "seg", aparelhos.OID_ARP)
        return [(f"{aparelhos.OID_ARP}.3.192.168.88.52", b"\xAA\xBB\xCC\x01\x02\x03"),
                (f"{aparelhos.OID_ARP}.3.192.168.88.53", b"\x00" * 6),
                (f"{aparelhos.OID_ARP}.3.192.168.88.255", b"\xff" * 6)]
    assert await aparelhos.ler_arp("192.168.88.1", "seg", walk=walk) == [("192.168.88.52", MAC1)]


def test_fabricante():
    assert "Hikvision" in aparelhos.fabricante("00:bc:99:12:34:56")
    assert aparelhos.fabricante("02:00:00:00:00:01") is None


def test_fabricante_bloco_menor_da_ieee():
    # 18:a5:9c é da própria IEEE (MA-L) e foi revendido em blocos MA-M: o 7º dígito diz o dono
    assert aparelhos.fabricante("18:a5:9c:bf:70:3c").startswith("CAL-COMP")
    assert aparelhos.fabricante("18:a5:9c:00:00:01") == "Omwave"
    assert "Hikvision" in aparelhos.fabricante("24:0f:9b:60:4f:9d")


async def test_ip_reaproveitado(db):
    fw = await _fw(db)
    await store.registrar_aparelhos(db, fw, [("192.168.88.52", MAC1)], T0)
    await store.registrar_aparelhos(db, fw, [("192.168.88.52", MAC2)], T0 + timedelta(minutes=10))
    por_mac = {a["mac"]: a for a in await store.listar_aparelhos(db, fw)}
    assert por_mac[MAC1]["ip"] is None and por_mac[MAC2]["ip"] == "192.168.88.52"
    assert (await store.aparelho_por_ip(db, fw))["192.168.88.52"]["mac"] == MAC2


async def test_mac_troca_de_ip(db):
    fw = await _fw(db)
    await store.registrar_aparelhos(db, fw, [("192.168.88.52", MAC1)], T0)
    await store.registrar_aparelhos(db, fw, [("192.168.88.60", MAC1)], T0 + timedelta(minutes=10))
    (a,) = await store.listar_aparelhos(db, fw)
    assert a["ip"] == "192.168.88.60" and a["visto_primeiro"] == T0


async def test_apelido_nao_sobrescrito(db):
    fw = await _fw(db)
    await store.registrar_aparelhos(db, fw, [("192.168.88.52", MAC1)], T0)
    assert await store.apelidar_aparelho(db, fw, MAC1, "DVR recepção")
    await store.registrar_aparelhos(db, fw, [("192.168.88.52", MAC1)], T0 + timedelta(minutes=10))
    (a,) = await store.listar_aparelhos(db, fw)
    assert a["apelido"] == "DVR recepção"
    assert not await store.apelidar_aparelho(db, fw, MAC2, "x")


async def test_novos_depois_da_base(db):
    fw = await _fw(db, base=False)
    assert await store.registrar_aparelhos(db, fw, [("192.168.88.52", MAC1)], T0) == []
    assert (await store.get_firewall(db, fw))["arp_base"] is not None
    novos = await store.registrar_aparelhos(db, fw, [("192.168.88.52", MAC1), ("192.168.88.53", MAC2)],
                                            T0 + timedelta(minutes=10))
    assert novos == [MAC2]


async def test_run_aparelhos_registra_e_pendentes(db, r):
    fw = await _fw(db)

    async def ler(ip, community):
        assert community == "seg"
        return [("192.168.88.52", MAC1)]
    await run_aparelhos(db, r, SET, T0, ler=ler)
    assert await r.get(f"fw:snmp:{fw}") == "1"
    assert (await store.get_firewall(db, fw))["novos_pendentes"] == [MAC1]


async def test_run_aparelhos_snmp_falha(db, r):
    fw = await _fw(db)

    async def ler(ip, community):
        raise snmp.SnmpErro("timeout")
    await run_aparelhos(db, r, SET, T0, ler=ler)
    assert await r.get(f"fw:snmp:{fw}") == "0"


async def test_arp_vazia_nao_vira_base(db):
    fw = await _fw(db, base=False)
    assert await store.registrar_aparelhos(db, fw, [], T0) == []
    assert (await store.get_firewall(db, fw)).get("arp_base") is None
    # a primeira ARP com aparelhos é que vira a base: nada de rajada de "aparelho novo"
    assert await store.registrar_aparelhos(db, fw, [("192.168.88.52", MAC1)], T0 + timedelta(minutes=10)) == []
