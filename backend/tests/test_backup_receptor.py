import asyncssh
import pytest

from nodebeat import backup_receptor as rec
from tests.test_worker import r  # noqa: F401

LEGADO = {"kex_algs": ["diffie-hellman-group14-sha1"], "signature_algs": ["ssh-rsa"],
          "mac_algs": ["hmac-sha1"], "encryption_algs": ["aes128-ctr"]}


@pytest.fixture
async def servidor(r, tmp_path):
    srv = await rec.servir(r, tmp_path, "127.0.0.1", 0)
    yield srv.sockets[0].getsockname()[1]
    srv.close()
    await srv.wait_closed()


def _conectar(porta, usuario, senha, **kw):
    return asyncssh.connect("127.0.0.1", porta, username=usuario, password=senha, known_hosts=None,
                            client_keys=None, agent_path=None, **kw)


async def _enviar(porta, usuario, senha, nome, dados, **kw):
    async with _conectar(porta, usuario, senha, **kw) as c, c.start_sftp_client() as s:
        async with s.open(nome, "wb") as f:
            await f.write(dados)


async def test_envia_os_dois_arquivos(r, tmp_path, servidor):
    senha = await rec.emitir_senha(r, "m1")
    async with _conectar(servidor, "mk-m1", senha) as c, c.start_sftp_client() as s:
        for nome, dados in (("nb-backup.backup", b"BIN"), ("nb-export.rsc", b"/ip\n")):
            async with s.open(nome, "wb") as f:
                await f.write(dados)
    assert (tmp_path / "entrada" / "m1" / "nb-backup.backup").read_bytes() == b"BIN"
    assert (tmp_path / "entrada" / "m1" / "nb-export.rsc").read_bytes() == b"/ip\n"


async def test_senha_guardada_so_como_hash(r):
    senha = await rec.emitir_senha(r, "m1")
    guardado = await r.get("backup:senha:m1")
    assert guardado and senha not in guardado
    assert 0 < await r.ttl("backup:senha:m1") <= rec.VALIDADE_S


async def test_senha_vale_para_os_dois_envios_e_so(r, tmp_path, servidor):
    """A MK abre uma sessão por /tool/fetch: a senha vale para 2 logins (um por arquivo), não para o 3º."""
    senha = await rec.emitir_senha(r, "m1")
    await _enviar(servidor, "mk-m1", senha, "nb-backup.backup", b"BIN")
    await _enviar(servidor, "mk-m1", senha, "nb-export.rsc", b"RSC")
    assert (tmp_path / "entrada" / "m1" / "nb-export.rsc").read_bytes() == b"RSC"
    with pytest.raises(asyncssh.PermissionDenied):
        await _enviar(servidor, "mk-m1", senha, "nb-export.rsc", b"x")


async def test_senha_de_outra_mk_recusada(r, servidor):
    senha = await rec.emitir_senha(r, "m2")
    with pytest.raises(asyncssh.PermissionDenied):
        await _enviar(servidor, "mk-m1", senha, "nb-export.rsc", b"x")


async def test_usuario_fora_do_padrao_recusado(r, servidor):
    senha = await rec.emitir_senha(r, "m1")
    for usuario in ("m1", "mk-../m1", "admin"):
        with pytest.raises(asyncssh.PermissionDenied):
            await _enviar(servidor, usuario, senha, "nb-export.rsc", b"x")


async def test_nome_inesperado_e_ponto_ponto_recusados(r, tmp_path, servidor):
    senha = await rec.emitir_senha(r, "m1")
    async with _conectar(servidor, "mk-m1", senha) as c, c.start_sftp_client() as s:
        for nome in ("../x.rsc", "outro.txt", "sub/nb-export.rsc"):
            with pytest.raises(asyncssh.SFTPError):
                async with s.open(nome, "wb") as f:
                    await f.write(b"x")
        async with s.open("nb-export.rsc", "wb") as f:
            await f.write(b"ok")
        with pytest.raises(asyncssh.SFTPError):
            await s.listdir(".")
        with pytest.raises(asyncssh.SFTPError):
            async with s.open("nb-export.rsc", "rb") as f:
                await f.read()
        with pytest.raises(asyncssh.SFTPError):
            await s.remove("nb-export.rsc")
    assert not (tmp_path / "entrada" / "x.rsc").exists()
    assert sorted(p.name for p in (tmp_path / "entrada" / "m1").iterdir()) == ["nb-export.rsc"]


async def test_limite_de_tamanho(r, tmp_path, servidor, monkeypatch):
    monkeypatch.setattr(rec, "MAX_BYTES", 10)
    senha = await rec.emitir_senha(r, "m1")
    with pytest.raises(asyncssh.SFTPError):
        await _enviar(servidor, "mk-m1", senha, "nb-backup.backup", b"x" * 11)
    assert not (tmp_path / "entrada" / "m1" / "nb-backup.backup").exists()


async def test_cliente_so_com_algoritmos_legados(r, tmp_path, servidor):
    senha = await rec.emitir_senha(r, "m1")
    await _enviar(servidor, "mk-m1", senha, "nb-export.rsc", b"v6", **LEGADO)
    assert (tmp_path / "entrada" / "m1" / "nb-export.rsc").read_bytes() == b"v6"


async def test_chave_do_servidor_persiste(r, tmp_path):
    a = await rec.servir(r, tmp_path, "127.0.0.1", 0)
    a.close()
    chave = (tmp_path / ".chave_servidor").read_bytes()
    b = await rec.servir(r, tmp_path, "127.0.0.1", 0)
    b.close()
    assert (tmp_path / ".chave_servidor").read_bytes() == chave


async def test_sftp_v6_nao_abre_nome_arbitrario(r, tmp_path, servidor):
    senha = await rec.emitir_senha(r, "m1")
    async with _conectar(servidor, "mk-m1", senha) as c, c.start_sftp_client(sftp_version=6) as s:
        with pytest.raises(asyncssh.SFTPError):
            async with s.open("qualquer.txt", "wb") as f:
                await f.write(b"x")
        with pytest.raises(asyncssh.SFTPError):
            await s.chmod(".", 0)
    assert not (tmp_path / "entrada" / "m1" / "qualquer.txt").exists()
