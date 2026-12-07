import json
from datetime import timedelta

from nodebeat import history, routeros, seguranca, store
from nodebeat.webhook import QUEUE
from nodebeat.worker import run_seguranca

from tests.test_worker import KEY, SET, T0, db, doc, r  # noqa: F401  (fixtures)

CHAVES = ["users", "groups", "ssh_keys", "scheduler", "scripts", "files", "services", "filter", "address_lists",
          "dns_static", "snmp", "routes", "addresses", "interfaces", "ipsec_peers", "log_chaves", "nat", "vpn"]


def leitura(invasor=False):
    out = {k: [] for k in CHAVES} | {"dns": {}, "resource": {}, "users": [{"name": "monitor", "group": "read"}]}
    if invasor:
        out["ssh_keys"] = [{"user": "admin", "key-owner": "x@evil", "bits": "2048"}]
    return out


async def mk_id(db):
    return await store.insert_mk(db, doc(usuario="monitor"))


async def rodar(db, r, ler, monkeypatch, usuarios=None, depois=0):
    def sessao(host, user, senha, pin, usar, **kw):
        if usuarios is not None:
            usuarios.append(user)
        return usar(None)
    monkeypatch.setattr(routeros, "sessao", sessao)
    await run_seguranca(db, r, SET, T0 + timedelta(hours=depois), ler=ler)


async def n_eventos(r, id):
    return len(await history.history(r, id, now=(T0 + timedelta(days=1)).timestamp()))


async def test_vigilancia_alerta_so_o_novo(db, r, monkeypatch):
    id = await mk_id(db)
    for h, (invasor, esperado) in enumerate(((True, 1), (True, 0), (False, 0), (True, 1))):
        antes_h, antes_q = await n_eventos(r, id), await r.llen(QUEUE)
        await rodar(db, r, lambda api: leitura(invasor), monkeypatch, depois=h)
        assert await n_eventos(r, id) - antes_h == esperado
        assert await r.llen(QUEUE) - antes_q == esperado
    assert json.loads((await r.lrange(QUEUE, 0, 0))[0])["evento"] == "seguranca"


async def test_vigilancia_mk_inacessivel_mantem_anterior(db, r, monkeypatch):
    id = await mk_id(db)
    await rodar(db, r, lambda api: leitura(True), monkeypatch)
    antes = await history.ler_seguranca(r, id)

    def cai(api):
        raise routeros.SemConexao("API sem resposta (timeout)")
    await rodar(db, r, cai, monkeypatch)
    depois = await history.ler_seguranca(r, id)
    assert depois["achados"] == antes["achados"] and depois["erro"]
    assert await r.llen(QUEUE) == 1  # a queda não gerou evento
    await rodar(db, r, lambda api: leitura(True), monkeypatch)  # voltou: não realerta
    assert await r.llen(QUEUE) == 1
    assert (await history.ler_seguranca(r, id))["erro"] is None


async def test_vigilancia_usa_monitor(db, r, monkeypatch):
    await mk_id(db)
    usuarios = []
    await rodar(db, r, lambda api: leitura(), monkeypatch, usuarios)
    assert usuarios == ["monitor"]


async def test_leitura_parcial_mantem_anterior_com_erro(db, r, monkeypatch):
    """Conexão que cai no meio do ler, ou sem usuários: nunca vira estado novo (nem "limpa")."""
    id = await mk_id(db)
    await rodar(db, r, lambda api: leitura(True), monkeypatch)
    antes = await history.ler_seguranca(r, id)

    def cai_no_meio(cmd, **kw):
        if cmd == "/ip/firewall/filter/print":
            raise OSError("caiu")
        return iter([{"name": "monitor"}] if cmd == "/user/print" else [])
    for ler in (lambda api: seguranca.ler(cai_no_meio), lambda api: {**leitura(), "users": []}):
        await rodar(db, r, ler, monkeypatch)
        depois = await history.ler_seguranca(r, id)
        assert depois["achados"] == antes["achados"] and depois["estado"] == "invadida" and depois["erro"]


async def hist(db, id):
    return [d async for d in db.seg_hist.find({"mk_id": id}, {"_id": 0}).sort("em", 1)]


def com_usuario(nome):
    def ler(api):
        out = leitura()
        out["users"] = out["users"] + [{"name": nome, "group": "full"}]
        return out
    return ler


async def test_seg_hist_grava_so_quando_muda(db, r, monkeypatch):
    id = await mk_id(db)
    for h in range(3):
        await rodar(db, r, lambda api: leitura(), monkeypatch, depois=h)
    assert [(l["estado"], l["chaves"]) for l in await hist(db, id)] == [("exposta", ["drop_final"])]
    await rodar(db, r, lambda api: leitura(True), monkeypatch, depois=3)
    linhas = await hist(db, id)
    assert len(linhas) == 2 and linhas[1]["estado"] == "invadida"
    assert linhas[1]["entraram"] == ["chave_ssh:admin|x@evil|2048"] and linhas[1]["sairam"] == []
    await rodar(db, r, lambda api: leitura(), monkeypatch, depois=4)
    assert (await hist(db, id))[-1]["sairam"] == ["chave_ssh:admin|x@evil|2048"]


async def test_leitura_falha_nao_grava_seg_hist(db, r, monkeypatch):
    id = await mk_id(db)

    def cai(api):
        raise routeros.SemConexao("API sem resposta (timeout)")
    await rodar(db, r, cai, monkeypatch)
    assert await hist(db, id) == []


async def test_reinvasao_vira_evento_proprio(db, r, monkeypatch):
    id = await mk_id(db)
    await store.marcar_limpos(db, id, ["usuario:svc"], "ana", T0)
    await rodar(db, r, com_usuario("svc"), monkeypatch, depois=1)
    ev = json.loads((await r.lrange(QUEUE, 0, 0))[0])
    assert ev["tipo"] == "reinvasao" and "voltou depois da limpeza de" in ev["detalhe"]
    achado = next(a for a in (await history.ler_seguranca(r, id))["achados"] if a["chave"] == "usuario:svc")
    assert achado["limpo_em"].startswith(T0.date().isoformat()[:4])


async def test_chave_limpa_em_outra_mk_nao_e_reinvasao(db, r, monkeypatch):
    outra = await store.insert_mk(db, doc(usuario="monitor", nome="Outra", ip_tunel="10.8.0.99"))
    await store.marcar_limpos(db, outra, ["usuario:svc"], "ana", T0)
    id = await mk_id(db)
    await rodar(db, r, com_usuario("svc"), monkeypatch, depois=1)
    eventos = [json.loads(x) for x in await r.lrange(QUEUE, 0, -1)]
    tipos = [e["tipo"] for e in eventos if e["mk"]["id"] == id]  # a outra MK lê o mesmo svc: lá é reinvasão
    assert tipos == ["usuario"]
    assert all("limpo_em" not in a for a in (await history.ler_seguranca(r, id))["achados"])


async def test_primeira_leitura_depois_do_deploy_grava_mesmo_sem_mudanca(db, r, monkeypatch):
    id = await mk_id(db)
    await rodar(db, r, lambda api: leitura(), monkeypatch)
    await db.seg_hist.delete_many({})  # como logo após o deploy: seg:<id> existe, histórico vazio
    await rodar(db, r, lambda api: leitura(), monkeypatch, depois=1)
    await rodar(db, r, lambda api: leitura(), monkeypatch, depois=2)
    assert len(await hist(db, id)) == 1
