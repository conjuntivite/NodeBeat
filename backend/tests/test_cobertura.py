from datetime import UTC, datetime, timedelta

from nodebeat import cobertura

AGORA = datetime(2026, 12, 7, 12, tzinfo=UTC)
H = timedelta(hours=1)


def mk(id="m1", nome="MK Norte", rw=True):
    return {"id": id, "nome": nome, **({"senha_rw_cifrada": "x"} if rw else {})}


SEG_OK = {"verificado_em": (AGORA - H).isoformat(), "erro": None, "rw_policy": True, "rw_ftp": True, "rw_sensitive": True}
BK_OK = {"situacao": "ok", "ultimo_ok": AGORA - 5 * H}


def um(m=None, st=None, log=None, seg=None, bk=None, backup_ativo=True):
    m = m or mk()
    [linha] = cobertura.montar([m], {m["id"]: st} if st else {}, {m["id"]: log}, {m["id"]: seg} if seg else {},
                               {m["id"]: bk} if bk else {}, AGORA, backup_ativo)
    return linha


def niveis(linha):
    return {k: v["nivel"] for k, v in linha["itens"].items()}


def test_tudo_em_dia_e_ok():
    x = um(st={"status": "no_ar"}, log=AGORA - timedelta(minutes=3), seg=SEG_OK, bk=BK_OK)
    assert niveis(x) == dict.fromkeys(("conexao", "syslog", "seguranca", "rw", "backup"), "ok")
    assert x["pior"] == "ok" and x["mk_id"] == "m1" and x["nome"] == "MK Norte"
    assert x["itens"]["syslog"]["texto"] == "há 3 min"


def test_mk_nova_sem_nada_nunca_e_ok():
    x = um(mk(rw=False))
    assert niveis(x) == {"conexao": "desconhecido", "syslog": "falha", "seguranca": "desconhecido", "rw": "falha",
                         "backup": "desconhecido"}
    assert x["itens"]["syslog"]["texto"] == "Nunca chegou log" and x["pior"] == "falha"


def test_syslog_por_idade():
    assert um(log=AGORA - 5 * H)["itens"]["syslog"]["nivel"] == "ok"
    s = um(log=AGORA - 7 * H)["itens"]["syslog"]
    assert s == {"nivel": "atencao", "texto": "há 7 h"}
    s = um(log=AGORA - 30 * H)["itens"]["syslog"]
    assert s == {"nivel": "falha", "texto": "Sem log há 1 dia"}


def test_conexao():
    assert um(st={"status": "vpn_caiu"})["itens"]["conexao"] == {"nivel": "falha", "texto": "Túnel caiu"}
    assert um(st={"status": "erro_acesso"})["itens"]["conexao"]["nivel"] == "falha"
    assert um(st={"status": "offline"})["itens"]["conexao"]["texto"] == "Fora do ar"


def test_seguranca_e_rw():
    assert um(seg=SEG_OK | {"erro": "Sem resposta da API"})["itens"]["seguranca"] == {
        "nivel": "falha", "texto": "Sem resposta da API"}
    assert um(seg=SEG_OK | {"verificado_em": (AGORA - 5 * H).isoformat()})["itens"]["seguranca"]["nivel"] == "atencao"
    assert um(seg=SEG_OK | {"verificado_em": (AGORA - 30 * H).isoformat()})["itens"]["seguranca"]["nivel"] == "falha"
    rw = um(seg=SEG_OK | {"rw_ftp": False, "rw_sensitive": False})["itens"]["rw"]
    assert rw == {"nivel": "atencao", "texto": "Faltam ftp, sensitive"}
    assert um()["itens"]["rw"] == {"nivel": "desconhecido", "texto": "Cadastrado; sem leitura"}


def test_backup():
    assert um(bk={"situacao": "falhou", "motivo": "MK fora do ar"})["itens"]["backup"] == {
        "nivel": "falha", "texto": "MK fora do ar"}
    assert um(bk={"situacao": "device_mode", "motivo": "x"})["itens"]["backup"]["nivel"] == "atencao"
    assert um(bk=BK_OK | {"ultimo_ok": AGORA - 40 * H})["itens"]["backup"]["nivel"] == "atencao"
    assert um(backup_ativo=False)["itens"]["backup"] == {"nivel": "desconhecido", "texto": "Backup desligado"}


def test_ordem_pior_primeiro_depois_nome():
    mks = [mk("a", "Alfa"), mk("b", "Beta"), mk("c", "Caju")]
    st = {i: {"status": "no_ar"} for i in "abc"}
    logs = {"a": AGORA, "b": None, "c": AGORA - 7 * H}
    seg = dict.fromkeys("abc", SEG_OK)
    bk = dict.fromkeys("abc", BK_OK)
    linhas = cobertura.montar(mks, st, logs, seg, bk, AGORA, True)
    assert [x["nome"] for x in linhas] == ["Beta", "Caju", "Alfa"]
