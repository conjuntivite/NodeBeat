from datetime import UTC, datetime

from cryptography.fernet import Fernet

from nodebeat import backups, store
from tests.test_worker import db  # noqa: F401

CHAVE = Fernet.generate_key().decode()
T = datetime(2026, 12, 5, 6, tzinfo=UTC)  # 03:00 em São Paulo
ARQ = {"backup": b"BINARIO-DA-MK", "rsc": b"/ip address\nadd address=10.0.0.1/24\n"}


def test_dia_de_usa_sao_paulo():
    assert backups.dia_de(datetime(2026, 12, 5, 2, tzinfo=UTC)) == "2026-12-04"
    assert backups.dia_de(T) == "2026-12-05"


async def test_guardar_cifra_e_le_de_volta(db, tmp_path):
    await backups.guardar(db, tmp_path, CHAVE, "m1", "2026-12-05", ARQ, T)
    bruto = (tmp_path / "m1" / "2026-12-05.backup.enc").read_bytes()
    assert b"BINARIO-DA-MK" not in bruto
    assert backups.ler(tmp_path, CHAVE, "m1", "2026-12-05", "backup") == ARQ["backup"]
    assert backups.ler(tmp_path, CHAVE, "m1", "2026-12-05", "rsc") == ARQ["rsc"]
    [b] = await backups.listar(db, "m1")
    assert b["dia"] == "2026-12-05" and b["tamanhos"] == {"backup": 13, "rsc": len(ARQ["rsc"])}


async def test_mesmo_dia_substitui(db, tmp_path):
    for i in range(3):
        await backups.guardar(db, tmp_path, CHAVE, "m1", "2026-12-05", {**ARQ, "backup": b"v%d" % i}, T)
    assert len(await backups.listar(db, "m1")) == 1
    assert sorted(p.name for p in (tmp_path / "m1").iterdir()) == ["2026-12-05.backup.enc", "2026-12-05.rsc.enc"]
    assert backups.ler(tmp_path, CHAVE, "m1", "2026-12-05", "backup") == b"v2"


async def test_gira_deixando_3_dias(db, tmp_path):
    for d in ("01", "02", "03", "04"):
        await backups.guardar(db, tmp_path, CHAVE, "m1", f"2026-12-{d}", ARQ, T)
    await backups.guardar(db, tmp_path, CHAVE, "m2", "2026-12-01", ARQ, T)  # outra MK não entra na conta
    assert [b["dia"] for b in await backups.listar(db, "m1")] == ["2026-12-04", "2026-12-03", "2026-12-02"]
    assert not (tmp_path / "m1" / "2026-12-01.backup.enc").exists()
    assert len(await backups.listar(db, "m2")) == 1


def test_ler_sem_arquivo():
    import pytest
    with pytest.raises(FileNotFoundError):
        backups.ler(__import__("pathlib").Path("nao-existe"), CHAVE, "m1", "2026-12-05", "rsc")


def test_mudancas_ignora_cabecalho():
    a = "# dec/05/2026 03:00:01 by RouterOS 6.49\n# software id = AB12\n/ip firewall filter\nadd chain=forward\n"
    b = a.replace("dec/05", "dec/06")
    assert backups.mudancas(a, b) == []
    c = b + "add chain=input action=drop\n"
    assert backups.mudancas(a, c) == [("+", "add chain=input action=drop")]
    assert backups.mudancas(c, a) == [("-", "add chain=input action=drop")]


async def test_estado_backup_guarda_ultimo_ok(db):
    await store.gravar_estado_backup(db, "m1", "ok", None, T, ok=True)
    depois = datetime(2026, 12, 6, 6, tzinfo=UTC)
    await store.gravar_estado_backup(db, "m1", "falhou", "MK fora do ar", depois, ok=False)
    e = (await store.estados_backup(db))["m1"]
    assert e["situacao"] == "falhou" and e["motivo"] == "MK fora do ar"
    assert e["ultimo_ok"].replace(tzinfo=UTC) == T
