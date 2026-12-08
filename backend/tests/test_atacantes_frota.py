from datetime import UTC, datetime, timedelta

from nodebeat import atacantes_frota
from nodebeat.geoip import Pais
from nodebeat.painel import Ctx

CTX = Ctx(["10.1.0.0/16"], ["198.51.100.7"])
NOMES = {"a": "MK A", "b": "MK B", "c": "MK C"}
T0 = datetime(2026, 12, 7, 12, tzinfo=UTC)


def falha(ip, mk="a", via="ssh", t=0):
    return {"mk_id": mk, "tipo": "login_falha", "campos": {}, "severidade": "crit",
            "recebido_em": T0 + timedelta(seconds=t), "mensagem": f"login failure for user root from {ip} via {via}"}


def login(ip, usuario="admin", mk="a", via="winbox", t=0):
    return {"mk_id": mk, "tipo": "login", "campos": {"ip": ip, "usuario": usuario, "via": via}, "severidade": "info",
            "recebido_em": T0 + timedelta(seconds=t), "mensagem": f"user {usuario} logged in from {ip} via {via}"}


def ag(evs, **kw):
    return atacantes_frota.agrupar(evs, NOMES, CTX, lambda ip: Pais("CN", "China", 0, 0) if ip.startswith("203.") else None,
                                   lambda ip: "CHINANET" if ip.startswith("203.") else None, **kw)


def test_junta_o_mesmo_ip_em_varias_mks():
    [x], total = ag([falha("203.0.113.5", "b", t=1), falha("203.0.113.5", "a", t=2),
                        falha("203.0.113.5", "a", via="ftp", t=3)])
    assert total == 1
    assert x["ip"] == "203.0.113.5" and x["pais"] == "CN" and x["pais_nome"] == "China" and x["provedor"] == "CHINANET"
    assert x["mks"] == [{"mk_id": "a", "nome": "MK A"}, {"mk_id": "b", "nome": "MK B"}]
    assert x["tentativas"] == 3 and x["vias"] == ["ftp", "ssh"] and x["entrou"] is False and x["usuarios"] == []
    assert x["primeiro"] == (T0 + timedelta(seconds=1)).isoformat() and x["ultimo"] == (T0 + timedelta(seconds=3)).isoformat()


def test_login_depois_de_5_falhas_e_forca_bruta():
    evs = [falha("203.0.113.9", t=i) for i in range(5)] + [login("203.0.113.9", "admin", t=10)]
    [x], _ = ag(evs)
    assert x["entrou"] and x["forca_bruta"] and x["usuarios"] == ["admin"] and x["tentativas"] == 5
    assert x["vias"] == ["ssh", "winbox"]


def test_login_sem_falhas_antes_nao_e_forca_bruta():
    # falhas depois do login e falhas em outra MK não contam
    evs = ([falha("203.0.113.9", "b", t=i) for i in range(5)] + [login("203.0.113.9", t=10)]
           + [falha("203.0.113.9", t=20 + i) for i in range(5)])
    [x], _ = ag(evs)
    assert x["entrou"] and not x["forca_bruta"]
    [y], _ = ag([falha("203.0.113.8", t=i) for i in range(4)] + [login("203.0.113.8", t=10)])
    assert not y["forca_bruta"]


def test_ip_interno_e_mk_apagada_ficam_de_fora():
    linhas, _ = ag([falha("10.1.2.3"), falha("198.51.100.7"), login("10.1.2.3"), falha("203.0.113.5", "apagada"),
                    login("203.0.113.6", "monitor")])
    assert linhas == []
    [x], _ = ag([falha("192.0.2.1")])  # sem país nem provedor
    assert x["pais"] is None and x["pais_nome"] is None and x["provedor"] is None


def test_ordem_entrou_mks_tentativas_e_teto():
    evs = ([falha("203.0.113.1", t=i) for i in range(9)]  # muitas tentativas, 1 MK
           + [falha("203.0.113.2", "a"), falha("203.0.113.2", "b")]  # 2 MKs
           + [falha("203.0.113.3", "c"), login("203.0.113.3", mk="c", t=5)])  # entrou
    linhas, total = ag(evs)
    assert [x["ip"] for x in linhas] == ["203.0.113.3", "203.0.113.2", "203.0.113.1"] and total == 3
    linhas, total = ag(evs, max_linhas=2)
    assert [x["ip"] for x in linhas] == ["203.0.113.3", "203.0.113.2"] and total == 3


def classe(evs, ip, **kw):
    return next(x for x in ag(evs, **kw)[0] if x["ip"] == ip)["classificacao"]


def test_ip_de_mk_cadastrada_e_cliente_validado():
    assert classe([falha("203.0.113.5")], "203.0.113.5",
                  ips_clientes=frozenset({"203.0.113.5"}))["comportamento"] == "Cliente validado"


def test_ip_botnet_do_sonicwall():
    c = classe([falha("203.0.113.5")], "203.0.113.5", ips_botnet=frozenset({"203.0.113.5"}))
    assert c == {"comportamento": "Botnet", "acao": "Bloqueio pelo SonicWall"}


def test_10_falhas_em_5_minutos_e_flood():
    evs = [falha("198.18.0.9", mk="ab"[i % 2], t=30 * i) for i in range(10)]
    assert classe(evs, "198.18.0.9")["comportamento"] == "Possível flood"


def test_brasileiro_sempre_no_mesmo_servico():
    evs = [falha("200.1.1.1", t=i * 3600) for i in range(3)]
    c = atacantes_frota.agrupar(evs, NOMES, CTX, lambda ip: Pais("BR", "Brasil", 0, 0), lambda ip: None)[0][0]
    assert c["classificacao"]["comportamento"] == "Mesma porta"


def test_sem_sinal_fica_sem_classificacao():
    assert classe([falha("198.18.0.9")], "198.18.0.9") is None


def test_mesma_porta_olha_so_os_servicos_das_falhas():
    evs = [falha("200.1.1.1", via="ssh", t=i) for i in range(3)] + [login("200.1.1.1", via="winbox", t=9)]
    [x] = atacantes_frota.agrupar(evs, NOMES, CTX, lambda ip: Pais("BR", "Brasil", 0, 0), lambda ip: None)[0]
    assert x["vias"] == ["ssh", "winbox"] and x["classificacao"]["comportamento"] == "Mesma porta"
