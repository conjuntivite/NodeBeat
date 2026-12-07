from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

from nodebeat import backup_ftp, backup_mk, backup_receptor, backups, crypto, store
from nodebeat.routeros import SemConexao
from tests.test_worker import KEY, SET, db, r  # noqa: F401

T = datetime(2026, 12, 5, 6, 1, tzinfo=UTC)  # 03:01 em São Paulo


def _set(tmp_path):
    return replace(SET, backup_host="192.168.1.253", backup_dir=str(tmp_path))


def _mk(**kw):
    return {"id": "m1", "nome": "PLAZA", "ip_tunel": "10.9.0.1", "ip_publico": "200.1.1.1", "sem_ipsec": False,
            "cert_sha256": None, "usuario": "monitor", "senha_rw_cifrada": crypto.encrypt("rw", KEY)} | kw


TIMEOUTS = []


def _sessao(host, user, senha, cert, usar, **kw):
    assert user == "nodebeat-rw" and senha == "rw"
    TIMEOUTS.append(kw.get("timeout"))
    return usar(object())


class Rede:
    """na_mk falso: guarda o mk recebido e chama o caminho do túnel."""

    def __init__(self, erro=None):
        self.mks, self.erro, self.executores = [], erro, []

    async def __call__(self, mk, chamar, executor=None):
        self.mks.append(mk)
        self.executores.append(executor)
        if self.erro:
            raise self.erro
        return chamar(mk["ip_tunel"]), "tunel"


def _enviar_que_escreve(tmp_path, r_, conteudo=None, devolve=None):
    conteudo = conteudo or {"backup": b"BIN", "rsc": b"/ip\n"}

    def enviar(api, host, portas, usuario, senha, **kw):
        assert (host, usuario) == ("192.168.1.253", "mk-m1") and senha
        assert portas == {"sftp": backup_receptor.PORTA, "ftp": backup_ftp.PORTA}
        pasta = Path(tmp_path) / "entrada" / "m1"
        pasta.mkdir(parents=True, exist_ok=True)
        for formato, nome in backups.NOMES.items():
            (pasta / nome).write_bytes(conteudo[formato])
        return devolve or {k: len(v) for k, v in conteudo.items()}
    return enviar


async def _fazer(db, r, tmp_path, mk=None, enviar=None, rede=None):
    return await backups.fazer_backup(db, r, _set(tmp_path), mk or _mk(), T, enviar=enviar or _enviar_que_escreve(tmp_path, r),
                                      na_mk=rede or Rede(), sessao=_sessao)


async def test_fazer_backup_ok(db, r, tmp_path):
    assert await _fazer(db, r, tmp_path) == "ok"
    [b] = await backups.listar(db, "m1")
    assert b["dia"] == "2026-12-05"
    assert backups.ler(tmp_path, KEY, "m1", "2026-12-05", "rsc") == b"/ip\n"
    assert not (tmp_path / "entrada" / "m1").exists()
    assert (await store.estados_backup(db))["m1"]["situacao"] == "ok"


async def test_chegou_menor_nao_guarda(db, r, tmp_path):
    for d in ("02", "03", "04"):
        await backups.guardar(db, tmp_path, KEY, "m1", f"2026-12-{d}", {"backup": b"a", "rsc": b"b"}, T)
    enviar = _enviar_que_escreve(tmp_path, r, devolve={"backup": 999, "rsc": 4})
    assert await _fazer(db, r, tmp_path, enviar=enviar) == "falhou"
    assert [b["dia"] for b in await backups.listar(db, "m1")] == ["2026-12-04", "2026-12-03", "2026-12-02"]
    e = (await store.estados_backup(db))["m1"]
    assert e["motivo"] == "O envio não chegou inteiro ao servidor"
    assert not (tmp_path / "entrada" / "m1").exists()


async def test_sem_ipsec_pula_sem_tocar(db, r, tmp_path):
    rede = Rede()
    assert await _fazer(db, r, tmp_path, mk=_mk(sem_ipsec=True), rede=rede) == "sem_tunel"
    assert rede.mks == []
    assert (await store.estados_backup(db))["m1"]["situacao"] == "sem_tunel"


async def test_bloqueio_vira_situacao(db, r, tmp_path):
    def enviar(*a, **k):
        raise backup_mk.BackupBloqueado("device_mode", backup_mk.MSG_DEVICE_MODE)
    assert await _fazer(db, r, tmp_path, enviar=enviar) == "device_mode"
    e = (await store.estados_backup(db))["m1"]
    assert e["motivo"] == backup_mk.MSG_DEVICE_MODE and "ultimo_ok" not in e


async def test_mk_fora_vira_falha(db, r, tmp_path):
    assert await _fazer(db, r, tmp_path, rede=Rede(SemConexao("API sem resposta (timeout)"))) == "falhou"
    assert (await store.estados_backup(db))["m1"]["motivo"] == "API sem resposta (timeout)"


async def test_sem_senha_rw_vira_falha(db, r, tmp_path):
    rede = Rede()
    assert await _fazer(db, r, tmp_path, mk=_mk(senha_rw_cifrada=None), rede=rede) == "falhou"
    assert rede.mks == [] and (await store.estados_backup(db))["m1"]["motivo"] == backups.MSG_SEM_RW


async def test_nunca_usa_ip_publico(db, r, tmp_path):
    rede = Rede()
    await _fazer(db, r, tmp_path, rede=rede)
    assert rede.mks[0]["ip_publico"] is None


async def test_senha_de_uso_unico_emitida_para_a_mk(db, r, tmp_path):
    vistas = []

    def enviar(api, host, portas, usuario, senha, **kw):
        vistas.append(senha)
        raise backup_mk.BackupBloqueado("sem_permissao", backup_mk.MSG_TEST)
    await _fazer(db, r, tmp_path, enviar=enviar)
    assert vistas and await r.get("backup:senha:m1") is None  # apagada depois da tentativa


async def _cadastrar(db, *nomes):
    return [await store.insert_mk(db, {"nome": n, "ip_tunel": f"10.9.0.{i}", "ip_publico": None, "usuario": "monitor",
                                        "senha_cifrada": crypto.encrypt("x", KEY)}) for i, n in enumerate(nomes, 1)]


async def test_run_backups_so_depois_das_3_e_1x_por_dia(db, r, tmp_path):
    await _cadastrar(db, "A", "B")
    feitos = []

    async def fazer(db_, r_, s, mk, agora):
        feitos.append((mk["nome"], agora))
        return "ok"
    s = _set(tmp_path)
    await backups.run_backups(db, r, s, T - timedelta(minutes=2), fazer=fazer)  # 02:59
    assert feitos == []
    await backups.run_backups(db, r, s, T, fazer=fazer)
    assert sorted(n for n, _ in feitos) == ["A", "B"]
    await backups.run_backups(db, r, s, T + timedelta(hours=5), fazer=fazer)
    assert len(feitos) == 2
    await backups.run_backups(db, r, s, T + timedelta(days=1), fazer=fazer)
    assert len(feitos) == 4


async def test_run_backups_pula_quem_ja_tem_hoje(db, r, tmp_path):
    a, _ = await _cadastrar(db, "A", "B")
    await backups.guardar(db, tmp_path, KEY, a, "2026-12-05", {"backup": b"x", "rsc": b"y"}, T)
    feitos = []

    async def fazer(db_, r_, s, mk, agora):
        feitos.append(mk["nome"])
        return "ok"
    await backups.run_backups(db, r, _set(tmp_path), T, fazer=fazer)
    assert feitos == ["B"]


async def test_run_backups_sem_host_nao_faz_nada(db, r, tmp_path):
    await _cadastrar(db, "A")
    feitos = []

    async def fazer(*a):
        feitos.append(1)
    await backups.run_backups(db, r, replace(_set(tmp_path), backup_host=None), T, fazer=fazer)
    assert feitos == []


async def test_run_backups_nunca_levanta(db, r, tmp_path):
    await _cadastrar(db, "A", "B")

    async def fazer(db_, r_, s, mk, agora):
        raise RuntimeError("boom")
    await backups.run_backups(db, r, _set(tmp_path), T, fazer=fazer)


async def test_dois_backups_da_mesma_mk_ao_mesmo_tempo(db, r, tmp_path):
    """O 2º pedido (botão + rotina, ou clique duplo) não mexe na pasta nem na senha do 1º."""
    await r.set("backup:lock:m1", "1", ex=600)
    rede = Rede()
    assert await _fazer(db, r, tmp_path, rede=rede) == "em_andamento"
    assert rede.mks == [] and "m1" not in await store.estados_backup(db)


async def test_lock_e_liberado_depois(db, r, tmp_path):
    await _fazer(db, r, tmp_path)
    assert await r.get("backup:lock:m1") is None


async def test_run_backups_marca_o_dia_so_no_fim(db, r, tmp_path):
    await _cadastrar(db, "A")
    vistas = []

    async def fazer(db_, r_, s, mk, agora):
        vistas.append(await db.backup_rotina.find_one({"_id": "rotina"}))
        return "ok"
    await backups.run_backups(db, r, _set(tmp_path), T, fazer=fazer)
    assert vistas == [None]  # se o worker cair no meio, a rotina roda de novo no mesmo dia
    assert (await db.backup_rotina.find_one({"_id": "rotina"}))["dia"] == "2026-12-05"


async def test_backup_usa_pool_proprio(db, r, tmp_path):
    rede = Rede()
    await _fazer(db, r, tmp_path, rede=rede)
    assert rede.executores == [backups.POOL]


async def test_conexao_espera_o_export_lento_da_v7(db, r, tmp_path):
    """O export da v7 levou 43 s na COSMOBRITA: 60 s de limite cortava a conexão no meio."""
    TIMEOUTS.clear()
    await _fazer(db, r, tmp_path)
    assert TIMEOUTS == [180]


async def _avisos(r):
    from nodebeat import history
    return [h for h in await history.history(r, "m1", now=(T + timedelta(days=1)).timestamp())
            if h["tipo"] == "config_suspeita"]


async def _ontem(db, tmp_path, rsc=b"# h\n/ip address\nadd address=10.0.0.1/24\n"):
    await backups.guardar(db, tmp_path, KEY, "m1", "2026-12-04", {"backup": b"B", "rsc": rsc}, T - timedelta(days=1))


SUSPEITO = b"# h2\n/ip address\nadd address=10.0.0.1/24\n/user\nadd name=svc group=full\n"


async def test_backup_com_usuario_novo_emite_config_suspeita(db, r, tmp_path):
    await _ontem(db, tmp_path)
    enviar = _enviar_que_escreve(tmp_path, r, {"backup": b"B", "rsc": SUSPEITO})
    assert await _fazer(db, r, tmp_path, enviar=enviar) == "ok"
    [ev] = await _avisos(r)
    assert ev["evento"] == "seguranca" and ev["detalhe"] == "PLAZA: configuração suspeita no backup de 05/12 (1 linha)"
    assert await _fazer(db, r, tmp_path, enviar=enviar) == "ok"  # backup manual igual no mesmo dia: não repete
    assert len(await _avisos(r)) == 1


async def test_backup_sem_mudanca_suspeita_nao_emite(db, r, tmp_path):
    await _ontem(db, tmp_path)
    rsc = b"# h2\n/ip address\nadd address=10.0.0.1/24\nadd address=10.0.1.1/24\n"
    assert await _fazer(db, r, tmp_path, enviar=_enviar_que_escreve(tmp_path, r, {"backup": b"B", "rsc": rsc})) == "ok"
    assert await _avisos(r) == []


async def test_primeiro_backup_sem_anterior_nao_emite(db, r, tmp_path):
    assert await _fazer(db, r, tmp_path, enviar=_enviar_que_escreve(tmp_path, r, {"backup": b"B", "rsc": SUSPEITO})) == "ok"
    assert await _avisos(r) == []


async def test_referencia_tambem_conta(db, r, tmp_path):
    await backups.guardar(db, tmp_path, KEY, "m1", "2026-12-01", {"backup": b"B", "rsc": b"/ip address\n"}, T)
    await backups.marcar_referencia(db, "m1", "2026-12-01")
    await _ontem(db, tmp_path, SUSPEITO)  # ontem já tinha o svc: contra ontem não muda nada
    assert await _fazer(db, r, tmp_path, enviar=_enviar_que_escreve(tmp_path, r, {"backup": b"B", "rsc": SUSPEITO})) == "ok"
    assert len(await _avisos(r)) == 1


async def test_erro_na_comparacao_nao_falha_o_backup(db, r, tmp_path, monkeypatch):
    await _ontem(db, tmp_path)

    def quebra(*a):
        raise ValueError("x")
    monkeypatch.setattr(backups, "mudancas", quebra)
    assert await _fazer(db, r, tmp_path, enviar=_enviar_que_escreve(tmp_path, r, {"backup": b"B", "rsc": SUSPEITO})) == "ok"
