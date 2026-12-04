import pytest

from nodebeat import redes_mk
from nodebeat.routeros import RouterOsError

TAG = "nodebeat-rede:"


class Mk:
    """MK falsa com tabelas: /print, /add (com place-before), /remove e /set, como o librouteros (gerador)."""

    def __init__(self, tabelas: dict, cair_em: str | None = None):
        self.t = {k: [dict(r) for r in v] for k, v in tabelas.items()}
        self.chamadas, self.cair_em, self._n = [], cair_em, 100

    def __call__(self, cmd, **kw):
        self.chamadas.append((cmd, kw))
        if cmd == self.cair_em:
            raise OSError("caiu")
        caminho, _, verbo = cmd.rpartition("/")
        rows = self.t.setdefault(caminho, [])
        if verbo == "print":
            yield from [dict(r) for r in rows]
        elif verbo == "add":
            self._n += 1
            row = {".id": f"*{self._n}", **{k: v for k, v in kw.items() if k != "place-before"}}
            antes = kw.get("place-before")
            i = next((i for i, r in enumerate(rows) if r[".id"] == antes), len(rows)) if antes else len(rows)
            rows.insert(i, row)
            yield {"ret": row[".id"]}
        elif verbo == "remove":
            alvo = kw.get(".id") or kw.get("numbers")
            self.t[caminho] = [r for r in rows if r[".id"] != alvo]

    def com_tag(self, caminho, nome="gerencia"):
        return [r for r in self.t.get(caminho, []) if r.get("comment") == TAG + nome]

    def adds(self):
        return [c for c, _ in self.chamadas if c.endswith("/add")]


def mk(**extra):
    base = {
        "/interface": [
            {".id": "*1", "name": "ether1", "type": "ether"}, {".id": "*2", "name": "ether2", "type": "ether"},
            {".id": "*5", "name": "ether5", "type": "ether"}, {".id": "*9", "name": "bridge", "type": "bridge"},
        ],
        "/interface/bridge/port": [{".id": "*a", "interface": "ether2", "bridge": "bridge"}],
        "/interface/vlan": [{".id": "*v1", "name": "vlan10", "vlan-id": 10, "interface": "bridge"}],
        "/ip/address": [{".id": "*b", "address": "192.168.1.1/24", "interface": "bridge"},
                        {".id": "*c", "address": "200.1.2.3/29", "interface": "ether1"}],
        "/ip/firewall/filter": [{".id": "*f1", "chain": "input", "action": "accept"},
                                {".id": "*f2", "chain": "forward", "action": "accept", "connection-state": "established,related"}],
        "/ip/ipsec/policy": [
            {".id": "*p0", "template": True, "src-address": "::/0", "dst-address": "::/0"},
            {".id": "*p1", "src-address": "192.168.1.0/24", "dst-address": "192.168.0.0/24", "peer": "sede",
             "tunnel": True, "action": "encrypt", "level": "unique", "proposal": "prop-sede"},
        ],
    }
    return Mk(base | extra)


PED = {"nome": "gerencia", "cidr": "192.168.70.0/24", "modo": "porta", "interface": "ether5", "vlan_id": None,
       "separada": True}


def test_opcoes_lista_porta_livre_bridges_e_vlans():
    o = redes_mk.ler_opcoes(mk())
    assert [i["nome"] for i in o["interfaces"] if i["livre"]] == ["ether5"]  # ether1 tem IP, ether2 está na bridge
    assert {i["nome"]: i["tipo"] for i in o["interfaces"]}["bridge"] == "bridge"
    assert o["vlans"] == [{"id": 10, "interface": "bridge"}] and o["criadas"] == []


def test_criar_em_porta_livre_com_dhcp_separada_e_sede():
    api = mk()
    res = redes_mk.criar_rede(api, PED, bloqueadas=[])
    [a] = api.com_tag("/ip/address")
    assert a["address"] == "192.168.70.1/24" and a["interface"] == "ether5"
    [pool] = api.t["/ip/pool"]
    assert pool["name"] == "nb-gerencia" and pool["ranges"] == "192.168.70.10-192.168.70.254"
    [net] = api.com_tag("/ip/dhcp-server/network")
    assert net["address"] == "192.168.70.0/24" and net["gateway"] == "192.168.70.1" and net["dns-server"] == "192.168.70.1"
    [srv] = api.t["/ip/dhcp-server"]
    assert srv["interface"] == "ether5" and srv["address-pool"] == "nb-gerencia" and srv["disabled"] == "no"
    # separada: as duas direções, no topo da chain forward (antes do accept established)
    fw = api.t["/ip/firewall/filter"]
    drops = [r for r in fw if r.get("comment") == TAG + "gerencia"]
    assert {(r["src-address"], r["dst-address"]) for r in drops} == {("192.168.70.0/24", "192.168.1.0/24"),
                                                                       ("192.168.1.0/24", "192.168.70.0/24")}
    assert all(r["action"] == "drop" and r["chain"] == "forward" for r in drops)
    assert fw.index(drops[0]) < fw.index(next(r for r in fw if r[".id"] == "*f2"))
    # sede: policy nova copiando o túnel existente, sem mexer na original
    [pol] = api.com_tag("/ip/ipsec/policy")
    assert pol["src-address"] == "192.168.70.0/24" and pol["dst-address"] == "192.168.0.0/24"
    assert pol["peer"] == "sede" and pol["proposal"] == "prop-sede" and pol["tunnel"] == "yes" and pol["level"] == "unique"
    assert next(r for r in api.t["/ip/ipsec/policy"] if r[".id"] == "*p1")["src-address"] == "192.168.1.0/24"
    assert res["gateway"] == "192.168.70.1" and res["dhcp"] is True and res["sede"] == 1
    assert any("SonicWall" in a and "192.168.70.0/24" in a for a in res["avisos"])


def test_criar_em_vlan_cria_a_interface_e_recusa_id_repetido():
    api = mk()
    redes_mk.criar_rede(api, PED | {"modo": "vlan", "interface": "bridge", "vlan_id": 70, "separada": False})
    [v] = api.com_tag("/interface/vlan")
    assert v["vlan-id"] == 70 and v["interface"] == "bridge" and v["name"] == "vlan70"
    assert api.com_tag("/ip/address")[0]["interface"] == "vlan70"
    assert not api.com_tag("/ip/firewall/filter")  # se enxergam
    api2 = mk()
    with pytest.raises(ValueError, match="VLAN 10"):
        redes_mk.criar_rede(api2, PED | {"modo": "vlan", "interface": "bridge", "vlan_id": 10})
    assert api2.adds() == []


def test_mesmo_cabo_na_bridge_sem_dhcp_e_com_aviso():
    api = mk()
    res = redes_mk.criar_rede(api, PED | {"modo": "bridge", "interface": "bridge"})
    assert api.com_tag("/ip/address")[0]["interface"] == "bridge"
    assert "/ip/dhcp-server" not in api.t or api.t["/ip/dhcp-server"] == []
    assert res["dhcp"] is False and any("trocar o próprio IP" in a for a in res["avisos"])


@pytest.mark.parametrize("ped,erro", [
    (PED | {"interface": "ether2"}, "não está livre"),
    (PED | {"interface": "ether1"}, "não está livre"),
    (PED | {"interface": "ether9"}, "não existe"),
    (PED | {"modo": "bridge", "interface": "ether5"}, "bridge"),
    (PED | {"cidr": "192.168.1.128/25"}, "sobrepõe"),
    (PED | {"cidr": "8.8.8.0/24"}, "privada"),
    (PED | {"cidr": "192.168.70.0/31"}, "/16 e /29"),
    (PED | {"nome": "Gerência!"}, "Nome"),
    (PED | {"modo": "vlan", "interface": "bridge", "vlan_id": 4095}, "VLAN"),
    (PED | {"modo": "wifi"}, "Forma"),
])
def test_recusa_antes_de_escrever(ped, erro):
    api = mk()
    with pytest.raises(ValueError, match=erro):
        redes_mk.criar_rede(api, ped)
    assert api.adds() == []


def test_recusa_faixa_ocupada_no_tunel_de_outra_mk_ou_na_sede():
    api = mk()
    with pytest.raises(ValueError, match="condo-beta"):
        redes_mk.criar_rede(api, PED, bloqueadas=[("condo-beta", "192.168.70.0/25")])
    assert api.adds() == []


def test_nome_repetido_recusa():
    api = mk()
    redes_mk.criar_rede(api, PED)
    with pytest.raises(ValueError, match="já existe"):
        redes_mk.criar_rede(api, PED | {"cidr": "192.168.71.0/24", "interface": "bridge", "modo": "bridge"})


def test_mk_sem_ipsec_cria_e_avisa_que_a_sede_nao_alcanca():
    api = mk(**{"/ip/ipsec/policy": []})
    res = redes_mk.criar_rede(api, PED)
    assert res["sede"] == 0 and any("sem túnel" in a for a in res["avisos"])


def test_remover_apaga_tudo_que_tem_a_etiqueta_e_nada_mais():
    api = mk()
    redes_mk.criar_rede(api, PED | {"modo": "vlan", "interface": "bridge", "vlan_id": 70})
    antes = {k: len(v) for k, v in mk().t.items()}
    assert redes_mk.remover_rede(api, "gerencia") > 0
    for caminho, rows in api.t.items():
        assert not [r for r in rows if r.get("comment") == TAG + "gerencia"], caminho
    assert not [r for r in api.t.get("/ip/pool", []) if r["name"] == "nb-gerencia"]
    assert not [r for r in api.t.get("/ip/dhcp-server", []) if r["name"] == "nb-gerencia"]
    assert {k: len(v) for k, v in api.t.items() if k in antes} == antes  # o que já existia ficou
    with pytest.raises(ValueError, match="não existe"):
        redes_mk.remover_rede(api, "gerencia")


def test_separar_e_juntar_depois():
    api = mk()
    redes_mk.criar_rede(api, PED | {"separada": False})
    redes_mk.separar(api, "gerencia", True)
    assert len(api.com_tag("/ip/firewall/filter")) == 2
    assert redes_mk.ler_opcoes(api)["criadas"] == [{"nome": "gerencia", "cidr": "192.168.70.0/24", "interface": "ether5",
                                                   "separada": True, "sede": True, "dhcp": True}]
    redes_mk.separar(api, "gerencia", False)
    assert api.com_tag("/ip/firewall/filter") == []


def test_queda_no_meio_vira_erro_que_manda_remover():
    api = mk()
    api.cair_em = "/ip/dhcp-server/add"
    escreveu = []
    with pytest.raises(RouterOsError) as e:
        redes_mk.criar_rede(api, PED, ao_escrever=lambda: escreveu.append(1))
    assert escreveu and "Remover rede" in e.value.detalhe
    assert api.com_tag("/ip/address")  # o que entrou ficou marcado: Remover rede limpa


def test_porta_nova_entra_na_lista_lan_quando_existe():
    """defconf da MikroTik: input drop in-interface-list=!LAN; fora da lista, DHCP e ping no gateway não passam."""
    api = mk(**{"/interface/list": [{".id": "*l1", "name": "LAN"}, {".id": "*l2", "name": "WAN"}],
                "/interface/list/member": [{".id": "*m1", "list": "LAN", "interface": "bridge"}]})
    redes_mk.criar_rede(api, PED)
    [m] = api.com_tag("/interface/list/member")
    assert m["list"] == "LAN" and m["interface"] == "ether5"
    redes_mk.remover_rede(api, "gerencia")
    assert api.t["/interface/list/member"] == [{".id": "*m1", "list": "LAN", "interface": "bridge"}]
    api2 = mk()  # sem lista LAN: não cria nada
    redes_mk.criar_rede(api2, PED | {"modo": "bridge", "interface": "bridge"})
    assert api2.com_tag("/interface/list/member") == []
