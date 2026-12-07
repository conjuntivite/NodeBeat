"""Backup diário das MKs (lote 5c): guardar cifrado, girar 3 dias e comparar o .rsc."""
from __future__ import annotations

import asyncio
import difflib
import hashlib
import logging
import shutil
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, time, timedelta
from pathlib import Path

from cryptography.fernet import Fernet

from nodebeat import crypto, routeros, store
from nodebeat.rules import SP

MANTER = 3
NOMES = {"backup": "nb-backup.backup", "rsc": "nb-export.rsc"}
HORA = 3  # 03:00 em São Paulo
PARALELO = 4
# pool próprio: um backup segura a thread por minutos; o pool padrão é o das sondas do ciclo de 30 s
POOL = ThreadPoolExecutor(PARALELO + 1, thread_name_prefix="backup")
TRAVA_S = 600
TIMEOUT_S = 180  # o export da v7 levou 43 s na COSMOBRITA; com 60 s a conexão caía no meio
USUARIO_RW = "nodebeat-rw"
MSG_SEM_RW = ("Para alterar esta MK pelo NodeBeat, aplique o script 'permitir alterações' da página "
              "Preparar MK e preencha a senha no cadastro.")
MSG_INCOMPLETO = "O envio não chegou inteiro ao servidor"
log = logging.getLogger(__name__)


def dia_de(agora: datetime) -> str:
    return agora.astimezone(SP).date().isoformat()


def _arq(raiz: Path, mk_id: str, dia: str, formato: str) -> Path:
    return Path(raiz) / mk_id / f"{dia}.{formato}.enc"


async def guardar(db, raiz: Path, chave: str, mk_id: str, dia: str, arquivos: dict[str, bytes], agora: datetime,
                  manual: bool = False) -> None:
    """Cifra e grava o dia (sobrescreve o mesmo dia); só depois apaga os dias além dos MANTER mais recentes."""
    f = Fernet(chave.encode())
    (Path(raiz) / mk_id).mkdir(parents=True, exist_ok=True)
    for formato, dados in arquivos.items():
        destino = _arq(raiz, mk_id, dia, formato)
        tmp = destino.with_suffix(".tmp")
        tmp.write_bytes(f.encrypt(dados))
        tmp.replace(destino)
    await db.backups.update_one({"_id": f"{mk_id}:{dia}"}, {"$set": {
        "mk_id": mk_id, "dia": dia, "em": agora, "manual": manual,
        "referencia": False,  # conteúdo novo deixa de ser o "conhecido bom"
        "tamanhos": {k: len(v) for k, v in arquivos.items()},
        "sha256": {k: hashlib.sha256(v).hexdigest() for k, v in arquivos.items()}}}, upsert=True)
    for velho in [b for b in await listar(db, mk_id) if not b.get("referencia")][MANTER:]:
        for formato in NOMES:
            _arq(raiz, mk_id, velho["dia"], formato).unlink(missing_ok=True)
        await db.backups.delete_one({"_id": f"{mk_id}:{velho['dia']}"})


async def listar(db, mk_id: str) -> list[dict]:
    return [store._utc(d) async for d in db.backups.find({"mk_id": mk_id}, {"_id": 0}).sort("dia", -1)]


def ler(raiz: Path, chave: str, mk_id: str, dia: str, formato: str) -> bytes:
    return Fernet(chave.encode()).decrypt(_arq(raiz, mk_id, dia, formato).read_bytes())


# Onde o invasor costuma se instalar numa MK (seção do /export; subseções contam, ex.: /user ssh-keys).
SECOES_SUSPEITAS = ("/user", "/system scheduler", "/system script", "/ip dns", "/ip service", "/file", "/tool fetch",
                    "/ip socks", "/ip proxy")


def _corpo(texto: str) -> list[tuple[str | None, str]]:
    """(seção, linha) sem o cabeçalho de comentários; linha quebrada com barra invertida volta a ser uma só."""
    linhas = texto.splitlines()
    i = 0
    while i < len(linhas) and linhas[i].startswith("#"):
        i += 1
    out, secao, aberta = [], None, ""
    for l in linhas[i:]:
        l = aberta + (l.lstrip() if aberta else l)
        if l.endswith("\\"):
            aberta = l[:-1]
            continue
        aberta = ""
        if l.startswith("/"):  # cabeçalho de seção: "/ip dns static" ou "/ip/dns/static"
            secao = "/" + " ".join(l.strip().replace("/", " ").split())
        out.append((secao, l))
    return out


def _suspeita(secao: str | None, texto: str) -> bool:
    if "disabled=yes" in texto or "nodebeat" in texto.lower():  # desligar algo, ou mudança do próprio NodeBeat
        return False
    return (any(secao == s or (secao or "").startswith(s + " ") for s in SECOES_SUSPEITAS)
            or "fetch" in texto or "ssh-keys import" in texto)


def mudancas(antes: str, depois: str) -> list[dict]:
    """Linhas que entraram (+) ou saíram (-), com a seção; `suspeita` só em linha que entrou."""
    a, b = _corpo(antes), _corpo(depois)
    out = []
    for op, i1, i2, j1, j2 in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        for tipo, trecho in (("-", a[i1:i2] if op in ("replace", "delete") else []),
                             ("+", b[j1:j2] if op in ("replace", "insert") else [])):
            out += [{"tipo": tipo, "secao": secao, "texto": l, "suspeita": tipo == "+" and _suspeita(secao, l)}
                    for secao, l in trecho if not l.startswith("/")]
    return out


async def marcar_referencia(db, mk_id: str, dia: str) -> bool:
    """O backup "conhecido bom" da MK: só um por MK; a rotação nunca o apaga."""
    if not await db.backups.find_one({"_id": f"{mk_id}:{dia}"}):
        return False
    await db.backups.update_many({"mk_id": mk_id}, {"$set": {"referencia": False}})
    await db.backups.update_one({"_id": f"{mk_id}:{dia}"}, {"$set": {"referencia": True}})
    return True


def proxima(agora: datetime) -> datetime:
    """Próxima rotina (03:00 em São Paulo), em UTC."""
    local = agora.astimezone(SP)
    alvo = datetime.combine(local.date(), time(HORA), SP)
    return (alvo if local < alvo else alvo + timedelta(days=1)).astimezone(agora.tzinfo)


async def fazer_backup(db, r, settings, mk: dict, agora: datetime, *, enviar=None, na_mk=routeros.na_mk,
                       sessao=routeros.sessao, manual: bool = False) -> str:
    """Backup de uma MK só pelo túnel; devolve e grava a situação. Nunca apaga o que já estava guardado se falhar."""
    from nodebeat import backup_mk, backup_receptor  # receptor importa este módulo
    enviar = enviar or backup_mk.enviar

    async def estado(situacao, motivo=None):
        await store.gravar_estado_backup(db, mk["id"], situacao, motivo, agora, ok=situacao == "ok")
        return situacao

    if mk.get("sem_ipsec"):
        return await estado("sem_tunel", "Sem túnel: backup quando houver caminho")
    if not mk.get("senha_rw_cifrada"):
        return await estado("falhou", MSG_SEM_RW)
    trava = f"backup:lock:{mk['id']}"
    if not await r.set(trava, "1", nx=True, ex=TRAVA_S):  # botão e rotina na mesma MK: o 2º não mexe no 1º
        return "em_andamento"
    try:
        return await _fazer(db, r, settings, mk, agora, enviar, na_mk, sessao, estado, manual)
    finally:
        await r.delete(trava)


async def _fazer(db, r, settings, mk, agora, enviar, na_mk, sessao, estado, manual) -> str:
    from nodebeat import backup_ftp, backup_mk, backup_receptor
    raiz = Path(settings.backup_dir)
    entrada = raiz / "entrada" / mk["id"]
    shutil.rmtree(entrada, ignore_errors=True)
    try:
        senha_rw = crypto.decrypt(mk["senha_rw_cifrada"], settings.secret_key)
        senha = await backup_receptor.emitir_senha(r, mk["id"])
        try:
            tamanhos, _ = await na_mk({**mk, "ip_publico": None}, lambda host, **kw: sessao(
                host, USUARIO_RW, senha_rw, mk.get("cert_sha256"),
                lambda api: enviar(api, settings.backup_host, {"sftp": backup_receptor.PORTA, "ftp": backup_ftp.PORTA},
                                   f"mk-{mk['id']}", senha),
                timeout=TIMEOUT_S, **kw), executor=POOL)
        except backup_mk.BackupBloqueado as e:
            return await estado(e.situacao, e.motivo)
        except routeros.RouterOsError as e:
            return await estado("falhou", e.detalhe)
        finally:
            await r.delete(f"backup:senha:{mk['id']}")
        arquivos = {}
        for formato, nome in NOMES.items():
            arq = entrada / nome
            if not arq.exists() or arq.stat().st_size != tamanhos[formato]:
                return await estado("falhou", MSG_INCOMPLETO)
            arquivos[formato] = arq.read_bytes()
        await guardar(db, raiz, settings.secret_key, mk["id"], dia_de(agora), arquivos, agora, manual)
        try:  # o backup já está guardado: comparar nunca o transforma em falha
            await _avisar_suspeitas(db, r, raiz, settings.secret_key, mk, dia_de(agora), agora)
        except Exception as e:
            log.warning("backup de %s: comparação: %s", mk["id"], type(e).__name__)
        return await estado("ok")
    except Exception as e:  # nunca ecoar str(e): pode conter segredo
        log.warning("backup de %s falhou: %s", mk["id"], type(e).__name__)
        return await estado("falhou", "Falha inesperada no backup")
    finally:
        shutil.rmtree(entrada, ignore_errors=True)


async def _avisar_suspeitas(db, r, raiz: Path, chave: str, mk: dict, dia: str, agora: datetime) -> None:
    """Linhas suspeitas que entraram desde o dia anterior e desde a referência; avisa só quando o conjunto muda."""
    from nodebeat.rules import Event, MkRef
    from nodebeat.worker import _emit  # import tardio: o worker importa este módulo

    lista = await listar(db, mk["id"])
    bases = [next((b["dia"] for b in lista if b["dia"] < dia), None),
             next((b["dia"] for b in lista if b.get("referencia") and b["dia"] != dia), None)]
    depois = ler(raiz, chave, mk["id"], dia, "rsc").decode("utf-8", "replace")
    linhas = set()
    for base in dict.fromkeys(b for b in bases if b):
        antes = ler(raiz, chave, mk["id"], base, "rsc").decode("utf-8", "replace")
        linhas |= {(m["secao"], m["texto"]) for m in mudancas(antes, depois) if m["suspeita"]}
    marca = hashlib.sha256(repr(sorted(linhas, key=str)).encode()).hexdigest() if linhas else ""
    k = f"backup:suspeitas:{mk['id']}"
    if marca == (await r.get(k) or ""):
        return
    await r.set(k, marca)
    if linhas:
        n = len(linhas)
        texto = (f"{mk['nome']}: configuração suspeita no backup de {dia[8:10]}/{dia[5:7]} "
                 f"({n} {'linha' if n == 1 else 'linhas'})")
        await _emit(r, [Event("seguranca", "config_suspeita", MkRef(mk["id"], mk["nome"]), texto, agora, None, None)], db)


async def run_backups(db, r, settings, now: datetime, *, fazer=fazer_backup) -> None:
    """Rotina diária: depois das 03:00 (São Paulo), 1x por dia, até PARALELO MKs por vez. Nunca levanta."""
    try:
        if not settings.backup_host or now.astimezone(SP).hour < HORA:
            return
        hoje = dia_de(now)
        marca = await db.backup_rotina.find_one({"_id": "rotina"})
        if marca and marca.get("dia") == hoje:
            return
        feitos = {d["mk_id"] async for d in db.backups.find({"dia": hoje}, {"mk_id": 1})}
        sem = asyncio.Semaphore(PARALELO)

        async def um(mk):
            async with sem:
                try:
                    await fazer(db, r, settings, mk, now)
                except Exception as e:
                    log.warning("backup de %s falhou: %s", mk["id"], type(e).__name__)
        await asyncio.gather(*(um(mk) for mk in await store.list_mks(db) if mk["id"] not in feitos))
        # marca só no fim: se o worker cair no meio, roda de novo hoje (feitos evita repetir quem já tem)
        await db.backup_rotina.update_one({"_id": "rotina"}, {"$set": {"dia": hoje, "em": now}}, upsert=True)
    except Exception as e:
        log.warning("rotina de backup falhou: %s", type(e).__name__)
