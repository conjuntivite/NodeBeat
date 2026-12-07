"""Trilha de auditoria do NodeBeat: quem fez o quê, quando, de onde e com que resultado."""
from __future__ import annotations

from contextvars import ContextVar
from datetime import UTC, datetime

from nodebeat import store

TTL_S = 365 * 86400
# Fora da auditoria: preferências de tela, a TV pública e o login (que grava o próprio registro).
IGNORADAS = ("/api/auth/login", "/api/auth/tema", "/api/auth/destaque")

# Detalhes que a rota corrente anexou (ex.: _registrar_alteracao); o middleware grava junto.
detalhes_atuais: ContextVar[list[dict] | None] = ContextVar("detalhes_atuais", default=None)

ROTULOS: dict[tuple[str, str], str] = {
    ("POST", "/api/auth/logout"): "Logout",
    ("PUT", "/api/auth/senha"): "Trocar a própria senha",
    ("POST", "/api/usuarios"): "Criar usuário",
    ("PUT", "/api/usuarios/{u}"): "Editar usuário",
    ("DELETE", "/api/usuarios/{u}"): "Remover usuário",
}


def rotulo(metodo: str, rota: str) -> str:
    return ROTULOS.get((metodo, rota), f"{metodo} {rota}")


def anexar(mk_id: str | None, mk_nome: str | None, texto: str) -> None:
    lista = detalhes_atuais.get()
    if lista is not None:
        lista.append({"mk_id": mk_id, "mk_nome": mk_nome, "texto": texto})


async def registrar(db, *, usuario: str | None, acao: str, ip: str | None, metodo: str, rota: str, status: int,
                    detalhes: list[dict] = ()) -> None:
    await db.auditoria.insert_one({"em": datetime.now(UTC), "usuario": usuario, "ip": ip, "acao": acao,
                                   "metodo": metodo, "rota": rota, "status": status, "ok": status < 400,
                                   "detalhes": list(detalhes)})


async def listar(db, desde: datetime, *, usuario: str | None = None, mk_id: str | None = None,
                 so_falhas: bool = False, limite: int = 2000) -> list[dict]:
    filtro: dict = {"em": {"$gte": desde}}
    if usuario:
        filtro["usuario"] = usuario
    if mk_id:
        filtro["detalhes.mk_id"] = mk_id
    if so_falhas:
        filtro["ok"] = False
    cur = db.auditoria.find(filtro).sort([("em", -1), ("_id", -1)]).limit(limite)
    return [store._utc(d) async for d in cur]


async def ultimos_logins(db) -> dict[str, datetime]:
    cur = db.auditoria.aggregate([{"$match": {"acao": "Login"}},
                                  {"$group": {"_id": "$usuario", "em": {"$max": "$em"}}}])
    return {d["_id"]: store._utc(d)["em"] async for d in cur}


async def garantir_indices(db) -> None:
    await db.auditoria.create_index("em", name="ttl_em", expireAfterSeconds=TTL_S)
    await db.auditoria.create_index("usuario", name="usuario")
