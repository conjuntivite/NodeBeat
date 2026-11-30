from datetime import UTC, datetime
from pathlib import Path

from nodebeat import sonicwall

AMOSTRAS = (Path(__file__).parent / "amostras_sonicwall.txt").read_bytes().splitlines()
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
    assert sonicwall.evento(IPS, "f1", AGORA, REDES, captura=False) is None


def test_direcao_saida_e_interna():
    saida = sonicwall.evento(AMOSTRAS[1], "f1", AGORA, REDES, captura=True)
    assert (saida["direcao"], saida["interno_ip"], saida["externo_ip"]) == ("saida", "192.168.88.40", "198.51.100.66")
    interna = sonicwall.evento(AMOSTRAS[3], "f1", AGORA, REDES, captura=True)
    assert interna["direcao"] == "interna" and interna["usuario"] == "admin"


def test_linha_enorme_truncada():
    c = sonicwall.parse(b"m=1 msg=" + b"x" * 10_000)
    assert len(c["msg"]) < 2048
