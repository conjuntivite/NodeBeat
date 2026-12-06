import datetime
import hashlib
import socket
import ssl
import threading

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID
from librouteros.exceptions import MultiTrapError, TrapError

from nodebeat import routeros
from nodebeat.routeros import (CertMismatch, RouterOsError, Snapshot, fetch,
                               list_interfaces, pinned_wrap)


@pytest.fixture
def tls_server(tmp_path):
    """Servidor TLS local (127.0.0.1) com cert autoassinado; devolve (porta, sha256 do cert)."""
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "teste")])
    now = datetime.datetime.now(datetime.timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name)
            .public_key(key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(now - datetime.timedelta(days=1))
            .not_valid_after(now + datetime.timedelta(days=1))
            .sign(key, hashes.SHA256()))
    cert_f, key_f = tmp_path / "c.pem", tmp_path / "k.pem"
    cert_f.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    key_f.write_bytes(key.private_bytes(serialization.Encoding.PEM,
                                        serialization.PrivateFormat.PKCS8,
                                        serialization.NoEncryption()))
    sctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    sctx.load_cert_chain(cert_f, key_f)
    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen(1)
    srv.settimeout(5)

    def serve():
        try:
            conn, _ = srv.accept()
            with conn:
                try:
                    with sctx.wrap_socket(conn, server_side=True) as t:
                        t.recv(1)
                except (ssl.SSLError, OSError):
                    pass
        except OSError:
            pass

    th = threading.Thread(target=serve)
    th.start()
    yield srv.getsockname()[1], hashlib.sha256(cert.public_bytes(serialization.Encoding.DER)).hexdigest()
    srv.close()
    th.join()


def _client_ctx():
    c = ssl.create_default_context()
    c.check_hostname = False
    c.verify_mode = ssl.CERT_NONE
    return c


def test_pinned_wrap_records_fingerprint(tls_server):
    port, sha = tls_server
    seen = []
    s = socket.create_connection(("127.0.0.1", port), timeout=5)
    w = pinned_wrap(_client_ctx(), s, None, seen)
    w.close()
    assert seen == [sha]


def test_pinned_wrap_mismatch_raises(tls_server):
    port, sha = tls_server
    seen = []
    s = socket.create_connection(("127.0.0.1", port), timeout=5)
    with pytest.raises(CertMismatch) as e:
        pinned_wrap(_client_ctx(), s, "0" * 64, seen)
    assert e.value.detalhe == "certificado mudou"
    assert seen == [sha]
    assert s.fileno() == -1  # socket fechado


class FakeApi:
    def __init__(self, login_reply=None, resource=None, ifaces=None, extra=None):
        self.login_reply, self.closed, self.extra = login_reply or [], False, extra or {}
        self.resource = resource or [{"version": "6.49.17 (stable)", "cpu-load": 12,
                                      "free-memory": 25, "total-memory": 100, "uptime": "1d2h"}]
        self.ifaces = ifaces if ifaces is not None else [
            {"name": "ether1", "running": True}, {"name": "ether2", "running": False}]

    def __call__(self, cmd, **kw):
        if cmd == "/login":
            return iter(self.login_reply)
        menus = {"/system/resource/print": self.resource, "/interface/print": self.ifaces, **self.extra}
        if cmd not in menus:  # como a MK: menu ausente dá trap
            raise TrapError(message="no such command")
        return iter(menus[cmd])

    def close(self):
        self.closed = True


def _patch_connect(monkeypatch, api):
    monkeypatch.setattr(routeros, "pinned_wrap", lambda ctx, s, exp, seen: seen.append("abc"))
    def fake(host, user, password, **kw):
        kw["ssl_wrapper"](None)
        kw["login_method"](api, user, password)
        return api
    monkeypatch.setattr(routeros.librouteros, "connect", fake)


def test_fetch_maps_resource(monkeypatch):
    api = FakeApi()
    _patch_connect(monkeypatch, api)
    snap, seen = fetch("h", "u", "p", None)
    assert snap == Snapshot("6.49.17", 12.0, 75.0, "1d2h", {"ether1": True, "ether2": False},
                            rb={"modelo": None, "serie": None, "firmware": None, "upgrade": None, "versao": "6.49.17"})
    assert seen == "abc"
    assert api.closed


def test_fetch_le_a_routerboard(monkeypatch):
    api = FakeApi(extra={"/system/routerboard/print": [{
        "routerboard": True, "model": "RB4011iGS+", "serial-number": "HF0123", "current-firmware": "7.24.2",
        "upgrade-firmware": "7.25.2"}]})
    _patch_connect(monkeypatch, api)
    snap, _ = fetch("h", "u", "p", None)
    assert snap.rb == {"modelo": "RB4011iGS+", "serie": "HF0123", "firmware": "7.24.2", "upgrade": "7.25.2",
                       "versao": "6.49.17"}


def test_fetch_chr_ou_sem_leitura_da_routerboard_usa_o_board_name(monkeypatch):
    api = FakeApi(resource=[{"version": "7.24.2 (stable)", "cpu-load": 1, "free-memory": 1, "total-memory": 2,
                             "uptime": "1d", "board-name": "CHR"}])  # sem /system/routerboard: o fake levanta
    _patch_connect(monkeypatch, api)
    snap, _ = fetch("h", "u", "p", None)
    assert snap.cpu == 1.0
    assert snap.rb == {"modelo": "CHR", "serie": None, "firmware": None, "upgrade": None, "versao": "7.24.2"}


def test_list_interfaces(monkeypatch):
    _patch_connect(monkeypatch, FakeApi())
    assert list_interfaces("h", "u", "p", None) == [("ether1", True), ("ether2", False)]


def test_old_routeros_detalhe(monkeypatch):
    api = FakeApi(login_reply=[{"ret": "abcdef"}])
    _patch_connect(monkeypatch, api)
    with pytest.raises(RouterOsError) as e:
        fetch("h", "u", "p", None)
    assert e.value.detalhe == "RouterOS anterior a 6.43, atualizar"


def _raising(exc):
    def fake(*a, **kw):
        raise exc
    return fake


@pytest.mark.parametrize("exc,detalhe", [
    (TimeoutError(), "API sem resposta (timeout)"),
    (ConnectionRefusedError(), "Conexão com a API recusada"),
    (ConnectionResetError(), "Conexão com a API recusada"),
    (TrapError("cannot log in"), "Login recusado (usuário ou senha)"),
    (UnicodeEncodeError("ascii", "ç", 0, 1, "x"), "Senha com caractere não ASCII"),
    (ssl.SSLError(1, "boom"), "Falha no TLS: boom"),
])
def test_error_mapping(monkeypatch, exc, detalhe):
    monkeypatch.setattr(routeros.librouteros, "connect", _raising(exc))
    with pytest.raises(RouterOsError) as e:
        fetch("h", "u", "senha-secreta", None)
    assert e.value.detalhe == detalhe
    assert "senha-secreta" not in str(e.value)


def test_cert_mismatch_passes_through(monkeypatch):
    monkeypatch.setattr(routeros.librouteros, "connect", _raising(CertMismatch()))
    with pytest.raises(CertMismatch):
        list_interfaces("h", "u", "p", "0" * 64)


def test_closes_on_failure_after_connect(monkeypatch):
    api = FakeApi(ifaces=None)
    api.resource = [{"version": "x"}]  # KeyError no parse
    _patch_connect(monkeypatch, api)
    with pytest.raises(KeyError):
        fetch("h", "u", "p", None)
    assert api.closed


_MENUS_TESTE = {
    "address": "/ip/address/print", "dhcp_network": "/ip/dhcp-server/network/print",
    "pool": "/ip/pool/print", "ipsec_policy": "/ip/ipsec/policy/print",
    "nat": "/ip/firewall/nat/print", "service": "/ip/service/print",
    "lease": "/ip/dhcp-server/lease/print", "arp": "/ip/arp/print",
    "bridge_host": "/interface/bridge/host/print",
    "bridge_port": "/interface/bridge/port/print", "neighbor": "/ip/neighbor/print"}


def _derruba(exc):
    def gen():
        raise exc
        yield
    return gen()


def test_fetch_inventario_le_todos_os_menus(monkeypatch):
    api = FakeApi(extra={cmd: [{"k": chave}] for chave, cmd in _MENUS_TESTE.items()})
    _patch_connect(monkeypatch, api)
    out = routeros.fetch_inventario("h", "u", "p", None)
    assert out == {chave: [{"k": chave}] for chave in _MENUS_TESTE}
    assert len(out) == 11
    assert api.closed


def test_fetch_inventario_menu_opcional_com_trap(monkeypatch):
    extra = {cmd: [{"k": chave}] for chave, cmd in _MENUS_TESTE.items()}
    extra["/interface/bridge/host/print"] = _derruba(TrapError("no such command"))
    _patch_connect(monkeypatch, FakeApi(extra=extra))
    out = routeros.fetch_inventario("h", "u", "p", None)
    assert out["bridge_host"] == []
    assert {k: v for k, v in out.items() if k != "bridge_host"} == {
        c: [{"k": c}] for c in _MENUS_TESTE if c != "bridge_host"}


def test_fetch_inventario_menu_obrigatorio_com_trap_continua_falhando(monkeypatch):
    extra = {cmd: [{"k": chave}] for chave, cmd in _MENUS_TESTE.items()}
    extra["/ip/address/print"] = _derruba(TrapError("failure"))
    _patch_connect(monkeypatch, FakeApi(extra=extra))
    with pytest.raises(RouterOsError):
        routeros.fetch_inventario("h", "u", "p", None)


def test_reboot_envia_comando_e_aceita_conexao_caindo(monkeypatch):
    from librouteros.exceptions import ConnectionClosed
    api = FakeApi(extra={"/system/reboot": _derruba(ConnectionClosed("fechou"))})
    _patch_connect(monkeypatch, api)
    routeros.reboot("h", "u", "p", None)  # a MK cai antes de responder: é sucesso
    assert api.closed


def test_reboot_usa_porta_informada(monkeypatch):
    portas = []

    def fake(host, user, password, **kw):
        portas.append(kw["port"])
        raise TimeoutError()
    monkeypatch.setattr(routeros.librouteros, "connect", fake)
    for kw in ({"porta": 18729}, {}):
        with pytest.raises(routeros.SemConexao):
            routeros.reboot("h", "u", "p", None, **kw)
    assert portas == [18729, 8729]


def test_reboot_sem_permissao(monkeypatch):
    api = FakeApi(extra={"/system/reboot": _derruba(TrapError("not enough permissions (9)"))})
    _patch_connect(monkeypatch, api)
    with pytest.raises(RouterOsError) as e:
        routeros.reboot("h", "u", "p", None)
    assert e.value.detalhe == "Usuário da MK sem permissão de reinício"


@pytest.mark.parametrize("exc,sem_conexao", [
    (TimeoutError(), True),
    (ConnectionRefusedError(), True),
    (TrapError("cannot log in"), False),
    (ssl.SSLError(1, "boom"), False),
])
def test_sem_conexao_so_para_falha_de_rede(monkeypatch, exc, sem_conexao):
    monkeypatch.setattr(routeros.librouteros, "connect", _raising(exc))
    with pytest.raises(RouterOsError) as e:
        routeros.reboot("h", "u", "p", None)
    assert isinstance(e.value, routeros.SemConexao) is sem_conexao


def test_cert_mismatch_nao_e_sem_conexao(monkeypatch):
    monkeypatch.setattr(routeros.librouteros, "connect", _raising(CertMismatch()))
    with pytest.raises(CertMismatch) as e:
        routeros.reboot("h", "u", "p", "0" * 64)
    assert not isinstance(e.value, routeros.SemConexao)


@pytest.mark.parametrize("user,detalhe", [
    ("nodebeat-rw", "Usuário nodebeat-rw sem permissão de escrita"),
    ("monitor", "not enough permissions (9)")])
def test_sessao_permissao(monkeypatch, user, detalhe):
    _patch_connect(monkeypatch, FakeApi())

    def usar(api):
        raise TrapError("not enough permissions (9)")
    with pytest.raises(RouterOsError) as e:
        routeros.sessao("h", user, "p", None, usar)
    assert e.value.detalhe == detalhe


def test_sessao_devolve_resultado_e_fecha(monkeypatch):
    api = FakeApi()
    _patch_connect(monkeypatch, api)
    assert routeros.sessao("h", "nodebeat-rw", "p", None, lambda a: 42) == 42
    assert api.closed


@pytest.mark.parametrize("trap,detalhe", [
    (TrapError("failure: item to place before is dynamic"), "failure: item to place before is dynamic"),
    (MultiTrapError(TrapError("a"), TrapError("b")), "a, b")])
def test_sessao_trap_na_escrita_e_texto_da_mk_nao_sem_conexao(monkeypatch, trap, detalhe):
    _patch_connect(monkeypatch, FakeApi())

    def usar(api):
        raise trap
    with pytest.raises(RouterOsError) as e:
        routeros.sessao("h", "nodebeat-rw", "p", None, usar)
    assert e.value.detalhe == detalhe and not isinstance(e.value, routeros.SemConexao)


def test_sessao_repassa_encoding(monkeypatch):
    vistos = []

    def fake(host, user, password, **kw):
        vistos.append(kw.get("encoding"))
        raise TimeoutError()
    monkeypatch.setattr(routeros.librouteros, "connect", fake)
    for kw in ({"encoding": "latin-1"}, {}):
        with pytest.raises(routeros.SemConexao):
            routeros.sessao("h", "u", "p", None, lambda api: None, **kw)
    assert vistos == ["latin-1", "ASCII"]


# --- túneis (lote 5b) ---

def _api_tuneis(menus: dict):
    def api(cmd, **kw):
        if cmd not in menus:
            raise TrapError(message="no such command")
        return iter(menus[cmd])
    return api


WG = "/interface/wireguard/peers/print"
IPSEC = "/ip/ipsec/active-peers/print"


def test_segundos_ros():
    s = routeros.segundos_ros
    assert (s("31s"), s("1h2m"), s("1w2d3h4m5s"), s("2d"), s("500ms")) == (31, 3720, 788645, 172800, 0)
    assert s(None) is None and s("xyz") is None and s("") is None


def test_wireguard_situacoes():
    t = routeros.ler_tuneis(_api_tuneis({WG: [
        {"name": "a", "interface": "wg1", "last-handshake": "2m59s", "rx": 10, "tx": 20, "disabled": False},
        {"name": "b", "interface": "wg1", "last-handshake": "3m1s", "rx": 0, "tx": 0, "disabled": False},
        {"name": "c", "interface": "wg1", "disabled": False},
        {"name": "d", "interface": "wg1", "last-handshake": "1s", "disabled": True},
    ]}))
    assert [(x["nome"], x["situacao"], x["contato_s"]) for x in t] == [
        ("a", "de_pe", 179), ("b", "caido", 181), ("c", "nunca", None)]
    assert t[0] == {"tipo": "wireguard", "nome": "a", "chave": "a", "situacao": "de_pe", "contato_s": 179, "rx": 10,
                    "tx": 20}


def test_ipsec_ativos():
    t = routeros.ler_tuneis(_api_tuneis({IPSEC: [
        {"remote-address": "200.1.1.1", "state": "established", "uptime": "1h", "rx-bytes": 5, "tx-bytes": 6},
        {"remote-address": "200.1.1.2", "state": "expired"},
    ]}))
    assert t == [{"tipo": "ipsec", "nome": "200.1.1.1", "situacao": "de_pe", "contato_s": 3600, "rx": 5, "tx": 6},
                 {"tipo": "ipsec", "nome": "200.1.1.2", "situacao": "caido", "contato_s": None, "rx": None, "tx": None}]


def test_sem_wireguard_v6():
    t = routeros.ler_tuneis(_api_tuneis({IPSEC: [{"remote-address": "1.1.1.1", "state": "established"}]}))
    assert [x["tipo"] for x in t] == ["ipsec"]


def test_nomes_repetidos_ganham_sufixo():
    t = routeros.ler_tuneis(_api_tuneis({WG: [
        {"comment": "matriz", "interface": "wg1"}, {"comment": "matriz", "interface": "wg2"},
        {"interface": "wg1", "endpoint-address": "1.2.3.4"}]}))
    assert [x["nome"] for x in t] == ["matriz", "matriz (2)", "wg1 1.2.3.4"]


def test_fetch_inclui_tuneis(monkeypatch):
    api = FakeApi(extra={WG: [{"name": "m", "interface": "wg1", "last-handshake": "5s"}]})
    _patch_connect(monkeypatch, api)
    snap, _ = fetch("h", "u", "p", None)
    assert [x["nome"] for x in snap.tuneis] == ["m"]


def test_nome_numerico_ou_booleano_vira_texto():
    t = routeros.ler_tuneis(_api_tuneis({WG: [{"name": 123, "interface": "wg1"}, {"name": False, "interface": "wg1"},
                                              {}]}))
    assert [x["nome"] for x in t] == ["123", "no", "peer"]


def test_chave_estavel_e_a_public_key():
    t = routeros.ler_tuneis(_api_tuneis({WG: [{"interface": "wg1", "public-key": "AAA="},
                                              {"interface": "wg1", "public-key": "BBB="}]}))
    assert [(x["nome"], x["chave"]) for x in t] == [("wg1", "AAA="), ("wg1 (2)", "BBB=")]


def test_falha_de_conexao_no_wireguard_sobe():
    def api(cmd, **kw):
        raise ConnectionResetError("caiu")
    with pytest.raises(ConnectionResetError):
        routeros.ler_tuneis(api)


def test_ipsec_um_por_endereco_sessao_expirada_nao_vira_caido():
    t = routeros.ler_tuneis(_api_tuneis({IPSEC: [
        {"remote-address": "1.1.1.1", "state": "expired", "uptime": "8h"},
        {"remote-address": "1.1.1.1", "state": "established", "uptime": "10m", "rx-bytes": 5, "tx-bytes": 6},
        {"remote-address": "2.2.2.2", "state": "expired"}]}))
    assert [(x["nome"], x["situacao"], x["contato_s"], x["rx"]) for x in t] == [
        ("1.1.1.1", "de_pe", 600, 5), ("2.2.2.2", "caido", None, None)]
