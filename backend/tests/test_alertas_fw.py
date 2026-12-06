from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

from nodebeat import alertas_fw

AGORA = datetime(2026, 11, 30, 17, tzinfo=UTC)  # 14h BRT
CADASTRO = AGORA - timedelta(days=10)


def ev(tipo, interno=None, externo=None, direcao=None, quando=AGORA, **kw):
    return {"tipo": tipo, "interno_ip": interno, "externo_ip": externo, "direcao": direcao,
            "recebido_em": quando, "texto": kw.pop("texto", ""), **kw}


def pais_fake(ip):
    return SimpleNamespace(cc={"203.0.113.9": "US", "198.51.100.7": "BR"}.get(ip, "BR"), nome="x")


def avaliar(eventos, ultimos=None, contagem_7d=0, ultimo_evento=AGORA, agora=AGORA, **kw):
    return alertas_fw.avaliar(eventos, ultimo_evento, CADASTRO, ultimos or {}, agora, contagem_7d,
                              pais=pais_fake, **kw)


def tipos(alertas):
    return sorted(a["tipo"] for a in alertas)


def test_botnet_gera_um_por_aparelho():
    out = avaliar([ev("botnet", "192.168.88.52", "203.0.113.9"), ev("botnet", "192.168.88.52", "203.0.113.9"),
                   ev("botnet", "192.168.88.31", "203.0.113.9")])
    assert tipos(out) == ["botnet", "botnet"]
    assert {a["chave"] for a in out} == {"botnet:192.168.88.52", "botnet:192.168.88.31"}
    assert all(a["inicio"] == AGORA and "203.0.113.9" in a["detalhe"] for a in out)


def test_dedupe_6h():
    e = [ev("botnet", "192.168.88.52", "203.0.113.9")]
    assert avaliar(e, {"botnet:192.168.88.52": AGORA - timedelta(hours=5)}) == []
    assert len(avaliar(e, {"botnet:192.168.88.52": AGORA - timedelta(hours=7)})) == 1


def test_malware_e_ataque_interno():
    out = avaliar([ev("malware", "192.168.88.31", "198.51.100.20", "entrada"),
                   ev("ips", "192.168.88.40", "203.0.113.9", "saida"),
                   ev("ips", "192.168.88.41", None, "interna")])
    assert tipos(out) == ["ataque_interno", "ataque_interno", "malware"]


def test_ips_entrada_nao_alerta_um_a_um():
    e = [ev("ips", "192.168.88.52", "203.0.113.9", "entrada")] * 3
    assert avaliar(e, contagem_7d=700, contagem_24h=3) == []


def test_surto():
    out = avaliar([], contagem_7d=70, contagem_24h=40)  # habitual 10/dia; 40 > 3x e >= 20
    assert tipos(out) == ["surto_ataques"]
    assert avaliar([], contagem_7d=70, contagem_24h=19) == []
    assert avaliar([], {"surto_ataques:": AGORA - timedelta(hours=1)}, contagem_7d=70, contagem_24h=40) == []


def test_forca_bruta_10_em_10min():
    assert tipos(avaliar([], falhas_10min=10)) == ["admin_forca_bruta"]
    assert avaliar([], falhas_10min=9) == []
    assert avaliar([], {"admin_forca_bruta:": AGORA - timedelta(minutes=30)}, falhas_10min=12) == []


def test_admin_externo_sempre():
    out = avaliar([ev("login_admin", "192.168.88.1", "203.0.113.9", usuario="admin"),
                   ev("login_admin", "192.168.88.1", "203.0.113.10", usuario="admin")],
                  {"admin_externo:192.168.88.1": AGORA})
    assert tipos(out) == ["admin_externo", "admin_externo"]
    assert avaliar([ev("login_admin", "192.168.88.1", None, "interna")]) == []


def test_config_alterada_junta_30min():
    e = [ev("config", usuario="admin", texto="Configuration changed")] * 3
    assert tipos(avaliar(e)) == ["config_alterada"]
    assert avaliar(e, {"config_alterada:": AGORA - timedelta(minutes=10)}) == []


def test_vpn_login_estranho():
    assert tipos(avaliar([ev("login_vpn", None, "203.0.113.9", usuario="joao")])) == ["vpn_login_estranho"]
    assert avaliar([ev("login_vpn", None, "198.51.100.7", usuario="joao")]) == []
    madrugada = AGORA.replace(hour=6)  # 3h BRT
    out = avaliar([ev("login_vpn", None, "198.51.100.7", quando=madrugada, usuario="joao")], agora=madrugada,
                  ultimo_evento=madrugada)
    assert tipos(out) == ["vpn_login_estranho"]


def test_tunel_caiu_por_peer():
    caiu = [ev("vpn_tunel", None, "198.51.100.7", estado="down", motivo="peer not responding"),
            ev("vpn_tunel", None, "198.51.100.8", estado="down", motivo="x")]
    out = avaliar(caiu)
    assert tipos(out) == ["tunel_caiu", "tunel_caiu"]
    assert any("peer not responding" in a["detalhe"] for a in out)
    assert avaliar(caiu[:1], {"tunel_caiu:198.51.100.7": AGORA - timedelta(minutes=20)}) == []
    assert avaliar([ev("vpn_tunel", None, "198.51.100.7", estado="up")]) == []


def test_wan():
    assert tipos(avaliar([ev("wan", estado="down", texto="PPPoE disconnected")])) == ["wan_caiu"]
    assert tipos(avaliar([ev("wan", estado="down", texto="WAN Failover: X1 down, using X2")])) == ["failover"]
    novo = [ev("wan", estado="up", texto="PPPoE connected, IP address 203.0.113.50")]
    assert tipos(avaliar(novo, ip_publico="203.0.113.40")) == ["ip_publico_mudou"]
    assert avaliar(novo, ip_publico="203.0.113.50") == []
    assert avaliar(novo, ip_publico=None) == []
    assert alertas_fw.ip_pppoe(novo[0]) == "203.0.113.50"


def test_mudo_sem_nunca_receber():
    out = avaliar([], ultimo_evento=None, agora=CADASTRO + timedelta(minutes=31))
    assert tipos(out) == ["firewall_mudo"]
    assert avaliar([], ultimo_evento=None, agora=CADASTRO + timedelta(minutes=29)) == []


def test_mudo_um_por_silencio():
    parou = AGORA - timedelta(hours=2)
    assert avaliar([], {"firewall_mudo:": parou + timedelta(minutes=31)}, ultimo_evento=parou) == []
    assert tipos(avaliar([], {"firewall_mudo:": parou - timedelta(days=1)}, ultimo_evento=parou)) == ["firewall_mudo"]


def test_detalhe_usa_nome_do_aparelho():
    (a,) = avaliar([ev("botnet", "192.168.88.52", "203.0.113.9")],
                   nome=lambda ip: "DVR recepção (Hikvision · 192.168.88.52)")
    assert a["detalhe"].startswith("DVR recepção (Hikvision · 192.168.88.52) contatou botnet em 203.0.113.9")


def test_tunel_caiu_so_peer_conhecido():
    scanner = [ev("vpn_tunel", None, "203.0.113.77", estado="down", motivo="IKE negotiation failed")]
    assert avaliar(scanner, peers_vpn={"198.51.100.7"}) == []  # ruído IKE da internet não é túnel nosso
    conhecido = [ev("vpn_tunel", None, "198.51.100.7", estado="down", motivo="x")]
    assert avaliar(conhecido, peers_vpn={"198.51.100.7"}) == []  # com tabela, a queda vem dela (2 min)
    assert tipos(avaliar(scanner, peers_vpn=None)) == ["tunel_caiu"]  # sem tabela de SAs: alerta como antes
