"""Leitura e diagnostico de seguranca das MKs (fixtures com nomes do invasor e IPs de documentacao)."""
from librouteros.exceptions import TrapError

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
                            "ipsec_peers", "log_chaves")}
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
