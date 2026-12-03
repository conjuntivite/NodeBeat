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
