"""Leitura e diagnostico de seguranca das MKs (fixtures com nomes do invasor e IPs de documentacao)."""
import pytest
from librouteros.exceptions import ConnectionClosed, MultiTrapError, TrapError

from nodebeat import seguranca

NOTA_2WAN = "faça manualmente (duas WANs)"


class FakeApi:
    def __init__(self, respostas: dict | None = None, falhas: dict | None = None):
        self.respostas, self.falhas = respostas or {}, falhas or {}

    def __call__(self, cmd, **kw):
        if cmd in self.falhas:
            raise self.falhas[cmd]
        yield from self.respostas.get(cmd, [])


def leitura(**kw) -> dict:
    base = {k: [] for k in ("users", "groups", "ssh_keys", "scheduler", "scripts", "files", "services", "filter",
                            "address_lists", "dns_static", "snmp", "routes", "addresses", "interfaces",
                            "ipsec_peers", "log_chaves", "nat", "vpn")}
    base.update(dns={}, resource={})
    base.update(kw)
    return base


def seguro(**kw) -> dict:  # MK sem nenhum achado: WAN reconhecida e drop final presente
    return leitura(routes=[rota(gw="ether1")], interfaces=[{"name": "ether1"}],
                   filter=[{"chain": "input", "action": "drop", "disabled": False, "in-interface": "ether1"}], **kw)


def achados(l, conhecidos=(), menos2=0):
    d = seguranca.diagnosticar(l, list(conhecidos), menos2, None)
    return {a["chave"]: a for a in d["achados"]}


def rota(gw="198.51.100.1", **kw):
    return {"dst-address": "0.0.0.0/0", "active": True, "disabled": False, "gateway": gw, **kw}


def test_usuario_desconhecido_full_e_invasao():
    l = leitura(users=[{"name": n, "group": g} for n, g in
                       [("admin", "full"), ("monitor", "read"), ("nodebeat-rw", "nodebeat-rw"),
                        ("svc", "full"), ("leitor", "read")]],
                groups=[{"name": "read", "policy": "read,api"}, {"name": "nodebeat-rw", "policy": "read,write,api"}])
    a = achados(l)
    assert a["usuario:svc"]["gravidade"] == "invasao"
    assert a["usuario:leitor"]["gravidade"] == "exposicao"
    assert not {"usuario:admin", "usuario:monitor", "usuario:nodebeat-rw"} & a.keys()


def test_usuario_marcado_nosso_some():
    l = seguro(users=[{"name": "SystemISP", "group": "full"}])
    assert achados(l, [{"tipo": "usuario", "alvo": "SystemISP"}]) == {}
    assert "usuario:SystemISP" in achados(l)


def test_agendamento_sched_log_e_invasao():
    l = leitura(scheduler=[
        {"name": "sched_log", "on-event": "/user add name=usr_x group=full;/file print;export file=bckp_x"},
        {"name": "reinicio", "on-event": "/system reboot"}])
    a = achados(l)
    assert a["agendamento:sched_log"]["gravidade"] == "invasao"
    assert a["agendamento:reinicio"]["gravidade"] == "exposicao"
    assert a["agendamento:reinicio"]["titulo"].startswith("Revisar")


def test_script_logrotate_e_invasao():
    l = leitura(scripts=[{"name": "logrotate", "source": "/tool fetch url=http://x"},
                         {"name": "ok", "source": ":log info oi"}])
    a = achados(l)
    assert a["script:logrotate"]["gravidade"] == "invasao"
    assert a["script:ok"]["gravidade"] == "exposicao"


def test_arquivo_bckp_invasao_e_rsc_exposicao():
    l = leitura(files=[{"name": "bckp_x.rsc"}, {"name": "config.rsc"}, {"name": "a.backup"}, {"name": "foto.png"}])
    a = achados(l)
    assert a["arquivo_export:bckp_x.rsc"]["gravidade"] == "invasao"
    assert a["arquivo_export:config.rsc"]["gravidade"] == "exposicao"
    assert a["arquivo_export:a.backup"]["gravidade"] == "exposicao"
    assert "arquivo_export:foto.png" not in a


def test_dns_estatico_publico_e_invasao():
    l = leitura(dns_static=[{"name": "x.exemplo", "address": "203.0.113.7"}, {"name": "lan", "address": "192.168.1.5"}])
    a = achados(l)
    assert a["dns_estatico:x.exemplo"]["gravidade"] == "invasao"
    assert "dns_estatico:lan" not in a


def test_chave_ssh_e_invasao_com_alvo():
    l = leitura(ssh_keys=[{".id": "*1", "user": "admin", "key-owner": "i49-builtin-test", "bits": 2048}])
    a = achados(l)
    assert a["chave_ssh:admin|i49-builtin-test|2048"]["alvo"] == "admin|i49-builtin-test|2048"
    assert a["chave_ssh:admin|i49-builtin-test|2048"]["gravidade"] == "invasao"


def test_chave_importada_do_log():
    l = leitura(log_chaves=[{"message": "public key imported"}])
    a = achados(l)["chave_importada"]
    assert a["gravidade"] == "invasao" and a["corrigivel"] is False


def test_nosso_suprime_achado_sem_objeto():
    l = seguro(services=[{"name": "winbox", "disabled": False, "address": "", "port": 8291}])
    assert "winbox_porta" in achados(l)
    assert "winbox_porta" not in achados(l, [{"tipo": "winbox_porta", "alvo": ""}])


def test_booleanos_chegam_como_bool_do_librouteros():  # o parser do librouteros converte yes/true/no/false em bool
    l = leitura(services=[{"name": "ssh", "disabled": True, "address": ""}], interfaces=[{"name": "ether1"}],
                routes=[rota(gw="ether1"), {**rota(gw="ether1"), "active": False}])
    assert "ssh" not in achados(l) and seguranca.wan_unica(l) == "ether1"


def test_ssh_aberto_com_menos2_e_invasao():
    l = leitura(services=[{"name": "ssh", "disabled": False, "address": ""}])
    assert achados(l, menos2=3)["ssh"]["gravidade"] == "invasao"
    assert achados(l, menos2=0)["ssh"]["gravidade"] == "exposicao"
    l = leitura(services=[{"name": "ssh", "disabled": False, "address": "203.0.113.0/24"}])
    assert "ssh" not in achados(l)


def test_servicos_www_dns_snmp_e_winbox():
    l = leitura(services=[{"name": "telnet", "disabled": False, "address": ""},
                          {"name": "www", "disabled": False, "address": ""},
                          {"name": "winbox", "disabled": False, "address": "", "port": 8291}],
                dns={"allow-remote-requests": True},
                snmp=[{"name": "public", "addresses": "::/0"}],
                routes=[rota()])
    a = achados(l)
    for k in ("servicos", "www", "dns_aberto", "snmp", "winbox_porta"):
        assert a[k]["gravidade"] == "exposicao", k
    assert a["winbox_porta"]["titulo"].startswith("Opcional:")
    assert a["dns_aberto"]["corrigivel"] is False  # sem interface WAN reconhecida


def test_drop_final():
    ifs = [{"name": "ether1"}]
    base = dict(routes=[rota(gw="ether1")], interfaces=ifs)
    drop = {"chain": "input", "action": "drop", "disabled": False, "in-interface": "ether1"}
    assert "drop_final" in achados(leitura(**base))
    assert "drop_final" not in achados(leitura(filter=[drop], **base))
    assert "drop_final" in achados(leitura(filter=[{**drop, "dst-port": "22"}], **base))
    assert achados(leitura(**base))["drop_final"]["corrigivel"] is True


def test_estado_e_pendencias():
    inv = seguranca.diagnosticar(leitura(users=[{"name": "svc", "group": "full"}]), [], 0, None)
    assert inv["estado"] == "invadida" and len(inv["pendencias"]) == 3
    assert inv["pendencias"][0] == "Trocar a senha do admin pelo Winbox"
    exp = seguranca.diagnosticar(leitura(files=[{"name": "c.rsc"}]), [], 0, None)
    assert exp["estado"] == "exposta" and exp["pendencias"] == []
    ok = seguranca.diagnosticar(seguro(), [], 0, None)
    assert ok["estado"] == "ok" and ok["achados"] == []


def test_duas_wans_drop_final_nao_corrigivel():
    l = leitura(routes=[rota("198.51.100.1"), rota("203.0.113.1")],
                dns={"allow-remote-requests": True}, snmp=[{"name": "public", "addresses": ""}])
    assert seguranca.wan_unica(l) is None
    a = achados(l)
    for k in ("drop_final", "dns_aberto", "snmp"):
        assert a[k]["corrigivel"] is False and a[k]["nota"] == NOTA_2WAN, k


def test_rw_policy():
    def rw(pol):
        return seguranca.diagnosticar(leitura(groups=[{"name": "nodebeat-rw", "policy": pol}]), [], 0, None)["rw_policy"]
    assert rw("read,write,api") is False
    assert rw("read,write,api,!policy") is False
    assert rw("read,write,api,policy") is True


def test_rw_ftp():
    def ftp(pol):
        return seguranca.diagnosticar(leitura(groups=[{"name": "nodebeat-rw", "policy": pol}]), [], 0, None)["rw_ftp"]
    assert ftp("read,write,api,policy,!ftp") is False
    assert ftp("read,write,api,policy,ftp") is True


def test_rw_sensitive():
    def sens(pol):
        return seguranca.diagnosticar(leitura(groups=[{"name": "nodebeat-rw", "policy": pol}]), [], 0, None)["rw_sensitive"]
    assert sens("read,write,ftp,!sensitive") is False
    assert sens("read,write,ftp,sensitive") is True


def test_porta_winbox():
    assert seguranca.porta_winbox(leitura()) == 8291
    assert seguranca.porta_winbox(leitura(services=[{"name": "winbox", "port": 18291}])) == 18291


def test_ler_tolera_comando_sem_permissao():
    api = FakeApi({"/user/print": [{"name": "svc"}]}, {"/log/print": TrapError("sem permissao")})
    l = seguranca.ler(api)
    assert l["log_chaves"] == [] and l["users"] == [{"name": "svc"}]
    assert set(l) >= {"users", "groups", "ssh_keys", "scheduler", "scripts", "files", "services", "filter",
                      "address_lists", "dns", "dns_static", "snmp", "routes", "addresses", "interfaces",
                      "ipsec_peers", "resource", "log_chaves"}


def test_ler_filtra_log():
    api = FakeApi({"/log/print": [{"message": "public key imported"}, {"message": "login ok"},
                                  {"message": "publickey accepted for admin"}]})
    assert len(seguranca.ler(api)["log_chaves"]) == 2


class GravaApi(FakeApi):
    def __init__(self, respostas=None):
        super().__init__(respostas)
        self.chamadas = []

    def __call__(self, cmd, **kw):
        if cmd.endswith(("/add", "/remove")):
            self.chamadas.append((cmd, kw))
        return super().__call__(cmd, **kw)


LISTA_ADD, REGRA_ADD, LISTA_RM = ("/ip/firewall/address-list/add", "/ip/firewall/filter/add", "/ip/firewall/address-list/remove")


def test_bloquear_cria_lista_e_regra_no_topo():
    api = GravaApi({"/ip/firewall/filter/print": [{".id": "*1", "chain": "forward"}, {".id": "*2", "chain": "input"}, {".id": "*3", "chain": "input"}]})
    assert seguranca.bloquear(api, ["203.0.113.9", "203.0.113.9", "198.51.100.4"], "invasão") == ["203.0.113.9", "198.51.100.4"]
    assert api.chamadas == [
        (LISTA_ADD, {"list": "nodebeat-bloqueio", "address": "203.0.113.9", "comment": "invasão"}),
        (LISTA_ADD, {"list": "nodebeat-bloqueio", "address": "198.51.100.4", "comment": "invasão"}),
        (REGRA_ADD, {"chain": "input", "src-address-list": "nodebeat-bloqueio", "action": "drop",
                     "comment": "nodebeat-bloqueio", "place-before": "*2"})]


def test_bloquear_idempotente():
    api = GravaApi({"/ip/firewall/address-list/print": [{".id": "*9", "list": "nodebeat-bloqueio", "address": "203.0.113.9"},
                                                        {".id": "*8", "list": "outra", "address": "198.51.100.4"}],
                    "/ip/firewall/filter/print": [{".id": "*2", "chain": "input", "src-address-list": "nodebeat-bloqueio", "action": "drop"}]})
    assert seguranca.bloquear(api, ["203.0.113.9", "198.51.100.4"], "x") == ["198.51.100.4"]
    assert [c[0] for c in api.chamadas] == [LISTA_ADD]


def test_bloquear_sem_regras_input():
    api = GravaApi()
    seguranca.bloquear(api, ["203.0.113.9"], "x")
    assert "place-before" not in api.chamadas[-1][1] and api.chamadas[-1][0] == REGRA_ADD


def test_desbloquear_so_na_lista_nodebeat():
    api = GravaApi({"/ip/firewall/address-list/print": [{".id": "*9", "list": "nodebeat-bloqueio", "address": "203.0.113.9"},
                                                        {".id": "*8", "list": "outra", "address": "198.51.100.4"}]})
    assert seguranca.desbloquear(api, "198.51.100.4") is False and api.chamadas == []
    assert seguranca.desbloquear(api, "203.0.113.9") is True
    assert api.chamadas == [(LISTA_RM, {".id": "*9"})]


def test_protegidos_e_motivo():
    class S:
        ips_publicos_sede = ["203.0.113.1"]
        ip_origem = "203.0.113.2"
    l = leitura(address_lists=[{"list": "nodebeat-sede", "address": "203.0.113.3"}, {"list": "outra", "address": "198.51.100.8"}],
                users=[{"name": "monitor", "address": "192.168.1.253/32,203.0.113.10/32,198.51.100.0/24"}, {"name": "x", "address": "198.51.100.99"}])
    p = seguranca.protegidos(l, S, "203.0.113.4")
    assert {"203.0.113.1", "203.0.113.2", "203.0.113.3", "203.0.113.4", "203.0.113.10"} <= p
    for ip in ("203.0.113.1", "203.0.113.10", "198.51.100.77"):
        assert seguranca.motivo_recusa(ip, p) == "IP protegido (sede/NodeBeat/MK)"
    assert seguranca.motivo_recusa("198.51.100.99", p) == "IP protegido (sede/NodeBeat/MK)"  # dentro do /24 do monitor
    assert seguranca.motivo_recusa("203.0.113.50", p) is None
    assert seguranca.motivo_recusa("10.0.0.1", p) == "IP privado"
    assert seguranca.motivo_recusa("lixo", p) == "IP inválido"
    assert seguranca.bloqueados(leitura(address_lists=[{"list": "nodebeat-bloqueio", "address": "203.0.113.9"}])) == {"203.0.113.9"}
    assert seguranca.protegidos(leitura(), S, None) == {"203.0.113.1", "203.0.113.2"}


def test_protegidos_faixa_malformada_e_sem_address():
    class S:
        ips_publicos_sede = []
        ip_origem = None
    l = leitura(address_lists=[{"list": "nodebeat-sede", "address": "203.0.113.1-203.0.113.9"},
                               {"list": "nodebeat-sede", "address": "x/abc"}, {"list": "nodebeat-sede"},
                               {"list": "nodebeat-sede", "address": None}, {"list": "nodebeat-bloqueio"}])
    p = seguranca.protegidos(l, S, None)
    assert "None" not in p and "" not in p
    assert seguranca.motivo_recusa("203.0.113.5", p) == "IP protegido (sede/NodeBeat/MK)"
    assert seguranca.motivo_recusa("203.0.113.10", p) is None
    assert seguranca.motivo_recusa("198.51.100.5", p) is None
    assert seguranca.bloqueados(l) == set()


def test_protegidos_faixa_mista_e_invertida():
    class S:
        ips_publicos_sede = ["203.0.113.1-2001:db8::1", "203.0.113.9-203.0.113.1"]
        ip_origem = None
    p = seguranca.protegidos(leitura(), S, None)
    assert seguranca.motivo_recusa("203.0.113.5", p) == "IP protegido (sede/NodeBeat/MK)"
    assert seguranca.motivo_recusa("203.0.113.10", p) is None


# --- Task 4: correcoes, limpeza de invasao e rede de seguranca ---

WAN = "pppoe-out1"
DROP = "nodebeat-sec:drop_final"
RELOGIO_V6 = {"time": "10:00:00", "date": "dec/02/2026"}


class EscritaApi(GravaApi):
    """Grava add/remove/set; prints vem de `respostas` (estaticos) e comandos em `falhas` levantam."""

    def __init__(self, respostas=None, falhas=None):
        super().__init__({"/system/clock/print": [RELOGIO_V6], **(respostas or {})})
        self.falhas = falhas or {}

    def __call__(self, cmd, **kw):
        if cmd.endswith("/set"):
            self.chamadas.append((cmd, kw))
        return super().__call__(cmd, **kw)


def mk_wan(**kw) -> dict:
    return leitura(routes=[rota(gw=WAN)], interfaces=[{"name": WAN}],
                   services=[{"name": "winbox", "disabled": False, "address": "", "port": 18291}],
                   ipsec_peers=[{"name": "sede", "address": "203.0.113.1/32"}], **kw)


def recusa(f, *args):
    try:
        f(*args)
    except ValueError:
        return True
    return False


def test_drop_final_ordem_e_winbox_sempre_aberto():
    pares = seguranca.comandos({"tipo": "drop_final", "chave": "drop_final"}, mk_wan())
    assert {c for c, _ in pares} == {"/ip/firewall/filter/add"}
    regras = [kw for _, kw in pares]
    base = {"chain": "input", "action": "accept"}
    assert regras == [
        {**base, "connection-state": "established,related", "comment": DROP},
        {**base, "in-interface": "!" + WAN, "comment": DROP},
        {**base, "protocol": "udp", "dst-port": "500,4500", "src-address": "203.0.113.1", "comment": DROP},
        {**base, "protocol": "ipsec-esp", "src-address": "203.0.113.1", "comment": DROP},
        {**base, "ipsec-policy": "in,ipsec", "comment": DROP},
        {**base, "protocol": "tcp", "dst-port": "8291,18291", "comment": DROP},
        {**base, "protocol": "tcp", "dst-port": "8729", "src-address-list": "nodebeat-sede", "comment": DROP},
        {**base, "protocol": "udp", "dst-port": "68", "in-interface": WAN, "comment": DROP},
        {**base, "protocol": "icmp", "comment": DROP},
        {"chain": "input", "action": "drop", "in-interface": WAN, "comment": DROP}]
    # o unico drop e o ultimo, e o Winbox e aceito antes dele de qualquer origem
    assert [r["action"] for r in regras].count("drop") == 1
    assert not any(k.startswith("src") for k in regras[5])
    assert "place-before" not in str(regras)  # no fim do input


def test_drop_final_peer_por_dominio_aceita_ike_de_qualquer_origem():
    l = mk_wan()
    l["ipsec_peers"] = [{"name": "sede", "address": "vpn.example.com"}, {"name": "off", "address": "198.51.100.1", "disabled": True}]
    regras = [kw for _, kw in seguranca.comandos({"tipo": "drop_final", "chave": "drop_final"}, l)]
    ike = [r for r in regras if r.get("dst-port") == "500,4500" or r.get("protocol") == "ipsec-esp"]
    assert len(ike) == 2 and not any("src-address" in r for r in ike)  # nunca corta o tunel por nao saber o IP do peer


def test_drop_final_comandos_v6_compativeis():
    for tipo in ("drop_final", "dns_aberto", "snmp", "winbox_porta"):
        for _, kw in seguranca.comandos({"tipo": tipo, "chave": tipo}, mk_wan()):
            assert "untracked" not in str(kw), tipo


def test_rede_sem_wan_unica_recusa():
    l = leitura(routes=[rota("198.51.100.1"), rota("203.0.113.1")])
    for tipo in ("drop_final", "dns_aberto", "snmp"):
        assert recusa(seguranca.comandos, {"tipo": tipo, "chave": tipo}, l), tipo


def test_dns_e_snmp_dropam_so_na_wan_fora_do_tunel():
    dns = [kw for _, kw in seguranca.comandos({"tipo": "dns_aberto", "chave": "dns_aberto"}, mk_wan())]
    snmp = [kw for _, kw in seguranca.comandos({"tipo": "snmp", "chave": "snmp"}, mk_wan())]
    regra = {"chain": "input", "action": "drop", "in-interface": WAN, "ipsec-policy": "in,none"}
    assert dns == [{**regra, "protocol": "udp", "dst-port": "53", "comment": "nodebeat-sec:dns_aberto"},
                   {**regra, "protocol": "tcp", "dst-port": "53", "comment": "nodebeat-sec:dns_aberto"}]
    assert snmp == [{**regra, "protocol": "udp", "dst-port": "161", "comment": "nodebeat-sec:snmp"}]


def test_como_texto():
    assert seguranca.como_texto([("/user/remove", {"find": {"name": "svc"}})]) == ['/user remove [find name="svc"]']
    assert seguranca.como_texto([("/ip/firewall/filter/add", {"chain": "input", "action": "drop", "in-interface": WAN,
                                                               "comment": DROP})]) == [
        "/ip firewall filter add chain=input action=drop in-interface=pppoe-out1 comment=nodebeat-sec:drop_final"]
    assert seguranca.como_texto([("/ip/service/set", {"find": {"name": "ssh"}, "disabled": True})]) == [
        '/ip service set [find name="ssh"] disabled=yes']
    assert seguranca.como_texto([("/user/remove", {"find": {"name": 'a"$b'}})]) == ['/user remove [find name="a\\"\\$b"]']
    assert seguranca.como_texto([("/user/remove", {"find": {"name": 'a"'}})]) == ['/user remove [find name="a\\""]']


def test_aplicar_rede_arma_antes():
    api = EscritaApi()
    r = seguranca.aplicar(api, {"tipo": "drop_final", "chave": "drop_final", "corrigivel": True}, mk_wan())
    cmds = [c for c, _ in api.chamadas]
    assert cmds[0] == "/system/scheduler/add"
    assert cmds[1:] == ["/ip/firewall/filter/add"] * 10
    assert "/system/scheduler/remove" not in cmds  # quem desarma e a API, depois de confirmar que a MK responde
    assert r == {"anterior": {}}


def test_aplicar_rede_nao_escreve_se_nao_armar():
    api = EscritaApi(falhas={"/system/scheduler/add": TrapError("sem permissao")})
    try:
        seguranca.aplicar(api, {"tipo": "drop_final", "chave": "drop_final", "corrigivel": True}, mk_wan())
        assert False
    except TrapError:
        pass
    assert [c for c, _ in api.chamadas] == ["/system/scheduler/add"]


def test_armar_revert_device_mode_vira_recusa_clara():
    api = EscritaApi(falhas={"/system/scheduler/add": TrapError("failure: not allowed by device-mode")})
    try:
        seguranca.armar_revert(api, "snmp")
        assert False
    except ValueError as e:
        assert "device-mode" in str(e) and "scheduler=yes" in str(e)


def test_armar_revert_v6_horario_e_script_exato():
    api = EscritaApi()
    seguranca.armar_revert(api, "drop_final")
    assert api.chamadas == [("/system/scheduler/add", {
        "name": "nodebeat-sec-revert-drop_final", "start-date": "dec/02/2026", "start-time": "10:05:00",
        "interval": "5m", "policy": "read,write",
        "on-event": '/ip firewall filter remove [find comment="nodebeat-sec:drop_final"]; '
                    '/system scheduler remove [find name="nodebeat-sec-revert-drop_final"]'})]


def test_armar_revert_v7_e_virada_de_dia_mes_ano():
    for relogio, data, hora in (({"time": "10:00:00", "date": "2026-12-02"}, "2026-12-02", "10:05:00"),
                                ({"time": "23:58:30", "date": "2026-12-31"}, "2027-01-01", "00:03:30"),
                                ({"time": "23:58:30", "date": "dec/31/2026"}, "jan/01/2027", "00:03:30"),
                                ({"time": "23:57:00", "date": "feb/28/2027"}, "mar/01/2027", "00:02:00")):
        api = EscritaApi({"/system/clock/print": [relogio]})
        seguranca.armar_revert(api, "snmp")
        kw = api.chamadas[0][1]
        assert (kw["start-date"], kw["start-time"]) == (data, hora), relogio


def test_armar_revert_sem_relogio_recusa():
    api = EscritaApi({"/system/clock/print": [{}]})
    assert recusa(seguranca.armar_revert, api, "snmp") and api.chamadas == []


def test_revert_winbox_volta_porta_e_se_remove():
    api = EscritaApi({"/ip/service/print": [{"name": "winbox", "port": 8291}]})
    seguranca.armar_revert(api, "winbox_porta")
    script = api.chamadas[0][1]["on-event"]
    assert script == ('/ip service set [find name="winbox"] port=8291; '
                      '/ip firewall filter remove [find comment="nodebeat-sec:winbox_porta"]; '
                      '/system scheduler remove [find name="nodebeat-sec-revert-winbox_porta"]')
    assert script.isascii()


def test_revert_chave_insegura_sanitizada():
    api = EscritaApi()
    seguranca.armar_revert(api, 'x"\\$[y] zé')
    kw = api.chamadas[0][1]
    assert kw["name"] == "nodebeat-sec-revert-x____y__z_"
    script = kw["on-event"]
    assert script.isascii() and '"nodebeat-sec:x____y__z_"' in script
    resto = script.replace('"nodebeat-sec:x____y__z_"', "").replace('"nodebeat-sec-revert-x____y__z_"', "")
    assert not set(resto) & set('"$\\')


def test_armar_revert_recusa_se_ja_pendente():
    api = EscritaApi({"/system/scheduler/print": [{".id": "*7", "name": "nodebeat-sec-revert-snmp"}]})
    assert recusa(seguranca.armar_revert, api, "snmp") and api.chamadas == []


def test_desarmar_revert():
    api = EscritaApi({"/system/scheduler/print": [{".id": "*7", "name": "nodebeat-sec-revert-snmp"},
                                                  {".id": "*8", "name": "outro"}]})
    seguranca.desarmar_revert(api, "snmp")
    assert api.chamadas == [("/system/scheduler/remove", {".id": "*7"})]


def test_winbox_porta_abre_a_nova_porta_antes_de_trocar():
    l = mk_wan(filter=[{".id": "*2", "chain": "input"}])
    l["services"] = [{".id": "*1", "name": "winbox", "disabled": False, "address": "", "port": 8291}]
    api = EscritaApi({"/ip/service/print": l["services"]})
    r = seguranca.aplicar(api, {"tipo": "winbox_porta", "chave": "winbox_porta", "corrigivel": True}, l)
    assert [c for c, _ in api.chamadas] == ["/system/scheduler/add", "/ip/firewall/filter/add", "/ip/service/set"]
    assert api.chamadas[1][1] == {"chain": "input", "action": "accept", "protocol": "tcp", "dst-port": "18291",
                                  "comment": "nodebeat-sec:winbox_porta", "place-before": "*2"}
    assert api.chamadas[2][1] == {".id": "*1", "port": 18291}
    assert r == {"anterior": {"port": 8291}}
    api = EscritaApi({"/ip/firewall/filter/print": [{".id": "*9", "comment": "nodebeat-sec:winbox_porta"}],
                      "/ip/service/print": [{".id": "*1", "name": "winbox", "port": 18291}]})
    seguranca.desfazer(api, "winbox_porta", r["anterior"])
    assert api.chamadas == [("/ip/service/set", {".id": "*1", "port": 8291}), ("/ip/firewall/filter/remove", {".id": "*9"})]


def invadida():
    return leitura(scheduler=[{".id": "*3", "name": "sched_log", "on-event": "/user add name=usr_x group=full", "interval": "1s"}],
                   users=[{".id": "*5", "name": "usr_x", "group": "full"}, {".id": "*1", "name": "admin", "group": "full"}])


def test_limpar_ordem_e_releitura_detecta_volta():
    l = invadida()
    api = EscritaApi({"/system/scheduler/print": l["scheduler"], "/user/print": l["users"]})
    esperas = []
    d = seguranca.diagnosticar(l, [], 0, None)
    r = seguranca.limpar(api, d["achados"], l, [], 0, None, espera=esperas.append)
    cmds = [c for c, _ in api.chamadas]
    assert cmds == ["/system/scheduler/remove", "/user/remove"]
    assert api.chamadas[1][1] == {".id": "*5"}
    assert esperas == [5]
    assert r["feitos"] == ["agendamento:sched_log", "usuario:usr_x"]
    assert "usuario:usr_x" in r["voltaram"] and r["falhas"] == []


def test_limpar_pula_conhecidos_e_nunca_remove_protegidos():
    nomes = ("admin", "monitor", "nodebeat-rw", "SystemISP", "svc")
    usuarios = [{".id": f"*{i}", "name": n, "group": "full"} for i, n in enumerate(nomes)]
    l = leitura(users=usuarios)
    api = EscritaApi({"/user/print": usuarios})
    forjados = [{"chave": f"usuario:{n}", "tipo": "usuario", "alvo": n, "gravidade": "invasao", "corrigivel": True} for n in nomes]
    r = seguranca.limpar(api, forjados, l, [{"tipo": "usuario", "alvo": "SystemISP"}], 0, None, espera=lambda s: None)
    assert api.chamadas == [("/user/remove", {".id": "*4"})]
    assert r["feitos"] == ["usuario:svc"]
    assert {f["chave"] for f in r["falhas"]} == {"usuario:admin", "usuario:monitor", "usuario:nodebeat-rw"}


def test_limpar_falha_nao_interrompe():
    l = invadida()
    api = EscritaApi({"/system/scheduler/print": l["scheduler"], "/user/print": l["users"]},
                     falhas={"/system/scheduler/remove": TrapError("sem permissao")})
    r = seguranca.limpar(api, seguranca.diagnosticar(l, [], 0, None)["achados"], l, [], 0, None, espera=lambda s: None)
    assert [c for c, _ in api.chamadas] == ["/system/scheduler/remove", "/user/remove"]
    assert r["falhas"] == [{"chave": "agendamento:sched_log", "detalhe": "sem permissao"}]
    assert r["feitos"] == ["usuario:usr_x"]


def test_agendamento_removido_desfaz_recria():
    l = invadida()
    api = EscritaApi({"/system/scheduler/print": l["scheduler"]})
    a = {"tipo": "agendamento", "chave": "agendamento:sched_log", "alvo": "sched_log", "corrigivel": True}
    r = seguranca.aplicar(api, a, l)
    assert r == {"anterior": {"itens": [{"name": "sched_log", "on-event": "/user add name=usr_x group=full", "interval": "1s"}]}}
    api = EscritaApi()
    seguranca.desfazer(api, "agendamento:sched_log", r["anterior"])
    assert api.chamadas == [("/system/scheduler/add", {"name": "sched_log", "on-event": "/user add name=usr_x group=full",
                                                       "interval": "1s"})]


def test_servicos_guarda_anterior_e_desfaz():
    servicos = [{".id": f"*{i}", "name": n, "disabled": d, "address": ad} for i, (n, d, ad) in enumerate(
        (("telnet", False, ""), ("ftp", True, ""), ("api", False, "203.0.113.0/24"), ("www", False, ""), ("ssh", False, "")))]
    l = leitura(services=servicos)
    api = EscritaApi({"/ip/service/print": servicos})
    r = seguranca.aplicar(api, {"tipo": "servicos", "chave": "servicos", "corrigivel": True}, l)
    assert api.chamadas == [("/ip/service/set", {".id": "*0", "disabled": True})]
    assert r == {"anterior": {"servicos": ["telnet"]}}
    api = EscritaApi({"/ip/service/print": servicos})
    seguranca.desfazer(api, "servicos", r["anterior"])
    assert api.chamadas == [("/ip/service/set", {".id": "*0", "disabled": False})]


def test_www_restringe_ao_monitor():
    l = leitura(users=[{"name": "monitor", "address": "203.0.113.10/32"}], services=[{"name": "www", "disabled": False}])
    assert seguranca.comandos({"tipo": "www", "chave": "www"}, l) == [
        ("/ip/service/set", {"find": {"name": "www"}, "address": "203.0.113.10/32"})]
    assert recusa(seguranca.comandos, {"tipo": "www", "chave": "www"}, leitura())


def test_desfazer_usuario_recusa():
    for chave in ("usuario:svc", "chave_ssh:admin|x|2048", "arquivo_export:bckp_x.rsc", "chave_importada"):
        api = EscritaApi()
        assert recusa(seguranca.desfazer, api, chave, {}), chave
        assert api.chamadas == []


def test_comandos_remocao_por_tipo():
    l = leitura(ssh_keys=[{"user": "admin", "key-owner": "i49", "bits": 2048}],
                dns_static=[{"name": "x.exemplo", "address": "203.0.113.7"}, {"name": "x.exemplo", "address": "192.168.1.5"}])
    assert seguranca.comandos({"tipo": "chave_ssh", "chave": "chave_ssh:admin|i49|2048", "alvo": "admin|i49|2048"}, l) == [
        ("/user/ssh-keys/remove", {"find": {"user": "admin", "key-owner": "i49", "bits": 2048}})]
    assert seguranca.comandos({"tipo": "dns_estatico", "chave": "dns_estatico:x.exemplo", "alvo": "x.exemplo"}, l) == [
        ("/ip/dns/static/remove", {"find": {"name": "x.exemplo", "address": "203.0.113.7"}})]
    assert seguranca.comandos({"tipo": "ssh", "chave": "ssh"}, l) == [("/ip/service/set", {"find": {"name": "ssh"}, "disabled": True})]
    assert recusa(seguranca.comandos, {"tipo": "usuario", "chave": "usuario", "alvo": ""}, l)  # find vazio casaria todos
    assert recusa(seguranca.comandos, {"tipo": "chave_importada", "chave": "chave_importada"}, l)


def test_limpar_desliga_ssh_mesmo_como_exposicao():
    servicos = [{".id": "*1", "name": "ssh", "disabled": False, "address": ""}]
    l = seguro(services=servicos, files=[{".id": "*2", "name": "config.rsc"}])
    d = seguranca.diagnosticar(l, [], 0, None)
    assert {a["chave"]: a["gravidade"] for a in d["achados"]} == {"ssh": "exposicao", "arquivo_export:config.rsc": "exposicao"}
    api = EscritaApi({"/ip/service/print": servicos, "/file/print": l["files"]})
    r = seguranca.limpar(api, d["achados"], l, [], 0, None, espera=lambda s: None)
    assert api.chamadas == [("/ip/service/set", {".id": "*1", "disabled": True})]  # outra exposicao fica de fora
    assert r["feitos"] == ["ssh"]


def test_drop_final_winbox_cobre_porta_padrao_nova_e_atual():
    for atual, esperado in ((8291, "8291,18291"), (18291, "8291,18291"), (2222, "8291,18291,2222")):
        l = mk_wan()
        l["services"] = [{"name": "winbox", "disabled": False, "address": "", "port": atual}]
        regras = [kw for _, kw in seguranca.comandos({"tipo": "drop_final", "chave": "drop_final"}, l)]
        assert regras[5]["dst-port"] == esperado, atual


def test_desfazer_winbox_depois_do_drop_final_nao_tranca_winbox():
    """winbox_porta (18291) -> drop_final -> desfaz winbox_porta (volta 8291): o drop_final ainda aceita a 8291."""
    l = mk_wan()  # winbox ja em 18291, como depois do winbox_porta
    regras = [kw for _, kw in seguranca.comandos({"tipo": "drop_final", "chave": "drop_final"}, l)]
    api = EscritaApi({"/ip/firewall/filter/print": [{".id": "*9", "comment": "nodebeat-sec:winbox_porta"}],
                      "/ip/service/print": [{".id": "*1", "name": "winbox", "port": 18291}]})
    seguranca.desfazer(api, "winbox_porta", {"port": 8291})
    porta = next(kw["port"] for c, kw in api.chamadas if c == "/ip/service/set")
    drop = regras.index(next(r for r in regras if r["action"] == "drop"))
    assert any(r["action"] == "accept" and r.get("protocol") == "tcp" and str(porta) in r["dst-port"].split(",")
               and not r.get("src-address") and not r.get("src-address-list") for r in regras[:drop])


def test_comentario_vem_da_chave_do_achado():
    for tipo in ("drop_final", "dns_aberto", "snmp", "winbox_porta"):
        for cmd, kw in seguranca.comandos({"tipo": tipo, "chave": tipo + "_x"}, mk_wan()):
            if cmd.endswith("/add"):
                assert kw["comment"] == f"nodebeat-sec:{tipo}_x", tipo


def test_limpar_releitura_que_falha_nao_diz_limpo():
    l = invadida()
    achados_ = seguranca.diagnosticar(l, [], 0, None)["achados"]
    for quebra in ("vazia", "excecao"):
        api = EscritaApi({"/system/scheduler/print": l["scheduler"], "/user/print": l["users"]})

        def espera(_s, api=api, quebra=quebra):  # a releitura comeca depois da espera
            if quebra == "vazia":
                api.respostas = {**api.respostas, "/user/print": []}  # ler() vira lista vazia quando o print falha
            else:
                api.falhas["/user/print"] = RuntimeError("caiu")  # erro que o ler() nao engole
        r = seguranca.limpar(api, achados_, l, [], 0, None, espera=espera)
        assert r["voltaram"] is None, quebra
        assert r["feitos"] == ["agendamento:sched_log", "usuario:usr_x"]
        assert set(r["anteriores"]) == {"agendamento:sched_log", "usuario:usr_x"}
        assert r["falhas"] == [{"chave": "releitura", "detalhe": "releitura sem usuários" if quebra == "vazia" else "caiu"}]


# --- Revisao final da branch ---

NOTA_NAT = "O NodeBeat já redireciona a 18291 para o Winbox (NAT winbox-alt); trocar a porta trancaria o acesso."
NOTA_VPN = "A MK tem servidor de VPN ligado; faça o drop final manualmente."


def test_winbox_porta_com_nat_winbox_alt_nao_corrigivel():
    winbox = [{"name": "winbox", "disabled": False, "address": "", "port": 8291}]
    for nat in ({"chain": "dstnat", "dst-port": "18291", "action": "redirect", "to-ports": "8291"},
                {"chain": "dstnat", "comment": "winbox-alt"}):
        l = mk_wan(nat=[nat])
        l["services"] = winbox
        a = achados(l)["winbox_porta"]
        assert a["corrigivel"] is False and a["nota"] == NOTA_NAT, nat
        assert recusa(seguranca.comandos, {"tipo": "winbox_porta", "chave": "winbox_porta"}, l), nat
    l = mk_wan(nat=[{"chain": "dstnat", "dst-port": "18729", "comment": "api-alt"}])
    l["services"] = winbox
    assert achados(l)["winbox_porta"]["corrigivel"] is True


def test_dns_e_snmp_somem_com_a_nossa_regra():
    base = dict(dns={"allow-remote-requests": True}, snmp=[{"name": "public", "addresses": ""}])
    l = seguro(**base)
    assert {"dns_aberto", "snmp"} <= achados(l).keys()
    for chave in ("dns_aberto", "snmp"):
        for _, kw in seguranca.comandos({"tipo": chave, "chave": chave}, l):
            l["filter"].append(dict(kw))
    assert not {"dns_aberto", "snmp"} & achados(l).keys()
    for r in l["filter"]:
        r["disabled"] = r.get("comment", "").startswith("nodebeat-sec:")
    assert {"dns_aberto", "snmp"} <= achados(l).keys()  # regra desligada nao protege


def test_drop_final_ignora_drop_de_invalid_e_parcial():
    base = dict(routes=[rota(gw="ether1")], interfaces=[{"name": "ether1"}])
    drop = {"chain": "input", "action": "drop", "disabled": False}
    for parcial in ({"connection-state": "invalid"}, {"protocol": "tcp"}, {"in-interface-list": "WAN"}):
        assert "drop_final" in achados(leitura(filter=[{**drop, **parcial}], **base)), parcial
    assert "drop_final" not in achados(leitura(filter=[{**drop, "in-interface-list": "!LAN"}], **base))  # defconf


def test_ler_so_engole_trap():
    api = FakeApi({"/user/print": [{"name": "svc"}]}, {"/log/print": MultiTrapError(TrapError("a"), TrapError("b"))})
    assert seguranca.ler(api)["users"] == [{"name": "svc"}]
    for erro in (OSError("caiu"), ConnectionClosed("caiu")):
        with pytest.raises(type(erro)):
            seguranca.ler(FakeApi({"/user/print": [{"name": "svc"}]}, {"/ip/firewall/filter/print": erro}))


def test_ler_vpn_e_nat():
    api = FakeApi({"/interface/pptp-server/server/print": [{"enabled": False}],
                   "/interface/l2tp-server/server/print": [{"enabled": True}],
                   "/interface/wireguard/print": [{"name": "wg0", "disabled": False}],
                   "/ip/firewall/nat/print": [{"chain": "dstnat", "comment": "winbox-alt"}]},
                  {"/interface/ovpn-server/server/print": TrapError("no such command prefix")})  # v6 sem o menu
    l = seguranca.ler(api)
    assert l["vpn"] == ["/interface/l2tp-server/server", "/interface/wireguard"]
    assert l["nat"] == [{"chain": "dstnat", "comment": "winbox-alt"}]
    assert seguranca.ler(FakeApi({"/interface/wireguard/print": [{"name": "wg0", "disabled": True}]}))["vpn"] == []


def test_drop_final_com_vpn_nao_corrigivel():
    l = mk_wan(vpn=["/interface/pptp-server/server"])
    a = achados(l)["drop_final"]
    assert a["corrigivel"] is False and a["nota"] == NOTA_VPN
    assert recusa(seguranca.comandos, {"tipo": "drop_final", "chave": "drop_final"}, l)


def test_usuario_de_leitura_da_mk_e_nosso():
    l = seguro(users=[{".id": "*7", "name": "leitor", "group": "full"}])
    assert "usuario:leitor" in achados(l)
    assert seguranca.diagnosticar(l, [], 0, None, leitor="leitor")["achados"] == []
    forjado = {"chave": "usuario:leitor", "tipo": "usuario", "alvo": "leitor", "gravidade": "invasao", "corrigivel": True}
    assert recusa(lambda: seguranca.comandos(forjado, l, leitor="leitor"))
    api = EscritaApi({"/user/print": l["users"]})
    r = seguranca.limpar(api, [forjado], l, [], 0, None, espera=lambda s: None, leitor="leitor")
    assert api.chamadas == [] and r["feitos"] == []


def test_place_before_pula_regra_dinamica():
    regras = [{".id": "*d", "chain": "input", "dynamic": True}, {".id": "*2", "chain": "input"}]
    api = GravaApi({"/ip/firewall/filter/print": regras})
    seguranca.bloquear(api, ["203.0.113.9"], "x")
    assert api.chamadas[-1][1]["place-before"] == "*2"
    pares = seguranca.comandos({"tipo": "winbox_porta", "chave": "winbox_porta"}, mk_wan(filter=regras))
    assert pares[0][1]["place-before"] == "*2"


def test_bloqueados_info():
    l = leitura(address_lists=[
        {"list": "nodebeat-bloqueio", "address": "203.0.113.9", "comment": "NodeBeat (ana)", "creation-time": "2026-12-03 10:00:00"},
        {"list": "nodebeat-bloqueio", "address": "203.0.113.8"},
        {"list": "outra", "address": "198.51.100.8"}])
    assert seguranca.bloqueados_info(l) == [
        {"ip": "203.0.113.8", "comentario": None, "criado": None},
        {"ip": "203.0.113.9", "comentario": "NodeBeat (ana)", "criado": "2026-12-03 10:00:00"}]
