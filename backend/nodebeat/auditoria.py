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
    ("POST", "/api/usuarios/{u}/encerrar-sessoes"): "Encerrar sessões",
    ("POST", "/api/mks"): "Cadastrar MK",
    ("PUT", "/api/mks/{id}"): "Editar MK",
    ("PUT", "/api/mks/{id}/desenho"): "Trocar desenho 3D da MK",
    ("DELETE", "/api/mks/{id}"): "Remover MK",
    ("POST", "/api/mks/{id}/reiniciar"): "Reiniciar MK",
    ("PUT", "/api/mks/{id}/ipsec/peers/{peer_id}"): "Trocar peer IPsec",
    ("POST", "/api/mks/{id}/portas/acao"): "Bloquear/limitar porta",
    ("POST", "/api/mks/{id}/backups"): "Pedir backup",
    ("POST", "/api/mks/{id}/backups/permissao"): "Liberar permissão de backup",
    ("POST", "/api/mks/{id}/backups/{dia}/referencia"): "Marcar backup de referência",
    ("POST", "/api/mks/{id}/redes"): "Criar rede",
    ("DELETE", "/api/mks/{id}/redes/{nome}"): "Remover rede",
    ("PUT", "/api/mks/{id}/redes/{nome}/separada"): "Separar rede",
    ("POST", "/api/mks/{id}/portas-liberadas"): "Liberar porta",
    ("DELETE", "/api/mks/{id}/portas-liberadas"): "Remover porta liberada",
    ("POST", "/api/seguranca/verificar"): "Verificar segurança",
    ("POST", "/api/mks/{id}/bloqueios"): "Bloquear IP",
    ("DELETE", "/api/mks/{id}/bloqueios/{ip}"): "Desbloquear IP",
    ("POST", "/api/mks/{id}/correcoes/{chave:path}"): "Corrigir achado",
    ("DELETE", "/api/mks/{id}/correcoes/{chave:path}"): "Desfazer correção",
    ("POST", "/api/mks/{id}/limpar"): "Limpar invasão",
    ("PUT", "/api/mks/{id}/conhecidos"): "Marcar como nosso",
    ("PUT", "/api/mks/{id}/interfaces-vigiadas"): "Escolher interfaces vigiadas",
    ("POST", "/api/mks/{id}/aceitar-certificado"): "Aceitar certificado",
    ("POST", "/api/faixas/atualizar"): "Atualizar faixas",
    ("POST", "/api/mks/{id}/inventario/atualizar"): "Atualizar inventário",
    ("DELETE", "/api/mks/{id}/ips/{ip}"): "Esquecer IP",
    ("PUT", "/api/mks/{id}/mapa/aparelhos/{ip}"): "Editar aparelho do mapa",
    ("PUT", "/api/mks/{id}/mapa/rotulo-porta"): "Rotular porta do mapa",
    ("POST", "/api/equipamentos"): "Cadastrar switch",
    ("PUT", "/api/equipamentos/{id}"): "Editar switch",
    ("DELETE", "/api/equipamentos/{id}"): "Remover switch",
    ("POST", "/api/firewalls"): "Cadastrar firewall",
    ("PUT", "/api/firewalls/{id}"): "Editar firewall",
    ("PUT", "/api/firewalls/{id}/desenho"): "Trocar desenho 3D do firewall",
    ("PUT", "/api/firewalls/{id}/aparelhos/{mac}"): "Apelidar aparelho do firewall",
    ("POST", "/api/firewalls/{id}/alertas/{alerta_id}/reconhecer"): "Reconhecer alerta",
    ("PUT", "/api/firewalls/{id}/alertas/{alerta_id}/responsavel"): "Assumir alerta",
    ("POST", "/api/firewalls/{id}/alertas/{alerta_id}/notas"): "Anotar alerta",
    ("POST", "/api/firewalls/{id}/alertas/{alerta_id}/encerrar"): "Encerrar alerta",
    ("POST", "/api/atendimentos/{origem}/{id}/mover"): "Mover atendimento",
    ("POST", "/api/atendimentos/{origem}/{id}/notas"): "Anotar atendimento",
    ("POST", "/api/relatorios/gerar"): "Gerar relatório diário",
    ("DELETE", "/api/firewalls/{id}"): "Remover firewall",
    ("GET", "/api/mks/{id}/backups/{dia}/{formato}"): "Baixar backup",
}


def rotulo(metodo: str, rota: str) -> str:
    return ROTULOS.get((metodo, rota), f"{metodo} {rota}")


def anexar(mk_id: str | None, mk_nome: str | None, texto: str) -> None:
    lista = detalhes_atuais.get()
    if lista is not None:
        lista.append({"mk_id": mk_id, "mk_nome": mk_nome, "texto": texto})


async def registrar(db, *, usuario: str | None, acao: str, ip: str | None, metodo: str, rota: str, status: int,
                    detalhes: list[dict] = (), mk_id: str | None = None, parametros: dict | None = None) -> None:
    """mk_id: a MK da rota (/api/mks/{id}/...); parametros: os da URL (nunca o corpo da requisição)."""
    await db.auditoria.insert_one({"em": datetime.now(UTC), "usuario": usuario, "ip": ip, "acao": acao,
                                   "metodo": metodo, "rota": rota, "status": status, "ok": status < 400,
                                   "detalhes": list(detalhes), "mk_id": mk_id, "parametros": parametros or {}})


async def listar(db, desde: datetime, *, usuario: str | None = None, mk_id: str | None = None,
                 so_falhas: bool = False, limite: int = 2000) -> list[dict]:
    filtro: dict = {"em": {"$gte": desde}}
    if usuario:
        filtro["usuario"] = usuario
    if mk_id:
        filtro["$or"] = [{"mk_id": mk_id}, {"detalhes.mk_id": mk_id}]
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
