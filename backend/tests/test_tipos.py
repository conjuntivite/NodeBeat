import pytest

from nodebeat.tipos import tipo_aparelho

FIXO = "24:0f:9b:60:4f:9d"  # MAC de fábrica (bit local desligado)


@pytest.mark.parametrize("mac, fab, esperado", [
    ("16:8b:b3:73:8f:e6", None, ("MAC aleatório", False)),
    ("1e:78:95:9f:e9:ec", "Apple, Inc.", ("MAC aleatório", False)),  # o bit local vale mais que o prefixo
    (FIXO, "Hangzhou Hikvision Digital Technology Co.,Ltd.", ("Câmera", False)),
    (FIXO, "Hangzhou Microimage Software Co., Ltd", ("Câmera", False)),
    (FIXO, "Intelbras", ("Câmera", True)),
    (FIXO, "Proxmox Server Solutions GmbH", ("Máquina virtual", False)),
    (FIXO, "PCS Systemtechnik GmbH", ("Máquina virtual", False)),
    (FIXO, "Intel Corporate", ("Computador", False)),
    (FIXO, "ASRock Incorporation", ("Computador", False)),
    (FIXO, "REALTEK SEMICONDUCTOR CORP.", ("Computador", True)),
    (FIXO, "Motorola Mobility LLC, a Lenovo Company", ("Celular", False)),
    (FIXO, "Xiaomi Communications Co Ltd", ("Celular", True)),
    (FIXO, "Samsung Electronics.,LTD", ("Celular ou TV", True)),
    (FIXO, "Apple, Inc.", ("Celular ou computador", True)),
    (FIXO, "Seiko Epson Corporation", ("Impressora", False)),
    (FIXO, "Brother industries, LTD.", ("Impressora", False)),
    (FIXO, "HP Inc.", ("Computador ou impressora", True)),
    (FIXO, "Hewlett Packard", ("Computador ou impressora", True)),
    (FIXO, "Hewlett Packard Enterprise", ("Servidor ou rede", True)),
    (FIXO, "Ubiquiti Inc", ("Rede", False)),
    (FIXO, "SonicWall", ("Rede", False)),
    (FIXO, "Routerboard.com", ("Rede", False)),
    (FIXO, "TP-LINK TECHNOLOGIES CO.,LTD.", ("Rede", True)),
    (FIXO, "Grandstream Networks, Inc.", ("Telefone IP", False)),
    (FIXO, "Control iD", ("Controle de acesso", False)),
    (FIXO, "Espressif Inc.", ("IoT / placa", False)),
    (FIXO, "Raspberry Pi Foundation", ("IoT / placa", False)),
    (FIXO, "Hui Zhou Gaoshengda Technology Co.,LTD", (None, False)),  # sem regra: não chuta
    (FIXO, None, (None, False)),
    ("lixo", None, (None, False)),
])
def test_tipo_aparelho(mac, fab, esperado):
    assert tipo_aparelho(mac, fab) == esperado
