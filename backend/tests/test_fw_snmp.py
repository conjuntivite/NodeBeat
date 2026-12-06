import json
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
    escalares = {O["cpu"]: 35, O["ram"]: 60, O["conexoes"]: 1200, O["conexoes_max"]: 500000,
                 O["modelo"]: b"TZ 370", O["serie"]: b"2CB8EDAB4BE0", O["firmware"]: b"SonicOS 7.3.4-7015-R10257",
                 O["rom"]: b"7.0.0.9", O["nome"]: b"Inviolavel Chapeco"}
    tabelas = {
        O["if_nome"]: [(f"{O['if_nome']}.1", b"X0"), (f"{O['if_nome']}.2", b"X1")],
        O["if_status"]: [(f"{O['if_status']}.1", 1), (f"{O['if_status']}.2", 2)],
        O["if_rx"]: [(f"{O['if_rx']}.1", 1000), (f"{O['if_rx']}.2", 50)],
        O["if_tx"]: [(f"{O['if_tx']}.1", 2000), (f"{O['if_tx']}.2", 70)],
        O["sa_peer"]: [(f"{O['sa_peer']}.{i}", p) for i, p in enumerate(tuneis, 1)],
        O["sa_nome"]: [(f"{O['sa_nome']}.{i}", f"Tunel {i}".encode()) for i in range(1, len(tuneis) + 1)],
        O["arp_mac"]: [(f"{O['arp_mac']}.1.192.168.1.5", bytes.fromhex("00e04cc10a32")),
                       (f"{O['arp_mac']}.3.10.0.0.9", bytes.fromhex("e0ca3cf2daa7")),
                       (f"{O['arp_mac']}.1.192.168.1.7", bytes(6))],  # incompleta: ignorada
    }

    async def get(ip, community, oid, timeout=2.0):
        return None if oid in sem else escalares.get(oid)

    async def walk(ip, community, oid, timeout=2.0):
        return [] if oid in sem else tabelas.get(oid, [])
    return get, walk


async def test_ler_monta_dict():
    get, walk = falsos(sem={O["ram"], O["sa_nome"]})
    d = await fw_snmp.ler("192.168.88.1", "seg", get=get, walk=walk)
    assert (d["cpu"], d["ram"], d["conexoes"], d["conexoes_max"]) == (35, None, 1200, 500000)
    assert d["interfaces"] == [{"nome": "X0", "up": True, "rx_bytes": 1000, "tx_bytes": 2000},
                               {"nome": "X1", "up": False, "rx_bytes": 50, "tx_bytes": 70}]
    assert d["tuneis"] == [{"peer": "198.51.100.7", "nome": None, "rx": None, "tx": None, "desde": None},
                           {"peer": "198.51.100.8", "nome": None, "rx": None, "tx": None, "desde": None}]
    assert d["arp"] == [{"ip": "192.168.1.5", "mac": "00:e0:4c:c1:0a:32", "if": "1"},
                        {"ip": "10.0.0.9", "mac": "e0:ca:3c:f2:da:a7", "if": "3"}]
    assert d["ficha"] == {"fabricante": "SonicWall", "modelo": "TZ 370", "serie": "2CB8EDAB4BE0",
                          "firmware": "SonicOS 7.3.4-7015-R10257", "rom": "7.0.0.9", "nome": "Inviolavel Chapeco"}


async def test_timeout_na_ficha_nao_derruba_a_saude():
    get, walk = falsos()

    async def get_lento(ip, community, oid, timeout=2.0):
        if oid in {O[k] for k in ("modelo", "serie", "firmware", "rom", "nome")}:
            raise snmp.SnmpErro("timeout")
        return await get(ip, community, oid)
    d = await fw_snmp.ler("192.168.88.1", "seg", get=get_lento, walk=walk)
    assert d["cpu"] == 35 and d["ficha"] is None


async def test_ler_sem_mib_sonicwall_fica_sem_ficha():
    get, walk = falsos(sem={O[k] for k in ("modelo", "serie", "firmware", "rom", "nome")})
    d = await fw_snmp.ler("192.168.88.1", "seg", get=get, walk=walk)
    assert d["cpu"] == 35 and d["ficha"] is None


A, B = "00:00:00:00:00:0a", "00:00:00:00:00:0b"


def _arp(*pares, iface="1"):
    return [{"ip": ip, "mac": mac, "if": iface} for ip, mac in pares]


def test_conflito_ip_mac_vai_e_volta():
    vistos, c = alertas_fw.conflitos_ip({}, _arp(("192.168.1.9", A)), AGORA)
    assert c == []
    vistos, c = alertas_fw.conflitos_ip(vistos, _arp(("192.168.1.9", B)), AGORA + timedelta(minutes=1))
    assert c == []  # uma troca só: aparelho trocado ou DHCP
    vistos, c = alertas_fw.conflitos_ip(vistos, _arp(("192.168.1.9", A)), AGORA + timedelta(minutes=2))
    assert c == [{"ip": "192.168.1.9", "macs": [A, B], "visto_em": (AGORA + timedelta(minutes=2)).isoformat()}]


def test_conflito_ip_esquece_depois_de_1h():
    vistos, _ = alertas_fw.conflitos_ip({}, _arp(("192.168.1.9", A)), AGORA)
    vistos, _ = alertas_fw.conflitos_ip(vistos, _arp(("192.168.1.9", B)), AGORA + timedelta(minutes=1))
    vistos, c = alertas_fw.conflitos_ip(vistos, _arp(("192.168.1.9", A)), AGORA + timedelta(minutes=90))
    assert c == []


def test_conflito_ip_duas_interfaces_na_mesma_leitura():
    arp = _arp(("192.168.1.9", A)) + _arp(("192.168.1.9", B), iface="2")
    _, c = alertas_fw.conflitos_ip({}, arp, AGORA)
    assert [x["ip"] for x in c] == ["192.168.1.9"]


def test_alerta_conflito_uma_vez_a_cada_6h():
    c = [{"ip": "192.168.1.9", "macs": [A, B], "visto_em": AGORA.isoformat()}]
    novos = alertas_fw.alertar_conflitos(c, AGORA)
    assert [(a["tipo"], a["ip_interno"]) for a in novos] == [("conflito_ip", "192.168.1.9")]
    assert A in novos[0]["detalhe"] and B in novos[0]["detalhe"]
    assert alertas_fw.alertar_conflitos(c, AGORA + timedelta(hours=1), {novos[0]["chave"]: AGORA}) == []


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


def test_tunel_caido_vira_alerta():
    out = alertas_fw.avaliar_saude([], AGORA, tuneis_caidos=["198.51.100.7"])
    assert [(a["tipo"], a["chave"]) for a in out] == [("tunel_caiu", "tunel_caiu:198.51.100.7")]
    assert "sumiu da tabela" in out[0]["detalhe"]
    ja_abriu = {"tunel_caiu:198.51.100.7": AGORA - timedelta(minutes=5)}
    assert alertas_fw.avaliar_saude([], AGORA, tuneis_caidos=["198.51.100.7"], ultimos=ja_abriu) == []


def _pend(antes, sumidos, agora_peers, s, fora=()):
    return alertas_fw.tuneis_pendentes(antes, sumidos, agora_peers, AGORA + timedelta(seconds=s), set(fora))


def test_pendente_volta_antes_sem_aviso():
    sumidos, caidos = _pend(["p", "q"], {}, ["q"], 0)
    assert caidos == [] and set(sumidos) == {"p"}
    sumidos, caidos = _pend(["q"], sumidos, ["p", "q"], 60)
    assert (sumidos, caidos) == ({}, [])


def test_pendente_avisa_em_2min_uma_vez():
    sumidos, _ = _pend(["p"], {}, [], 0)
    sumidos, caidos = _pend([], sumidos, [], 60)
    assert caidos == [] and set(sumidos) == {"p"}
    sumidos, caidos = _pend([], sumidos, [], 120)
    assert (sumidos, caidos) == ({}, ["p"])
    assert _pend([], sumidos, [], 180) == ({}, [])


def test_pendente_primeira_leitura_sem_comparacao():
    assert _pend(None, {}, ["q"], 0) == ({}, [])


def test_peer_de_mk_fora_nao_avisa():
    sumidos, _ = _pend(["p"], {}, [], 0)
    assert _pend([], sumidos, [], 120, fora={"p"}) == ({}, [])


async def test_ler_tuneis_com_trafego_e_desde():
    get, walk = falsos(tuneis=("170.231.243.51",))
    base = "1.3.6.1.4.1.8741.1.3.2.1.1.1"
    extra = {f"{base}.7": [(f"{base}.7.1", b"12/05/2026 21:21:09")], f"{base}.9": [(f"{base}.9.1", 608486)],
             f"{base}.11": [(f"{base}.11.1", 1517693)]}

    async def walk2(ip, community, oid, timeout=2.0):
        return extra[oid] if oid in extra else await walk(ip, community, oid)
    d = await fw_snmp.ler("192.168.88.1", "seg", get=get, walk=walk2)
    assert d["tuneis"] == [{"peer": "170.231.243.51", "nome": "Tunel 1", "rx": 1517693, "tx": 608486,
                            "desde": "2026-12-05T21:21:09-03:00"}]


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
    assert await db.alertas_fw.count_documents({"tipo": "tunel_caiu"}) == 0  # sumiu há 1 min: ainda pendente
    await run_fw_snmp(db, r, SET, agora + timedelta(minutes=3), ler=ler)
    assert await db.alertas_fw.count_documents({"tipo": "tunel_caiu", "ip_externo": "198.51.100.7"}) == 1
    assert await r.get(f"fw:ficha:{fw}") is None  # leitura sem ficha não grava


async def test_run_fw_snmp_peer_de_mk_fora_nao_avisa(db):
    from nodebeat import history
    from nodebeat.worker import run_fw_snmp
    r = fakeredis.FakeAsyncRedis(decode_responses=True)
    await store.inserir_firewall(db, {"nome": "fw", "ip": "192.168.88.1", "community_cifrada": crypto.encrypt("seg", KEY)})
    mk = await store.insert_mk(db, {"nome": "mk", "ip_tunel": "10.0.0.1", "ip_publico": "198.51.100.7", "usuario": "u",
                                    "senha_cifrada": crypto.encrypt("x", KEY), "cert_sha256": None, "interfaces_vigiadas": []})
    await history.save_state(r, mk, {"status": "vpn_caiu"})
    agora = datetime.now(UTC)

    async def ler(ip, community):
        return {"cpu": 1, "interfaces": [], "tuneis": [{"peer": p, "nome": None} for p in ler.tuneis]}
    ler.tuneis = ["198.51.100.7"]
    await run_fw_snmp(db, r, SET, agora, ler=ler)
    ler.tuneis = []
    for m in (1, 3, 5):
        await run_fw_snmp(db, r, SET, agora + timedelta(minutes=m), ler=ler)
    assert await db.alertas_fw.count_documents({"tipo": "tunel_caiu"}) == 0


async def test_run_fw_snmp_grava_a_ficha(db):
    from nodebeat.worker import run_fw_snmp
    r = fakeredis.FakeAsyncRedis(decode_responses=True)
    fw = await store.inserir_firewall(db, {"nome": "fw", "ip": "192.168.88.1",
                                           "community_cifrada": crypto.encrypt("seg", KEY)})
    ficha = {"fabricante": "SonicWall", "modelo": "TZ 370"}

    async def ler(ip, community):
        return {"cpu": 1, "interfaces": [], "tuneis": [], "ficha": ficha}
    await run_fw_snmp(db, r, SET, AGORA, ler=ler)
    assert json.loads(await r.get(f"fw:ficha:{fw}")) == ficha


async def test_run_fw_snmp_conflito_de_ip(db):
    from nodebeat.worker import run_fw_snmp
    r = fakeredis.FakeAsyncRedis(decode_responses=True)
    fw = await store.inserir_firewall(db, {"nome": "fw", "ip": "192.168.88.1",
                                           "community_cifrada": crypto.encrypt("seg", KEY)})

    async def ler(ip, community):
        return {"cpu": 30, "ram": 50, "conexoes": 900, "conexoes_max": 1000, "interfaces": [], "tuneis": [],
                "arp": _arp(("192.168.1.9", ler.mac))}
    for i, ler.mac in enumerate((A, B, A, B)):
        await run_fw_snmp(db, r, SET, AGORA + timedelta(minutes=i), ler=ler)
    assert await db.alertas_fw.count_documents({"fw_id": fw, "tipo": "conflito_ip", "ip_interno": "192.168.1.9"}) == 1
    import json
    assert [c["ip"] for c in json.loads(await r.get(f"fw:conflitos:{fw}"))] == ["192.168.1.9"]


async def test_run_fw_snmp_falha_nao_levanta(db):
    from nodebeat.worker import run_fw_snmp
    r = fakeredis.FakeAsyncRedis(decode_responses=True)
    fw = await store.inserir_firewall(db, {"nome": "fw", "ip": "192.168.88.1",
                                           "community_cifrada": crypto.encrypt("seg", KEY)})

    async def ler(ip, community):
        raise snmp.SnmpErro("timeout")
    await run_fw_snmp(db, r, SET, AGORA, ler=ler)
    assert await r.get(f"fw:snmp:{fw}") == "0"
