"""GET /api/cobertura: junta estado, último log, segurança e backup de cada MK (leitura para todo logado)."""
import json
from datetime import UTC, datetime, timedelta

from nodebeat import history, store
from tests.test_api_seguranca import app, bia, client, criar, db, r  # noqa: F401  (fixtures)


async def test_cobertura_junta_as_fontes(client, bia, db, r):
    a = await criar(client, nome="MK Alfa")
    b = await criar(client, nome="MK Beta", ip_tunel="10.8.0.9", senha_rw=None)
    agora = datetime.now(UTC)
    await history.save_state(r, a, {"status": "no_ar"})
    await db.eventos.insert_one({"mk_id": a, "recebido_em": agora - timedelta(minutes=2), "tipo": "outro", "mensagem": "x"})
    await r.set(f"seg:{a}", json.dumps({"verificado_em": agora.isoformat(), "erro": None, "rw_policy": True,
                                         "rw_ftp": True, "rw_sensitive": True}))
    await store.gravar_estado_backup(db, a, "ok", None, agora, ok=True)
    resp = await bia.get("/api/cobertura")
    assert resp.status_code == 200
    d = resp.json()
    assert [x["nome"] for x in d["mks"]] == ["MK Beta", "MK Alfa"]  # quem tem falha vem antes
    alfa = d["mks"][1]
    assert {k: v["nivel"] for k, v in alfa["itens"].items()} == dict.fromkeys(("conexao", "syslog", "seguranca", "rw"), "ok") | {
        "backup": "desconhecido"}  # SET dos testes não tem backup_host
    assert alfa["itens"]["backup"]["texto"] == "Backup desligado"
    beta = d["mks"][0]["itens"]
    assert beta["syslog"]["texto"] == "Nunca chegou log" and beta["rw"]["texto"] == "Sem nodebeat-rw cadastrado"
    assert d["resumo"] == {"conexao": 0, "syslog": 1, "seguranca": 0, "rw": 1, "backup": 0}  # MKs com falha em cada item
