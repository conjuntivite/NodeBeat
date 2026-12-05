"""Comandos do backup na MK (lote 5c): gerar .backup e .rsc, enviar ao NodeBeat e sempre apagar da MK.

A v7 envia por SFTP (backup_receptor); a v6 não tem sftp no /tool fetch e envia por FTP (backup_ftp)."""
from __future__ import annotations

import logging
import time

from librouteros.exceptions import MultiTrapError, TrapError

from nodebeat.backups import NOMES
from nodebeat.routeros import RouterOsError

MSG_TEST = ("O usuário nodebeat-rw precisa da permissão test para enviar o backup. No terminal da MK: "
            "/user group set nodebeat-rw policy=read,write,api,policy,ftp,sensitive,test")
MSG_DEVICE_MODE = "Envio bloqueado pelo device-mode da MK (modo home): libere em campo"
ESPERA_S, TENTATIVAS = 2, 30  # até 60 s para a MK terminar de gravar os arquivos
log = logging.getLogger(__name__)


class BackupBloqueado(Exception):
    """A MK não deixa enviar (permissão ou device-mode): não é falha de rede. Não herda RouterOsError de propósito:
    routeros.na_mk reembrulha RouterOsError e perderia a situação."""

    def __init__(self, situacao: str, motivo: str):
        super().__init__(motivo)
        self.situacao, self.motivo = situacao, motivo


def _nosso(nome) -> bool:
    """Acha pelo nome do arquivo: em MK com NAND pequena a v6 grava em flash/."""
    return str(nome or "").rsplit("/", 1)[-1] in NOMES.values()


def _arquivos(api) -> dict[str, tuple[str, int]]:
    """nome do arquivo -> (caminho na MK, tamanho)."""
    return {str(f["name"]).rsplit("/", 1)[-1]: (str(f["name"]), int(f.get("size") or 0))
            for f in api("/file/print") if _nosso(f.get("name"))}


def _esperar(api, esperar) -> dict[str, tuple[str, int]]:
    antes = None
    for _ in range(TENTATIVAS):
        agora = _arquivos(api)
        if len(agora) == len(NOMES) and agora == antes:
            return agora
        antes = agora
        esperar(ESPERA_S)
    raise RouterOsError("A MK não terminou de gerar os arquivos do backup a tempo")


def _remover(api) -> None:
    for f in list(api("/file/print")):
        if _nosso(f.get("name")):
            list(api("/file/remove", **{".id": f[".id"]}))


def enviar(api, host: str, portas: dict[str, int], usuario: str, senha: str, ao_escrever=None,
           esperar=time.sleep) -> dict[str, int]:
    """Limpa restos, gera, espera, envia e (sempre) apaga; devolve os tamanhos informados pela MK por formato.
    portas: {"sftp": ..., "ftp": ...}."""
    v7 = str(next(iter(api("/system/resource/print")), {}).get("version", "")).startswith("7")
    modo = "sftp" if v7 else "ftp"
    if ao_escrever:
        ao_escrever()
    try:
        _remover(api)  # restos de um backup cuja conexão caiu no meio
        list(api("/system/backup/save", name=NOMES["backup"].rsplit(".", 1)[0], **{"dont-encrypt": "yes"}))
        list(api("/export", file=NOMES["rsc"].rsplit(".", 1)[0], **({"show-sensitive": ""} if v7 else {})))
        tamanhos = _esperar(api, esperar)
        for nome in NOMES.values():
            list(api("/tool/fetch", mode=modo, upload="yes", address=host, port=str(portas[modo]), user=usuario,
                     password=senha, **{"src-path": tamanhos[nome][0], "dst-path": nome}))
        return {formato: tamanhos[nome][1] for formato, nome in NOMES.items()}
    except (TrapError, MultiTrapError) as e:
        texto = str(e)
        if "not enough permissions" in texto:
            raise BackupBloqueado("sem_permissao", MSG_TEST) from None
        if "device-mode" in texto:
            raise BackupBloqueado("device_mode", MSG_DEVICE_MODE) from None
        raise RouterOsError(f"A MK recusou: {texto}") from None
    finally:
        try:
            _remover(api)
        except Exception as e:  # conexão já caída: o próximo backup limpa antes de gerar
            log.warning("não apagou os arquivos do backup na MK: %s", type(e).__name__)


def adicionar_test(api, ao_escrever=None) -> None:
    """Acrescenta a policy test ao grupo nodebeat-rw, mantendo as outras positivas."""
    g = next(g for g in api("/user/group/print") if g.get("name") == "nodebeat-rw")
    atuais = [p for p in str(g.get("policy", "")).split(",") if p and not p.startswith("!")]
    if ao_escrever:
        ao_escrever()
    list(api("/user/group/set", **{".id": g[".id"], "policy": ",".join(dict.fromkeys([*atuais, "test"]))}))
