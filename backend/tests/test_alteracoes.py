"""Peer do IPsec: leitura e troca de endereco.

Campos confirmados numa v7 real (RouterOS 7.24.4, print anonimizado) e na doc da v6, com IPs de exemplo:
- peer (v6 e v7): `.id`, `name` (v7; na v6 pode faltar), `address` (IP, IP/prefixo ou dominio como
  vpn.exemplo.com), `disabled` ("true"/"false"), `comment`.
- policy v7: tem `peer=<name do peer>` e `sa-dst-address` (somente leitura, derivado do peer);
  a policy template (`template=true`) deve ser ignorada.
- policy v6: sem `peer`; `sa-dst-address` (ex.: 203.0.113.1) precisa acompanhar o novo endereco.
"""
import pytest
from librouteros.exceptions import TrapError

from nodebeat import alteracoes

PEER = "/ip/ipsec/peer"
POLICY = "/ip/ipsec/policy"


class FakeApi:
    def __init__(self, respostas: dict, falhas: dict | None = None):
        self.respostas, self.falhas, self.chamadas = respostas, falhas or {}, []

    def __call__(self, cmd, **kw):  # gerador como o librouteros: so age quando consumido
        self.chamadas.append((cmd, kw))
        f = self.falhas.get(cmd)
        if f is not None and (not isinstance(f, list) or f.pop(0)):
            raise (f if not isinstance(f, list) else OSError("caiu"))
        yield from self.respostas.get(cmd, [])

    def sets(self, prefixo):
        return [kw for c, kw in self.chamadas if c == prefixo + "/set"]


def peer(id="*1", address="203.0.113.1/32", name="peer-ipsec", **kw):
    return {".id": id, "name": name, "address": address, "disabled": False, **kw}


def test_ler_peers_dominio():
    api = FakeApi({PEER + "/print": [peer(address="vpn.exemplo.com", comment="x"),
                                     peer(id="*2", address="203.0.113.1/32"),
                                     peer(id="*3", address="203.0.113.9", disabled=True)]})
    a, b, c = alteracoes.ler_peers(api)
    assert a == {"id": "*1", "nome": "peer-ipsec", "endereco": "vpn.exemplo.com", "desativado": False,
                 "comentario": "x", "por_dominio": True}
    assert b["por_dominio"] is False and c["por_dominio"] is False and c["desativado"] is True


def test_ler_peers_v6_sem_nome():
    [p] = alteracoes.ler_peers(FakeApi({PEER + "/print": [{".id": "*1", "address": "203.0.113.1/32"}]}))
    assert p["nome"] is None and p["comentario"] == ""


def test_trocar_peer_v7_nao_mexe_policy():
    api = FakeApi({PEER + "/print": [peer()],
                   POLICY + "/print": [{".id": "*5", "peer": "peer-ipsec", "sa-dst-address": "203.0.113.1"}]})
    r = alteracoes.trocar_peer(api, "*1", "203.0.113.2")
    assert api.sets(PEER) == [{".id": "*1", "address": "203.0.113.2"}]
    assert api.sets(POLICY) == [] and r["policies"] == [] and r["policies_erro"] == []
    assert r["antigo"] == "203.0.113.1/32" and r["novo"] == "203.0.113.2"


def test_trocar_peer_v6_atualiza_sa_dst():
    api = FakeApi({PEER + "/print": [peer()],
                   POLICY + "/print": [{".id": "*5", "sa-dst-address": "203.0.113.1"},
                                       {".id": "*6", "sa-dst-address": "203.0.113.77"},
                                       {".id": "*7", "template": True, "sa-dst-address": "203.0.113.1"}]})
    r = alteracoes.trocar_peer(api, "*1", "203.0.113.2")
    assert api.sets(POLICY) == [{".id": "*5", "sa-dst-address": "203.0.113.2"}]
    assert r["policies"] == ["*5"] and r["policies_erro"] == []


def test_trocar_peer_set_policy_falha():
    api = FakeApi({PEER + "/print": [peer()], POLICY + "/print": [{".id": "*5", "sa-dst-address": "203.0.113.1"}]},
                  {POLICY + "/set": TrapError("failure: x")})
    r = alteracoes.trocar_peer(api, "*1", "203.0.113.2")
    assert r["policies_erro"] == ["*5"] and r["policies"] == [] and api.sets(PEER)


def test_trocar_peer_conexao_cai_depois_do_set():
    # primeiro print (localizar) funciona; o segundo (confirmar) cai
    api = FakeApi({PEER + "/print": [peer()]}, {PEER + "/print": [False, True]})
    r = alteracoes.trocar_peer(api, "*1", "203.0.113.2")
    assert r["confirmado"] is False and api.sets(PEER)


def test_trocar_peer_conexao_cai_durante_o_set():
    api = FakeApi({PEER + "/print": [peer()]}, {PEER + "/set": OSError("caiu")})
    r = alteracoes.trocar_peer(api, "*1", "203.0.113.2")
    assert r["confirmado"] is False and r["policies"] == []


def test_trocar_peer_trap_no_set_propaga():
    api = FakeApi({PEER + "/print": [peer()]}, {PEER + "/set": TrapError("failure: x")})
    with pytest.raises(TrapError):
        alteracoes.trocar_peer(api, "*1", "203.0.113.2")


def test_trocar_peer_avisa_antes_de_escrever():
    visto = []
    api = FakeApi({PEER + "/print": [peer()]})
    alteracoes.trocar_peer(api, "*1", "203.0.113.2", lambda: visto.append(api.sets(PEER)))
    assert visto == [[]]


def test_trocar_peer_confirma():
    class Api(FakeApi):
        def __call__(self, cmd, **kw):
            if cmd == PEER + "/set":
                self.respostas[PEER + "/print"] = [peer(address=kw["address"] + "/32")]  # a MK guarda com /32
            yield from super().__call__(cmd, **kw)
    api = Api({PEER + "/print": [peer()]})
    assert alteracoes.trocar_peer(api, "*1", "203.0.113.2")["confirmado"] is True


def test_trocar_peer_v6_policy_com_prefixo():
    api = FakeApi({PEER + "/print": [peer(address="203.0.113.1")],
                   POLICY + "/print": [{".id": "*5", "sa-dst-address": "203.0.113.1/32"}]})
    assert alteracoes.trocar_peer(api, "*1", "203.0.113.2")["policies"] == ["*5"]


def test_ler_peers_campos_numericos_viram_texto():
    # librouteros converte palavra so de digitos em int
    [p] = alteracoes.ler_peers(FakeApi({PEER + "/print": [peer(name=2, comment=1)]}))
    assert p["nome"] == "2" and p["comentario"] == "1"


def test_liberacoes_wan_numerica_vira_texto():
    [x] = alteracoes.liberacoes([nat(protocol="tcp", comment="nodebeat:A", **{"in-interface": 1})])
    assert x["wan"] == "1"


def test_trocar_peer_igual_valueerror():
    api = FakeApi({PEER + "/print": [peer()]})
    with pytest.raises(ValueError):
        alteracoes.trocar_peer(api, "*1", "203.0.113.1")
    assert api.sets(PEER) == []


def test_trocar_peer_id_inexistente_keyerror():
    with pytest.raises(KeyError):
        alteracoes.trocar_peer(FakeApi({PEER + "/print": [peer()]}), "*9", "203.0.113.2")


# ---- liberar porta ----
NAT = "/ip/firewall/nat"
IFACES = {"ether1", "ether2"}


def test_wan_pelo_ip_publico():
    assert alteracoes.wan([{"address": "8.8.4.4/30", "interface": "ether1"}], [], IFACES, "8.8.4.4") == "ether1"


def test_wan_rota_menor_distance():
    rotas = [{"dst-address": "0.0.0.0/0", "active": True, "distance": 2, "gateway": "ether2"},
             {"dst-address": "0.0.0.0/0", "active": True, "distance": 1, "gateway": "ether1"},
             {"dst-address": "0.0.0.0/0", "active": False, "distance": 0, "gateway": "ether2"}]
    assert alteracoes.wan([], rotas, IFACES, None) == "ether1"


def test_wan_v7_immediate_gw():
    rotas = [{"dst-address": "0.0.0.0/0", "active": True, "distance": 1, "gateway": "192.0.2.1",
              "immediate-gw": "192.0.2.1%ether1"}]
    assert alteracoes.wan([], rotas, IFACES, None) == "ether1"


def test_wan_v6_gateway_status():
    rotas = [{"dst-address": "0.0.0.0/0", "active": True, "distance": 1, "gateway": "192.0.2.1",
              "gateway-status": "192.0.2.1 reachable via  ether1"}]
    assert alteracoes.wan([], rotas, IFACES, None) == "ether1"


def test_wan_nenhuma():
    assert alteracoes.wan([], [], IFACES, "8.8.4.4") is None
    rotas = [{"dst-address": "0.0.0.0/0", "active": True, "distance": 1, "gateway": "192.0.2.1%vlan9"}]
    assert alteracoes.wan([], rotas, IFACES, None) is None


class RwApi(FakeApi):
    def __init__(self, nat=(), falha_add=None):
        super().__init__({NAT + "/print": list(nat), "/ip/service/print": [{"name": "api-ssl", "port": 8729}],
                          "/ip/address/print": [{"address": "8.8.4.4/30", "interface": "ether1"}],
                          "/ip/route/print": [], "/interface/print": [{"name": "ether1"}]})
        self.falha_add, self.n_add, self.removidos = falha_add, 0, []

    def __call__(self, cmd, **kw):
        if cmd == NAT + "/add":
            self.n_add += 1
            if self.n_add == self.falha_add:
                self.chamadas.append((cmd, kw))
                raise TrapError("falhou")
            self.chamadas.append((cmd, kw))
            yield {"ret": f"*{self.n_add}"}
            return
        if cmd == NAT + "/remove":
            self.removidos.append(kw[".id"])
        yield from super().__call__(cmd, **kw)

    def adds(self):
        return [kw for c, kw in self.chamadas if c == NAT + "/add"]


PEDIDO = {"protocolo": "tcp", "porta_externa": 8080, "ip_interno": "192.168.88.50", "porta_interna": 80,
          "descricao": "DVR bloco B"}
RES = {8729, 18729, 8291, 18291}


def nat(**kw):
    return {".id": "*9", "chain": "dstnat", "action": "dst-nat", "disabled": False, **kw}


@pytest.mark.parametrize("porta", [8050, 8080])
def test_liberar_conflito_faixa_e_lista(porta):
    api = RwApi([nat(protocol="tcp", **{"dst-port": "8000-8100"}), nat(protocol="tcp", **{"dst-port": "80,8080"})])
    with pytest.raises(ValueError, match="em uso"):
        alteracoes.liberar_porta(api, PEDIDO | {"porta_externa": porta}, "8.8.4.4", RES)
    assert api.adds() == []


def test_liberar_regra_desativada_nao_conflita():
    api = RwApi([nat(protocol="tcp", disabled=True, **{"dst-port": "8080"})])
    assert alteracoes.liberar_porta(api, PEDIDO, "8.8.4.4", RES)["regras"] == ["*1"]


def test_liberar_ambos_cria_duas_com_comentario():
    api = RwApi()
    r = alteracoes.liberar_porta(api, PEDIDO | {"protocolo": "ambos"}, "8.8.4.4", RES)
    assert r == {"wan": "ether1", "regras": ["*1", "*2"]}
    assert api.adds() == [{"chain": "dstnat", "action": "dst-nat", "protocol": p, "dst-port": "8080",
                           "to-addresses": "192.168.88.50", "to-ports": "80", "in-interface": "ether1",
                           "comment": "nodebeat:DVR bloco B"} for p in ("tcp", "udp")]


def test_liberar_ambos_segunda_falha_remove_primeira():
    api = RwApi(falha_add=2)
    with pytest.raises(TrapError):
        alteracoes.liberar_porta(api, PEDIDO | {"protocolo": "ambos"}, "8.8.4.4", RES)
    assert api.removidos == ["*1"]


def test_liberar_conexao_cai_vira_routeroserror_simples():
    from nodebeat import routeros

    class Cai(RwApi):
        def __call__(self, cmd, **kw):
            if cmd == NAT + "/add":
                raise OSError("caiu")
            yield from super().__call__(cmd, **kw)
    with pytest.raises(routeros.RouterOsError) as e:
        alteracoes.liberar_porta(Cai(), PEDIDO, "8.8.4.4", RES)
    assert not isinstance(e.value, routeros.SemConexao) and "Conexão caiu" in e.value.detalhe


def test_liberar_porta_reservada():
    for porta in (8729, 8729 + 0):
        with pytest.raises(ValueError, match="reservada"):
            alteracoes.liberar_porta(RwApi(), PEDIDO | {"porta_externa": porta}, "8.8.4.4", RES)
    api = RwApi()
    api.respostas["/ip/service/print"].append({"name": "www", "port": 8088, "disabled": True})
    with pytest.raises(ValueError, match="reservada"):
        alteracoes.liberar_porta(api, PEDIDO | {"porta_externa": 8088}, "8.8.4.4", RES)


def test_liberar_descricao_repetida_case_insensitive():
    api = RwApi([nat(protocol="tcp", comment="nodebeat:dvr BLOCO b", **{"dst-port": "9000"})])
    with pytest.raises(ValueError, match="descrição"):
        alteracoes.liberar_porta(api, PEDIDO, "8.8.4.4", RES)


def test_liberar_wan_nao_reconhecida():
    with pytest.raises(ValueError, match="WAN"):
        alteracoes.liberar_porta(RwApi(), PEDIDO, "9.9.9.9", RES)


def test_liberacoes_agrupa_e_ignora_sem_prefixo():
    rows = [nat(protocol="udp", comment="nodebeat:B", **{"dst-port": "81", "to-addresses": "192.168.88.2",
                                                           "to-ports": "81", "in-interface": "ether1"}),
            nat(protocol="tcp", comment="nodebeat:A", disabled=True, **{"dst-port": "80", "to-addresses": "192.168.88.1",
                                                                         "to-ports": "8080", "in-interface": "ether1"}),
            nat(protocol="udp", comment="nodebeat:A", **{"dst-port": "80", "to-addresses": "192.168.88.1",
                                                          "to-ports": "8080", "in-interface": "ether1"}),
            nat(protocol="tcp", comment="DVR", **{"dst-port": "80"})]
    a, b = alteracoes.liberacoes(rows)
    assert a == {"descricao": "A", "protocolos": ["tcp", "udp"], "porta_externa": "80", "ip_interno": "192.168.88.1",
                 "porta_interna": "8080", "wan": "ether1", "desativada": True}
    assert b["descricao"] == "B"


def test_remover_so_mexe_com_prefixo():
    api = RwApi([nat(**{".id": "*1"}, comment="nodebeat:DVR bloco B"), nat(**{".id": "*2"}, comment="nodebeat:DVR bloco B"),
                 nat(**{".id": "*3"}, comment="DVR bloco B")])
    assert alteracoes.remover_porta(api, "dvr bloco b") == 2
    assert api.removidos == ["*1", "*2"]
    assert alteracoes.remover_porta(RwApi(), "x") == 0


# --- card único de portas: lista, bloquear, limitar e desfazer ---

def _r(id, proto="tcp", porta="8000", dst="192.168.1.50", to="8000", comment="DVR", **kw):
    return nat(**{".id": id, "protocol": proto, "dst-port": porta, "to-addresses": dst, "to-ports": to,
                  "comment": comment}, **kw)


class SetApi(FakeApi):
    """Aplica os /set na lista, como a MK: o /print seguinte já vê a mudança."""
    def __init__(self, rows):
        super().__init__({NAT + "/print": rows})
        self.rows = rows

    def __call__(self, cmd, **kw):
        if cmd == NAT + "/set":
            self.chamadas.append((cmd, kw))
            row = next(r for r in self.rows if r[".id"] == kw[".id"])
            for k, v in kw.items():
                if k != ".id":
                    row[k] = v == "yes" if k == "disabled" else v  # "" fica "": não provado que limpa na MK
            return
            yield
        if cmd == NAT + "/unset":
            self.chamadas.append((cmd, kw))
            next(r for r in self.rows if r[".id"] == kw["numbers"]).pop(kw["value-name"], None)
            return
        yield from super().__call__(cmd, **kw)


def test_regras_nat_agrupa_protocolos_e_marca_origem():
    rows = [_r("*1"), _r("*2", proto="udp"), _r("*3", porta="8080", to="80", comment="nodebeat:camera lab",
                                                 **{"src-address": "200.1.2.3"}),
            {".id": "*4", "chain": "srcnat", "action": "masquerade"}]
    regs = alteracoes.regras_nat(rows)
    assert [r["ids"] for r in regs] == [["*1", "*2"], ["*3"]]
    a, b = regs
    assert a | {} == a and a["protocolos"] == ["tcp", "udp"] and a["origem"] == "mk" and a["nome"] == "DVR"
    assert a["aberta"] is True and a["so_de"] is None and a["bloqueada"] is False and a["limitada"] is False
    assert b["origem"] == "nodebeat" and b["nome"] == "camera lab" and b["so_de"] == "200.1.2.3" and b["aberta"] is False
    assert a["impressao"] == ["tcp|8000|192.168.1.50|8000", "udp|8000|192.168.1.50|8000"]


def test_bloquear_e_desfazer_volta_ao_original():
    rows = [_r("*1"), _r("*2", proto="udp")]
    api = SetApi(rows)
    imp = alteracoes.regras_nat(rows)[0]["impressao"]
    assert alteracoes.aplicar(api, "bloquear", ["*1", "*2"], imp) == 2
    reg = alteracoes.regras_nat(rows)[0]
    assert reg["bloqueada"] and not reg["ativa"] and reg["nome"] == "DVR"
    assert rows[0]["comment"] == "[bloqueado NodeBeat] DVR" and rows[0]["disabled"] is True
    alteracoes.aplicar(api, "desbloquear", ["*1", "*2"], reg["impressao"])
    assert rows[0]["comment"] == "DVR" and rows[0]["disabled"] is False and rows[1]["comment"] == "DVR"


def test_bloquear_regra_sem_comentario_desfaz_para_vazio():
    rows = [_r("*1", comment="")]
    api = SetApi(rows)
    imp = alteracoes.regras_nat(rows)[0]["impressao"]
    alteracoes.aplicar(api, "bloquear", ["*1"], imp)
    alteracoes.aplicar(api, "desbloquear", ["*1"], imp)
    assert rows[0].get("comment", "") == "" and rows[0]["disabled"] is False


def test_regra_do_nodebeat_bloqueia_sem_mexer_no_comentario():
    rows = [_r("*1", comment="nodebeat:DVR bloco B")]
    api = SetApi(rows)
    imp = alteracoes.regras_nat(rows)[0]["impressao"]
    alteracoes.aplicar(api, "bloquear", ["*1"], imp)
    assert rows[0]["comment"] == "nodebeat:DVR bloco B" and rows[0]["disabled"] is True
    reg = alteracoes.regras_nat(rows)[0]
    assert reg["bloqueada"] is True and reg["origem"] == "nodebeat"
    alteracoes.aplicar(api, "desbloquear", ["*1"], imp)
    assert rows[0]["disabled"] is False


def test_limitar_e_desfazer():
    rows = [_r("*1")]
    api = SetApi(rows)
    imp = alteracoes.regras_nat(rows)[0]["impressao"]
    alteracoes.aplicar(api, "limitar", ["*1"], imp, ip="200.1.2.3")
    reg = alteracoes.regras_nat(rows)[0]
    assert reg["limitada"] and reg["so_de"] == "200.1.2.3" and not reg["aberta"] and reg["nome"] == "DVR"
    assert rows[0]["comment"] == "[limitado NodeBeat] DVR"
    # bloquear por cima e desfazer os dois, em qualquer ordem
    alteracoes.aplicar(api, "bloquear", ["*1"], imp)
    assert rows[0]["comment"] == "[bloqueado NodeBeat] [limitado NodeBeat] DVR"
    alteracoes.aplicar(api, "deslimitar", ["*1"], imp)
    assert rows[0]["comment"] == "[bloqueado NodeBeat] DVR" and "src-address" not in rows[0]
    alteracoes.aplicar(api, "desbloquear", ["*1"], imp)
    assert rows[0]["comment"] == "DVR" and rows[0]["disabled"] is False


def test_limitar_so_regra_aberta_da_mk():
    for row in (_r("*1", **{"src-address": "200.9.9.9"}), _r("*1", **{"src-address-list": "parceiros"}),
                _r("*1", comment="nodebeat:x")):
        api = SetApi([row])
        imp = alteracoes.regras_nat([row])[0]["impressao"]
        with pytest.raises(ValueError):
            alteracoes.aplicar(api, "limitar", ["*1"], imp, ip="200.1.2.3")
        assert api.sets(NAT) == []


def test_regra_mudou_entre_leitura_e_acao_nao_escreve_nada():
    rows = [_r("*1"), _r("*2", proto="udp")]
    imp = alteracoes.regras_nat(rows)[0]["impressao"]
    rows[1]["to-addresses"] = "192.168.1.99"  # alguém mexeu no Winbox
    api = SetApi(rows)
    with pytest.raises(alteracoes.RegraMudou):
        alteracoes.aplicar(api, "bloquear", ["*1", "*2"], imp)
    assert api.sets(NAT) == []
    with pytest.raises(alteracoes.RegraMudou):
        alteracoes.aplicar(SetApi([_r("*1")]), "bloquear", ["*1", "*7"], imp)  # id sumiu


def test_desfazer_o_que_nao_foi_o_nodebeat_recusa():
    rows = [_r("*1", disabled=True)]  # desativada por alguém, sem prefixo
    api = SetApi(rows)
    imp = alteracoes.regras_nat(rows)[0]["impressao"]
    with pytest.raises(ValueError):
        alteracoes.aplicar(api, "desbloquear", ["*1"], imp)
    assert api.sets(NAT) == []


def test_conexao_cai_no_set_vira_routeroserror():
    rows = [_r("*1")]
    api = SetApi(rows)
    api.falhas = {NAT + "/set": OSError("caiu")}
    imp = alteracoes.regras_nat(rows)[0]["impressao"]
    orig = SetApi.__call__

    def cai(self, cmd, **kw):
        if cmd == NAT + "/set":
            raise OSError("caiu")
        yield from orig(self, cmd, **kw)
    api.__class__ = type("Cai", (SetApi,), {"__call__": cai})
    with pytest.raises(alteracoes.RouterOsError):
        alteracoes.aplicar(api, "bloquear", ["*1"], imp)


def test_liberar_so_de_um_ip():
    api = RwApi()
    alteracoes.liberar_porta(api, PEDIDO | {"so_de": "200.1.2.3"}, "8.8.4.4", RES)
    assert api.adds()[0]["src-address"] == "200.1.2.3"
    api = RwApi()
    alteracoes.liberar_porta(api, PEDIDO | {"so_de": None}, "8.8.4.4", RES)
    assert "src-address" not in api.adds()[0]


def test_bloquear_regra_ja_desativada_na_mk_recusa():
    rows = [_r("*1", disabled=True)]
    api = SetApi(rows)
    with pytest.raises(ValueError, match="desativada"):
        alteracoes.aplicar(api, "bloquear", ["*1"], alteracoes.regras_nat(rows)[0]["impressao"])
    assert api.sets(NAT) == []


# ---- correções da revisão do lote 3 ----
def test_deslimitar_usa_unset_e_nao_src_address_vazio():
    rows = [_r("*1")]
    api = SetApi(rows)
    imp = alteracoes.regras_nat(rows)[0]["impressao"]
    alteracoes.aplicar(api, "limitar", ["*1"], imp, ip="200.1.2.3")
    alteracoes.aplicar(api, "deslimitar", ["*1"], imp)
    assert "src-address" not in rows[0] and rows[0]["comment"] == "DVR"
    assert (NAT + "/unset", {"numbers": "*1", "value-name": "src-address"}) in api.chamadas
    assert not [kw for c, kw in api.chamadas if c == NAT + "/set" and kw.get("src-address") == ""]


def test_mk_que_ignora_a_mudanca_vira_erro():
    rows = [_r("*1")]
    orig = SetApi.__call__

    def ignora(self, cmd, **kw):
        if cmd == NAT + "/set":
            return  # a MK "aceita" e não muda nada
            yield
        yield from orig(self, cmd, **kw)
    api = type("Ignora", (SetApi,), {"__call__": ignora})(rows)
    imp = alteracoes.regras_nat(rows)[0]["impressao"]
    with pytest.raises(alteracoes.RouterOsError) as e:
        alteracoes.aplicar(api, "bloquear", ["*1"], imp)
    assert "recarregue" in e.value.detalhe


def test_par_pela_metade_repetir_termina_o_que_faltou():
    rows = [_r("*1"), _r("*2", proto="udp")]
    imp = alteracoes.regras_nat(rows)[0]["impressao"]
    rows[0]["disabled"], rows[0]["comment"] = True, "[bloqueado NodeBeat] DVR"  # o tcp passou, a conexão caiu
    api = SetApi(rows)
    assert alteracoes.aplicar(api, "bloquear", ["*1", "*2"], imp) == 1
    assert rows[1]["disabled"] is True and rows[1]["comment"] == "[bloqueado NodeBeat] DVR"
    assert [kw[".id"] for c, kw in api.chamadas if c == NAT + "/set"] == ["*2"]
    with pytest.raises(ValueError, match="já está bloqueada"):  # nada a fazer: continua recusando
        alteracoes.aplicar(api, "bloquear", ["*1", "*2"], imp)


def test_conexao_caiu_manda_recarregar():
    assert "recarregue" in alteracoes._MSG_CAIU and "nodebeat:" not in alteracoes._MSG_CAIU


def test_prefixo_bloqueado_mas_religada_no_winbox_nao_mostra_bloqueada_e_rebloqueia():
    rows = [_r("*1", comment="[bloqueado NodeBeat] DVR")]  # alguém religou sem tirar o prefixo
    reg = alteracoes.regras_nat(rows)[0]
    assert reg["bloqueada"] is False and reg["aberta"] is True
    api = SetApi(rows)
    alteracoes.aplicar(api, "bloquear", ["*1"], reg["impressao"])
    assert rows[0]["comment"] == "[bloqueado NodeBeat] DVR" and rows[0]["disabled"] is True


def test_prefixo_limitado_sem_src_address_pode_limitar_de_novo():
    rows = [_r("*1", comment="[limitado NodeBeat] DVR")]  # src-address apagado no Winbox
    reg = alteracoes.regras_nat(rows)[0]
    assert reg["limitada"] is False and reg["aberta"] is True
    api = SetApi(rows)
    alteracoes.aplicar(api, "limitar", ["*1"], reg["impressao"], ip="200.1.2.3")
    assert rows[0]["comment"] == "[limitado NodeBeat] DVR" and rows[0]["src-address"] == "200.1.2.3"


def test_comentario_yes_no_vindo_como_bool_recusa_mexer():
    rows = [_r("*1", comment=True)]  # o librouteros transforma "yes"/"true" em True
    api = SetApi(rows)
    with pytest.raises(ValueError, match="comentário"):
        alteracoes.aplicar(api, "bloquear", ["*1"], alteracoes.regras_nat(rows)[0]["impressao"])
    assert api.sets(NAT) == []
