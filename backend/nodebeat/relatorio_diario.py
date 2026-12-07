"""Relatório diário das 8h: o que aconteceu nas 24 h anteriores, guardado em `relatorios_diarios` (_id = dia).

Gerado pelo worker uma vez por dia a partir das 08:00 de São Paulo; a janela fecha às 08:00 mesmo se rodar depois.
Sem envio por e-mail: não há SMTP configurado (decisão do dono).
"""
from __future__ import annotations

import logging
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

from nodebeat import cobertura, geoip, painel, store

log = logging.getLogger("nodebeat.relatorio_diario")
SP = ZoneInfo("America/Sao_Paulo")
HORA = 8
TTL_S = 400 * 86400
ESPERA, ESPERA_S = "relatorio:espera", 600  # depois de uma falha
SECOES = {
    "invasoes": "Invasões novas",
    "logins_fora": "Logins de fora",
    "fora_horario": "Mudanças fora do horário",
    "backups_falharam": "Backups que falharam",
    "sem_log": "MKs sem log",
    "alertas_fw": "Alertas do firewall abertos",
}


def _linha(mk_id: str | None, nome: str | None, quando: datetime | None, detalhe: str) -> dict:
    return {"mk_id": mk_id, "nome": nome, "quando": quando.isoformat() if quando else None, "detalhe": detalhe}


def montar(nomes: dict[str, str], eventos: list[dict], seg_hist: list[dict], backups: dict[str, dict],
           cob: list[dict], alertas: list[dict], ctx: painel.Ctx) -> dict[str, list[dict]]:
    """Puro: cada seção é uma lista de {mk_id, nome, quando, detalhe}, do mais novo para o mais velho."""
    s: dict[str, list[dict]] = {k: [] for k in SECOES}
    for h in seg_hist:
        if h["estado"] == "invadida" and h["mk_id"] in nomes:
            s["invasoes"].append(_linha(h["mk_id"], nomes[h["mk_id"]], h["em"], ", ".join(h.get("entraram") or [])
                                        or "continua invadida"))
    for ev in eventos:
        if ev["mk_id"] not in nomes:
            continue
        if ev["tipo"] == "login" and painel.categoria(ev, ctx) == ("acesso", "login_externo_ok"):
            c = ev["campos"]
            p = ctx.pais_de(c["ip"])
            s["logins_fora"].append(_linha(ev["mk_id"], nomes[ev["mk_id"]], ev["recebido_em"],
                                           f"{c.get('usuario')} de {c['ip']} via {c.get('via', '?')}"
                                           + (f" ({p.nome})" if p else "")))
        elif ev["tipo"] == "config" and not painel.HORA_INI <= ev["recebido_em"].astimezone(painel.BRT).hour < painel.HORA_FIM:
            c = ev["campos"]
            s["fora_horario"].append(_linha(ev["mk_id"], nomes[ev["mk_id"]], ev["recebido_em"],
                                            f"{c.get('usuario') or '?'}: {c.get('acao') or ''} {c.get('objeto') or ''}".strip()))
    for mk_id, b in backups.items():
        if b.get("situacao") in ("falhou", "sem_permissao") and mk_id in nomes:
            s["backups_falharam"].append(_linha(mk_id, nomes[mk_id], b.get("ultima_tentativa"), b.get("motivo") or "Falhou"))
    for x in cob:
        if x["itens"]["syslog"]["nivel"] == "falha":
            s["sem_log"].append(_linha(x["mk_id"], x["nome"], None, x["itens"]["syslog"]["texto"]))
    for a in alertas:
        s["alertas_fw"].append(_linha(None, "Firewall", a["em"], f"{a['tipo']}: {a.get('detalhe') or ''}".strip()))
    for v in s.values():
        v.sort(key=lambda x: x["quando"] or "", reverse=True)
    return s


def janela(agora: datetime, manual: bool) -> tuple[str, datetime, datetime]:
    """(dia, desde, ate): o automático fecha às 08:00 do dia; o manual fecha agora."""
    local = agora.astimezone(SP)
    ate = agora if manual else datetime.combine(local.date(), time(HORA), SP)
    return local.date().isoformat(), ate - timedelta(hours=24), ate


async def gerar(db, r, settings, agora: datetime, manual: bool | None = False) -> dict:
    """manual=None (botão "Gerar agora"): antes das 08:00 fecha agora e o das 08:00 substitui; depois, refaz o do dia."""
    if manual is None:
        manual = agora.astimezone(SP).hour < HORA
    dia, desde, ate = janela(agora, manual)
    nomes = {m["id"]: m["nome"] for m in await store.list_mks(db)}
    f = {"recebido_em": {"$gte": desde, "$lt": ate}, "mk_id": {"$in": list(nomes)}, "tipo": {"$in": ["login", "config"]}}
    eventos = [store._utc(d) async for d in db.eventos.find(f).sort("recebido_em", 1)]
    hist = [store._utc(d) async for d in db.seg_hist.find({"em": {"$gte": desde, "$lt": ate}})]
    alertas = [store._utc(d) async for d in db.alertas_fw.find({"visto": False, "fim": None}).sort("em", -1).limit(200)]
    cob = await cobertura.ler(db, r, bool(settings.backup_host), agora)
    ctx = painel.Ctx(settings.sede_redes, settings.ips_publicos_sede, geoip.pais)
    secoes = montar(nomes, eventos, hist, await store.estados_backup(db), cob["mks"], alertas, ctx)
    doc = {"_id": dia, "desde": desde, "ate": ate, "gerado_em": agora, "manual": manual, "secoes": secoes,
           "contagens": {k: len(v) for k, v in secoes.items()}}
    await db.relatorios_diarios.replace_one({"_id": dia}, doc, upsert=True)
    return doc


async def run_relatorio(db, r, settings, now: datetime) -> None:
    """Chamado a cada volta do worker: gera o do dia depois das 08:00 se ainda não há um automático. Nunca levanta."""
    try:
        if now.astimezone(SP).hour < HORA or await r.exists(ESPERA):
            return
        feito = await db.relatorios_diarios.find_one({"_id": now.astimezone(SP).date().isoformat()}, {"manual": 1})
        if feito and not feito.get("manual"):
            return
        await gerar(db, r, settings, now)
    except Exception as e:
        log.warning("relatório diário falhou: %s", type(e).__name__)
        try:  # sem isso o worker tenta (e loga) a cada 30 s
            await r.set(ESPERA, "1", ex=ESPERA_S)
        except Exception:
            pass


async def garantir_indices(db) -> None:
    await db.relatorios_diarios.create_index("gerado_em", name="ttl_gerado_em", expireAfterSeconds=TTL_S)
