from datetime import UTC, date, datetime, timedelta

from nodebeat.classificacao import classificar, dia_br, rajada

T0 = datetime(2026, 12, 8, 12, tzinfo=UTC)
D1, D2 = date(2026, 12, 7), date(2026, 12, 8)


def c(**kw):
    base = {"cliente": False, "botnet": False, "rajada": False, "portas": set(), "pais": None, "dias": set(),
            "tentativas": 1}
    r = classificar(**(base | kw))
    return r and (r["comportamento"], r["acao"])


def test_cliente_validado():
    assert c(cliente=True) == ("Cliente validado", "Monitoramento de disponibilidade")


def test_botnet():
    assert c(botnet=True) == ("Botnet", "Bloqueio pelo SonicWall")


def test_flood():
    assert c(rajada=True) == ("Possível flood", "Investigar possível flood")


def test_port_scan_a_partir_de_10_portas():
    assert c(portas={f"tcp/{p}" for p in range(10)}) == ("Possível port scan", "Alerta de possível port scan")
    assert c(portas={f"tcp/{p}" for p in range(9)}, pais="US") is None


def test_estrangeiro_recorrente_em_2_dias():
    assert c(pais="US", dias={D1, D2}) == ("Estrangeiro recorrente", "Alerta de segurança")
    assert c(pais="US", dias={D2}) is None


def test_brasileiro_mesma_porta():
    assert c(pais="BR", portas={"ssh"}, tentativas=3) == ("Mesma porta", "Verificar possível equipamento de cliente")


def test_brasileiro_mesma_porta_com_uma_tentativa_fica_sem_classificacao():
    assert c(pais="BR", portas={"ssh"}, tentativas=1) is None


def test_cliente_vence_botnet():
    assert c(cliente=True, botnet=True, rajada=True)[0] == "Cliente validado"


def test_botnet_vence_flood():
    assert c(botnet=True, rajada=True)[0] == "Botnet"


def test_pais_desconhecido_nao_e_estrangeiro_nem_mesma_porta():
    assert c(pais=None, dias={D1, D2}, portas={"ssh"}, tentativas=5) is None


def test_sem_sinal_e_none():
    assert c() is None


def test_rajada_10_em_10_minutos():
    assert rajada([T0 + timedelta(minutes=i) for i in range(10)])  # 10 em 9 min
    assert not rajada([T0 + timedelta(seconds=73 * i) for i in range(10)])  # 10 em ~11 min
    assert not rajada([])


def test_dia_no_horario_de_brasilia():
    assert dia_br(datetime(2026, 12, 8, 2, 30, tzinfo=UTC)) == D1


def test_barrados_rajada_por_lote_e_ordem():
    from nodebeat.classificacao import barrados
    lotes = [{"ip": "1.1.1.1", "tipo": "geoip", "n": 12, "quando": T0},
             {"ip": "2.2.2.2", "tipo": "geoip", "n": 1, "quando": T0},
             {"ip": "2.2.2.2", "tipo": "botnet", "n": 1, "quando": T0 + timedelta(minutes=1)}]
    out = barrados(lotes, {}, set(), pais_de=lambda ip: None)
    assert [x["ip"] for x in out] == ["1.1.1.1", "2.2.2.2"]
    assert out[0]["classificacao"]["comportamento"] == "Possível flood"
    assert out[1]["tipos"] == ["botnet", "geoip"] and out[1]["n"] == 2
    assert out[1]["primeiro"] == T0 and out[1]["ultimo"] == T0 + timedelta(minutes=1)
