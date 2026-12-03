from datetime import UTC, datetime
import asyncio
import socket
from collections import Counter
from unittest.mock import Mock

import pytest
from mongomock_motor import AsyncMongoMockClient

from nodebeat import store, syslog

MSG = b"system,info,account user admin logged in from 10.0.0.1 via winbox"


@pytest.fixture
def db():
    return AsyncMongoMockClient()["nodebeat"]


async def montar(mapa, **kw):
    fila = kw.pop("fila", asyncio.Queue())
    pedir = Mock()
    rec = syslog.Receptor(mapa, fila, pedir, **kw)
    transp, _ = await asyncio.get_running_loop().create_datagram_endpoint(
        lambda: rec, local_addr=("127.0.0.1", 0))
    return rec, fila, pedir, transp


async def enviar(transp, *dados):
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    for d in dados:
        s.sendto(d, transp.get_extra_info("sockname"))
    s.close()
    await asyncio.sleep(0.05)


async def test_ip_cadastrado_vai_para_fila():
    rec, fila, _, t = await montar({"127.0.0.1": "mk1"})
    await enviar(t, MSG)
    ev = fila.get_nowait()
    assert ev["mk_id"] == "mk1" and ev["tipo"] == "login"
    t.close()


async def test_ip_desconhecido_descartado_e_pede_recarga():
    rec, fila, pedir, t = await montar({})
    await enviar(t, MSG)
    assert fila.empty() and rec.descartes[("desconhecido", "127.0.0.1")] == 1
    pedir.assert_called()
    t.close()


async def test_ip_ambiguo_descartado():
    rec, fila, _, t = await montar({"127.0.0.1": None})
    await enviar(t, MSG)
    assert fila.empty() and rec.descartes[("ambiguo", "127.0.0.1")] == 1
    t.close()


async def test_limite_por_mk():
    agora = [100.0]
    rec, fila, _, t = await montar({"127.0.0.1": "mk1"}, limite_por_s=3, relogio=lambda: agora[0])
    await enviar(t, *[MSG] * 5)
    assert fila.qsize() == 3 and rec.descartes[("limite", "mk1")] == 2
    agora[0] += 1
    await enviar(t, MSG)
    assert fila.qsize() == 4
    t.close()


async def test_ruido_nao_entra():
    rec, fila, _, t = await montar({"127.0.0.1": "mk1"}, ip_origem="127.0.0.1")
    await enviar(t, b"system,info,account user monitor logged in from 127.0.0.1 via api",
                 b"ipsec,debug,packet x")
    assert fila.empty() and not rec.descartes
    t.close()


async def test_fila_cheia():
    rec, fila, _, t = await montar({"127.0.0.1": "mk1"}, fila=asyncio.Queue(maxsize=1))
    await enviar(t, MSG, MSG)
    assert rec.descartes[("fila_cheia", "")] == 1
    t.close()


def test_datagrama_vazio_ignorado():
    fila = asyncio.Queue()
    rec = syslog.Receptor({"127.0.0.1": "mk1"}, fila, Mock())
    rec.datagram_received(b"", ("127.0.0.1", 1))
    assert fila.empty() and rec.descartes == Counter()


async def test_mapa_ips_ambiguo(db):
    await db.mks.insert_many([{"nome": "a", "ip_tunel": "10.0.0.1"}, {"nome": "b", "ip_tunel": "10.0.0.1"}])
    id3 = await store.insert_mk(db, {"nome": "c", "ip_tunel": "10.0.0.2"})
    assert await syslog.mapa_ips(db) == {"10.0.0.1": None, "10.0.0.2": id3}


async def test_mapa_reflete_alteracao(db):
    id1 = await store.insert_mk(db, {"nome": "a", "ip_tunel": "10.0.0.1"})
    await store.update_mk(db, id1, {"ip_tunel": "10.0.0.9"})
    assert await syslog.mapa_ips(db) == {"10.0.0.9": id1}


async def test_mapa_ips_inclui_equipamentos(db):
    id_mk = await store.insert_mk(db, {"nome": "a", "ip_tunel": "10.0.0.1"})
    id_eq = await store.inserir_equipamento(db, {"nome": "sw", "ip": "10.0.0.5", "tipo": "switch"})
    await store.inserir_equipamento(db, {"nome": "dup_mk", "ip": "10.0.0.1", "tipo": "switch"})
    await store.inserir_equipamento(db, {"nome": "x", "ip": "10.0.0.7", "tipo": "switch"})
    await store.inserir_equipamento(db, {"nome": "y", "ip": "10.0.0.7", "tipo": "switch"})
    # MK x equipamento no mesmo IP: a MK ganha; equipamento x equipamento continua ambíguo
    assert await syslog.mapa_ips(db) == {"10.0.0.1": id_mk, "10.0.0.5": f"eq:{id_eq}", "10.0.0.7": None}


async def test_mapa_ips_mk_ganha_mesmo_com_dois_equipamentos_e_mk_duplicada_segue_ambigua(db):
    id_mk = await store.insert_mk(db, {"nome": "a", "ip_tunel": "10.0.0.1"})
    for n in ("e1", "e2"):
        await store.inserir_equipamento(db, {"nome": n, "ip": "10.0.0.1", "tipo": "switch"})
    await db.mks.insert_many([{"nome": "b", "ip_tunel": "10.0.0.2"}, {"nome": "c", "ip_tunel": "10.0.0.2"}])
    await store.inserir_equipamento(db, {"nome": "e3", "ip": "10.0.0.2", "tipo": "switch"})
    assert await syslog.mapa_ips(db) == {"10.0.0.1": id_mk, "10.0.0.2": None}


def doc(i):
    return {"mk_id": "m", "mensagem": str(i)}


async def test_gravador_grava_em_lote(db):
    fila = asyncio.Queue()
    for i in range(3):
        fila.put_nowait(doc(i))
    with pytest.raises(TimeoutError):
        await asyncio.wait_for(syslog.gravar(db, fila, intervalo_s=0.05), 0.2)
    assert await db.eventos.count_documents({}) == 3


async def test_gravador_sobrevive_erro_do_mongo(db, monkeypatch):
    original = store.inserir_eventos
    n = []

    async def falha(db, docs):
        n.append(1)
        if len(n) == 1:
            raise RuntimeError("x")
        await original(db, docs)

    monkeypatch.setattr(store, "inserir_eventos", falha)
    fila = asyncio.Queue()
    fila.put_nowait(doc(1))
    task = asyncio.create_task(syslog.gravar(db, fila, intervalo_s=0.05))
    await asyncio.sleep(0.2)
    fila.put_nowait(doc(2))
    await asyncio.sleep(0.2)
    task.cancel()
    assert await db.eventos.count_documents({}) == 1


def test_desconhecidos_com_teto_por_minuto():
    rec = syslog.Receptor({}, asyncio.Queue(), Mock())
    for i in range(syslog.MAX_DESCONHECIDOS + 10):
        rec.datagram_received(MSG, (f"192.0.2.{i}", 1))
    rec.datagram_received(MSG, ("192.0.2.0", 1))  # já contado: continua na própria chave
    desc = [k for k in rec.descartes if k[0] == "desconhecido"]
    assert len(desc) == syslog.MAX_DESCONHECIDOS + 1
    assert rec.descartes["desconhecido", "outros"] == 10
    assert rec.descartes["desconhecido", "192.0.2.0"] == 2


FW = (b'<134>id=firewall sn=C0EAE4000000 m=82 c=32 msg="Possible port scan detected" '
      b'src=203.0.113.9:51234:X1 dst=192.168.88.52:554:X0')


def test_firewall_vai_para_fila_com_fw_id():
    fila = asyncio.Queue()
    rec = syslog.Receptor({"127.0.0.1": "fw:f1"}, fila, Mock(), captura=True)
    rec.datagram_received(FW, ("127.0.0.1", 1))
    ev = fila.get_nowait()
    assert ev["fw_id"] == "f1" and "mk_id" not in ev


def test_limite_fw_separado_das_mks():
    fila = asyncio.Queue()
    rec = syslog.Receptor({"10.0.0.1": "fw:f1", "10.0.0.2": "mk1"}, fila, Mock(), captura=True,
                          limite_fw_por_s=2, relogio=lambda: 100.0)
    for _ in range(5):
        rec.datagram_received(FW, ("10.0.0.1", 1))
    rec.datagram_received(MSG, ("10.0.0.2", 1))
    docs = [fila.get_nowait() for _ in range(fila.qsize())]
    assert sum("fw_id" in d for d in docs) == 2 and sum(d.get("mk_id") == "mk1" for d in docs) == 1
    assert rec.descartes["limite_fw", "f1"] == 3 and ("limite", "mk1") not in rec.descartes


def test_firewall_sem_captura_descarta_nao_seguranca():
    fila = asyncio.Queue()
    rec = syslog.Receptor({"10.0.0.1": "fw:f1"}, fila, Mock())
    rec.datagram_received(b"<134>m=537 c=1024 msg=\"Connection Closed\"", ("10.0.0.1", 1))
    assert fila.empty() and rec.descartes["nao_seguranca", "f1"] == 1


async def test_mapa_ips_firewall_vence_equipamento(db):
    await store.inserir_equipamento(db, {"nome": "sw", "ip": "10.0.0.5", "tipo": "switch"})
    id_fw = await store.inserir_firewall(db, {"nome": "fw", "ip": "10.0.0.5"})
    assert await syslog.mapa_ips(db) == {"10.0.0.5": f"fw:{id_fw}"}


async def test_gravar_separa_colecoes(db):
    fila = asyncio.Queue()
    fila.put_nowait({"fw_id": "f1", "recebido_em": datetime.now(UTC)})
    fila.put_nowait({"mk_id": "mk1", "recebido_em": datetime.now(UTC)})
    with pytest.raises(TimeoutError):
        await asyncio.wait_for(syslog.gravar(db, fila, intervalo_s=0.05), 0.2)
    assert await db.eventos_fw.count_documents({}) == 1 and await db.eventos.count_documents({}) == 1
    assert await db.eventos.count_documents({"mk_id": "mk1"}) == 1


def test_firewall_visto_mesmo_sem_seguranca_e_ips_sede():
    fila = asyncio.Queue()
    rec = syslog.Receptor({"10.0.0.1": "fw:f1"}, fila, Mock(), ips_sede=["203.0.113.1"])
    rec.datagram_received(b"<134>m=537 c=1024 msg=\"Connection Closed\"", ("10.0.0.1", 1))
    assert "f1" in rec.visto  # o firewall está vivo mesmo sem evento de segurança
    rec.datagram_received(b'm=29 msg="Administrator login allowed" src=198.51.100.9:1:X1 dst=203.0.113.1:443:X1',
                          ("10.0.0.1", 1))
    assert fila.get_nowait()["interno_ip"] == "203.0.113.1"


async def test_equipamento_usa_parser_do_dell():
    rec, fila, _, t = await montar({"127.0.0.1": "eq:d1"})
    await enviar(t, b"<189> Dec  2 04:20:00 h-1 TRAPMGR[trapTask]: traputil.c(721) 1 %% Link Down: Gi1/0/5\x00",
                 b"<190> Dec  2 04:20:00 h-1 DNS_CLI[dnsTask]: d.c(723) 2 %% DNS Client: Failed\x00")
    ev = fila.get_nowait()
    assert ev["origem"] == "dell" and ev["tipo"] == "cliente_desconectou"
    assert fila.empty()  # o ruído não entra
    t.close()


_AMOSTRAS = {int(l.split(b" m=")[1].split()[0]): l for l in
             (__import__("pathlib").Path(__file__).parent / "amostras_sonicwall.txt").read_bytes().splitlines()
             if b"2026-12-02" in l}  # as linhas reais


def test_firewall_agrega_ataques_e_descarta_ruido_sem_parse():
    fila = asyncio.Queue()
    rec = syslog.Receptor({"10.0.0.1": "fw:f1"}, fila, Mock())
    for m in (1198, 1198, 1200, 98, 537, 97):
        rec.datagram_received(_AMOSTRAS[m], ("10.0.0.1", 1))
    assert rec.sonicwall == Counter({("geoip", "179.238.105.246"): 2, ("botnet", "77.91.71.30"): 1})
    assert fila.empty() and rec.descartes["nao_seguranca", "f1"] == 3 and "f1" in rec.visto


def test_firewall_teto_de_chaves_agregadas():
    rec = syslog.Receptor({"10.0.0.1": "fw:f1"}, asyncio.Queue(), Mock())
    rec.sonicwall = Counter({("geoip", f"8.8.{i // 256}.{i % 256}"): 1 for i in range(syslog.MAX_CHAVES_SONICWALL)})
    rec.datagram_received(_AMOSTRAS[1198], ("10.0.0.1", 1))
    rec.datagram_received(_AMOSTRAS[1198].replace(b"src=179.238.105.246", b"src=8.8.0.0"), ("10.0.0.1", 1))
    assert ("geoip", "179.238.105.246") not in rec.sonicwall and rec.descartes["sonicwall_teto", ""] == 1
    assert rec.sonicwall["geoip", "8.8.0.0"] == 2  # chave que já existe continua contando


async def test_gravar_sonicwall_lote(db):
    rec = syslog.Receptor({}, asyncio.Queue(), Mock())
    rec.sonicwall[("geoip", "179.238.105.246")] = 2
    with pytest.raises(TimeoutError):
        await asyncio.wait_for(syslog.gravar_sonicwall(db, rec, intervalo_s=0.05), 0.2)
    [d] = await db.ataques_sonicwall.find({}, {"_id": 0}).to_list(None)
    assert d["ip"] == "179.238.105.246" and d["tipo"] == "geoip" and d["n"] == 2 and d["quando"]
    assert not rec.sonicwall


async def test_gravar_sonicwall_mongo_fora_nao_derruba(db, monkeypatch, caplog):
    async def falha(*a):
        raise ConnectionError
    monkeypatch.setattr(store, "inserir_ataques_sonicwall", falha)
    rec = syslog.Receptor({}, asyncio.Queue(), Mock())
    rec.sonicwall[("botnet", "77.91.71.30")] = 1
    with pytest.raises(TimeoutError):
        await asyncio.wait_for(syslog.gravar_sonicwall(db, rec, intervalo_s=0.05), 0.2)
    assert "ConnectionError" in caplog.text


# --- entradas da WAN do SonicWall (portas de entrada) ---
from test_sonicwall import FECHOU_OK, FECHOU_SEM, GEO  # noqa: E402

DO_FW = ("10.0.0.1", 1)


def _rec_fw(relogio=lambda: 0.0):
    return syslog.Receptor({"10.0.0.1": "fw:f1"}, asyncio.Queue(), Mock(), relogio=relogio)


def _por_resultado(rec) -> Counter:
    out = Counter()
    for chave, n in rec.entradas_n.items():
        out[chave[-1]] += n
    return out


def test_entrada_soma_por_chave():
    rec = _rec_fw()
    rec.datagram_received(FECHOU_OK, DO_FW)
    rec.datagram_received(FECHOU_OK, DO_FW)
    [chave] = rec.entradas_n
    assert chave == ("f1", "tcp", 9009, "203.0.113.150", "192.168.1.104", 9009, "179.238.105.35",
                     "RECPÇÃO DE ALARMES", "conectou")
    assert rec.entradas_n[chave] == 2 and rec.entradas_bytes[chave] == 922
    assert rec.fila.empty()


def test_entrada_bloqueio_nao_conta_duas_vezes():
    rec = _rec_fw()
    rec.datagram_received(GEO, DO_FW)
    rec.datagram_received(FECHOU_SEM, DO_FW)
    assert _por_resultado(rec) == Counter({"bloqueado": 1})
    assert rec.sonicwall[("geoip", "179.238.105.246")] == 1  # a TV continua igual


def test_entrada_bloqueio_depois_do_537():
    rec = _rec_fw()
    rec.datagram_received(FECHOU_SEM, DO_FW)
    rec.datagram_received(GEO, DO_FW)
    assert _por_resultado(rec) == Counter({"sem_resposta": 1, "bloqueado": 1})  # limite aceito no desenho


def test_entrada_lembra_bloqueio_so_60s():
    agora = [0.0]
    rec = _rec_fw(lambda: agora[0])
    rec.datagram_received(GEO, DO_FW)
    agora[0] = 61.0
    rec.datagram_received(FECHOU_SEM, DO_FW)
    assert _por_resultado(rec) == Counter({"bloqueado": 1, "sem_resposta": 1})


def test_entrada_teto(monkeypatch):
    monkeypatch.setattr(syslog, "MAX_CHAVES_ENTRADA", 3)
    monkeypatch.setattr(syslog, "MAX_BLOQUEIOS_RECENTES", 2)
    rec = _rec_fw()
    for i in range(5):
        rec.datagram_received(FECHOU_OK.replace(b"179.238.105.35", f"179.238.105.{40 + i}".encode()), DO_FW)
        rec.datagram_received(GEO.replace(b"179.238.105.246", f"179.238.106.{i}".encode()), DO_FW)
    assert len(rec.entradas_n) == 3
    assert rec.descartes["entrada_teto", ""] == 7
    assert len(rec.bloqueios_recentes) == 2


async def test_gravar_entradas_lote(db):
    rec = _rec_fw()
    rec.datagram_received(FECHOU_OK, DO_FW)
    with pytest.raises(TimeoutError):
        await asyncio.wait_for(syslog.gravar_entradas(db, rec, intervalo_s=0.05), 0.2)
    [d] = await db.entradas_fw.find({}, {"_id": 0}).to_list(None)
    assert {k: d[k] for k in ("fw_id", "proto", "porta", "ip_interno", "ip_externo", "resultado", "n", "bytes")} == {
        "fw_id": "f1", "proto": "tcp", "porta": 9009, "ip_interno": "192.168.1.104", "ip_externo": "179.238.105.35",
        "resultado": "conectou", "n": 1, "bytes": 461}
    assert d["quando"] and d["regra"] == "RECPÇÃO DE ALARMES" and d["ip_publico"] == "203.0.113.150"
    assert not rec.entradas_n and not rec.entradas_bytes
