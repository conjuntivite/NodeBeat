"""Receptor FTP do backup para RouterOS v6, cujo /tool fetch não tem sftp. Segue as mesmas regras do receptor SFTP:
a senha vem de backup_receptor.emitir_senha (vale 2 logins); só se escreve em entrada/<id>/, só os nomes de
backups.NOMES e até MAX_BYTES; ler, listar, apagar e renomear são negados. A senha passa aberta dentro do túnel
IPsec e no trecho da rede da sede entre o SonicWall e o servidor (decisão do dono em 05/12).
"""
from __future__ import annotations

import hmac
import logging
import os
from pathlib import Path

import redis
from pyftpdlib.authorizers import AuthenticationFailed, DummyAuthorizer
from pyftpdlib.handlers import DTPHandler, FTPHandler
from pyftpdlib.servers import FTPServer

from nodebeat import backups
from nodebeat.backup_receptor import LOGINS, USUARIO, VALIDADE_S, _hash
from nodebeat.config import load_settings

PORTA = 2121
PASSIVAS = range(30000, 30010)  # publicadas no compose: precisam bater
MAX_BYTES = 50 * 2**20
log = logging.getLogger(__name__)


class _Autorizador(DummyAuthorizer):
    """Sem tabela de usuários: o usuário mk-<id> vale enquanto houver senha emitida no Redis."""

    def __init__(self, r, raiz: Path):
        super().__init__()
        self._r, self._raiz = r, Path(raiz)

    def validate_authentication(self, username, password, handler):
        m = USUARIO.match(username or "")
        guardado = m and self._r.get(f"backup:senha:{m.group(1)}")
        if not guardado or not hmac.compare_digest(guardado, _hash(password)):
            raise AuthenticationFailed("Login recusado")
        usos = f"backup:usos:{m.group(1)}"
        if self._r.incr(usos) > LOGINS:
            self._r.delete(f"backup:senha:{m.group(1)}")
            raise AuthenticationFailed("Login recusado")
        self._r.expire(usos, VALIDADE_S)

    def has_user(self, username):
        return bool(USUARIO.match(username or ""))

    def get_home_dir(self, username):
        pasta = self._raiz / "entrada" / USUARIO.match(username).group(1)
        pasta.mkdir(parents=True, exist_ok=True)
        return str(pasta)

    def has_perm(self, username, perm, path=None):
        return perm == "w"

    def get_perms(self, username):
        return "w"

    def get_msg_login(self, username):
        return "ok"

    def get_msg_quit(self, username):
        return "ok"


class _Dtp(DTPHandler):
    def handle_read(self):
        super().handle_read()
        if self.tot_bytes_received > MAX_BYTES and not self._closed:
            self._resp = ("552 Arquivo grande demais.", log.warning)
            self.close()  # transferência incompleta: on_incomplete_file_received apaga o arquivo

    handle_read_event = handle_read  # o DTPHandler liga o evento à função dele na criação da classe


class _Handler(FTPHandler):
    dtp_handler = _Dtp
    banner = "NodeBeat"

    def ftp_STOR(self, file, mode="w"):
        pasta = os.path.normcase(os.path.realpath(self.fs.root))
        if (os.path.basename(file) not in backups.NOMES.values()
                or os.path.normcase(os.path.realpath(os.path.dirname(file))) != pasta):
            self.respond("550 Somente envio do backup.")
            return None
        return super().ftp_STOR(file, mode)

    def ftp_STOU(self, line):  # grava com nome aleatório sem passar pelo ftp_STOR: só com perm "w" encheria o disco
        self.respond("550 Somente envio do backup.")

    def on_incomplete_file_received(self, file):
        try:
            os.remove(file)
        except OSError:
            pass


def servidor(r, raiz, host: str, porta: int = PORTA, passivas=PASSIVAS, masquerade: str | None = None) -> FTPServer:
    h = type("Handler", (_Handler,), {"authorizer": _Autorizador(r, raiz), "passive_ports": passivas,
                                      "masquerade_address": masquerade})
    s = FTPServer((host, porta), h)
    s.max_cons, s.max_cons_per_ip = 20, 10
    return s


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    settings = load_settings()
    r = redis.Redis.from_url(settings.redis_url, decode_responses=True)
    log.info("receptor FTP de backup na porta %s", PORTA)
    servidor(r, settings.backup_dir, "0.0.0.0", PORTA, masquerade=settings.backup_host).serve_forever()


if __name__ == "__main__":
    main()
