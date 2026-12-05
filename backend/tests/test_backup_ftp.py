"""Receptor FTP do backup (RouterOS v6): mesmas regras do SFTP — senha de 2 logins, só os dois nomes, só escrita."""
import ftplib
import io
import threading
import time

import fakeredis
import pytest

from nodebeat import backup_ftp, backup_receptor as rec


@pytest.fixture
def redis_par():
    srv = fakeredis.FakeServer()
    return (fakeredis.FakeAsyncRedis(server=srv, decode_responses=True),
            fakeredis.FakeRedis(server=srv, decode_responses=True))


@pytest.fixture
def servidor(redis_par, tmp_path, monkeypatch):
    monkeypatch.setattr(backup_ftp._Handler, "auth_failed_timeout", 0)  # em produção espera 3 s por login errado
    s = backup_ftp.servidor(redis_par[1], tmp_path, "127.0.0.1", 0, passivas=None)
    t = threading.Thread(target=s.serve_forever, kwargs={"timeout": 0.05}, daemon=True)
    t.start()
    yield s.address[1]
    s.close_all()
    t.join(2)


def _ftp(porta, usuario, senha):
    f = ftplib.FTP()
    f.connect("127.0.0.1", porta, timeout=5)
    f.login(usuario, senha)
    return f


def _enviar(porta, usuario, senha, nome, dados):
    with _ftp(porta, usuario, senha) as f:
        f.storbinary(f"STOR {nome}", io.BytesIO(dados))


async def test_dois_envios_e_o_terceiro_login_recusado(redis_par, tmp_path, servidor):
    senha = await rec.emitir_senha(redis_par[0], "m1")
    _enviar(servidor, "mk-m1", senha, "nb-backup.backup", b"BIN")
    _enviar(servidor, "mk-m1", senha, "nb-export.rsc", b"RSC")
    pasta = tmp_path / "entrada" / "m1"
    assert (pasta / "nb-backup.backup").read_bytes() == b"BIN" and (pasta / "nb-export.rsc").read_bytes() == b"RSC"
    with pytest.raises(ftplib.error_perm):
        _ftp(servidor, "mk-m1", senha)


async def test_senha_de_outra_mk_ou_usuario_estranho(redis_par, servidor):
    senha = await rec.emitir_senha(redis_par[0], "m1")
    for usuario in ("mk-m2", "admin", "mk-../m1"):
        with pytest.raises(ftplib.error_perm):
            _ftp(servidor, usuario, senha)
    with pytest.raises(ftplib.error_perm):
        _ftp(servidor, "mk-m1", "errada")


async def test_so_os_dois_nomes_na_propria_pasta(redis_par, tmp_path, servidor):
    senha = await rec.emitir_senha(redis_par[0], "m1")
    with _ftp(servidor, "mk-m1", senha) as f:
        for nome in ("x.txt", "sub/nb-backup.backup", "../m2/nb-backup.backup"):
            with pytest.raises(ftplib.error_perm):
                f.storbinary(f"STOR {nome}", io.BytesIO(b"x"))
        f.storbinary("STOR /../../nb-export.rsc", io.BytesIO(b"R"))  # o chroot normaliza: cai na própria pasta
    assert [p.relative_to(tmp_path).as_posix() for p in tmp_path.rglob("*") if p.is_file()] == ["entrada/m1/nb-export.rsc"]


async def test_nao_le_lista_nem_apaga(redis_par, tmp_path, servidor):
    senha = await rec.emitir_senha(redis_par[0], "m1")
    with _ftp(servidor, "mk-m1", senha) as f:
        f.storbinary("STOR nb-backup.backup", io.BytesIO(b"BIN"))
        for cmd in (lambda: f.retrbinary("RETR nb-backup.backup", print), lambda: f.nlst(),
                    lambda: f.delete("nb-backup.backup"), lambda: f.rename("nb-backup.backup", "x"),
                    lambda: f.mkd("d"), lambda: f.storbinary("APPE nb-backup.backup", io.BytesIO(b"x")),
                    lambda: f.storbinary("STOU", io.BytesIO(b"x"))):  # STOU grava com nome aleatório
            with pytest.raises(ftplib.error_perm):
                cmd()
    assert [p.name for p in (tmp_path / "entrada" / "m1").iterdir()] == ["nb-backup.backup"]
    assert (tmp_path / "entrada" / "m1" / "nb-backup.backup").read_bytes() == b"BIN"


async def test_arquivo_grande_demais_e_descartado(redis_par, tmp_path, servidor, monkeypatch):
    monkeypatch.setattr(backup_ftp, "MAX_BYTES", 1000)
    senha = await rec.emitir_senha(redis_par[0], "m1")
    f = _ftp(servidor, "mk-m1", senha)
    with pytest.raises((ftplib.Error, OSError)):  # o servidor corta a conexão de dados e responde 552
        f.storbinary("STOR nb-backup.backup", io.BytesIO(b"x" * 2_000_000))
    f.close()
    arq = tmp_path / "entrada" / "m1" / "nb-backup.backup"
    for _ in range(40):  # o servidor responde 552 antes de apagar (em outra thread)
        if not arq.exists():
            break
        time.sleep(0.05)
    assert not arq.exists()
