"""Rotas do relatório diário: lista, um dia, exportação (todo logado) e gerar agora (admin)."""
from datetime import UTC, datetime

from nodebeat import relatorio_diario
from tests.test_api_seguranca import app, bia, client, criar, db, r  # noqa: F401  (fixtures)

DOC = {"_id": "2026-12-07", "desde": datetime(2026, 12, 6, 11, tzinfo=UTC), "ate": datetime(2026, 12, 7, 11, tzinfo=UTC),
       "gerado_em": datetime(2026, 12, 7, 11, 0, 30, tzinfo=UTC), "manual": False,
       "secoes": {"invasoes": [], "logins_fora": [{"mk_id": "m1", "nome": "MK Alfa", "quando": "2026-12-07T09:00:00+00:00",
                                                    "detalhe": "admin de 203.0.113.5 via ssh"}],
                  "fora_horario": [], "backups_falharam": [], "sem_log": [], "alertas_fw": []},
       "contagens": {"invasoes": 0, "logins_fora": 1, "fora_horario": 0, "backups_falharam": 0, "sem_log": 0, "alertas_fw": 0}}


async def test_lista_e_um_dia(bia, db):
    await db.relatorios_diarios.insert_many([DOC, {**DOC, "_id": "2026-12-06", "contagens": {}}])
    lista = (await bia.get("/api/relatorios")).json()
    assert [x["dia"] for x in lista] == ["2026-12-07", "2026-12-06"]
    assert lista[0]["contagens"]["logins_fora"] == 1 and "secoes" not in lista[0]
    d = (await bia.get("/api/relatorios/2026-12-07")).json()
    assert d["dia"] == "2026-12-07" and d["secoes"]["logins_fora"][0]["nome"] == "MK Alfa"
    assert d["ate"].startswith("2026-12-07T11:00:00") and d["rotulos"]["logins_fora"] == "Logins de fora"
    assert (await bia.get("/api/relatorios/2026-12-01")).status_code == 404
    assert (await bia.get("/api/relatorios/nao-e-dia")).status_code == 422


async def test_exportar_csv(bia, db):
    await db.relatorios_diarios.insert_one(DOC)
    resp = await bia.get("/api/relatorios/2026-12-07.csv")
    assert resp.status_code == 200 and resp.headers["content-type"].startswith("text/csv")
    texto = resp.content.decode("utf-8-sig")
    assert "Seção;MK;Detalhe;Quando" in texto and "Logins de fora;MK Alfa;admin de 203.0.113.5 via ssh;07/12/2026 06:00" in texto
    assert (await bia.get("/api/relatorios/2026-12-01.pdf")).status_code == 404


async def test_gerar_agora_so_admin(client, bia, db):
    await criar(client, nome="MK Alfa")
    assert (await bia.post("/api/relatorios/gerar")).status_code == 403
    resp = await client.post("/api/relatorios/gerar")
    assert resp.status_code == 200
    d = resp.json()
    assert d["manual"] is (datetime.now(relatorio_diario.SP).hour < relatorio_diario.HORA)
    assert d["contagens"]["sem_log"] == 1
    assert await db.relatorios_diarios.count_documents({}) == 1
