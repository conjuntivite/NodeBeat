from datetime import UTC, datetime, timedelta

from nodebeat import aparelhos_switch as a
from nodebeat import store
from tests.test_worker import db  # noqa: F401

T = datetime(2026, 12, 5, 12, tzinfo=UTC)


def linha(mac, porta, ip=None, visto=T, **kw):
    return {"mac": mac, "porta": porta, "ip": ip, "nome": None, "fabricante": None,
            "visto_primeiro": T - timedelta(days=3), "visto_ultimo": visto, "porta_anterior": None,
            "trocou_em": None} | kw


PORTAS = {"0/1": {"up": True, "velocidade": 1000, "desde": T.isoformat()},
          "0/2": {"up": False, "velocidade": None, "desde": T.isoformat()},
          "0/3": {"up": False, "velocidade": None, "desde": T.isoformat()},
          "0/24": {"up": True, "velocidade": 1000, "desde": T.isoformat()}}


def test_num_porta():
    assert [a.num_porta(n) for n in ("0/12", "12", "Porta 3", "ge-0")] == ["12", "12", "3", "0"]


def test_ips_livres_agrupa_faixas_e_tira_rede_e_broadcast():
    r = a.ips_livres("192.168.1.0/29", {"192.168.1.1", "192.168.1.4"})
    assert r == {"rede": "192.168.1.0/29", "motivo": None,
                 "faixas": [{"de": "192.168.1.2", "ate": "192.168.1.3", "n": 2},
                            {"de": "192.168.1.5", "ate": "192.168.1.6", "n": 2}]}


def test_ips_livres_rede_grande_ou_desconhecida_da_motivo():
    assert a.ips_livres("10.0.0.0/16", set())["motivo"] == "Rede maior que /22: não calculado"
    assert a.ips_livres(None, set()) == {"rede": None, "faixas": [], "motivo": "Rede do switch não identificada"}


def test_montar_porta_de_outro_switch_vira_uplink_e_resto_lista():
    linhas = [linha("aa:00:00:00:00:01", "0/1", "192.168.1.50"),
              linha("aa:00:00:00:00:02", "0/1", "192.168.1.51"),   # 2 na mesma porta, sem switch: lista os dois
              linha("bb:00:00:00:00:09", "0/24", "192.168.1.2"),    # IP de outro switch cadastrado
              linha("cc:00:00:00:00:03", "0/24", "192.168.1.60")]
    r = a.montar(linhas, PORTAS, {"192.168.1.2"}, set(), T)
    assert [x["mac"] for x in r["aparelhos"]] == ["aa:00:00:00:00:01", "aa:00:00:00:00:02"]
    assert r["uplinks"] == [{"porta": "0/24", "n": 2}]
    assert r["aparelhos"][0]["link"] == {"up": True, "velocidade": 1000, "desde": T.isoformat()}


def test_montar_uplink_do_unifi_pelo_numero():
    r = a.montar([linha("aa:00:00:00:00:01", "24")], PORTAS, set(), {"24"}, T)
    assert r["aparelhos"] == [] and r["uplinks"] == [{"porta": "24", "n": 1}]


def test_presente_trocou_e_ip_repetido():
    linhas = [linha("aa:00:00:00:00:01", "0/1", "192.168.1.80", porta_anterior="0/3", trocou_em=T - timedelta(hours=2)),
              linha("aa:00:00:00:00:02", "0/1", "192.168.1.80", visto=T - timedelta(minutes=30)),
              linha("aa:00:00:00:00:03", "0/1", "192.168.1.90", visto=T - timedelta(days=2),
                    porta_anterior="0/2", trocou_em=T - timedelta(days=2))]
    r = a.montar(linhas, PORTAS, set(), set(), T)
    ap = {x["mac"]: x for x in r["aparelhos"]}
    assert ap["aa:00:00:00:00:01"]["presente"] and ap["aa:00:00:00:00:01"]["porta_anterior"] == "0/3"
    assert not ap["aa:00:00:00:00:02"]["presente"]
    assert not ap["aa:00:00:00:00:03"]["presente"] and ap["aa:00:00:00:00:03"]["porta_anterior"] is None  # troca > 24 h
    assert r["ips_repetidos"] == [{"ip": "192.168.1.80", "macs": ["aa:00:00:00:00:01", "aa:00:00:00:00:02"]}]
    assert ap["aa:00:00:00:00:01"]["visto_ultimo"] == T.isoformat()


def test_ordem_por_porta_e_mac():
    linhas = [linha("aa:00:00:00:00:09", "0/24"), linha("aa:00:00:00:00:02", "0/3", visto=T - timedelta(days=1)),
              linha("aa:00:00:00:00:01", "0/3")]
    assert [x["mac"] for x in a.montar(linhas, PORTAS, set(), set(), T)["aparelhos"]] == [
        "aa:00:00:00:00:01", "aa:00:00:00:00:02", "aa:00:00:00:00:09"]


def test_portas_livres_sem_link_e_sem_mac_em_7_dias():
    linhas = [linha("aa:00:00:00:00:01", "0/2", visto=T - timedelta(days=6)),
              linha("aa:00:00:00:00:02", "0/3", visto=T - timedelta(days=8))]
    assert a.montar(linhas, PORTAS, set(), set(), T)["portas_livres"] == ["0/3"]


async def test_gravar_upsert_troca_de_porta_ip_ultimo_conhecido_e_limpeza(db):
    await store.gravar_aparelhos_switch(db, "e1", [{"mac": "aa:00:00:00:00:01", "porta": "0/1", "ip": "192.168.1.5",
                                                   "nome": "dvr", "fabricante": "Hik"}], T)
    await store.gravar_aparelhos_switch(db, "e1", [{"mac": "aa:00:00:00:00:01", "porta": "0/2", "ip": None,
                                                   "nome": None, "fabricante": "Hik"}], T + timedelta(minutes=5))
    [l] = await store.listar_aparelhos_switch(db, "e1")
    assert (l["porta"], l["porta_anterior"], l["trocou_em"]) == ("0/2", "0/1", T + timedelta(minutes=5))
    assert l["ip"] == "192.168.1.5" and l["nome"] == "dvr"          # vazio não apaga o último conhecido
    assert l["visto_primeiro"] == T and l["visto_ultimo"] == T + timedelta(minutes=5)
    await store.gravar_aparelhos_switch(db, "e1", [{"mac": "aa:00:00:00:00:01", "porta": "0/2", "ip": None,
                                                   "nome": None, "fabricante": "Hik"}], T + timedelta(minutes=10))
    [l] = await store.listar_aparelhos_switch(db, "e1")
    assert (l["porta_anterior"], l["trocou_em"]) == ("0/1", T + timedelta(minutes=5))  # mesma porta: não mexe
    assert await store.listar_aparelhos_switch(db, "outro") == []
    await store.gravar_aparelhos_switch(db, "e1", [], T + timedelta(days=31))
    assert await store.listar_aparelhos_switch(db, "e1") == []      # > 30 dias sem ver: some


def test_portas_livres_e_link_pelo_nome_exato_quando_ha_nome():
    portas = {"Gi1/0/1": {"up": False, "velocidade": None, "desde": T.isoformat()},
              "Te1/0/1": {"up": False, "velocidade": None, "desde": T.isoformat()}}
    r = a.montar([linha("aa:00:00:00:00:01", "Gi1/0/1")], portas, set(), set(), T)
    assert r["portas_livres"] == ["Te1/0/1"]  # Te1/0/1 não é a "1" do Gi1/0/1
    r = a.montar([linha("aa:00:00:00:00:01", "1")], portas, set(), set(), T)  # linha do UniFi: casa pelo número
    assert r["portas_livres"] == []


def test_uplink_pelo_mac_de_outro_switch_sem_ip():
    linhas = [linha("02:00:00:00:00:09", "0/24"), linha("cc:00:00:00:00:03", "0/24")]
    r = a.montar(linhas, PORTAS, set(), set(), T, macs_switches={"02:00:00:00:00:09"})
    assert r["aparelhos"] == [] and r["uplinks"] == [{"porta": "0/24", "n": 2}]


def test_montar_lista_portas_em_ordem_com_estado():
    linhas = [linha("aa:00:00:00:00:01", "0/1"), linha("02:00:00:00:00:09", "0/24")]
    r = a.montar(linhas, PORTAS, set(), set(), T, macs_switches={"02:00:00:00:00:09"})
    assert r["portas"] == [{"nome": "0/1", "estado": "uso"}, {"nome": "0/2", "estado": "livre"},
                           {"nome": "0/3", "estado": "livre"}, {"nome": "0/24", "estado": "uplink"}]
