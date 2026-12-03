from datetime import UTC, datetime
from pathlib import Path

import pytest

from nodebeat import sonicwall

_LINHAS = (Path(__file__).parent / "amostras_sonicwall.txt").read_bytes().splitlines()
AMOSTRAS = [x for x in _LINHAS if x.strip() and not x.startswith(b"#")]
# (linha, tipo esperado): o comentário "# m=<n> <tipo>" logo antes de cada linha
ESPERADOS = [(x, None if c.split()[-1] == b"none" else c.split()[-1].decode())
             for c, x in zip(_LINHAS, _LINHAS[1:]) if c.startswith(b"# m=")]
IPS = (b'<134>id=firewall sn=C0EAE4000000 time="2026-11-30 10:42:01 UTC" m=82 c=32 msg="Port scan a=b" '
       b'src=203.0.113.9:51234:X1 dst=192.168.88.52:554:X0')
AGORA = datetime(2026, 11, 30, 13, tzinfo=UTC)
REDES = ["192.168.88.0/24"]


def test_parse_aspas_e_pri():
    c = sonicwall.parse(IPS)
    assert c["m"] == "82" and c["msg"] == "Port scan a=b"
    assert c["time"] == "2026-11-30 10:42:01 UTC" and c["src"] == "203.0.113.9:51234:X1"
    assert c["id"] == "firewall"


def test_parse_linha_sem_pares():
    assert sonicwall.parse(b"lixo") == {}


def test_parse_amostras_nao_quebram():
    for linha in AMOSTRAS:
        c = sonicwall.parse(linha)
        assert c["m"].isdigit() and c["msg"]


def test_endereco():
    assert sonicwall.endereco("203.0.113.9:51234:X1") == ("203.0.113.9", 51234, "X1")
    assert sonicwall.endereco("203.0.113.9") == ("203.0.113.9", None, None)
    assert sonicwall.endereco("192.168.88.10::X0") == ("192.168.88.10", None, "X0")
    assert sonicwall.endereco(None) == (None, None, None)


def test_evento_captura_guarda_bruto():
    ev = sonicwall.evento(IPS, "f1", AGORA, REDES, captura=True)
    assert ev["fw_id"] == "f1" and ev["recebido_em"] == AGORA
    assert ev["direcao"] == "entrada" and ev["interno_ip"] == "192.168.88.52" and ev["externo_ip"] == "203.0.113.9"
    assert (ev["msg_id"], ev["categoria"], ev["src_porta"], ev["dst_porta"]) == (82, "32", 51234, 554)
    assert ev["texto"] == "Port scan a=b" and ev["bruto"] == IPS.decode()


def test_evento_sem_captura_descarta():
    assert sonicwall.evento(next(x for x, t in ESPERADOS if t is None), "f1", AGORA, REDES, captura=False) is None


@pytest.mark.parametrize(("linha", "tipo"), ESPERADOS)
def test_classifica_amostra(linha, tipo):
    assert sonicwall.classificar(sonicwall.parse(linha)) == tipo


def test_amostra_tem_esperados():
    assert len(ESPERADOS) == len(AMOSTRAS) >= 6


def test_tunel_e_wan():
    tunel = sonicwall.evento(b'<134>m=999 c=16 msg="IKE Responder: Tunnel down - peer not responding" '
                             b'src=198.51.100.7:500:X1 dst=203.0.113.1:500:X1', "f1", AGORA, REDES, captura=False)
    assert (tunel["tipo"], tunel["estado"]) == ("vpn_tunel", "down")
    assert tunel["motivo"] == "IKE Responder: Tunnel down - peer not responding"
    wan = sonicwall.evento(b'<134>m=998 c=4 msg="PPPoE disconnected: LCP echo timeout"', "f1", AGORA, REDES,
                           captura=False)
    assert (wan["tipo"], wan["estado"]) == ("wan", "down")
    up = sonicwall.evento(b'<134>m=997 msg="PPPoE connected"', "f1", AGORA, REDES, captura=False)
    assert up["estado"] == "up"


def test_palavras_sem_msg_id_conhecido():
    assert sonicwall.classificar({"m": "99999", "msg": "Botnet Filter: blocked"}) == "botnet"
    assert sonicwall.classificar({"msg": "Connection Opened"}) is None
    assert sonicwall.classificar({"msg": "Administrator login denied due to bad credentials"}) == "login_admin_falha"
    assert sonicwall.classificar({"msg": "SSL VPN login failed: wrong password"}) == "login_vpn_falha"
    assert sonicwall.classificar({"msg": "Global VPN Client user login successful"}) == "login_vpn"
    assert sonicwall.classificar({"msg": "WAN Failover: X1 link down, switching to X2"}) == "wan"


def test_evento_sem_captura_guarda_seguranca():
    ev = sonicwall.evento(AMOSTRAS[1], "f1", AGORA, REDES, captura=False)
    assert ev["tipo"] == "botnet" and ev["bruto"] is None and ev["estado"] is None and ev["motivo"] is None
    assert sonicwall.classificar({"msg": "User unliked strike"}) is None  # "ike" só como palavra


def test_usuario_de_user():
    ev = sonicwall.evento(b'm=29 msg="Administrator login allowed" user="joao"', "f1", AGORA, REDES, captura=True)
    assert ev["usuario"] == "joao"


def test_direcao_saida_e_interna():
    saida = sonicwall.evento(AMOSTRAS[1], "f1", AGORA, REDES, captura=True)
    assert (saida["direcao"], saida["interno_ip"], saida["externo_ip"]) == ("saida", "192.168.88.40", "198.51.100.66")
    interna = sonicwall.evento(AMOSTRAS[3], "f1", AGORA, REDES, captura=True)
    assert interna["direcao"] == "interna" and interna["usuario"] == "admin"


def test_linha_enorme_truncada():
    c = sonicwall.parse(b"m=1 msg=" + b"x" * 10_000)
    assert len(c["msg"]) < 2048


def test_login_admin_pela_wan_tem_externo():
    # dst = IP público do próprio SonicWall: o login vem da internet mesmo sem o dst estar na LAN
    linha = b'm=29 msg="Administrator login allowed" usr="admin" src=198.51.100.9:50000:X1 dst=203.0.113.1:443:X1'
    for ips_sede in ([], ["203.0.113.1"]):
        ev = sonicwall.evento(linha, "f1", AGORA, REDES, captura=False, ips_sede=ips_sede)
        assert (ev["direcao"], ev["externo_ip"]) == ("entrada", "198.51.100.9")


def test_sem_sede_redes_lan_privada_conta_como_sede():
    ev = sonicwall.evento(AMOSTRAS[1], "f1", AGORA, [], captura=False)  # botnet de 192.168.88.40
    assert (ev["direcao"], ev["interno_ip"], ev["externo_ip"]) == ("saida", "192.168.88.40", "198.51.100.66")


def _real(m: int) -> bytes:
    return next(x for x, _ in ESPERADOS if f" m={m} ".encode() in x)


def test_codigo():
    assert sonicwall.codigo(_real(98)) == 98 and sonicwall.codigo(_real(1198)) == 1198
    assert sonicwall.codigo(b"x") is None and sonicwall.codigo(b"") is None


def test_ataque_de_fora():
    assert sonicwall.ataque(_real(1198)) == ("geoip", "179.238.105.246")
    assert sonicwall.ataque(_real(1200)) == ("botnet", "77.91.71.30")


def test_ataque_ignora_ruido_origem_privada_e_lixo():
    for m in (97, 98, 537, 82):
        assert sonicwall.ataque(_real(m)) is None
    assert sonicwall.ataque(_real(1198).replace(b"src=179.238.105.246", b"src=192.168.88.50")) is None
    assert sonicwall.ataque(b"\xff\x00 m=1198 src=lixo:1") is None
