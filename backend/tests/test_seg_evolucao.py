from datetime import UTC, date, datetime

from nodebeat.seg_evolucao import por_dia


def l(mk, iso, estado):
    return {"mk_id": mk, "em": datetime.fromisoformat(iso).replace(tzinfo=UTC), "estado": estado}


def test_por_dia_carrega_estado_para_os_dias_sem_mudanca():
    linhas = [l("a", "2026-12-01T12:00", "invadida"), l("a", "2026-12-03T12:00", "ok")]
    dias = por_dia(linhas, ["a"], date(2026, 12, 4), 4)
    assert [(d["dia"], d["invadida"], d["ok"]) for d in dias] == [
        ("2026-12-01", 1, 0), ("2026-12-02", 1, 0), ("2026-12-03", 0, 1), ("2026-12-04", 0, 1)]


def test_por_dia_mk_sem_historico_e_sem_leitura():
    dias = por_dia([l("a", "2026-12-02T12:00", "exposta")], ["a", "b"], date(2026, 12, 2), 2)
    assert dias == [{"dia": "2026-12-01", "invadida": 0, "exposta": 0, "ok": 0, "sem_leitura": 2},
                    {"dia": "2026-12-02", "invadida": 0, "exposta": 1, "ok": 0, "sem_leitura": 1}]


def test_por_dia_vira_o_dia_em_sao_paulo():
    # 02:30 UTC de 03/12 ainda é 23:30 de 02/12 em São Paulo
    dias = por_dia([l("a", "2026-12-03T02:30", "invadida")], ["a"], date(2026, 12, 3), 2)
    assert [d["invadida"] for d in dias] == [1, 1]


def test_por_dia_linha_anterior_ao_periodo_conta_desde_o_primeiro_dia():
    dias = por_dia([l("a", "2026-10-01T12:00", "exposta")], ["a"], date(2026, 12, 2), 2)
    assert [d["exposta"] for d in dias] == [1, 1]


def test_por_dia_ignora_mk_que_nao_existe_mais():
    dias = por_dia([l("apagada", "2026-12-01T12:00", "invadida")], ["a"], date(2026, 12, 1), 1)
    assert dias[0]["invadida"] == 0 and dias[0]["sem_leitura"] == 1
