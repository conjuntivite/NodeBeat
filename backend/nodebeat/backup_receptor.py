"""Receptor SFTP do backup (lote 5c): a MK envia os dois arquivos com uma senha de uso único; só escrita.

Usuário mk-<id>; a senha (gerada pela rotina) fica no Redis só como sha256 e vale para LOGINS logins
(a MK abre uma sessão SSH por /tool/fetch, uma por arquivo); a rotina a apaga ao terminar.
Cada MK escreve só em entrada/<id>/ e só os nomes de backups.NOMES; ler, listar, apagar e renomear são negados.
"""
from __future__ import annotations

import asyncio
import hashlib
import hmac
import logging
import os
import re
import secrets
from pathlib import Path

import asyncssh
import redis.asyncio

from nodebeat import backups
from nodebeat.config import load_settings

PORTA = 2222
VALIDADE_S = 900
MAX_BYTES = 50 * 2**20
LOGINS = len(backups.NOMES)  # um /tool/fetch (uma sessão) por arquivo
USUARIO = re.compile(r"^mk-([A-Za-z0-9_-]{1,64})$")
log = logging.getLogger(__name__)


def _hash(senha: str) -> str:
    return hashlib.sha256(senha.encode()).hexdigest()


async def emitir_senha(r, mk_id: str) -> str:
    senha = secrets.token_urlsafe(24)
    await r.set(f"backup:senha:{mk_id}", _hash(senha), ex=VALIDADE_S)
    await r.delete(f"backup:usos:{mk_id}")
    return senha


def _negado(*_a, **_k):
    raise asyncssh.SFTPPermissionDenied("Somente envio do backup")


class _Sftp(asyncssh.SFTPServer):
    def __init__(self, chan, raiz: Path):
        m = USUARIO.match(chan.get_extra_info("username") or "")
        pasta = Path(raiz) / "entrada" / m.group(1)
        pasta.mkdir(parents=True, exist_ok=True)
        self._pasta = pasta
        self._escritos: dict[int, tuple[Path, int]] = {}
        super().__init__(chan, chroot=str(pasta))

    def _nome(self, path: bytes) -> str:
        nome = path.decode(errors="replace").lstrip("/")
        nome = nome[2:] if nome.startswith("./") else nome
        if nome not in backups.NOMES.values():
            _negado()
        return nome

    def open(self, path, pflags, attrs):
        nome = self._nome(path)
        if pflags & asyncssh.FXF_READ or not pflags & asyncssh.FXF_WRITE:
            _negado()
        f = super().open(("/" + nome).encode(), pflags, attrs)
        self._escritos[id(f)] = (self._pasta / nome, 0)
        return f

    def write(self, file_obj, offset, data):
        destino, _ = self._escritos[id(file_obj)]
        if offset + len(data) > MAX_BYTES:
            file_obj.close()
            destino.unlink(missing_ok=True)
            raise asyncssh.SFTPFailure("Arquivo maior que o limite do backup")
        return super().write(file_obj, offset, data)

    def close(self, file_obj):
        self._escritos.pop(id(file_obj), None)
        if not file_obj.closed:
            super().close(file_obj)

    def stat(self, path):
        return super().stat(("/" + self._nome(path)).encode())

    def realpath(self, path):
        return b"/"

    def setstat(self, path, attrs):  # alguns clientes ajustam permissões depois do envio: aceita sem fazer nada
        self._nome(path)

    def fsetstat(self, file_obj, attrs):
        pass

    read = scandir = remove = rename = posix_rename = mkdir = rmdir = readlink = symlink = link = _negado
    lstat = statvfs = _negado


class _Servidor(asyncssh.SSHServer):
    def __init__(self, r):
        self._r = r

    def begin_auth(self, username):
        return True

    def password_auth_supported(self):
        return True

    async def validate_password(self, username, password):
        m = USUARIO.match(username or "")
        if not m:
            return False
        chave = f"backup:senha:{m.group(1)}"
        guardado = await self._r.get(chave)
        if not guardado or not hmac.compare_digest(guardado, _hash(password)):
            return False
        usos = f"backup:usos:{m.group(1)}"
        if await self._r.incr(usos) > LOGINS:
            await self._r.delete(chave)
            return False
        await self._r.expire(usos, VALIDADE_S)
        return True


def _chave(raiz: Path) -> asyncssh.SSHKey:
    arq = Path(raiz) / ".chave_servidor"
    if arq.exists():
        return asyncssh.read_private_key(str(arq))
    Path(raiz).mkdir(parents=True, exist_ok=True)
    k = asyncssh.generate_private_key("ssh-rsa", key_size=3072)
    k.write_private_key(str(arq))
    os.chmod(arq, 0o600)
    return k


async def servir(r, raiz: Path, host: str, porta: int = PORTA):
    """ssh-rsa e os algoritmos SHA-1 ficam nos padrões do asyncssh: o cliente SSH do RouterOS v6 só fala esses."""
    return await asyncssh.create_server(
        lambda: _Servidor(r), host, porta, server_host_keys=[_chave(raiz)],
        sftp_factory=lambda chan: _Sftp(chan, raiz), allow_scp=False, agent_forwarding=False,
        x11_forwarding=False, encoding=None)


async def main() -> None:
    logging.basicConfig(level=logging.INFO)
    s = load_settings()
    r = redis.asyncio.Redis.from_url(s.redis_url, decode_responses=True)
    await servir(r, Path(s.backup_dir), "0.0.0.0", PORTA)
    log.info("receptor de backup na porta %d", PORTA)
    await asyncio.Event().wait()


if __name__ == "__main__":
    asyncio.run(main())
