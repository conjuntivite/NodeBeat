import pytest
from librouteros.exceptions import TrapError

from nodebeat import backup_mk
from nodebeat.routeros import RouterOsError


class Mk:
    """MK falsa: backup/export criam o arquivo; /file/print devolve os tamanhos da fila; fetch pode falhar."""

    def __init__(self, versao="6.49.17 (stable)", tamanhos=None, falha_fetch=None):
        self.versao, self.falha_fetch = versao, falha_fetch
        self.tamanhos = tamanhos or {"nb-backup.backup": [300], "nb-export.rsc": [40]}
        self.arquivos: set[str] = set()
        self.chamadas, self.prefixo = [], ""

    def __call__(self, cmd, **kw):
        self.chamadas.append((cmd, kw))
        if cmd == "/system/resource/print":
            yield {"version": self.versao}
        elif cmd == "/system/backup/save":
            self.arquivos.add(self.prefixo + kw["name"] + ".backup")
        elif cmd == "/export":
            self.arquivos.add(self.prefixo + kw["file"] + ".rsc")
        elif cmd == "/file/print":
            for nome in sorted(self.arquivos):
                fila = self.tamanhos[nome]
                t = fila.pop(0) if len(fila) > 1 else fila[0]
                if t is not None:
                    yield {".id": "*" + nome, "name": nome, "size": t}
        elif cmd == "/tool/fetch":
            if self.falha_fetch:
                raise TrapError(self.falha_fetch)
            yield {"status": "finished"}
        elif cmd == "/file/remove":
            self.arquivos.discard(kw[".id"][1:])

    def cmds(self):
        return [c for c, _ in self.chamadas if c not in ("/file/print", "/system/resource/print")]


def _enviar(mk):
    return backup_mk.enviar(mk, "192.168.1.253", 2222, "mk-m1", "s3nha", esperar=lambda s: None)


def test_enviar_ordem_e_limpa():
    mk = Mk()
    assert _enviar(mk) == {"backup": 300, "rsc": 40}
    assert mk.cmds() == ["/system/backup/save", "/export", "/tool/fetch", "/tool/fetch", "/file/remove", "/file/remove"]
    save = dict(mk.chamadas)["/system/backup/save"]
    assert save == {"name": "nb-backup", "dont-encrypt": "yes"}
    fetches = [kw for c, kw in mk.chamadas if c == "/tool/fetch"]
    assert fetches[0] == {"mode": "sftp", "upload": "yes", "address": "192.168.1.253", "port": "2222",
                          "user": "mk-m1", "password": "s3nha", "src-path": "nb-backup.backup",
                          "dst-path": "nb-backup.backup"}
    assert fetches[1]["src-path"] == "nb-export.rsc"
    assert mk.arquivos == set()


def test_v7_exporta_com_show_sensitive():
    mk = Mk(versao="7.21.3 (stable)")
    _enviar(mk)
    assert "show-sensitive" in dict(mk.chamadas)["/export"]


def test_v6_sem_show_sensitive():
    mk = Mk()
    _enviar(mk)
    assert dict(mk.chamadas)["/export"] == {"file": "nb-export"}


def test_sem_permissao_vira_bloqueio_e_limpa():
    mk = Mk(falha_fetch="not enough permissions (9)")
    with pytest.raises(backup_mk.BackupBloqueado) as e:
        _enviar(mk)
    assert e.value.situacao == "sem_permissao" and "policy=" in e.value.motivo
    assert mk.arquivos == set()


def test_device_mode_vira_bloqueio():
    mk = Mk(falha_fetch="failure: not allowed by device-mode")
    with pytest.raises(backup_mk.BackupBloqueado) as e:
        _enviar(mk)
    assert e.value.situacao == "device_mode"
    assert mk.arquivos == set()


def test_outro_erro_da_mk_vira_routeros_error():
    mk = Mk(falha_fetch="failure: connection refused")
    with pytest.raises(RouterOsError) as e:
        _enviar(mk)
    assert "connection refused" in e.value.detalhe
    assert mk.arquivos == set()


def test_espera_tamanho_estavel():
    mk = Mk(tamanhos={"nb-backup.backup": [300], "nb-export.rsc": [None, 10, 20, 20]})
    assert _enviar(mk)["rsc"] == 20


def test_desiste_se_o_arquivo_nao_aparece():
    mk = Mk(tamanhos={"nb-backup.backup": [300], "nb-export.rsc": [None]})
    with pytest.raises(RouterOsError):
        _enviar(mk)
    assert "nb-backup.backup" not in mk.arquivos  # o .rsc nunca apareceu no /file/print: não há o que apagar


def test_adicionar_test_mantem_as_outras():
    chamadas = []

    def api(cmd, **kw):
        chamadas.append((cmd, kw))
        if cmd == "/user/group/print":
            yield {".id": "*9", "name": "nodebeat-rw",
                   "policy": "ftp,read,write,policy,sensitive,api,!local,!telnet,!ssh,!reboot,!test,!winbox"}
            yield {".id": "*1", "name": "full", "policy": "local,telnet"}

    backup_mk.adicionar_test(api)
    [(cmd, kw)] = [c for c in chamadas if c[0] == "/user/group/set"]
    assert kw[".id"] == "*9"
    assert set(kw["policy"].split(",")) == {"ftp", "read", "write", "policy", "sensitive", "api", "test"}


def test_arquivos_na_pasta_flash():
    """Em MK com NAND pequena a v6 grava em flash/: acha pelo nome do arquivo e envia o caminho inteiro."""
    mk = Mk(tamanhos={"flash/nb-backup.backup": [300], "flash/nb-export.rsc": [40]})
    mk.prefixo = "flash/"
    assert _enviar(mk) == {"backup": 300, "rsc": 40}
    fetches = [kw for c, kw in mk.chamadas if c == "/tool/fetch"]
    assert [f["src-path"] for f in fetches] == ["flash/nb-backup.backup", "flash/nb-export.rsc"]
    assert [f["dst-path"] for f in fetches] == ["nb-backup.backup", "nb-export.rsc"]
    assert mk.arquivos == set()
