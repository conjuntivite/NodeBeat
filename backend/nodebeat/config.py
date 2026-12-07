"""Configuração por variáveis de ambiente NODEBEAT_*."""
from __future__ import annotations

import ipaddress
import os
from dataclasses import dataclass, field


@dataclass
class Settings:
    mongo_url: str
    redis_url: str
    secret_key: str
    webhook_url: str
    webhook_token: str | None
    reference_host: str
    interval_s: int = 30
    inventario_s: int = 3600
    sede_redes: list[str] = field(default_factory=list)
    ip_origem: str | None = None  # IP com que o NodeBeat chega na MK (script do Preparar MK)
    ips_publicos_sede: list[str] = field(default_factory=list)  # saídas da sede (load balance): regra de ICMP do script
    redes_tunel_extra: list[str] = field(default_factory=list)  # LANs de MK fora da faixa privada aceitas como IP do túnel
    syslog_dias: int = 90  # retenção dos eventos das MKs (TTL); 90 dias para investigar invasão descoberta tarde
    mapa_s: int = 60  # intervalo do ping dos aparelhos vigiados (mapa de rede)
    snmp_communities: list[str] = field(default_factory=lambda: ["public"])  # segredo: nunca logar
    switch_s: int = 600  # intervalo da leitura SNMP dos switches gerenciáveis
    unifi_url: str | None = None  # controlador UniFi Network (opcional)
    unifi_api_key: str | None = None  # segredo: nunca logar
    fw_captura: bool = False  # NODEBEAT_FW_CAPTURA=1: guarda toda linha do firewall (amostra real)
    ip_lan_sede: str | None = None  # IP/máscara do NodeBeat na rede da sede: o Preparar MK libera esse IP nas MKs dela
    seguranca_s: int = 3600  # intervalo da leitura de segurança das MKs (somente leitura)
    entradas_dias: int = 7  # retenção das entradas da WAN do firewall (portas de entrada)
    backup_host: str | None = None  # IP dos receptores de backup (SFTP e FTP) que as MKs alcançam pelo túnel (vazio = sem backup)
    backup_dir: str = "/data/backups"  # volume dos backups cifrados


def _req(nome: str) -> str:
    v = os.environ.get(nome)
    if not v:
        raise RuntimeError(f"variável de ambiente obrigatória ausente: {nome}")
    return v


def _redes(nome: str) -> list[str]:
    try:
        return [str(ipaddress.ip_network(c.strip(), strict=False))
                for c in (os.environ.get(nome) or "").split(",") if c.strip()]
    except ValueError:
        raise RuntimeError(f"{nome} inválida") from None


def _ip_opcional(nome: str) -> str | None:
    v = (os.environ.get(nome) or "").strip()
    if not v:
        return None
    try:
        return str(ipaddress.IPv4Address(v))
    except ValueError:
        raise RuntimeError(f"{nome} inválida") from None


def _iface_opcional(nome: str) -> str | None:
    v = (os.environ.get(nome) or "").strip()
    if not v:
        return None
    try:
        if "/" not in v:
            raise ValueError
        return str(ipaddress.IPv4Interface(v))
    except ValueError:
        raise RuntimeError(f"{nome} inválida") from None


def _ips(nome: str) -> list[str]:
    try:
        return [str(ipaddress.IPv4Address(c.strip())) for c in (os.environ.get(nome) or "").split(",") if c.strip()]
    except ValueError:
        raise RuntimeError(f"{nome} inválida") from None


def _dias(nome: str, padrao: int) -> int:
    try:
        v = int(os.environ.get(nome) or padrao)
    except ValueError:
        raise RuntimeError(f"{nome} inválida") from None
    if v < 1:  # 0 ou negativo faria o Mongo apagar os eventos na hora
        raise RuntimeError(f"{nome} inválida")
    return v


def load_settings() -> Settings:
    return Settings(
        _req("NODEBEAT_MONGO_URL"), _req("NODEBEAT_REDIS_URL"), _req("NODEBEAT_SECRET_KEY"),
        _req("NODEBEAT_WEBHOOK_URL"), os.environ.get("NODEBEAT_WEBHOOK_TOKEN") or None,
        _req("NODEBEAT_REFERENCE_HOST"), int(os.environ.get("NODEBEAT_INTERVAL_S") or 30),
        int(os.environ.get("NODEBEAT_INVENTARIO_S") or 3600), _redes("NODEBEAT_SEDE_REDES"),
        _ip_opcional("NODEBEAT_IP_ORIGEM"), _ips("NODEBEAT_IPS_PUBLICOS_SEDE"), _redes("NODEBEAT_REDES_TUNEL_EXTRA"),
        _dias("NODEBEAT_SYSLOG_DIAS", 90), _dias("NODEBEAT_MAPA_S", 60),
        [c.strip() for c in (os.environ.get("NODEBEAT_SNMP_COMMUNITIES") or "").split(",") if c.strip()]
        or ["public"], _dias("NODEBEAT_SWITCH_S", 600),
        (os.environ.get("NODEBEAT_UNIFI_URL") or "").strip() or None,
        (os.environ.get("NODEBEAT_UNIFI_API_KEY") or "").strip() or None,
        (os.environ.get("NODEBEAT_FW_CAPTURA") or "").strip() == "1",
        _iface_opcional("NODEBEAT_IP_LAN_SEDE"), seguranca_s=_dias("NODEBEAT_SEGURANCA_S", 3600),
        entradas_dias=_dias("NODEBEAT_ENTRADAS_DIAS", 7), backup_host=_ip_opcional("NODEBEAT_BACKUP_HOST"),
        backup_dir=(os.environ.get("NODEBEAT_BACKUP_DIR") or "").strip() or "/data/backups")
