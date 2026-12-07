"""Cobertura do monitoramento: o que o NodeBeat está (ou não) vendo de cada MK. `montar` é puro; `ler` busca as fontes.

Cada item tem nível ok | atencao | falha | desconhecido. Nunca "ok" sem dado: MK que parou de mandar log
parece "tudo quieto", e é justamente isso que a grade existe para mostrar.
"""
from __future__ import annotations

from datetime import datetime, timedelta

from nodebeat import history, store

ORDEM = {"falha": 0, "atencao": 1, "desconhecido": 2, "ok": 3}
SYSLOG_OK, SYSLOG_ATENCAO = timedelta(hours=6), timedelta(hours=24)
SEG_OK, SEG_ATENCAO = timedelta(hours=3), timedelta(hours=24)
BACKUP_OK = timedelta(hours=36)
POLICIES_RW = ("policy", "ftp", "sensitive")
_CONEXAO = {"no_ar": ("ok", "No ar"), "vpn_caiu": ("falha", "Túnel caiu"), "offline": ("falha", "Fora do ar"),
            "erro_acesso": ("falha", "API recusou o acesso")}


def _idade(d: timedelta) -> str:
    m = int(d.total_seconds() // 60)
    if m < 60:
        return f"{max(m, 0)} min"
    if m < 1440:
        return f"{m // 60} h"
    return "1 dia" if m < 2880 else f"{m // 1440} dias"


def _item(nivel: str, texto: str) -> dict:
    return {"nivel": nivel, "texto": texto}


def _por_idade(quando: datetime | None, agora: datetime, ok: timedelta, atencao: timedelta, nunca: str,
               velho: str) -> dict:
    if quando is None:
        return _item("falha", nunca)
    d = agora - quando
    if d <= ok:
        return _item("ok", f"há {_idade(d)}")
    return _item("atencao" if d <= atencao else "falha", f"{'há' if d <= atencao else velho} {_idade(d)}".strip())


def _seguranca(seg: dict | None, agora: datetime) -> dict:
    if not seg or not seg.get("verificado_em"):
        return _item("desconhecido", "Ainda não verificada")
    if seg.get("erro"):
        return _item("falha", seg["erro"])
    d = agora - datetime.fromisoformat(seg["verificado_em"])
    if d <= SEG_OK:
        return _item("ok", f"há {_idade(d)}")
    return _item("atencao" if d <= SEG_ATENCAO else "falha", f"Última leitura há {_idade(d)}")


def _rw(mk: dict, seg: dict | None) -> dict:
    if not mk.get("senha_rw_cifrada"):
        return _item("falha", "Sem nodebeat-rw cadastrado")
    if not seg or "rw_policy" not in seg:
        return _item("desconhecido", "Cadastrado; sem leitura")
    faltam = [p for p in POLICIES_RW if not seg.get(f"rw_{p}")]
    return _item("atencao", f"Faltam {', '.join(faltam)}") if faltam else _item("ok", "Completo")


def _backup(bk: dict | None, agora: datetime, ativo: bool) -> dict:
    if not ativo:
        return _item("desconhecido", "Backup desligado")
    if not bk:
        return _item("desconhecido", "Ainda não rodou")
    s = bk.get("situacao")
    if s == "ok" and bk.get("ultimo_ok"):
        d = agora - bk["ultimo_ok"]
        return _item("ok", f"há {_idade(d)}") if d <= BACKUP_OK else _item("atencao", f"Último ok há {_idade(d)}")
    if s in ("device_mode", "sem_tunel"):
        return _item("atencao", bk.get("motivo") or s)
    return _item("falha", bk.get("motivo") or "Falhou")


def montar(mks: list[dict], estados: dict[str, dict], ultimos_logs: dict[str, datetime | None],
           seg: dict[str, dict], backups: dict[str, dict], agora: datetime, backup_ativo: bool) -> list[dict]:
    linhas = []
    for mk in mks:
        st, s = estados.get(mk["id"]), seg.get(mk["id"])
        itens = {
            "conexao": _item(*_CONEXAO.get((st or {}).get("status"), ("desconhecido", "Aguardando 1ª leitura"))),
            "syslog": _por_idade(ultimos_logs.get(mk["id"]), agora, SYSLOG_OK, SYSLOG_ATENCAO, "Nunca chegou log", "Sem log há"),
            "seguranca": _seguranca(s, agora),
            "rw": _rw(mk, s),
            "backup": _backup(backups.get(mk["id"]), agora, backup_ativo),
        }
        pior = min((i["nivel"] for i in itens.values()), key=ORDEM.__getitem__)
        linhas.append({"mk_id": mk["id"], "nome": mk["nome"], "itens": itens, "pior": pior})
    return sorted(linhas, key=lambda x: (ORDEM[x["pior"]], x["nome"].casefold()))


ITENS = ("conexao", "syslog", "seguranca", "rw", "backup")


async def ler(db, r, backup_ativo: bool, agora: datetime) -> dict:
    """{"mks": linhas (pior primeiro), "resumo": {item: MKs em falha}}."""
    lista = await store.list_mks(db)
    seg = {m["id"]: s for m in lista if (s := await history.ler_seguranca(r, m["id"]))}
    logs = {m["id"]: await store.ultimo_evento(db, m["id"]) for m in lista}
    linhas = montar(lista, await history.load_states(r), logs, seg, await store.estados_backup(db), agora, backup_ativo)
    return {"mks": linhas, "resumo": {i: sum(x["itens"][i]["nivel"] == "falha" for x in linhas) for i in ITENS}}
