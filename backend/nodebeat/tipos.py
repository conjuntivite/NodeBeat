"""Tipo provável do aparelho (câmera, computador, celular…) pelo MAC e pelo fabricante; sem I/O."""
from __future__ import annotations

from .mapa import norm_mac

# (trecho do nome do fabricante na IEEE, em minúsculas; tipo; provável). A primeira que casar vale:
# o mais específico vem antes ("hewlett packard enterprise" antes de "hewlett packard").
# provável = o fabricante também faz outras coisas; o tipo é o mais comum numa rede de empresa.
REGRAS: list[tuple[str, str, bool]] = [
    ("hikvision", "Câmera", False), ("microimage", "Câmera", False), ("dahua", "Câmera", False),
    ("uniview", "Câmera", False), ("axis communications", "Câmera", False), ("intelbras", "Câmera", True),
    ("proxmox", "Máquina virtual", False), ("vmware", "Máquina virtual", False),
    ("pcs systemtechnik", "Máquina virtual", False), ("microsoft", "Máquina virtual", True),
    ("hewlett packard enterprise", "Servidor ou rede", True),
    ("hewlett packard", "Computador ou impressora", True), ("hp inc", "Computador ou impressora", True),
    ("epson", "Impressora", False), ("brother", "Impressora", False), ("canon", "Impressora", False),
    ("kyocera", "Impressora", False), ("lexmark", "Impressora", False), ("ricoh", "Impressora", False),
    ("motorola mobility", "Celular", False), ("xiaomi", "Celular", True), ("oppo", "Celular", False),
    ("vivo mobile", "Celular", False), ("realme", "Celular", False), ("huawei device", "Celular", False),
    ("samsung", "Celular ou TV", True), ("apple", "Celular ou computador", True),
    ("intel corporate", "Computador", False), ("dell", "Computador", False), ("lenovo", "Computador", False),
    ("asustek", "Computador", False), ("asrock", "Computador", False), ("giga-byte", "Computador", False),
    ("biostar", "Computador", False), ("micro-star", "Computador", False), ("positivo", "Computador", False),
    ("realtek", "Computador", True), ("liteon", "Computador", True), ("azurewave", "Computador", True),
    ("ubiquiti", "Rede", False), ("sonicwall", "Rede", False), ("routerboard", "Rede", False),
    ("mikrotik", "Rede", False), ("cisco", "Rede", False), ("aruba", "Rede", False), ("fortinet", "Rede", False),
    ("tp-link", "Rede", True),
    ("grandstream", "Telefone IP", False), ("yealink", "Telefone IP", False), ("khomp", "Telefone IP", True),
    ("control id", "Controle de acesso", False),
    ("espressif", "IoT / placa", False), ("raspberry pi", "IoT / placa", False),
    ("microchip", "IoT / placa", False), ("qinheng", "IoT / placa", False), ("tuya", "IoT / placa", False),
]


def tipo_aparelho(mac: str | None, fabricante: str | None) -> tuple[str | None, bool]:
    """(tipo, provável). MAC com o bit local ligado é aleatório: celular/notebook com MAC privado ou VM."""
    m = norm_mac(mac)
    if not m:
        return None, False
    if int(m[:2], 16) & 0x02:
        return "MAC aleatório", False
    nome = (fabricante or "").lower()
    for trecho, tipo, provavel in REGRAS:
        if trecho in nome:
            return tipo, provavel
    return None, False
