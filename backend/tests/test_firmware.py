import json
from datetime import UTC, datetime, timedelta

import fakeredis
import httpx

from nodebeat import firmware as fwm


def test_versao():
    assert fwm.versao("7.25.2") == (7, 25, 2)
    assert fwm.versao("7.6") == (7, 6)
    assert fwm.versao(" 6.49.17 ") == (6, 49, 17)
    for ruim in (None, "", "7.19rc1", "7.20beta2", "abc", "7..1"):
        assert fwm.versao(ruim) is None


def test_ultima_do_feed():
    assert fwm.ultima_do_feed("7.25.2 1795173070\n") == "7.25.2"
    assert fwm.ultima_do_feed("<html>erro</html>") is None
    assert fwm.ultima_do_feed("") is None


def test_atualizacao_routeros_compara_com_a_mesma_linha():
    ult = {"6": "6.49.23", "7": "7.25.2"}
    assert fwm.atualizacao_routeros("7.24.2", ult) == "7.25.2"
    assert fwm.atualizacao_routeros("7.6", ult) == "7.25.2"
    assert fwm.atualizacao_routeros("6.49.17", ult) == "6.49.23"  # linha 6 nunca aponta para a 7
    assert fwm.atualizacao_routeros("7.25.2", ult) is None
    assert fwm.atualizacao_routeros("7.26", ult) is None  # mais nova que a publicada (beta instalada antes)
    assert fwm.atualizacao_routeros("7.19rc1", ult) is None
    assert fwm.atualizacao_routeros("7.24.2", {}) is None
    assert fwm.atualizacao_routeros(None, ult) is None
    assert fwm.atualizacao_routeros("6.49.17", {"7": "7.25.2"}) is None


def test_firmware_novo():
    assert fwm.firmware_novo("7.24.2", "7.25.2") is True
    assert fwm.firmware_novo("7.25.2", "7.25.2") is False
    assert fwm.firmware_novo("3.41", "6.49.17") is True
    assert fwm.firmware_novo(None, "7.25.2") is False
    assert fwm.firmware_novo("7.25.2", "") is False


def test_ficha_descr():
    assert fwm.ficha_descr("Dell EMC Networking N1148T-ON, 6.4.2.8, Linux 3.6.5") == {
        "fabricante": "Dell", "modelo": "N1148T-ON", "firmware": "6.4.2.8"}
    assert fwm.ficha_descr("USW-Pro-48, 7.6.11.17272, Linux 3.6.5") == {
        "fabricante": None, "modelo": "USW-Pro-48", "firmware": "7.6.11.17272"}
    assert fwm.ficha_descr("Linux UBNT 4.4.153 #0 Thu Aug 30 12:10:54 2018 mips") == {
        "fabricante": None, "modelo": None, "firmware": None}
    assert fwm.ficha_descr(None) == {"fabricante": None, "modelo": None, "firmware": None}


def _cliente(respostas: dict[str, httpx.Response]) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(lambda req: respostas.get(req.url.path, httpx.Response(404))))


async def test_atualizar_ultimas_grava_e_respeita_24h():
    r = fakeredis.FakeAsyncRedis(decode_responses=True)
    agora = datetime(2026, 12, 3, 12, tzinfo=UTC)
    c = _cliente({"/routeros/NEWESTa7.stable": httpx.Response(200, text="7.25.2 1795173070"),
                  "/routeros/NEWEST6.long-term": httpx.Response(200, text="6.49.23 1791389116")})
    await fwm.atualizar_ultimas(r, c, agora)
    d = json.loads(await r.get(fwm.CHAVE))
    assert (d["6"], d["7"]) == ("6.49.23", "7.25.2")
    # dentro de 24 h não consulta de novo
    c2 = _cliente({"/routeros/NEWESTa7.stable": httpx.Response(200, text="7.99.0 1")})
    await fwm.atualizar_ultimas(r, c2, agora + timedelta(hours=23))
    assert json.loads(await r.get(fwm.CHAVE))["7"] == "7.25.2"
    await fwm.atualizar_ultimas(r, c2, agora + timedelta(hours=25))
    d = json.loads(await r.get(fwm.CHAVE))
    assert d["7"] == "7.99.0"
    assert d["6"] == "6.49.23"  # feed da linha 6 fora: mantém a anterior


async def test_atualizar_ultimas_feed_fora_nao_levanta():
    r = fakeredis.FakeAsyncRedis(decode_responses=True)

    def erro(req):
        raise httpx.ConnectError("sem internet")

    async with httpx.AsyncClient(transport=httpx.MockTransport(erro)) as c:
        await fwm.atualizar_ultimas(r, c, datetime(2026, 12, 3, tzinfo=UTC))
    assert set(await fwm.ultimas(r)) <= {"lido_em"}  # nenhuma versão: sem selo; tenta de novo amanhã


async def test_redis_corrompido_nao_quebra_e_se_corrige():
    r = fakeredis.FakeAsyncRedis(decode_responses=True)
    for ruim in ("{nao json", "[1, 2]", "7", json.dumps({"7": 7, "lido_em": "ontem"})):
        await r.set(fwm.CHAVE, ruim)
        ult = await fwm.ultimas(r)
        assert isinstance(ult, dict)
        assert fwm.atualizacao_routeros("7.24.2", ult) is None
    c = _cliente({"/routeros/NEWESTa7.stable": httpx.Response(200, text="7.25.2 1")})
    await fwm.atualizar_ultimas(r, c, datetime(2026, 12, 3, tzinfo=UTC))  # lido_em inválido = vencido
    assert (await fwm.ultimas(r))["7"] == "7.25.2"


def test_versao_so_aceita_texto():
    assert fwm.versao(7) is None
    assert fwm.versao(["7.1"]) is None
