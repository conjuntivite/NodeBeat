"""App FastAPI do painel."""
from __future__ import annotations

import asyncio
import ipaddress
import json
import logging
import re
import time
from collections import Counter
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from datetime import time as hora_
from pathlib import Path
from typing import Callable, Literal, TypeVar

from bson import ObjectId
from bson.errors import InvalidId
from fastapi import APIRouter, Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi import Path as Path_
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, field_validator, model_validator
from pymongo.errors import DuplicateKeyError

from nodebeat import alteracoes, atendimentos, classificacao, aparelhos_switch, atacantes_frota, cobertura, relatorio_diario, auditoria, seg_evolucao, backup_mk, backups, redes_mk, ataques, auth, cidade, cli, crypto, eventos, firmware, fw_snmp, geoip, history, inventario, mapa, painel, relatorio, routeros, seguranca, store, switch_painel, tipos, tv as tv_pub, unifi, webhook, worker
from nodebeat.rules import LIMITE, SP, Event, MkRef, _pct

USUARIO_RW = "nodebeat-rw"
T = TypeVar("T")
log = logging.getLogger(__name__)


_na_mk = routeros.na_mk  # o worker usa o mesmo caminho (túnel -> IP público -> porta alternativa)
_MSG_SEM_RW = backups.MSG_SEM_RW


PAINEL_TTL = 120 # s: maior que os 60 s com que a TV do mapa de ataques relê o painel
LIMITE_LEITURA = 5000  # eventos lidos por chamada do feed de ataques
_COOKIE = {"path": "/api", "httponly": True, "secure": True, "samesite": "strict"}


class AssumirIn(BaseModel):
    assumir: bool


class NotaIn(BaseModel):
    texto: str = Field(max_length=500)

    @field_validator("texto")
    @classmethod
    def _texto(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("Escreva a nota")
        return v.strip()


class EncerrarIn(BaseModel):
    motivo: Literal["resolvido", "falso_positivo", "esperado", "outro"]
    nota: str | None = Field(None, max_length=500)

    @model_validator(mode="after")
    def _nota(self):
        self.nota = (self.nota or "").strip() or None
        if self.motivo == "outro" and not self.nota:
            raise ValueError("Diga o motivo na nota")
        return self


class MoverIn(BaseModel):
    coluna: Literal["novo", "atendimento", "finalizado"]
    motivo: Literal["resolvido", "falso_positivo", "esperado", "outro"] | None = None
    nota: str | None = Field(None, max_length=500)

    @model_validator(mode="after")
    def _finalizar(self):
        self.nota = (self.nota or "").strip() or None
        if self.coluna == "finalizado" and not (self.motivo and self.nota):
            raise ValueError("Para finalizar, escolha o motivo e escreva a nota")
        return self


MAX_SENHA = 256  # teto antes do hash: senha gigante faria o argon2 gastar CPU à toa


class LoginIn(BaseModel):
    usuario: str = Field(max_length=64)  # o usuário digitado vai para a auditoria: sem limite, encheria o disco
    senha: str = Field(max_length=MAX_SENHA)


class TemaIn(BaseModel):
    tema: Literal["claro", "escuro"]


class DestaqueIn(BaseModel):
    # mesmas ids de frontend/lib/theme/destaques.dart; sem vermelho, que se confunde com os alertas
    destaque: Literal["grafite", "ciano", "indigo", "violeta"]


class SenhaIn(BaseModel):
    atual: str = Field(max_length=MAX_SENHA)
    nova: str = Field(min_length=cli.MIN_SENHA, max_length=MAX_SENHA)


class UsuarioIn(BaseModel):
    usuario: str = Field(min_length=1)
    senha: str = Field(min_length=cli.MIN_SENHA, max_length=MAX_SENHA)
    admin: bool = False

    @field_validator("usuario")
    @classmethod
    def _norm(cls, v: str) -> str:
        v = v.strip().lower()
        if not v:
            raise ValueError("vazio")
        return v


class UsuarioPatch(BaseModel):
    senha: str | None = Field(default=None, min_length=cli.MIN_SENHA, max_length=MAX_SENHA)
    admin: bool | None = None


class PeerIn(BaseModel):
    endereco: str

    @field_validator("endereco")
    @classmethod
    def _publico(cls, v: str) -> str:
        try:
            ok = ipaddress.IPv4Address(v.strip()).is_global
        except ValueError:
            ok = False
        if not ok:
            raise ValueError("Use um IPv4 público")
        return v.strip()


class _Falha(Exception):
    """Erro da MK já registrado; vira 502 com {"detalhe"} na rota."""

    def __init__(self, detalhe: str):
        self.detalhe = detalhe


def _ip_publico(v: str) -> str:
    try:
        ip = ipaddress.IPv4Address(v.strip())
    except ValueError:
        raise ValueError("Use um IPv4 público")
    if not ip.is_global:
        raise ValueError("Use um IPv4 público")
    return str(ip)


class RedeIn(BaseModel):
    nome: str = Field(max_length=20)
    cidr: str = Field(max_length=18)
    modo: str = Field(max_length=10)
    interface: str = Field(max_length=64)
    vlan_id: int | None = None
    separada: bool = False


class SeparadaIn(BaseModel):
    separada: bool


class AcaoPortaIn(BaseModel):
    acao: str = Field(pattern="^(bloquear|desbloquear|limitar|deslimitar)$")
    ids: list[str] = Field(min_length=1, max_length=8)
    impressao: list[str] = Field(min_length=1, max_length=8)
    ip: str | None = None

    @field_validator("ip")
    @classmethod
    def _ip(cls, v: str | None) -> str | None:
        return None if v is None else _ip_publico(v)


class PortaIn(BaseModel):
    protocolo: str = Field(pattern="^(tcp|udp|ambos)$")
    porta_externa: int = Field(ge=1, le=65535)
    ip_interno: str
    porta_interna: int | None = Field(default=None, ge=1, le=65535)
    descricao: str = Field(pattern=r"^[A-Za-z0-9 ._-]{1,40}$")
    so_de: str | None = None  # IP externo único que pode acessar (empresa de monitoramento no DVR)

    @field_validator("so_de")
    @classmethod
    def _so_de(cls, v: str | None) -> str | None:
        return None if v is None or not v.strip() else _ip_publico(v)

    @field_validator("ip_interno")
    @classmethod
    def _privado(cls, v: str) -> str:
        try:
            ok = ipaddress.IPv4Address(v.strip()).is_private
        except ValueError:
            ok = False
        if not ok:
            raise ValueError("Use um IPv4 privado")
        return v.strip()


class MkIn(BaseModel):
    nome: str = Field(min_length=1, max_length=80)
    ip_tunel: str = ""  # vazio quando sem_ipsec
    ip_publico: str = ""  # vazio = MK sem IP público (ex.: na rede da sede, acessada pelo IP interno)
    sem_ipsec: bool = False  # MK sem VPN: o NodeBeat acessa pelo IP público (guardado também como ip_tunel)
    interna: bool = False  # MK na rede da sede: acesso pelo IP interno (em ip_tunel), sem IPsec nem IP público
    usuario: str = Field(min_length=1)
    senha: str = ""
    senha_rw: str = ""  # senha do usuário nodebeat-rw (alterações); vazio = não mexe
    remover_rw: bool = False
    provedor_manual: str = Field("", max_length=60)  # vazio = o da base de ASN pelo IP público

    @field_validator("provedor_manual")
    @classmethod
    def _provedor(cls, v: str) -> str:
        return v.strip()

    @field_validator("nome", "usuario")
    @classmethod
    def _nome(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("nome vazio")
        return v

    @field_validator("ip_tunel", "ip_publico")
    @classmethod
    def _ip(cls, v: str, info) -> str:
        if not v:
            return v  # o handler exige: ip_tunel com IPsec, ip_publico sem IPsec
        ip = ipaddress.IPv4Address(v)  # ValueError -> 422
        if info.field_name == "ip_tunel":  # faixa privada (ou redes extra) é checada no handler, que tem o settings
            ok = not (ip.is_loopback or ip.is_link_local or ip.is_unspecified or ip.is_multicast)
        else:
            ok = ip.is_global
        if not ok:
            raise ValueError("faixa de IP inválida")
        return v


class AparelhoIn(BaseModel):
    apelido: str | None = Field(None, max_length=60)
    vigiar: bool | None = None
    e_switch: bool | None = None


TIPOS_EQ = {"switch"}


class EquipamentoIn(BaseModel):
    tipo: str
    nome: str = Field(min_length=1, max_length=80)
    ip: str
    local: str
    community: str | None = None


class EquipamentoPut(BaseModel):
    nome: str | None = Field(default=None, max_length=80)
    ip: str | None = None
    community: str | None = None


class DesenhoIn(BaseModel):
    desenho: Literal["predio", "escola", "casa", "barracao", "sede", "condominio"]
    letreiro: str | None = Field(None, max_length=24)  # None mantém o gravado; "" volta ao nome

    @field_validator("letreiro")
    @classmethod
    def _letreiro(cls, v: str | None) -> str | None:
        if v is None:
            return v
        v = v.strip()
        if len(v) > 24 or any(ord(c) < 32 or ord(c) == 127 for c in v):
            raise ValueError("Letreiro inválido")
        return v


class FirewallIn(BaseModel):
    nome: str = Field(min_length=1, max_length=80)
    ip: ipaddress.IPv4Address
    community: str = ""
    api_usuario: str = Field("", max_length=80)
    api_senha: str = ""
    api_porta: int | None = Field(None, ge=1, le=65535)  # HTTPS da gerência; ausente = mantém (padrão 443)
    remover_api: bool = False


class ApelidoIn(BaseModel):
    apelido: str | None = Field(None, max_length=40)


class RotuloPortaIn(BaseModel):
    porta: str = Field(min_length=1, max_length=100)
    rotulo: str | None = Field(None, max_length=40)


class VerificarIn(BaseModel):
    mk_id: str | None = None


class BloqueioIn(BaseModel):
    ips: list[str] = Field(min_length=1, max_length=500)
    confirmar_winbox: bool = False


class LimparIn(BaseModel):
    chaves: list[str]


class ConhecidoIn(BaseModel):
    tipo: str = Field(min_length=1)
    alvo: str | None = None
    nosso: bool


_espera = time.sleep  # o limpar espera 5 s antes de reler (trocado nos testes)
_MSG_POLICY = "Rode de novo o script 'permitir alterações' nesta MK"
_MSG_FTP = ("Para apagar arquivo o nodebeat-rw precisa das policies ftp e sensitive (.backup). No terminal da MK: "
            "/user group set nodebeat-rw policy=read,write,api,policy,ftp,sensitive")
_MSG_WINBOX = "Esse IP já entrou pelo Winbox com sucesso. É você?"
_ORDEM_SEG = {"invadida": 0, "exposta": 1, "desconhecido": 2, "ok": 3}


class _Falha502(Exception):
    """Falha da MK numa escrita de segurança: vira 502 {"detalhe"} (texto já seguro para mostrar)."""


def _motivo(ip: str, protegidos: set[str]) -> str | None:
    try:
        v4 = ipaddress.ip_address(ip).version == 4
    except ValueError:
        v4 = False
    return seguranca.motivo_recusa(ip, protegidos) if v4 else "IP inválido"  # a address-list é IPv4


def _bloquear(api, protegidos: set[str], ips: list[str], comentario: str) -> tuple[list[str], list[str], list[dict]]:
    """Filtra pelos protegidos ANTES de bloquear (seguranca.bloquear não confere); (aceitos, novos, recusados)."""
    ips = list(dict.fromkeys(ips))
    recusados = [{"ip": ip, "motivo": m} for ip in ips if (m := _motivo(ip, protegidos))]
    ok = [ip for ip in ips if not _motivo(ip, protegidos)]
    return ok, (seguranca.bloquear(api, ok, comentario) if ok else []), recusados


class VigiadasIn(BaseModel):
    interfaces: list[str]

    @field_validator("interfaces")
    @classmethod
    def _ifaces(cls, v: list[str]) -> list[str]:
        if not all(v):
            raise ValueError("nome vazio")
        return list(dict.fromkeys(v))


FORA = {"offline", "vpn_caiu", "erro_acesso"}


def _alertas(mk: dict, st: dict) -> list[str]:
    out = []
    for campo, rotulo in (("cpu", "CPU alta"), ("mem", "Memória alta")):
        if (st.get(campo) or 0) > LIMITE:
            out.append(f"{rotulo} ({_pct(st[campo])}%)")
    ifaces = st.get("ifaces") or {}
    out += [f"Interface {n} caída" for n in mk.get("interfaces_vigiadas") or [] if ifaces.get(n) is False]
    return out


_MSG_422 = {"nome": "Campo obrigatório", "usuario": "Campo obrigatório", "senha": "Campo obrigatório",
            "nova": "Mínimo de 12 caracteres",
            "ip_tunel": "Use o IP privado do túnel",
            "ip_tunel_repetido": "Já existe uma MK com esse IP do túnel", "ip_publico": "Use o IP público fixo",
            "endereco": "Use um IPv4 público", "ip_interno": "Use um IPv4 privado",
            "descricao": "Descrição: 1 a 40 caracteres, só letras sem acento, números, espaço, . _ -",
            "porta_externa": "Porta de 1 a 65535", "porta_interna": "Porta de 1 a 65535",
            "protocolo": "Use tcp, udp ou ambos"}


async def ler_eventos_painel(db, agora: datetime, periodo: str) -> list[dict]:
    """Só a janela que `painel.montar` usa + os marcos do resto dos 30 dias: mesmo resultado que ler os 30 dias."""
    desde = painel.janela(agora, periodo)
    antes = await store.primeiros_eventos(db, agora - timedelta(days=30), desde)
    return painel.marcos(antes) + await store.listar_eventos_periodo(db, desde)


@asynccontextmanager
async def _vida(app: FastAPI):
    # geoip leva ~3 s para carregar: em segundo plano, sem segurar o boot nem a 1.ª consulta do painel
    app.state.geoip = asyncio.create_task(asyncio.to_thread(geoip.precarregar))
    yield


def _hora(dt: datetime) -> str:
    """dd/mm/aaaa hh:mm no horário de Brasília (o Mongo pode devolver sem fuso: é UTC)."""
    return (dt if dt.tzinfo else dt.replace(tzinfo=UTC)).astimezone(SP).strftime("%d/%m/%Y %H:%M")


def _periodo(horas: int) -> str:
    return f"últimas {horas} h" if horas < 48 else f"últimos {horas // 24} dias"


def _nome_pais(ip: str) -> str | None:
    p = geoip.pais(ip)
    return p.nome if p else None


def _json_ou_none(bruto: str | None) -> dict | None:
    """Valor do Redis que o worker grava; corrompido vira None em vez de erro 500."""
    try:
        d = json.loads(bruto) if bruto else None
    except ValueError:
        return None
    return d if isinstance(d, dict) else None


def create_app(db, r, settings) -> FastAPI:
    app = FastAPI(lifespan=_vida)
    app.state.db, app.state.r, app.state.settings = db, r, settings

    @app.exception_handler(_Falha502)
    async def _falha502(request: Request, exc: _Falha502) -> JSONResponse:
        return JSONResponse({"detalhe": exc.args[0]}, status_code=502)

    @app.exception_handler(RequestValidationError)
    async def _invalida(request: Request, exc: RequestValidationError) -> JSONResponse:
        # Só loc + texto fixo: nunca "input"/"ctx" (eco do corpo vazaria a senha).
        detail = [{"loc": list(e["loc"]),
                   "msg": _MSG_422["nova"] if e["type"] == "string_too_short" and e["loc"][-1] == "senha"
                   else _MSG_422.get(str(e["loc"][-1]), "Valor inválido")} for e in exc.errors()]
        return JSONResponse({"detail": detail}, status_code=422)

    async def _auditar(**kw) -> None:
        try:
            await auditoria.registrar(db, **kw)
        except Exception as e:  # a auditoria nunca derruba a resposta
            log.warning("auditoria: %s", type(e).__name__)

    async def _dono(token: str | None) -> str | None:
        """Mesmo critério do auth.current_user: sessão fora de sess_u (antiga) não conta."""
        u = await r.get(f"sess:{token}") if token else None
        return u if u and await r.sismember(f"sess_u:{u}", token) else None

    @app.middleware("http")
    async def _trilha(request: Request, call_next):
        caminho, metodo = request.url.path, request.method
        if not caminho.startswith("/api/") or caminho.startswith("/api/tv") or caminho in auditoria.IGNORADAS:
            return await call_next(request)
        token_sess = request.cookies.get(auth.COOKIE)
        escrita = metodo in ("POST", "PUT", "PATCH", "DELETE")
        usuario = await _dono(token_sess) if escrita else None  # antes: o logout apaga a sessão
        lista: list[dict] = []
        marca = auditoria.detalhes_atuais.set(lista)
        status = 500
        try:
            resp = await call_next(request)
            status = resp.status_code
            return resp
        finally:
            auditoria.detalhes_atuais.reset(marca)
            if not escrita and lista:  # GET só grava com detalhe; ler a sessão antes seria 1 Redis por atualização
                usuario = await _dono(token_sess)
            if usuario and (escrita or lista):
                rota_obj = request.scope.get("route")
                rota = getattr(rota_obj, "path", caminho)
                params = dict(request.scope.get("path_params") or {})
                await _auditar(usuario=usuario, acao=auditoria.rotulo(metodo, rota),
                               ip=request.client.host if request.client else None, metodo=metodo, rota=rota,
                               status=status, detalhes=lista, parametros=params,
                               mk_id=params.get("id") if rota.startswith("/api/mks/{id}") else None)

    @app.post("/api/auth/login", status_code=204)
    async def login(body: LoginIn, request: Request) -> Response:
        quem, ip = body.usuario.strip().lower(), request.client.host if request.client else None
        reg = {"usuario": quem, "ip": ip, "metodo": "POST", "rota": "/api/auth/login"}
        try:
            token = await auth.login(db, r, body.usuario, body.senha)
        except auth.TooManyAttempts:
            await _auditar(acao="Login bloqueado", status=429, **reg)
            raise HTTPException(429, "Muitas tentativas; aguarde 15 minutos")
        except auth.LoginFailed:
            await _auditar(acao="Login falhou", status=401, **reg)
            raise HTTPException(401, "Usuário ou senha inválidos")
        await _auditar(acao="Login", status=204, **reg)
        resp = Response(status_code=204)
        resp.set_cookie(auth.COOKIE, token, max_age=auth.SESSAO_TTL, **_COOKIE)
        return resp

    @app.post("/api/auth/logout", status_code=204)
    async def logout(request: Request) -> Response:
        token = request.cookies.get(auth.COOKIE)
        if token:
            usuario = await r.get(f"sess:{token}")
            await r.delete(f"sess:{token}")
            if usuario:
                await r.srem(f"sess_u:{usuario}", token)
        resp = Response(status_code=204)
        resp.delete_cookie(auth.COOKIE, **_COOKIE)
        return resp

    @app.get("/api/auth/me")
    async def me(user: dict = Depends(auth.current_user)) -> dict:
        return {k: user[k] for k in ("usuario", "admin", "tema", "destaque")}

    @app.put("/api/auth/tema", status_code=204)
    async def tema(body: TemaIn, user: dict = Depends(auth.current_user)) -> Response:
        await store.atualizar_user(db, user["usuario"], {"tema": body.tema})
        return Response(status_code=204)

    @app.put("/api/auth/destaque", status_code=204)
    async def destaque(body: DestaqueIn, user: dict = Depends(auth.current_user)) -> Response:
        await store.atualizar_user(db, user["usuario"], {"destaque": body.destaque})
        return Response(status_code=204)

    @app.put("/api/auth/senha", status_code=204)
    async def trocar_senha(body: SenhaIn, user: dict = Depends(auth.current_user)) -> Response:
        u = await store.get_user(db, user["usuario"])
        if not u:
            raise HTTPException(401, "Não autenticado")
        if not await asyncio.to_thread(auth.verify_password, u["senha_hash"], body.atual):
            raise HTTPException(400, "Senha atual incorreta")
        h = await asyncio.to_thread(auth.hash_password, body.nova)
        await store.atualizar_user(db, user["usuario"], {"senha_hash": h})
        await auth.encerrar_sessoes(r, user["usuario"], manter=user["token"])
        return Response(status_code=204)

    @app.get("/api/usuarios")
    async def listar_usuarios(_: dict = Depends(auth.admin_user)) -> list[dict]:
        logins = await auditoria.ultimos_logins(db)
        out = []
        for u in await store.listar_users(db):
            tokens = await r.smembers(f"sess_u:{u['usuario']}")
            vivas = sum([await r.exists(f"sess:{t}") for t in tokens])  # o conjunto guarda tokens já expirados
            out.append({**u, "ultimo_login": logins.get(u["usuario"]), "sessoes": vivas})
        return out

    @app.post("/api/usuarios/{u}/encerrar-sessoes", status_code=204)
    async def encerrar_sessoes(u: str, me: dict = Depends(auth.admin_user)) -> Response:
        u = u.strip().lower()
        if not await store.get_user(db, u):
            raise HTTPException(404, "Usuário não encontrado")
        await auth.encerrar_sessoes(r, u, manter=me["token"] if u == me["usuario"] else None)
        return Response(status_code=204)

    async def _auditoria(horas: int, usuario: str | None, mk: str | None, falhas: bool, limite: int = 2000):
        linhas = await auditoria.listar(db, datetime.now(UTC) - timedelta(hours=horas), usuario=usuario, mk_id=mk,
                                        so_falhas=falhas, limite=limite + 1)
        nomes = {m["id"]: m["nome"] for m in await store.list_mks(db)}  # MK apagada fica só com o id
        for l in linhas:
            l["mk_nome"] = nomes.get(l.get("mk_id"))
        return linhas[:limite], len(linhas) > limite

    @app.get("/api/auditoria")
    async def ler_auditoria(horas: int = Query(168, ge=1, le=2160), usuario: str | None = Query(None, max_length=64),
                            mk: str | None = Query(None, max_length=64), falhas: bool = False,
                            _: dict = Depends(auth.admin_user)) -> dict:
        linhas, truncado = await _auditoria(horas, usuario, mk, falhas)
        return {"linhas": linhas, "truncado": truncado}

    @app.get("/api/auditoria.{formato}")
    async def exportar_auditoria(formato: str = Path_(pattern="^(csv|pdf)$"), horas: int = Query(168, ge=1, le=2160),
                                 usuario: str | None = Query(None, max_length=64),
                                 mk: str | None = Query(None, max_length=64), falhas: bool = False,
                                 _: dict = Depends(auth.admin_user)) -> Response:
        linhas, _t = await _auditoria(horas, usuario, mk, falhas)

        def mk_e_texto(l):
            d = l.get("detalhes") or []
            nomes = {x["mk_nome"] for x in d if x.get("mk_nome")} | ({l["mk_nome"]} if l.get("mk_nome") else set())
            return ", ".join(sorted(nomes)), " | ".join(x["texto"] for x in d)
        tab = [[_hora(l["em"]), l.get("usuario") or "", l.get("acao") or "", "ok" if l.get("ok") else "falhou",
                *mk_e_texto(l), l.get("ip") or ""] for l in linhas]
        return await _arquivo(formato, "auditoria", "Auditoria do NodeBeat", _periodo(horas),
                              ["Quando", "Usuário", "Ação", "Resultado", "MK", "Detalhe", "IP"], tab)

    @app.post("/api/usuarios", status_code=201)
    async def criar_usuario(body: UsuarioIn, _: dict = Depends(auth.admin_user)) -> dict:
        h = await asyncio.to_thread(auth.hash_password, body.senha)
        try:
            await store.insert_user(db, body.usuario, h, admin=body.admin)
        except DuplicateKeyError:
            raise HTTPException(409, "Usuário já existe")
        return {"usuario": body.usuario}

    async def _alvo_com_travas(u: str, eu: str, perde_admin: bool) -> dict:
        alvo = await store.get_user(db, u)
        if not alvo:
            raise HTTPException(404, "Usuário não encontrado")
        if perde_admin and u == eu:
            raise HTTPException(409, "Você não pode remover nem rebaixar a si mesmo")
        if perde_admin and alvo.get("admin", True) and await store.contar_admins(db) <= 1:
            raise HTTPException(409, "Precisa haver ao menos um admin")
        return alvo

    @app.put("/api/usuarios/{u}", status_code=204)
    async def editar_usuario(u: str, body: UsuarioPatch, me: dict = Depends(auth.admin_user)) -> Response:
        u = u.strip().lower()
        await _alvo_com_travas(u, me["usuario"], body.admin is False)
        campos = {}
        if body.admin is not None:
            campos["admin"] = body.admin
        if body.senha is not None:
            campos["senha_hash"] = await asyncio.to_thread(auth.hash_password, body.senha)
        if campos:
            await store.atualizar_user(db, u, campos)
        if body.senha is not None:
            await auth.encerrar_sessoes(r, u, manter=me["token"] if u == me["usuario"] else None)
        return Response(status_code=204)

    @app.delete("/api/usuarios/{u}", status_code=204)
    async def apagar_usuario(u: str, me: dict = Depends(auth.admin_user)) -> Response:
        u = u.strip().lower()
        await _alvo_com_travas(u, me["usuario"], True)
        await store.apagar_user(db, u)
        await auth.encerrar_sessoes(r, u)
        return Response(status_code=204)

    mks = APIRouter(prefix="/api", dependencies=[Depends(auth.current_user)])

    async def _achar(id: str) -> dict:
        mk = await store.get_mk(db, id)
        if not mk:
            raise HTTPException(404, "MK não encontrada")
        return mk

    def _provedor(mk: dict) -> str | None:
        return mk.get("provedor_manual") or (geoip.provedor(mk["ip_publico"]) if mk.get("ip_publico") else None)

    async def _nome_livre(nome: str, ignorar: str | None = None) -> None:
        # ponytail: varre a coleção (dezenas de MKs); índice único com collation se crescer
        if any(m["nome"].casefold() == nome.casefold() and m["id"] != ignorar for m in await store.list_mks(db)):
            raise HTTPException(409, "Já existe uma MK com esse nome")

    async def _tunel_livre(ip: str, ignorar: str | None = None) -> None:
        if any(m["ip_tunel"] == ip and m["id"] != ignorar for m in await store.list_mks(db)):
            raise HTTPException(422, [{"loc": ["body", "ip_tunel"], "msg": _MSG_422["ip_tunel_repetido"]}])

    @mks.get("/status")
    async def status() -> dict:
        estados = await history.load_states(r)
        resumo = {"no_ar": 0, "com_alerta": 0, "fora": 0}
        bk = await store.estados_backup(db)
        linhas = []
        for mk in await store.list_mks(db):
            st = estados.get(mk["id"])
            s = st["status"] if st else "aguardando"
            vig = mk.get("interfaces_vigiadas") or []
            alertas = _alertas(mk, st) if s == "no_ar" else []
            resumo["fora"] += s in FORA
            resumo["no_ar"] += s == "no_ar" and not alertas
            resumo["com_alerta"] += bool(alertas)
            ifaces = (st or {}).get("ifaces") or {}
            linhas.append(({"id": mk["id"], "nome": mk["nome"], "status": s, "desde": (st or {}).get("desde"),
                            "cpu": (st or {}).get("cpu"), "mem": (st or {}).get("mem"),
                            "uptime": (st or {}).get("uptime"), "ifaces_ok": sum(ifaces.get(n) is True for n in vig),
                            "ifaces_total": len(vig), "alertas": alertas, "versao": (st or {}).get("versao"),
                            "provedor": _provedor(mk),
                            "backup_falhou": (bk.get(mk["id"]) or {}).get("situacao") in ("falhou", "sem_permissao")},
                           s in FORA))
        linhas.sort(key=lambda x: (not x[1], not x[0]["alertas"], x[0]["nome"].casefold()))
        eng = await r.get("engine")
        return {"resumo": resumo, "fila_pendente": await webhook.pending_count(r),
                "sede_ok": not (eng and json.loads(eng).get("frozen")),
                "dados_ok": bool(await r.exists("worker:vivo")), "mks": [x[0] for x in linhas],
                "alertas_fw": await store.contar_alertas_abertos(db),
                "atendimentos": await atendimentos.contar_abertos(db)}

    extras = [ipaddress.ip_network(n) for n in settings.redes_tunel_extra]

    def _senha_rw(mk: dict) -> str:
        if not mk.get("senha_rw_cifrada"):
            raise HTTPException(409, _MSG_SEM_RW)
        return crypto.decrypt(mk["senha_rw_cifrada"], settings.secret_key)

    def _tunel_ok(body: MkIn) -> dict:
        """Campos a gravar; sem IPsec o IP de acesso (ip_tunel) é o público."""
        campos = body.model_dump(exclude={"senha", "senha_rw", "remover_rw"})
        if body.interna:
            if not body.ip_tunel or not ipaddress.IPv4Address(body.ip_tunel).is_private:
                raise HTTPException(422, [{"loc": ["body", "ip_tunel"], "msg": "Use o IP interno (privado) da MK"}])
            return campos | {"ip_publico": "", "sem_ipsec": False}
        if body.sem_ipsec:
            if not body.ip_publico:
                raise HTTPException(422, [{"loc": ["body", "ip_publico"], "msg": "Campo obrigatório"}])
            return campos | {"ip_tunel": body.ip_publico}
        if not body.ip_tunel:
            raise HTTPException(422, [{"loc": ["body", "ip_tunel"], "msg": "Campo obrigatório"}])
        ip = ipaddress.IPv4Address(body.ip_tunel)
        if not (ip.is_private or any(ip in n for n in extras)):
            raise HTTPException(422, [{"loc": ["body", "ip_tunel"], "msg": _MSG_422["ip_tunel"]}])
        return campos

    @mks.post("/mks", status_code=201)
    async def criar(body: MkIn) -> dict:
        campos = _tunel_ok(body)
        if not body.senha:
            raise HTTPException(422, [{"loc": ["body", "senha"], "msg": "Campo obrigatório"}])
        await _nome_livre(body.nome)
        await _tunel_livre(campos["ip_tunel"])
        doc = campos | {
            "senha_cifrada": crypto.encrypt(body.senha, settings.secret_key),
            "cert_sha256": None, "interfaces_vigiadas": []}
        if body.senha_rw:
            doc["senha_rw_cifrada"] = crypto.encrypt(body.senha_rw, settings.secret_key)
        return {"id": await store.insert_mk(db, doc)}

    @mks.get("/mks/{id}")
    async def obter(id: str) -> dict:
        mk = achado = await _achar(id)
        tem_rw, provedor = bool(mk.get("senha_rw_cifrada")), _provedor(mk)
        mk = {k: v for k, v in mk.items() if k in ("id", "nome", "ip_tunel", "ip_publico", "usuario", "sem_ipsec", "interna",
                                                   "interfaces_vigiadas", "cert_sha256", "provedor_manual")}
        mk["tem_rw"], mk["provedor"] = tem_rw, provedor
        mk.setdefault("provedor_manual", "")
        mk["desenho"], mk["letreiro"] = cidade.desenho_mk(achado), achado.get("letreiro") or ""
        mk["estado"] = (await history.load_states(r)).get(id)
        rb = (mk["estado"] or {}).get("rb")
        mk["ficha"] = None if not rb else {
            "modelo": rb.get("modelo"), "serie": rb.get("serie"), "routeros": rb.get("versao"),
            "atualizacao": firmware.atualizacao_routeros(rb.get("versao"), await firmware.ultimas(r)),
            "firmware": rb.get("firmware"), "firmware_novo": firmware.firmware_novo(rb.get("firmware"), rb.get("upgrade"))}
        return mk

    @mks.put("/mks/{id}", status_code=204)
    async def alterar(id: str, body: MkIn) -> Response:
        campos = _tunel_ok(body)
        antigo = await _achar(id)
        await _nome_livre(body.nome, id)
        await _tunel_livre(campos["ip_tunel"], id)
        if body.senha:
            campos["senha_cifrada"] = crypto.encrypt(body.senha, settings.secret_key)
        if body.senha_rw:
            campos["senha_rw_cifrada"] = crypto.encrypt(body.senha_rw, settings.secret_key)
        if campos["ip_tunel"] != antigo["ip_tunel"]:
            campos["cert_sha256"] = None  # outro aparelho: o pin antigo não vale
        remover = ("senha_rw_cifrada",) if body.remover_rw and not body.senha_rw else ()
        await store.update_mk(db, id, campos, remover)
        return Response(status_code=204)

    async def _trocar_desenho(equip: dict, atual: str, body: DesenhoIn, user: dict, gravar) -> Response:
        campos: dict = {"desenho": body.desenho}
        detalhe = f"Desenho da cidade 3D: {atual} → {body.desenho} por {user['usuario']}"
        if body.letreiro is not None:
            campos["letreiro"] = body.letreiro
            if body.letreiro != (equip.get("letreiro") or ""):
                detalhe += f'; letreiro "{body.letreiro}"'
        await gravar(campos)
        await _registrar_alteracao(equip, detalhe)
        return Response(status_code=204)

    @mks.put("/mks/{id}/desenho", status_code=204)
    async def trocar_desenho_mk(id: str, body: DesenhoIn, user: dict = Depends(auth.admin_user)) -> Response:
        mk = await _achar(id)
        return await _trocar_desenho(mk, cidade.desenho_mk(mk), body, user, lambda c: store.update_mk(db, id, c))

    @mks.delete("/mks/{id}", status_code=204)
    async def apagar(id: str) -> Response:
        await _achar(id)
        await store.delete_mk(db, id)
        await store.apagar_inventario(db, id)
        await store.apagar_eventos(db, id)
        await history.delete_mk(r, id)
        return Response(status_code=204)

    @mks.get("/mks/{id}/interfaces")
    async def interfaces(id: str):
        mk = await _achar(id)
        try:
            senha = crypto.decrypt(mk["senha_cifrada"], settings.secret_key)
            rows = await asyncio.to_thread(routeros.list_interfaces, mk["ip_tunel"], mk["usuario"], senha,
                                           mk.get("cert_sha256"))
        except routeros.RouterOsError as e:
            return JSONResponse({"detalhe": e.detalhe}, status_code=502)
        except Exception:  # nunca ecoar str(e): pode conter segredo
            return JSONResponse({"detalhe": "Resposta inesperada da API"}, status_code=502)
        return [{"nome": n, "running": run} for n, run in rows]

    @mks.post("/mks/{id}/reiniciar")
    async def reiniciar(id: str, user: dict = Depends(auth.current_user)):
        mk = await _achar(id)

        try:
            senha = crypto.decrypt(mk["senha_cifrada"], settings.secret_key)
            _, via = await _na_mk(mk, lambda host, **kw: routeros.reboot(
                host, mk["usuario"], senha, mk.get("cert_sha256"), **kw))
        except routeros.RouterOsError as e:
            return JSONResponse({"detalhe": e.detalhe}, status_code=502)
        except Exception:  # nunca ecoar str(e): pode conter segredo
            return JSONResponse({"detalhe": "Resposta inesperada da API"}, status_code=502)
        await r.set(worker.REINICIO + id, user["usuario"], ex=worker.JANELA_REINICIO)
        detalhe = f"Solicitado por {user['usuario']}" + (" pelo IP público" if via == "publico" else "")
        await history.record(r, Event("reinicio", "reinicio", MkRef(id, mk["nome"]), detalhe,
                                      datetime.now(UTC), None, None))
        return {"via": via}

    async def _arquivo(formato: str, nome: str, titulo: str, subtitulo: str, colunas: list[str], linhas: list[list]):
        if formato == "csv":
            corpo, tipo = relatorio.csv_bytes(colunas, linhas), "text/csv; charset=utf-8"
        else:  # PDF de 30 dias pode ter milhares de linhas: fora do event loop
            corpo, tipo = await asyncio.to_thread(relatorio.pdf_bytes, titulo, subtitulo, colunas, linhas), "application/pdf"
        return Response(corpo, media_type=tipo, headers={"Content-Disposition": f'attachment; filename="{nome}.{formato}"'})

    async def _registrar_alteracao(mk: dict, detalhe: str) -> None:
        await history.record(r, Event("alteracao", "alteracao", MkRef(mk["id"], mk["nome"]), detalhe,
                                      datetime.now(UTC), None, None))
        auditoria.anexar(mk["id"], mk["nome"], detalhe)

    @mks.get("/mks/{id}/ipsec/peers")
    async def ipsec_peers(id: str):
        mk = await _achar(id)
        try:
            senha = crypto.decrypt(mk["senha_cifrada"], settings.secret_key)
            peers, via = await _na_mk(mk, lambda host, **kw: routeros.sessao(
                host, mk["usuario"], senha, mk.get("cert_sha256"), alteracoes.ler_peers, **kw))
        except routeros.RouterOsError as e:
            return JSONResponse({"detalhe": e.detalhe}, status_code=502)
        except Exception:  # nunca ecoar str(e): pode conter segredo
            return JSONResponse({"detalhe": "Resposta inesperada da API"}, status_code=502)
        return {"peers": peers, "via": via}

    @mks.put("/mks/{id}/ipsec/peers/{peer_id}")
    async def trocar_peer(id: str, peer_id: str, body: PeerIn, user: dict = Depends(auth.current_user)):
        mk = await _achar(id)
        if mk.get("sem_ipsec") or mk.get("interna"):
            raise HTTPException(409, "MK sem IPsec")
        senha = _senha_rw(mk)
        escreveu = []
        try:
            res, via = await _na_mk(mk, lambda host, **kw: routeros.sessao(
                host, USUARIO_RW, senha, mk.get("cert_sha256"),
                lambda api: alteracoes.trocar_peer(api, peer_id, body.endereco, lambda: escreveu.append(1)),
                **kw), publico_primeiro=True)
        except KeyError:
            raise HTTPException(404, "Peer não encontrado na MK")
        except ValueError:
            raise HTTPException(422, "O peer já está com esse endereço")
        except routeros.RouterOsError as e:
            if escreveu:
                await _registrar_alteracao(mk, f"Falhou: {e.detalhe}")
            return JSONResponse({"detalhe": e.detalhe}, status_code=502)
        except Exception:  # nunca ecoar str(e): pode conter segredo
            if escreveu:
                await _registrar_alteracao(mk, "Falhou: resposta inesperada da API")
            return JSONResponse({"detalhe": "Resposta inesperada da API"}, status_code=502)
        nome = res.get("nome") or peer_id
        await _registrar_alteracao(mk, f"Peer IPsec {nome}: {res['antigo']} → {res['novo']}, por {user['usuario']}"
                                   + (" pelo IP público" if via == "publico" else "")
                                   + ("" if res["confirmado"] else " (não confirmado)")
                                   + (f" (policy {', '.join(res['policies_erro'])} não atualizada)"
                                      if res["policies_erro"] else ""))
        return res | {"via": via}

    @mks.get("/mks/{id}/portas")
    async def portas_mk(id: str):
        """Card único: todas as regras dst-nat e os serviços, lidos ao vivo com o usuário monitor."""
        mk = await _achar(id)
        try:
            senha = crypto.decrypt(mk["senha_cifrada"], settings.secret_key)
            res, via = await _na_mk(mk, lambda host, **kw: routeros.sessao(
                host, mk["usuario"], senha, mk.get("cert_sha256"), alteracoes.ler_portas, **kw))
        except routeros.RouterOsError as e:
            return JSONResponse({"detalhe": e.detalhe}, status_code=502)
        except Exception:  # nunca ecoar str(e): pode conter segredo
            return JSONResponse({"detalhe": "Resposta inesperada da API"}, status_code=502)
        return res | {"via": via}

    _FEITO = {"bloquear": "bloqueada", "desbloquear": "desbloqueada", "limitar": "limitada a {ip}",
              "deslimitar": "aberta de novo para todos"}

    @mks.post("/mks/{id}/portas/acao")
    async def acao_porta(id: str, body: AcaoPortaIn, user: dict = Depends(auth.current_user)):
        mk = await _achar(id)
        if body.acao == "limitar" and not body.ip:
            raise HTTPException(422, "Informe o IP externo que pode acessar")
        senha = _senha_rw(mk)
        escreveu = []
        try:
            n, via = await _na_mk(mk, lambda host, **kw: routeros.sessao(
                host, USUARIO_RW, senha, mk.get("cert_sha256"),
                lambda api: alteracoes.aplicar(api, body.acao, body.ids, body.impressao, body.ip,
                                               lambda: escreveu.append(1)), encoding="latin-1", **kw))
        except alteracoes.RegraMudou as e:
            raise HTTPException(409, str(e))
        except ValueError as e:
            raise HTTPException(422, str(e))
        except routeros.RouterOsError as e:
            if escreveu:
                await _registrar_alteracao(mk, f"Falhou: {e.detalhe}")
            return JSONResponse({"detalhe": e.detalhe}, status_code=502)
        except Exception:  # nunca ecoar str(e): pode conter segredo
            if escreveu:
                await _registrar_alteracao(mk, "Falhou: resposta inesperada da API")
            return JSONResponse({"detalhe": "Resposta inesperada da API"}, status_code=502)
        porta = body.impressao[0].split("|")
        await _registrar_alteracao(mk, f"Porta {porta[1]} → {porta[2]} {_FEITO[body.acao].format(ip=body.ip)}, "
                                   f"por {user['usuario']}" + (" pelo túnel" if via == "tunel" else " pelo IP público"))
        return {"regras": n, "via": via}

    async def _na_mk_rw(mk: dict, usar, rotulo: str):
        """Roda usar(api, ao_escrever) com o nodebeat-rw; ValueError→422, MK→502 (com histórico se já escreveu)."""
        senha = _senha_rw(mk)
        escreveu = []
        try:
            return await _na_mk(mk, lambda host, **kw: routeros.sessao(
                host, USUARIO_RW, senha, mk.get("cert_sha256"), lambda api: usar(api, lambda: escreveu.append(1)),
                **kw))
        except ValueError as e:
            raise HTTPException(422, str(e))
        except routeros.RouterOsError as e:
            if escreveu:
                await _registrar_alteracao(mk, f"Falhou ({rotulo}): {e.detalhe}")
            raise _Falha(e.detalhe)
        except Exception:  # nunca ecoar str(e): pode conter segredo
            if escreveu:
                await _registrar_alteracao(mk, f"Falhou ({rotulo}): resposta inesperada da API")
            raise _Falha("Resposta inesperada da API")

    def _nome_rede(nome: str) -> None:
        if not redes_mk.NOME.match(nome):
            raise HTTPException(422, "Nome de rede inválido")

    def _via_txt(via: str) -> str:
        return " pelo túnel" if via == "tunel" else " pelo IP público"

    _DIA = re.compile(r"^\d{4}-\d{2}-\d{2}$")

    def _dia_ok(dia: str) -> None:
        if not _DIA.match(dia):
            raise HTTPException(422, "Dia inválido")

    @mks.get("/mks/{id}/backups")
    async def backups_da_mk(id: str) -> dict:
        mk = await _achar(id)
        e = (await store.estados_backup(db)).get(id) or {}
        agora = datetime.now(UTC)
        return {"situacao": e.get("situacao"), "motivo": e.get("motivo"), "ultimo_ok": e.get("ultimo_ok"),
                "proximo": backups.proxima(agora).isoformat(),
                "backups": [{"dia": b["dia"], "em": b["em"], "tamanhos": b["tamanhos"], "manual": b.get("manual", False),
                             "referencia": b.get("referencia", False)}
                            for b in await backups.listar(db, mk["id"])],
                "admin_pode_adicionar_test": e.get("situacao") == "sem_permissao",
                "em_andamento": bool(await r.exists(f"backup:lock:{mk['id']}", f"backup:pedido:{mk['id']}"))}

    @mks.get("/mks/{id}/backups/{dia}/mudancas")
    async def mudancas_backup(id: str, dia: str, contra: str = Query("anterior", pattern="^(anterior|referencia)$"),
                              _: dict = Depends(auth.admin_user)) -> dict:
        mk = await _achar(id)
        _dia_ok(dia)
        lista = await backups.listar(db, mk["id"])
        if dia not in [b["dia"] for b in lista]:
            raise HTTPException(404, "Backup não encontrado")
        if contra == "referencia":
            base = next((b["dia"] for b in lista if b.get("referencia")), None)
            if base is None:
                raise HTTPException(409, "Nenhuma referência marcada")
        else:
            base = next((b["dia"] for b in lista if b["dia"] < dia), None)
        if base is None or base == dia:
            return {"anterior": base, "linhas": []}
        raiz, ler = Path(settings.backup_dir), backups.ler
        antes = ler(raiz, settings.secret_key, mk["id"], base, "rsc").decode("utf-8", "replace")
        depois = ler(raiz, settings.secret_key, mk["id"], dia, "rsc").decode("utf-8", "replace")
        return {"anterior": base, "linhas": backups.mudancas(antes, depois)}

    @mks.post("/mks/{id}/backups/{dia}/referencia", status_code=204)
    async def marcar_referencia(id: str, dia: str, user: dict = Depends(auth.admin_user)) -> Response:
        mk = await _achar(id)
        _dia_ok(dia)
        if not await backups.marcar_referencia(db, mk["id"], dia):
            raise HTTPException(404, "Backup não encontrado")
        await _registrar_alteracao(mk, f"Backup de {dia} marcado como referência, por {user['usuario']}")
        return Response(status_code=204)

    @mks.get("/mks/{id}/backups/{dia}/{formato}")
    async def baixar_backup(id: str, dia: str, formato: str, user: dict = Depends(auth.admin_user)) -> Response:
        mk = await _achar(id)
        _dia_ok(dia)
        if formato not in backups.NOMES:
            raise HTTPException(422, "Formato inválido: backup ou rsc")
        try:
            dados = backups.ler(Path(settings.backup_dir), settings.secret_key, mk["id"], dia, formato)
        except FileNotFoundError:
            raise HTTPException(404, "Backup não encontrado") from None
        await _registrar_alteracao(mk, f"Backup de {dia} (.{formato}) baixado por {user['usuario']}")
        nome = re.sub(r"[^A-Za-z0-9_-]+", "_", mk["nome"]).strip("_") or "mk"
        return Response(dados, media_type="application/octet-stream" if formato == "backup" else "text/plain",
                        headers={"Content-Disposition": f'attachment; filename="{nome}-{dia}.{formato}"'})

    _backups_rodando: set[asyncio.Task] = set()  # referência forte: o loop só guarda weakref das tasks

    @mks.post("/mks/{id}/backups", status_code=202)
    async def backup_agora(id: str, user: dict = Depends(auth.admin_user)) -> dict:
        """Responde na hora e roda em segundo plano: o backup pode passar do tempo do nginx (60 s)."""
        mk = await _achar(id)
        pedido = f"backup:pedido:{mk['id']}"  # em andamento já na resposta: a tarefa ainda não pegou a trava
        await r.set(pedido, "1", ex=backups.TRAVA_S)

        async def rodar():
            try:
                situacao = await backups.fazer_backup(db, r, settings, mk, datetime.now(UTC), manual=True)
                if situacao == "em_andamento":
                    return
                e = (await store.estados_backup(db)).get(mk["id"]) or {}
                await _registrar_alteracao(mk, f"Backup pedido por {user['usuario']}: "
                                               + ("feito" if situacao == "ok" else e.get("motivo") or situacao))
            except Exception as e:  # nunca ecoar str(e): pode conter segredo
                log.warning("backup pedido de %s falhou: %s", mk["id"], type(e).__name__)
            finally:
                await r.delete(pedido)
        tarefa = asyncio.create_task(rodar())
        _backups_rodando.add(tarefa)
        tarefa.add_done_callback(_backups_rodando.discard)
        return {"situacao": "em_andamento"}

    @mks.post("/mks/{id}/backups/permissao", status_code=204)
    async def permitir_backup(id: str, user: dict = Depends(auth.admin_user)) -> Response:
        mk = await _achar(id)
        try:
            await _na_mk_rw(mk, lambda api, ao: backup_mk.adicionar_test(api, ao), "permissão do backup")
        except _Falha as e:
            return JSONResponse({"detalhe": e.detalhe}, status_code=502)
        await _registrar_alteracao(mk, f"Permissão test adicionada ao grupo nodebeat-rw (backup) por {user['usuario']}")
        return Response(status_code=204)

    @mks.get("/mks/{id}/redes")
    async def redes_da_mk(id: str):
        """Interfaces para criar rede e as redes que o NodeBeat já criou, lidas ao vivo com o usuário monitor."""
        mk = await _achar(id)
        try:
            senha = crypto.decrypt(mk["senha_cifrada"], settings.secret_key)
            res, via = await _na_mk(mk, lambda host, **kw: routeros.sessao(
                host, mk["usuario"], senha, mk.get("cert_sha256"), redes_mk.ler_opcoes, **kw))
        except routeros.RouterOsError as e:
            return JSONResponse({"detalhe": e.detalhe}, status_code=502)
        except Exception:
            return JSONResponse({"detalhe": "Resposta inesperada da API"}, status_code=502)
        return res | {"via": via}

    @mks.post("/mks/{id}/redes", status_code=201)
    async def criar_rede(id: str, body: RedeIn, user: dict = Depends(auth.current_user)):
        mk = await _achar(id)
        # a rede nova passa pelo túnel: não pode sobrepor rede de túnel de outra MK nem da sede
        nomes = {m["id"]: m["nome"] for m in await store.list_mks(db)}
        bloqueadas = [(nomes.get(i["mk_id"], "outra MK"), x["rede"]) for i in await store.listar_inventarios(db)
                      if i["mk_id"] != id and i["mk_id"] in nomes for x in i.get("redes", []) if x.get("tunel")]
        bloqueadas += [("Sede", s) for s in settings.sede_redes]
        try:
            res, via = await _na_mk_rw(mk, lambda api, esc: redes_mk.criar_rede(api, body.model_dump(), bloqueadas, esc),
                                       f"criar rede {body.nome}")
        except _Falha as f:
            return JSONResponse({"detalhe": f.detalhe}, status_code=502)
        sep = "separada das outras" if body.separada else "se enxergam com as outras"
        await _registrar_alteracao(mk, f"Rede {body.nome} ({body.cidr}) criada em {res['interface']}, {sep}, "
                                   f"por {user['usuario']}" + _via_txt(via))
        return res | {"via": via}

    @mks.delete("/mks/{id}/redes/{nome}")
    async def remover_rede(id: str, nome: str, user: dict = Depends(auth.current_user)):
        mk = await _achar(id)
        _nome_rede(nome)
        try:
            n, via = await _na_mk_rw(mk, lambda api, esc: (esc(), redes_mk.remover_rede(api, nome))[1],
                                     f"remover rede {nome}")
        except _Falha as f:
            return JSONResponse({"detalhe": f.detalhe}, status_code=502)
        await _registrar_alteracao(mk, f"Rede {nome} removida ({n} itens), por {user['usuario']}" + _via_txt(via))
        return {"itens": n, "via": via}

    @mks.put("/mks/{id}/redes/{nome}/separada")
    async def separar_rede(id: str, nome: str, body: SeparadaIn, user: dict = Depends(auth.current_user)):
        mk = await _achar(id)
        _nome_rede(nome)
        try:
            _, via = await _na_mk_rw(mk, lambda api, esc: (esc(), redes_mk.separar(api, nome, body.separada))[1],
                                     f"separar rede {nome}")
        except _Falha as f:
            return JSONResponse({"detalhe": f.detalhe}, status_code=502)
        estado = "separada das outras redes" if body.separada else "agora se enxergam com as outras redes"
        await _registrar_alteracao(mk, f"Rede {nome}: {estado}, por {user['usuario']}" + _via_txt(via))
        return {"separada": body.separada, "via": via}

    @mks.get("/mks/{id}/portas-liberadas")
    async def portas_liberadas(id: str):
        mk = await _achar(id)
        try:
            senha = crypto.decrypt(mk["senha_cifrada"], settings.secret_key)
            lista, via = await _na_mk(mk, lambda host, **kw: routeros.sessao(
                host, mk["usuario"], senha, mk.get("cert_sha256"), alteracoes.ler_liberacoes, **kw))
        except routeros.RouterOsError as e:
            return JSONResponse({"detalhe": e.detalhe}, status_code=502)
        except Exception:  # nunca ecoar str(e): pode conter segredo
            return JSONResponse({"detalhe": "Resposta inesperada da API"}, status_code=502)
        return {"liberacoes": lista, "via": via}

    @mks.post("/mks/{id}/portas-liberadas", status_code=201)
    async def liberar_porta(id: str, body: PortaIn, user: dict = Depends(auth.current_user)):
        mk = await _achar(id)
        senha = _senha_rw(mk)
        inv = await _inv(id)
        avisos = ["Se não abrir, confira o filtro forward da MK"]
        if any(x.get("ip") == body.ip_interno for x in inv["redes"]):
            raise HTTPException(422, "IP é da própria MK")
        redes = [ipaddress.ip_network(x["rede"]) for x in inv["redes"] if x.get("origem") != "ipsec"]
        if not redes or inv["desatualizado"]:
            avisos.insert(0, "Inventário desatualizado: confira o IP")
        elif not any(ipaddress.ip_address(body.ip_interno) in n for n in redes):
            raise HTTPException(422, "IP fora das redes da MK")
        pedido = body.model_dump() | {"porta_interna": body.porta_interna or body.porta_externa}
        reservadas = {8729, routeros.PORTA_API_ALT, 8291, 18291}
        escreveu = []
        try:
            res, via = await _na_mk(mk, lambda host, **kw: routeros.sessao(
                host, USUARIO_RW, senha, mk.get("cert_sha256"),
                lambda api: alteracoes.liberar_porta(api, pedido, mk.get("ip_publico"), reservadas,
                                                     lambda: escreveu.append(1)), **kw))
        except ValueError as e:
            raise HTTPException(422, str(e))
        except routeros.RouterOsError as e:
            if escreveu:
                await _registrar_alteracao(mk, f"Falhou: {e.detalhe}")
            return JSONResponse({"detalhe": e.detalhe}, status_code=502)
        except Exception:  # nunca ecoar str(e): pode conter segredo
            if escreveu:
                await _registrar_alteracao(mk, "Falhou: resposta inesperada da API")
            return JSONResponse({"detalhe": "Resposta inesperada da API"}, status_code=502)
        proto = "tcp+udp" if body.protocolo == "ambos" else body.protocolo
        await _registrar_alteracao(mk, f"Porta {proto} {body.porta_externa} → {body.ip_interno}:"
                                   f"{pedido['porta_interna']} liberada ({body.descricao})"
                                   + (f" só para {body.so_de}" if body.so_de else "") + f", por {user['usuario']}"
                                   + (" pelo túnel" if via == "tunel" else " pelo IP público"))
        return res | {"via": via, "avisos": avisos}

    @mks.delete("/mks/{id}/portas-liberadas", status_code=204)
    async def remover_porta(id: str, descricao: str = Query(pattern=r"^[A-Za-z0-9 ._-]{1,40}$"),
                            user: dict = Depends(auth.current_user)) -> Response:
        mk = await _achar(id)
        senha = _senha_rw(mk)
        escreveu = []
        try:
            n, via = await _na_mk(mk, lambda host, **kw: routeros.sessao(
                host, USUARIO_RW, senha, mk.get("cert_sha256"),
                lambda api: alteracoes.remover_porta(api, descricao, lambda: escreveu.append(1)), **kw))
        except routeros.RouterOsError as e:
            if escreveu:
                await _registrar_alteracao(mk, f"Falhou: {e.detalhe}")
            return JSONResponse({"detalhe": e.detalhe}, status_code=502)
        except Exception:  # nunca ecoar str(e): pode conter segredo
            if escreveu:
                await _registrar_alteracao(mk, "Falhou: resposta inesperada da API")
            return JSONResponse({"detalhe": "Resposta inesperada da API"}, status_code=502)
        if not n:
            raise HTTPException(404, "Liberação não encontrada na MK")
        await _registrar_alteracao(mk, f"Porta liberada ({descricao}) removida, por {user['usuario']}"
                                   + (" pelo IP público" if via == "publico" else ""))
        return Response(status_code=204)

    # --- Segurança: leitura para todo logado; toda escrita só admin, com o nodebeat-rw ---

    async def _seg_atualizar(mk: dict) -> None:
        try:
            await worker.verificar_mk(db, r, settings, mk, datetime.now(UTC))
        except Exception as e:  # a escrita já deu certo; o seg: se acerta na próxima vigilância
            log.warning("mk %s: segurança: %s", mk["id"], type(e).__name__)

    async def _rw(mk: dict, usar: Callable) -> tuple:
        """usar(api) numa sessão nodebeat-rw; devolve (resultado, caminho) com o host/porta que funcionou."""
        senha, caminho, entrou = _senha_rw(mk), {}, []

        def usar_uma_vez(api):
            entrou.append(1)
            return usar(api)

        def chamar(host, **kw):
            if entrou:  # caiu no meio da escrita: refazer por outro caminho perderia os anteriores
                raise routeros.RouterOsError("A conexão caiu no meio da alteração; confira a MK antes de repetir")
            caminho.update(host=host, kw=kw)
            return routeros.sessao(host, USUARIO_RW, senha, mk.get("cert_sha256"), usar_uma_vez, **kw)
        try:
            res, _ = await _na_mk(mk, chamar)
        except HTTPException:
            raise
        except ValueError as e:  # recusa do seguranca (duas WANs, revert pendente, sem desfazer): texto próprio
            raise HTTPException(409, str(e))
        except routeros.RouterOsError as e:
            raise _Falha502(e.detalhe)
        except Exception as e:  # nunca ecoar str(e): pode conter segredo
            log.warning("mk %s: escrita de segurança: %s", mk["id"], type(e).__name__)
            raise _Falha502("Resposta inesperada da API")
        return res, caminho

    async def _contexto_seg(id: str) -> tuple[list[dict], int]:
        return (await store.get_conhecidos(db, id),
                await store.contar_menos2(db, id, datetime.now(UTC) - timedelta(days=30)))

    async def _logins_externos(id: str) -> list[dict]:
        """campos dos logins de fora aceitos nos últimos 30 dias (o mesmo critério no bloqueio e no limpar)."""
        ctx = painel.Ctx(settings.sede_redes, settings.ips_publicos_sede)
        evs = await store.listar_eventos_periodo(db, datetime.now(UTC) - timedelta(days=30), id)
        return [ev["campos"] for ev in evs if painel.categoria(ev, ctx) == ("acesso", "login_externo_ok")]

    @mks.get("/seguranca")
    async def lista_seguranca() -> list[dict]:
        out = []
        for mk in await store.list_mks(db):
            s = await history.ler_seguranca(r, mk["id"]) or {}
            out.append({"mk_id": mk["id"], "nome": mk["nome"], "estado": s.get("estado", "desconhecido"),
                        "resumo": [a["titulo"] for a in s.get("achados", [])], "pendencias": s.get("pendencias", []),
                        "verificado_em": s.get("verificado_em"), "erro": s.get("erro")})
        out.sort(key=lambda x: (_ORDEM_SEG.get(x["estado"], 2), x["nome"].casefold()))
        return out

    @mks.post("/seguranca/verificar")
    async def verificar_seguranca(body: VerificarIn, _: dict = Depends(auth.admin_user)) -> list[dict]:
        if body.mk_id:
            await worker.verificar_mk(db, r, settings, await _achar(body.mk_id), datetime.now(UTC))
        else:
            await worker.run_seguranca(db, r, settings, datetime.now(UTC))
        return await lista_seguranca()

    def _relatorio_out(d: dict) -> dict:
        d = store._utc(d) | {"dia": d["_id"]}
        return {k: v.isoformat() if isinstance(v, datetime) else v for k, v in d.items()} | {
            "rotulos": relatorio_diario.SECOES}

    _DIA_REL = Path_(pattern=r"^\d{4}-\d{2}-\d{2}$")

    @mks.get("/relatorios")
    async def listar_relatorios() -> list[dict]:
        """Os últimos 60 relatórios diários, só com as contagens (o detalhe vem por dia)."""
        return [{"dia": d["_id"], "gerado_em": store._utc(d)["gerado_em"].isoformat(), "manual": d.get("manual", False),
                 "contagens": d.get("contagens", {})}
                async for d in db.relatorios_diarios.find({}, {"secoes": 0}).sort("_id", -1).limit(60)]

    @mks.get("/relatorios/{dia}.{formato}")
    async def exportar_relatorio(dia: str = _DIA_REL, formato: str = Path_(pattern="^(csv|pdf)$")) -> Response:
        d = await db.relatorios_diarios.find_one({"_id": dia})
        if not d:
            raise HTTPException(404, "Relatório não encontrado")
        linhas = [[rotulo, x["nome"], x["detalhe"], _hora(datetime.fromisoformat(x["quando"])) if x["quando"] else None]
                  for k, rotulo in relatorio_diario.SECOES.items() for x in d["secoes"].get(k, [])]
        de, ate = store._utc(d)["desde"], store._utc(d)["ate"]
        return await _arquivo(
            formato, f"relatorio-diario-{dia}", f"Relatório diário · {dia[8:]}/{dia[5:7]}/{dia[:4]}",
            f"de {_hora(de)} a {_hora(ate)} · {len(linhas)} itens · gerado em {_hora(store._utc(d)['gerado_em'])}",
            ["Seção", "MK", "Detalhe", "Quando"], linhas)

    @mks.get("/relatorios/{dia}")
    async def ver_relatorio(dia: str = _DIA_REL) -> dict:
        d = await db.relatorios_diarios.find_one({"_id": dia})
        if not d:
            raise HTTPException(404, "Relatório não encontrado")
        return _relatorio_out(d)

    @mks.post("/relatorios/gerar")
    async def gerar_relatorio(_: dict = Depends(auth.admin_user)) -> dict:
        """Antes das 08:00: o de hoje com as últimas 24 h (o das 08:00 o substitui). Depois: refaz o do dia."""
        return _relatorio_out(await relatorio_diario.gerar(db, r, settings, datetime.now(UTC), manual=None))

    @mks.get("/cobertura")
    async def ver_cobertura() -> dict:
        """O que o NodeBeat está vendo de cada MK: conexão, syslog, segurança, usuário rw e backup."""
        return await cobertura.ler(db, r, bool(settings.backup_host), datetime.now(UTC))

    @mks.get("/seguranca/evolucao")
    async def seguranca_evolucao(dias: int = Query(30, ge=7, le=90)) -> dict:
        hoje = datetime.now(SP).date()
        desde = datetime.combine(hoje - timedelta(days=dias - 1), hora_(), SP)
        ids = [m["id"] for m in await store.list_mks(db)]
        linhas = []
        for mk_id in ids:  # o estado com que cada MK entra no período
            antes = await db.seg_hist.find_one({"mk_id": mk_id, "em": {"$lt": desde}}, sort=[("em", -1)])
            if antes:
                linhas.append(store._utc(antes))
        linhas += [store._utc(d) async for d in db.seg_hist.find({"em": {"$gte": desde}})]
        linhas.sort(key=lambda d: d["em"])
        return {"dias": seg_evolucao.por_dia(linhas, ids, hoje, dias)}

    _atacantes_cache: dict = {}  # horas -> (instante, resposta)

    async def _atacantes(horas: int) -> dict:
        if horas not in (24, 168):
            raise HTTPException(422, "Período deve ser 24 ou 168 horas")
        if (c := _atacantes_cache.get(horas)) and time.monotonic() - c[0] < PAINEL_TTL:
            return c[1]
        desde = datetime.now(UTC) - timedelta(hours=horas)
        mks_ = await store.list_mks(db)
        nomes = {m["id"]: m["nome"] for m in mks_}
        clientes = frozenset(m["ip_publico"] for m in mks_ if m.get("ip_publico"))
        botnet = frozenset(await db.ataques_sonicwall.distinct("ip", {"tipo": "botnet", "quando": {"$gte": desde}}))
        evs = [store._utc(d) async for d in db.eventos.find(
            {"recebido_em": {"$gte": desde}, "mk_id": {"$in": list(nomes)}, "tipo": {"$in": ["login_falha", "erro", "login"]}},
            {"mk_id": 1, "tipo": 1, "campos": 1, "mensagem": 1, "recebido_em": 1, "severidade": 1}).sort("recebido_em", 1)]
        linhas, total = await asyncio.to_thread(  # 7 dias = ~150 mil eventos: fora do event loop
            atacantes_frota.agrupar, evs, nomes, painel.Ctx(settings.sede_redes, settings.ips_publicos_sede),
            ips_clientes=clientes, ips_botnet=botnet)
        sede = {d["_id"]: d["n"] async for d in db.ataques_sonicwall.aggregate([
            {"$match": {"quando": {"$gte": desde}, "ip": {"$in": [x["ip"] for x in linhas]}}},
            {"$group": {"_id": "$ip", "n": {"$sum": "$n"}}}])}
        for x in linhas:
            x["sede"] = sede.get(x["ip"], 0)
        res = {"linhas": linhas, "truncado": total > len(linhas), "total": total, "horas": horas}
        _atacantes_cache[horas] = (time.monotonic(), res)
        return res

    @mks.get("/seguranca/atacantes")
    async def seguranca_atacantes(horas: int = 24) -> dict:
        """IPs da internet que tentaram entrar nas MKs, um por linha, juntando todas as MKs."""
        return await _atacantes(horas)

    @mks.get("/seguranca/atacantes.{formato}")
    async def exportar_atacantes(formato: Literal["csv", "pdf"], horas: int = 24) -> Response:
        d = await _atacantes(horas)
        linhas = [[x["ip"], x["pais_nome"], x["provedor"], ", ".join(m["nome"] for m in x["mks"]), x["tentativas"],
                   "sim" if x["entrou"] else "não", ", ".join(x["usuarios"]), ", ".join(x["vias"]), x["sede"],
                   _hora(datetime.fromisoformat(x["ultimo"]))] for x in d["linhas"]]
        return await _arquivo(
            formato, f"atacantes-frota-{datetime.now(SP):%Y-%m-%d}", "Atacantes da frota",
            f"{_periodo(horas)} · {len(linhas)} IPs · gerado em {_hora(datetime.now(UTC))}",
            ["IP", "País", "Provedor", "MKs", "Tentativas", "Entrou", "Usuários", "Serviços", "Sede", "Último"], linhas)

    @mks.get("/mks/{id}/seguranca/linha-do-tempo")
    async def seguranca_linha_do_tempo(id: str) -> list[dict]:
        await _achar(id)
        return [store._utc(d) async for d in db.seg_hist.find({"mk_id": id}).sort("em", -1).limit(200)]

    @mks.get("/mks/{id}/seguranca")
    async def seguranca_mk(id: str) -> dict:
        mk = await _achar(id)
        s = await history.ler_seguranca(r, id) or {"estado": "desconhecido", "achados": [], "pendencias": [],
                                                   "verificado_em": None, "erro": None}
        s.setdefault("bloqueados", [])
        for a in s["achados"]:
            a.setdefault("comandos", [])
        # achado é sempre problema vivo; o que dá para desfazer é o corrigido que sumiu da leitura
        vivos = {a["chave"] for a in s["achados"]}
        s["corrigidas"] = [{"chave": c} for c in await store.get_anteriores(db, id) if c not in vivos]
        evs = await store.listar_eventos_periodo(db, datetime.now(UTC) - timedelta(hours=24), id)
        s["atacantes"], _ = ataques.agrupar(evs, {id: mk["nome"]},
                                            painel.Ctx(settings.sede_redes, settings.ips_publicos_sede))
        return s

    @mks.post("/mks/{id}/bloqueios")
    async def bloquear_ips(id: str, body: BloqueioIn, user: dict = Depends(auth.admin_user)):
        mk = await _achar(id)
        _senha_rw(mk)
        winbox = {c["ip"] for c in await _logins_externos(id) if c.get("via") == "winbox"}
        if not body.confirmar_winbox and winbox & set(body.ips):
            return JSONResponse({"detalhe": _MSG_WINBOX}, status_code=409)

        def usar(api):
            prot = seguranca.protegidos(seguranca.ler(api), settings, mk.get("ip_publico"))
            return _bloquear(api, prot, body.ips, f"NodeBeat ({user['usuario']})")
        (ok, novos, recusados), _ = await _rw(mk, usar)
        if novos:
            await _registrar_alteracao(mk, f"Bloqueado {', '.join(novos)}, por {user['usuario']}")
        await _seg_atualizar(mk)
        return {"bloqueados": ok, "recusados": recusados}

    @mks.delete("/mks/{id}/bloqueios/{ip}", status_code=204)
    async def desbloquear_ip(id: str, ip: str, user: dict = Depends(auth.admin_user)) -> Response:
        mk = await _achar(id)
        achou, _ = await _rw(mk, lambda api: seguranca.desbloquear(api, ip))
        if not achou:
            raise HTTPException(404, "IP não está bloqueado nesta MK")
        await _registrar_alteracao(mk, f"Desbloqueado {ip}, por {user['usuario']}")
        await _seg_atualizar(mk)
        return Response(status_code=204)

    @mks.post("/mks/{id}/correcoes/{chave:path}")  # :path: o alvo de arquivo tem "/"
    async def aplicar_correcao(id: str, chave: str, user: dict = Depends(auth.admin_user)) -> dict:
        mk = await _achar(id)
        conhecidos, menos2 = await _contexto_seg(id)

        def usar(api):
            leitura = seguranca.ler(api)
            diag = seguranca.diagnosticar(leitura, conhecidos, menos2, mk.get("ip_publico"), mk["usuario"])
            achado = next((a for a in diag["achados"] if a["chave"] == chave), None)
            if achado is None:
                raise HTTPException(404, "Achado não encontrado na MK")
            if not achado["corrigivel"]:
                raise HTTPException(409, achado["nota"] or "Esse achado não tem correção automática")
            if achado["tipo"] in ("usuario", "chave_ssh") and not diag["rw_policy"]:
                raise HTTPException(409, _MSG_POLICY)
            if achado["tipo"] == "arquivo_export" and not (
                    diag["rw_ftp"] and (diag["rw_sensitive"] or not chave.endswith(".backup"))):
                raise HTTPException(409, _MSG_FTP)
            return achado, seguranca.aplicar(api, achado, leitura, mk["usuario"])["anterior"]
        (achado, anterior), caminho = await _rw(mk, usar)
        await store.marcar_limpos(db, id, [chave], user["usuario"], datetime.now(UTC))  # se voltar, é reinvasão
        if achado["tipo"] not in seguranca.SEM_DESFAZER:
            await store.set_anterior(db, id, chave, anterior)
        revert = None
        if achado["tipo"] in seguranca.REDE:  # desarma por uma sessão nova, pelo mesmo caminho da correção
            try:
                await asyncio.to_thread(routeros.sessao, caminho["host"], USUARIO_RW, _senha_rw(mk), mk.get("cert_sha256"),
                                        lambda api: seguranca.desarmar_revert(api, chave), **caminho["kw"])
                revert = "desarmado"
            except Exception as e:  # não voltou a falar com a MK: ela desfaz sozinha em 5 min
                log.warning("mk %s: desarmar revert: %s", id, type(e).__name__)
                revert = "pendente"
        feito = (f"Removido usuário {achado['alvo']}" if achado["tipo"] == "usuario"
                 else f"Correção {chave} aplicada") + f", por {user['usuario']}"
        await _registrar_alteracao(mk, feito + (" (desfaz sozinha em 5 min)" if revert == "pendente" else ""))
        await _seg_atualizar(mk)
        return {"ok": True, "revert": revert}

    @mks.delete("/mks/{id}/correcoes/{chave:path}", status_code=204)
    async def desfazer_correcao(id: str, chave: str, user: dict = Depends(auth.admin_user)) -> Response:
        mk = await _achar(id)
        if (tipo := chave.split(":", 1)[0]) in seguranca.SEM_DESFAZER:
            raise HTTPException(409, f"{tipo} não tem desfazer")
        anterior = await store.get_anterior(db, id, chave)
        if anterior is None:
            raise HTTPException(409, "Nada a desfazer: essa correção não foi aplicada pelo NodeBeat")

        def usar(api):
            seguranca.desfazer(api, chave, anterior)
            if chave.split(":", 1)[0] in seguranca.REDE:  # senão o revert armado recusa um novo aplicar por 5 min
                seguranca.desarmar_revert(api, chave)
        await _rw(mk, usar)
        await store.set_anterior(db, id, chave, None)
        await store.desmarcar_limpo(db, id, chave)  # voltou de propósito: não é reinvasão
        await _registrar_alteracao(mk, f"Correção {chave} desfeita, por {user['usuario']}")
        await _seg_atualizar(mk)
        return Response(status_code=204)

    @mks.post("/mks/{id}/limpar")
    async def limpar_invasao(id: str, body: LimparIn, user: dict = Depends(auth.admin_user)) -> dict:
        mk = await _achar(id)
        conhecidos, menos2 = await _contexto_seg(id)
        logins = await _logins_externos(id)
        # quem entrou pelo Winbox pode ser o operador: nunca bloqueia calado, a tela pede confirmação
        winbox = list(dict.fromkeys(c["ip"] for c in logins if c.get("via") == "winbox"))
        entraram = [c["ip"] for c in logins if c["ip"] not in winbox]
        marcadas = set(body.chaves)

        def usar(api):
            leitura = seguranca.ler(api)
            diag = seguranca.diagnosticar(leitura, conhecidos, menos2, mk.get("ip_publico"), mk["usuario"])
            res = seguranca.limpar(api, [a for a in diag["achados"] if a["chave"] in marcadas], leitura, conhecidos,
                                   menos2, mk.get("ip_publico"), espera=_espera, leitor=mk["usuario"])
            res["bloqueados"], res["recusados"], res["pedem_confirmacao"] = [], [], winbox
            try:  # uma falha aqui não pode perder os anteriores do que já foi limpo
                prot = seguranca.protegidos(leitura, settings, mk.get("ip_publico"))
                res["pedem_confirmacao"] = [ip for ip in winbox if not _motivo(ip, prot)]
                _, res["bloqueados"], res["recusados"] = _bloquear(api, prot, entraram, f"NodeBeat ({user['usuario']})")
            except Exception as e:
                log.warning("mk %s: bloqueio na limpeza: %s", id, type(e).__name__)
                res["falhas"].append({"chave": "bloqueio", "detalhe": "Não consegui bloquear os IPs que entraram"})
            return res
        res, _ = await _rw(mk, usar)
        await store.marcar_limpos(db, id, res["feitos"], user["usuario"], datetime.now(UTC))  # se voltar, é reinvasão
        for chave, anterior in res["anteriores"].items():
            if chave.split(":", 1)[0] not in seguranca.SEM_DESFAZER:
                await store.set_anterior(db, id, chave, anterior)
        n, volta = len(res["feitos"]), res["voltaram"]
        texto = f"Limpeza de invasão: {n} {'item' if n == 1 else 'itens'}"
        if volta is None:
            texto += ", não foi possível reler"
        elif volta:
            texto += f", {len(volta)} {'voltou' if len(volta) == 1 else 'voltaram'} ({', '.join(volta)})"
        if falhas := [f for f in res["falhas"] if f["chave"] != "releitura"]:  # a releitura já foi dita acima
            texto += f", {len(falhas)} falha(s)"
        await _registrar_alteracao(mk, texto + f", por {user['usuario']}")
        if res["bloqueados"]:
            await _registrar_alteracao(mk, f"Bloqueado {', '.join(res['bloqueados'])}, por {user['usuario']}")
        await _seg_atualizar(mk)
        return res

    @mks.put("/mks/{id}/conhecidos", status_code=204)
    async def marcar_conhecido(id: str, body: ConhecidoIn, user: dict = Depends(auth.admin_user)) -> Response:
        mk = await _achar(id)
        await store.set_conhecido(db, id, body.tipo, body.alvo, body.nosso)
        item = f"{body.tipo} {body.alvo}" if body.alvo else body.tipo
        await _registrar_alteracao(mk, f"{'Marcado' if body.nosso else 'Desmarcado'} como nosso: {item}, "
                                       f"por {user['usuario']}")
        await _seg_atualizar(mk)
        return Response(status_code=204)

    @mks.put("/mks/{id}/interfaces-vigiadas", status_code=204)
    async def vigiar(id: str, body: VigiadasIn) -> Response:
        await _achar(id)
        await store.update_mk(db, id, {"interfaces_vigiadas": body.interfaces})
        return Response(status_code=204)

    @mks.post("/mks/{id}/aceitar-certificado", status_code=204)
    async def aceitar(id: str) -> Response:
        await _achar(id)
        await store.set_cert(db, id, None)
        return Response(status_code=204)

    @mks.get("/mks/{id}/historico")
    async def historico(id: str) -> list[dict]:
        await _achar(id)
        return await history.history(r, id)

    _VAZIO = {"lido_em": None, "erro": None, "redes": [], "pools": [], "nat": [], "servicos": []}

    async def _inv(id: str) -> dict:
        """Inventário da MK (campos da API) ou vazio; sempre com 'desatualizado'."""
        inv = await store.get_inventario(db, id) or {}
        out = {k: inv.get(k, v) for k, v in _VAZIO.items()}
        out["desatualizado"] = inventario.desatualizado(out["lido_em"], datetime.now(UTC))
        return out

    @mks.get("/faixas")
    async def faixas() -> dict:
        invs = {i["mk_id"]: i for i in await store.listar_inventarios(db)}
        agora = datetime.now(UTC)
        linhas = []
        for mk in sorted(await store.list_mks(db), key=lambda m: m["nome"].casefold()):
            i = invs.get(mk["id"]) or {}
            lido = i.get("lido_em")
            linhas.append({"id": mk["id"], "nome": mk["nome"], "lido_em": lido, "erro": i.get("erro"),
                           "desatualizado": inventario.desatualizado(lido, agora), "redes": i.get("redes", [])})
        return {"mks": linhas, "sede": settings.sede_redes,
                "sobreposicoes": inventario.sobreposicoes(linhas, settings.sede_redes)}

    @mks.get("/faixas/conferir")
    async def conferir_faixa(cidr: str) -> dict:
        invs = {i["mk_id"]: i for i in await store.listar_inventarios(db)}
        lista = [{"nome": m["nome"], "redes": (invs.get(m["id"]) or {}).get("redes", []),
                  "lido_em": (invs.get(m["id"]) or {}).get("lido_em")} for m in await store.list_mks(db)]
        try:
            return inventario.conferir_faixa(cidr, lista, settings.sede_redes, datetime.now(UTC))
        except ValueError:
            raise HTTPException(422, "Faixa inválida")

    @mks.get("/preparar-mk")
    async def preparar_mk() -> dict:
        return {"ip_origem": settings.ip_origem, "ips_publicos_sede": settings.ips_publicos_sede,
                "ip_lan_sede": settings.ip_lan_sede}

    @mks.post("/faixas/atualizar", status_code=202)
    async def pedir_atualizacao() -> Response:
        await r.set(worker.PEDIDO_INVENTARIO, "1")
        return Response(status_code=202)

    @mks.get("/mks/{id}/inventario")
    async def inventario_mk(id: str) -> dict:
        await _achar(id)
        return await _inv(id)

    @mks.post("/mks/{id}/inventario/atualizar")
    async def atualizar_inventario(id: str):
        mk = await _achar(id)
        erro = await worker.atualizar_mk(db, settings, mk, datetime.now(UTC), fetch=routeros.fetch_inventario)
        if erro:
            return JSONResponse({"detalhe": erro}, status_code=502)
        return await _inv(id)

    @mks.get("/mks/{id}/eventos")
    async def eventos_mk(id: str, tipo: list[str] | None = Query(None), desde: datetime | None = None,
                         ate: datetime | None = None, q: str | None = Query(None, max_length=100),
                         limite: int = Query(200, ge=1, le=1000)) -> dict:
        await _achar(id)
        if tipo and any(t not in eventos.TIPOS for t in tipo):
            raise HTTPException(422, [{"loc": ["query", "tipo"], "msg": "Valor inválido"}])
        lista = await store.listar_eventos(db, id, tipos=tipo, desde=desde, ate=ate, q=q, limite=limite)
        ultimo = await store.ultimo_evento(db, id)
        return {"eventos": [{k: v for k, v in e.items() if k != "mk_id"} for e in lista],
                "syslog_ativo": ultimo is not None and ultimo > datetime.now(UTC) - timedelta(hours=24)}

    _painel_cache: dict = {}  # (periodo, mk) -> (instante, resposta); no máx. 3 períodos x (1 + 19 MKs)
    _painel_calc: dict = {}  # (periodo, mk) -> Task em andamento: quem chega junto espera o mesmo cálculo

    async def _calcular_painel(chave: tuple, periodo: str, mk: str | None) -> dict:
        t, agora = time.monotonic(), datetime.now(UTC)
        # ponytail: a janela ainda vai para a memória (~30 mil eventos/dia); pipeline do Mongo se o cache não bastar
        evs = await ler_eventos_painel(db, agora, periodo)
        ctx = painel.Ctx(settings.sede_redes, settings.ips_publicos_sede, geoip.pais)
        res = await asyncio.to_thread(painel.montar, evs, await store.list_mks(db), ctx, agora, periodo, mk)
        _painel_cache[chave] = (t, res)
        return res

    @mks.get("/eventos/painel")
    async def painel_eventos(periodo: str = Query("24h", pattern="^(24h|7d|30d)$"), mk: str | None = None) -> dict:
        if mk:
            await _achar(mk)
        chave = (periodo, mk)
        if (c := _painel_cache.get(chave)) and time.monotonic() - c[0] < PAINEL_TTL:
            return c[1]
        if chave not in _painel_calc:
            tarefa = _painel_calc[chave] = asyncio.create_task(_calcular_painel(chave, periodo, mk))
            tarefa.add_done_callback(lambda _: _painel_calc.pop(chave, None))
        return await asyncio.shield(_painel_calc[chave])  # shield: um cliente que desiste não cancela os outros

    @mks.get("/eventos/ataques")
    async def ataques_ao_vivo(desde: str | None = None) -> dict:
        if desde is None:
            u = await store.ultimo_evento_id(db)  # 1ª chamada: só fixa o cursor
            return {"cursor": str(u) if u else "", "ataques": [], "descartados": 0}
        try:
            cur = ObjectId(desde) if desde else None
        except InvalidId:
            raise HTTPException(400, "cursor inválido")
        evs = await store.listar_eventos_apos(db, cur, LIMITE_LEITURA)
        # cursor = último lido, mesmo que não vire ataque
        novo = str(evs[-1]["_id"]) if evs else desde
        nomes = {m["id"]: m["nome"] for m in await store.list_mks(db)}
        grupos, desc = ataques.agrupar(evs, nomes, painel.Ctx(settings.sede_redes, settings.ips_publicos_sede))
        return {"cursor": novo, "ataques": grupos, "descartados": desc}

    # Rotas públicas da TV: sem sessão, campos fechados (nodebeat.tv)
    tv = APIRouter(prefix="/api/tv")

    @tv.get("/ataques")
    async def tv_ataques(desde: str | None = None) -> dict:
        if not desde:  # None ou "": refixa o cursor, nunca lê a base desde o início
            u = await store.ultimo_evento_id(db)
            return {"cursor": str(u) if u else "", "ataques": [], "descartados": 0}
        try:
            # cursor antigo não faz a rota pública varrer o histórico: no máximo 10 min para trás
            cur = max(ObjectId(desde), ObjectId.from_datetime(datetime.now(UTC) - timedelta(minutes=10)))
        except InvalidId:
            raise HTTPException(400, "cursor inválido")
        evs = await store.listar_eventos_apos(db, cur, LIMITE_LEITURA)
        novo = str(evs[-1]["_id"]) if evs else desde
        nomes = {m["id"]: m["nome"] for m in await store.list_mks(db)}
        grupos, desc = ataques.agrupar(evs, nomes, painel.Ctx(settings.sede_redes, settings.ips_publicos_sede))
        return {"cursor": novo, "ataques": tv_pub.juntar_publicos(grupos), "descartados": desc}

    @tv.get("/tops")
    async def tv_tops() -> dict:
        chave = ("24h", None)
        c = _painel_cache.get(chave)
        if (not c or time.monotonic() - c[0] >= PAINEL_TTL) and chave not in _painel_calc:
            # stale-while-revalidate: dispara o cálculo sem esperar
            tarefa = _painel_calc[chave] = asyncio.create_task(_calcular_painel(chave, "24h", None))
            tarefa.add_done_callback(lambda _: _painel_calc.pop(chave, None))
        return tv_pub.tops_publicos(c[1]["blocos"]["acesso"] if c else None)

    @tv.get("/locais")
    async def tv_locais() -> list[dict]:
        return cidade.locais_publicos(await store.list_mks(db), await store.listar_firewalls(db))

    @tv.get("/estados")
    async def tv_estados() -> list[dict]:
        """Só as MKs fora do ar ou com alerta, com nome e situação (nada de motivo, IP ou id)."""
        estados = await history.load_states(r)
        out = []
        for mk in await store.list_mks(db):
            st = estados.get(mk["id"])
            s = st["status"] if st else "aguardando"
            sit = "fora" if s in FORA else "alerta" if s == "no_ar" and _alertas(mk, st) else None
            if sit:
                out.append({"nome": mk["nome"], "situacao": sit})
        return out

    @tv.get("/sonicwall/ataques")
    async def tv_sonicwall_ataques(desde: str | None = None) -> dict:
        if not desde:
            u = await store.ultimo_ataque_sonicwall_id(db)
            return {"cursor": str(u) if u else "", "ataques": [], "descartados": 0}
        try:
            cur = max(ObjectId(desde), ObjectId.from_datetime(datetime.now(UTC) - timedelta(minutes=10)))
        except InvalidId:
            raise HTTPException(400, "cursor inválido")
        docs = await store.listar_ataques_sonicwall_apos(db, cur, LIMITE_LEITURA)
        novo = str(docs[-1]["_id"]) if docs else desde
        return {"cursor": novo, "ataques": tv_pub.ataques_sonicwall(docs), "descartados": 0}

    _tops_sw: list = []  # [(instante, resposta)]: a soma de 24 h roda no máximo a cada 60 s

    @tv.get("/sonicwall/tops")
    async def tv_sonicwall_tops() -> dict:
        if _tops_sw and time.monotonic() - _tops_sw[0][0] < 60:
            return _tops_sw[0][1]
        linhas = await store.somar_ataques_sonicwall(db, datetime.now(UTC) - timedelta(hours=24))
        res = await asyncio.to_thread(tv_pub.tops_sonicwall, linhas)
        _tops_sw[:] = [(time.monotonic(), res)]
        return res

    async def _capacidade(sws: list[dict], agora: datetime, desde: datetime) -> list[dict]:
        retratos = await store.listar_retratos(db, [e["id"] for e in sws], agora - timedelta(days=30))
        out = []
        for e in sws:
            bruto = await r.get(f"unifi:eq:{e['id']}")
            rets = [x for x in retratos if x["eq_id"] == e["id"]]
            if not bruto and not rets:
                continue
            atual = None
            if bruto:
                est = json.loads(bruto)
                sis, portas = est.get("sistema") or {}, est.get("portas") or {}
                poe = sorted(({"porta": k, "w": p["poe_w"]} for k, p in portas.items() if (p.get("poe_w") or 0) > 0),
                             key=lambda x: -x["w"])
                atual = {**{c: sis.get(c) for c in ("poe_usado_w", "poe_max_w", "clientes", "temperatura")},
                         "portas_total": len(portas), "portas_em_uso": sum(bool(p.get("up")) for p in portas.values()),
                         "poe_por_porta": poe}
            out.append({"switch_id": e["id"], "switch_nome": e["nome"], "atual": atual,
                        "historico": switch_painel.reduzir([x for x in rets if x["em"] >= desde]), "projecoes": switch_painel.projecoes(rets, agora)})
        return out

    async def _estados(sws: list[dict]) -> dict:
        out = {}
        for e in sws:
            if bruto := await r.get(f"unifi:eq:{e['id']}"):
                out[f"eq:{e['id']}"] = json.loads(bruto).get("portas") or {}
        return out

    @mks.get("/eventos/switches")
    async def eventos_switches(periodo: str = Query("24h", pattern="^(1h|24h|7d|30d)$")) -> dict:
        horas = {"1h": 1, "24h": 24, "7d": 168, "30d": 720}[periodo]
        desde = datetime.now(UTC) - timedelta(hours=horas)
        evs = await store.listar_eventos_unifi(db, desde)
        nomes = {e["id"]: e["nome"] for e in await store.listar_equipamentos(db)}
        contagens = dict.fromkeys(("clientes", "alertas", "poe", "mudancas"), 0)
        for tipo, n in (await store.contar_eventos_unifi(db, desde)).items():
            contagens[unifi.GRUPOS.get(tipo, "alertas")] += n
        agora = datetime.now(UTC)
        ant = await store.listar_eventos_unifi_periodo(db, desde - timedelta(hours=horas), desde)
        atual = await store.listar_eventos_unifi_periodo(db, desde, agora + timedelta(seconds=1))
        sws = await store.listar_equipamentos(db, tipo="switch")
        nomes_eq = {f"eq:{e['id']}": e["nome"] for e in sws}
        todas = [p | {"switch_id": p["switch_id"][3:]} for p in switch_painel.portas_top(atual, nomes_eq, horas, n=None)]
        ptop = todas[:10]
        return {"contagens": contagens, "totais": switch_painel.totais(atual, ant, horas, todas),
                "serie": switch_painel.serie(atual, desde, periodo), "portas_top": ptop,
                "clientes_top": switch_painel.clientes_top(atual, nomes_eq, estados=await _estados(sws)),
                "capacidade": await _capacidade(sws, agora, desde), "eventos": [
            {"quando": e["recebido_em"].isoformat(), "switch_id": e["mk_id"][3:],
             "switch_nome": nomes.get(e["mk_id"][3:], "Switch removido"), "porta": (e.get("campos") or {}).get("porta"),
             "tipo": e["tipo"], "grupo": unifi.GRUPOS.get(e["tipo"], "alertas"), "mensagem": e["mensagem"],
             "severidade": e["severidade"]} for e in evs]}

    @mks.get("/mks/{id}/portas/conferir")
    async def conferir_porta(id: str, porta: int = Query(ge=1, le=65535),
                             protocolo: str = Query("tcp", pattern="^(tcp|udp)$")) -> dict:
        await _achar(id)
        inv = await _inv(id)
        return inventario.conferir_porta(porta, protocolo, inv) | {"desatualizado": inv["desatualizado"]}

    @mks.get("/mks/{id}/ips")
    async def ips(id: str) -> list[dict]:
        await _achar(id)
        agora = datetime.now(UTC)
        return [v | {"em_uso": inventario.ip_em_uso(v, agora)} for v in await store.listar_ips(db, id)]

    @mks.get("/mks/{id}/ips/conferir")
    async def conferir_ip(id: str, ip: str) -> dict:
        await _achar(id)
        inv = await _inv(id)
        try:
            res = inventario.conferir_ip(ip, inv, await store.listar_ips(db, id), datetime.now(UTC))
        except ValueError:
            raise HTTPException(422, "IP inválido")
        return res | {"desatualizado": inv["desatualizado"]}

    @mks.delete("/mks/{id}/ips/{ip}", status_code=204)
    async def esquecer_ip(id: str, ip: str) -> Response:
        await _achar(id)
        if not await store.esquecer_ip(db, id, ip):
            raise HTTPException(404, "IP não encontrado")
        return Response(status_code=204)

    @mks.get("/mks/{id}/mapa")
    async def mapa_mk(id: str, q: str | None = Query(None, max_length=100), so_problema: bool = False) -> dict:
        await _achar(id)
        inv = await store.get_inventario(db, id) or {}
        lido = inv.get("lido_em")
        row = (await history.load_states(r)).get(id) or {}
        no_ar = row.get("status") == "no_ar"
        portas = mapa.montar_arvore(
            await store.listar_ips(db, id), link=row.get("portas_link") or {},
            rotulos=await store.rotulos_portas(db, id), estados=await history.load_aparelhos(r, id),
            mk_no_ar=no_ar, redes_tunel=[x["rede"] for x in inv.get("redes", []) if x.get("tunel")],
            busca=q, so_problema=so_problema, agora=datetime.now(UTC),
            switches=await store.listar_switches(db, id))
        return {"lido_em": lido, "desatualizado": inventario.desatualizado(lido, datetime.now(UTC)),
                "mk_no_ar": no_ar, "portas": portas}

    @mks.put("/mks/{id}/mapa/aparelhos/{ip}", status_code=204)
    async def editar_aparelho(id: str, ip: str, body: AparelhoIn) -> Response:
        await _achar(id)
        campos = {"apelido": body.apelido or None, "vigiar_manual": body.vigiar, "e_switch_manual": body.e_switch}
        dados = {"apelido": "apelido", "vigiar_manual": "vigiar", "e_switch_manual": "e_switch"}
        campos = {k: v for k, v in campos.items() if dados[k] in body.model_fields_set}
        if not await store.editar_aparelho(db, id, ip, campos):
            raise HTTPException(404, "Aparelho não encontrado")
        return Response(status_code=204)

    @mks.put("/mks/{id}/mapa/rotulo-porta", status_code=204)
    async def rotulo_porta(id: str, body: RotuloPortaIn) -> Response:
        await _achar(id)
        await store.set_rotulo_porta(db, id, body.porta, body.rotulo or None)
        return Response(status_code=204)

    async def _eq(id: str) -> dict:
        eq = await store.get_equipamento(db, id)
        if not eq:
            raise HTTPException(404, "Equipamento não encontrado")
        return eq

    def _provedor_local(local: str, mks_: dict[str, dict]) -> str | None:
        """O switch sai pela internet do local: a MK onde está ou os links da sede."""
        if local != "sede":
            return _provedor(mks_[local]) if local in mks_ else None
        nomes = dict.fromkeys(filter(None, map(geoip.provedor, settings.ips_publicos_sede)))
        return " / ".join(nomes) or None

    async def _linha(eq: dict, estado: dict | None, mks_: dict[str, dict]) -> dict:
        portas = (estado or {}).get("portas") or {}
        local = mks_.get(eq["local"])
        return {"id": eq["id"], "tipo": eq["tipo"], "nome": eq["nome"], "ip": eq["ip"], "local": eq["local"],
                "local_nome": "Sede" if eq["local"] == "sede" else (local or {}).get("nome", eq["local"]),
                # só os cadastrados: os achados na varredura da rede ficam sem provedor
                "provedor": _provedor_local(eq["local"], mks_) if eq["origem"] == "manual" else None,
                "origem": eq["origem"], "estado": estado, "portas_total": len(portas),
                "portas_up": sum(p.get("up") is True for p in portas.values())}

    async def _mks_por_id() -> dict[str, dict]:
        return {m["id"]: m for m in await store.list_mks(db)}

    def _ip_ok(ip: str) -> str:
        try:
            return str(ipaddress.IPv4Address(ip))
        except ValueError:
            raise HTTPException(422, [{"loc": ["body", "ip"], "msg": "IP inválido"}]) from None

    async def _eq_livre(local: str, ip: str, ignorar: str | None = None) -> None:
        if any(e["local"] == local and e["ip"] == ip and e["id"] != ignorar
               for e in await store.listar_equipamentos(db)):
            raise HTTPException(409, "Já existe um equipamento com esse IP nesse local")

    @mks.get("/equipamentos")
    async def listar_eqs(tipo: str | None = None) -> list[dict]:
        estados, mks_ = await history.load_eq_states(r), await _mks_por_id()
        linhas = [await _linha(e, estados.get(e["id"]), mks_) for e in await store.listar_equipamentos(db, tipo)]
        linhas.sort(key=lambda x: (x["local"] != "sede", x["local_nome"].casefold(), x["nome"].casefold()))
        return linhas

    @mks.post("/equipamentos", status_code=201)
    async def criar_eq(body: EquipamentoIn) -> dict:
        if body.tipo not in TIPOS_EQ:
            raise HTTPException(422, [{"loc": ["body", "tipo"], "msg": "Tipo desconhecido"}])
        ip = _ip_ok(body.ip)
        if body.local != "sede" and not await store.get_mk(db, body.local):
            raise HTTPException(422, [{"loc": ["body", "local"], "msg": "Local não existe"}])
        await _eq_livre(body.local, ip)
        community = body.community or settings.snmp_communities[0]
        return {"id": await store.inserir_equipamento(db, {
            "tipo": body.tipo, "nome": body.nome, "ip": ip, "local": body.local, "origem": "manual",
            "community_cifrada": crypto.encrypt(community, settings.secret_key)})}

    async def _unifi_eq(id: str, estado: dict | None) -> dict | None:
        bruto = await r.get(f"unifi:eq:{id}")
        if not bruto:
            return None
        dados = json.loads(bruto)
        # nome SNMP (ex. "0/12") casa pelo número no fim; sem par: "Porta <idx>"
        snmp = {m.group(1): n for n in (estado or {}).get("portas") or {} if (m := re.search(r"(\d+)$", n))}
        return {"lido_em": dados.get("lido_em"), "sistema": dados.get("sistema"),
                "portas": {snmp.get(idx, f"Porta {idx}"): p for idx, p in (dados.get("portas") or {}).items()}}

    @mks.get("/equipamentos/{id}")
    async def obter_eq(id: str) -> dict:
        eq = await _eq(id)
        estado = (await history.load_eq_states(r)).get(id)
        unifi_ = await _unifi_eq(id, estado)
        sis = (unifi_ or {}).get("sistema") or {}
        ficha = ({"fabricante": "Ubiquiti", "modelo": sis.get("modelo"), "firmware": sis.get("firmware"),
                  "atualizacao": bool(sis.get("atualizacao"))} if sis.get("modelo") or sis.get("firmware")
                 else (estado or {}).get("ficha"))
        if ficha and "atualizacao" not in ficha:
            ficha = {**ficha, "atualizacao": False}  # SNMP não sabe de versão nova
        if ficha and not any(ficha.get(k) for k in ("fabricante", "modelo", "firmware")):
            ficha = None
        return await _linha(eq, estado, await _mks_por_id()) | {"uplinks": (estado or {}).get("uplinks") or {},
                                                               "unifi": unifi_, "ficha": ficha}

    @mks.get("/equipamentos/{id}/aparelhos")
    async def aparelhos_eq(id: str) -> dict:
        eq = await _eq(id)
        agora = datetime.now(UTC)
        mes = agora - timedelta(days=30)
        linhas = await store.listar_aparelhos_switch(db, id)
        todos = await store.listar_equipamentos(db)
        arp = [a for fw in await store.listar_firewalls(db) for a in await store.listar_aparelhos(db, fw["id"])]
        apelido = {str(a["mac"]).lower(): a["apelido"] for a in arp if a.get("apelido")}
        for l in linhas:
            l["nome"] = l.get("nome") or apelido.get(l["mac"])
        outros = [e for e in todos if e["tipo"] == "switch" and e["id"] != id]
        bruto = await r.get(f"unifi:eq:{id}")
        uplink_unifi = {str(i) for i, p in ((json.loads(bruto).get("portas") or {}) if bruto else {}).items()
                        if p.get("uplink")}
        macs_sw = {m for e in outros if (b := await r.get(f"unifi:eq:{e['id']}")) and (m := json.loads(b).get("mac"))}
        out = aparelhos_switch.montar(
            linhas, ((await history.load_eq_states(r)).get(id) or {}).get("portas") or {},
            {e["ip"] for e in outros}, uplink_unifi, agora, macs_sw)
        firewalls = await store.listar_firewalls(db)
        usados = {e["ip"] for e in todos} | {fw["ip"] for fw in firewalls if fw.get("ip")}  # gateway nunca é livre
        usados |= {l["ip"] for l in linhas if l.get("ip") and l["visto_ultimo"] >= mes}
        usados |= {a["ip"] for a in arp if a.get("ip") and a.get("visto_ultimo") and a["visto_ultimo"] >= mes}
        if eq["local"] == "sede":
            redes = list(settings.sede_redes)
        else:
            inv = ((await store.get_inventario(db, eq["local"])) or {}).get("redes") or []
            redes = [x["rede"] for x in inv]
            usados |= {x["ip"] for x in inv if x.get("ip")}  # o endereço da própria MK (gateway)
            usados |= {a["ip"] for a in await store.listar_ips(db, eq["local"])}
        ip = ipaddress.ip_address(eq["ip"])
        rede = next((x for x in redes if ip in ipaddress.ip_network(x, strict=False)), None)
        return out | {"ips_livres": aparelhos_switch.ips_livres(rede, usados), "lido": bool(linhas)}

    @mks.put("/equipamentos/{id}", status_code=204)
    async def editar_eq(id: str, body: EquipamentoPut) -> Response:
        eq = await _eq(id)
        dados = body.model_dump(exclude_unset=True)
        if eq["origem"] != "manual" and set(dados) - {"nome"}:
            raise HTTPException(422, [{"loc": ["body", k], "msg": "Switch descoberto só aceita o nome"}
                                      for k in dados if k != "nome"])
        campos: dict = {}
        if dados.get("nome"):
            campos["nome"] = dados["nome"]
        if dados.get("ip"):
            campos["ip"] = _ip_ok(dados["ip"])
            await _eq_livre(eq["local"], campos["ip"], id)
        if dados.get("community"):
            campos["community_cifrada"] = crypto.encrypt(dados["community"], settings.secret_key)
        if campos:
            await store.atualizar_equipamento(db, id, campos)
        return Response(status_code=204)

    @mks.delete("/equipamentos/{id}", status_code=204)
    async def apagar_eq(id: str) -> Response:
        eq = await _eq(id)
        if eq["origem"] != "manual":
            raise HTTPException(409, "Switch descoberto some sozinho quando deixa de responder SNMP")
        await store.apagar_equipamento(db, id)
        await history.delete_eq(r, id)
        return Response(status_code=204)

    @mks.get("/equipamentos/{id}/eventos")
    async def eventos_eq(id: str) -> list[dict]:
        await _eq(id)
        return await store.listar_eventos(db, f"eq:{id}", limite=200)

    @mks.get("/equipamentos/{id}/historico")
    async def historico_eq(id: str) -> list[dict]:
        await _eq(id)
        return await history.history(r, f"eq:{id}")

    async def _fw(id: str) -> dict:
        fw = await store.get_firewall(db, id)
        if not fw:
            raise HTTPException(404, "Firewall não encontrado")
        return fw

    async def _fw_livre(ip: str, ignorar: str | None = None) -> None:
        if any(f["ip"] == ip and f["id"] != ignorar for f in await store.listar_firewalls(db)):
            raise HTTPException(409, "Já existe um firewall com esse IP")

    async def _fw_linha(fw: dict) -> dict:
        ultimo = await store.ultimo_evento_fw(db, fw["id"])
        return {"id": fw["id"], "nome": fw["nome"], "ip": fw["ip"],
                "ultimo_evento": ultimo.isoformat() if ultimo else None,
                "snmp_ok": {"1": True, "0": False}.get(await r.get(f"fw:snmp:{fw['id']}")),
                "alertas_abertos": await store.contar_alertas_abertos(db, fw["id"]),
                "api_usuario": fw.get("api_usuario") or None, "api": await r.get(f"fw:api:{fw['id']}"),
                "api_porta": fw.get("api_porta") or 443,
                "versao": fw.get("versao"), "licencas": fw.get("licencas") or [],
                "ficha": _json_ou_none(await r.get(f"fw:ficha:{fw['id']}")),
                "desenho": cidade.desenho_fw(fw), "letreiro": fw.get("letreiro") or ""}

    @mks.get("/firewalls")
    async def listar_fws() -> list[dict]:
        return [await _fw_linha(f) for f in await store.listar_firewalls(db)]

    @mks.post("/firewalls", status_code=201)
    async def criar_fw(body: FirewallIn) -> dict:
        await _fw_livre(str(body.ip))
        return {"id": await store.inserir_firewall(db, {
            "nome": body.nome, "ip": str(body.ip),
            "community_cifrada": crypto.encrypt(body.community or "public", settings.secret_key),
            "api_usuario": body.api_usuario.strip(), "api_porta": body.api_porta or 443,
            **({"api_senha_cifrada": crypto.encrypt(body.api_senha, settings.secret_key)} if body.api_senha else {})})}

    @mks.get("/firewalls/{id}")
    async def obter_fw(id: str) -> dict:
        return await _fw_linha(await _fw(id))

    @mks.put("/firewalls/{id}/desenho", status_code=204)
    async def trocar_desenho_fw(id: str, body: DesenhoIn, user: dict = Depends(auth.admin_user)) -> Response:
        fw = await _fw(id)
        return await _trocar_desenho(fw, cidade.desenho_fw(fw), body, user, lambda c: store.atualizar_firewall(db, id, c))

    @mks.put("/firewalls/{id}", status_code=204)
    async def editar_fw(id: str, body: FirewallIn) -> Response:
        await _fw(id)
        await _fw_livre(str(body.ip), id)
        campos: dict = {"nome": body.nome, "ip": str(body.ip)}
        if body.api_porta:
            campos["api_porta"] = body.api_porta
        if body.community:
            campos["community_cifrada"] = crypto.encrypt(body.community, settings.secret_key)
        if body.remover_api:
            campos |= {"api_usuario": "", "api_senha_cifrada": None}
            await r.delete(f"fw:api:{id}", f"fw:vpn:{id}")
        else:
            campos["api_usuario"] = body.api_usuario.strip()
            if body.api_senha:
                campos["api_senha_cifrada"] = crypto.encrypt(body.api_senha, settings.secret_key)
        await store.atualizar_firewall(db, id, campos)
        return Response(status_code=204)

    @mks.get("/firewalls/{id}/aparelhos")
    async def aparelhos_fw(id: str) -> list[dict]:
        await _fw(id)
        desde = datetime.now(UTC) - timedelta(hours=24)
        n = Counter([d.get("interno_ip") async for d in db.eventos_fw.find(
            {"fw_id": id, "recebido_em": {"$gte": desde}}, {"interno_ip": 1})])
        out = []
        for a in await store.listar_aparelhos(db, id):
            tipo, provavel = tipos.tipo_aparelho(a["mac"], a.get("fabricante"))
            out.append({"mac": a["mac"], "ip": a.get("ip"), "fabricante": a.get("fabricante"), "apelido": a.get("apelido"),
                        "nome": a.get("apelido") or f"{a.get('fabricante') or tipo or 'Aparelho'} · {a.get('ip') or a['mac']}",
                        "tipo": tipo, "tipo_provavel": provavel,
                        "visto_primeiro": a["visto_primeiro"].isoformat(), "visto_ultimo": a["visto_ultimo"].isoformat(),
                        "eventos_24h": n[a["ip"]] if a.get("ip") else 0})
        return out

    @mks.put("/firewalls/{id}/aparelhos/{mac}", status_code=204)
    async def apelidar_fw(id: str, mac: str, body: ApelidoIn) -> Response:
        await _fw(id)
        if not await store.apelidar_aparelho(db, id, mac.lower(), (body.apelido or "").strip() or None):
            raise HTTPException(404, "Aparelho não encontrado")
        return Response(status_code=204)

    @mks.get("/firewalls/{id}/alertas")
    async def alertas_fw(id: str, abertos: bool = False,
                         situacao: Literal["abertos", "encerrados"] | None = None) -> list[dict]:
        await _fw(id)
        return await store.listar_alertas_fw(db, id, situacao or ("abertos" if abertos else None))

    @mks.get("/firewalls/{id}/alertas/tempos")
    async def tempos_alertas_fw(id: str) -> dict:
        await _fw(id)
        return await store.tempos_alertas(db, id, datetime.now(UTC))

    _ALERTA_404 = HTTPException(404, "Alerta não encontrado")

    @mks.post("/firewalls/{id}/alertas/{alerta_id}/reconhecer", status_code=204)
    async def reconhecer_alerta_fw(id: str, alerta_id: str, user: dict = Depends(auth.current_user)) -> Response:
        await _fw(id)
        if not await store.reconhecer_alerta(db, id, alerta_id, user["usuario"], datetime.now(UTC)):
            raise _ALERTA_404
        return Response(status_code=204)

    @mks.put("/firewalls/{id}/alertas/{alerta_id}/responsavel", status_code=204)
    async def responsavel_alerta_fw(id: str, alerta_id: str, body: AssumirIn,
                                    user: dict = Depends(auth.current_user)) -> Response:
        await _fw(id)
        if not await store.assumir_alerta(db, id, alerta_id, user["usuario"], body.assumir, datetime.now(UTC)):
            raise _ALERTA_404
        return Response(status_code=204)

    @mks.post("/firewalls/{id}/alertas/{alerta_id}/notas", status_code=204)
    async def anotar_alerta_fw(id: str, alerta_id: str, body: NotaIn, user: dict = Depends(auth.current_user)) -> Response:
        await _fw(id)
        if not await store.anotar_alerta(db, id, alerta_id, user["usuario"], body.texto, datetime.now(UTC)):
            raise _ALERTA_404
        return Response(status_code=204)

    @mks.post("/firewalls/{id}/alertas/{alerta_id}/encerrar", status_code=204)
    async def encerrar_alerta_fw(id: str, alerta_id: str, body: EncerrarIn,
                                 user: dict = Depends(auth.current_user)) -> Response:
        await _fw(id)
        res = await store.encerrar_alerta(db, id, alerta_id, user["usuario"], body.motivo, body.nota, datetime.now(UTC))
        if res == "nao_existe":
            raise _ALERTA_404
        if res == "ja_encerrado":
            raise HTTPException(409, "Alerta já encerrado")
        return Response(status_code=204)

    @mks.get("/firewalls/{id}/eventos")
    async def eventos_fw(id: str, tipo: str | None = None, ip: str | None = None,
                         limite: int = Query(100, ge=1, le=500)) -> list[dict]:
        await _fw(id)
        f: dict = {"fw_id": id, "tipo": tipo or {"$ne": None}}
        if ip:
            f["$or"] = [{"interno_ip": ip}, {"externo_ip": ip}]
        por_ip = await store.aparelho_por_ip(db, id)
        out = []
        async for d in db.eventos_fw.find(f, {"bruto": 0}).sort("recebido_em", -1).limit(limite):
            e = store._utc(d)
            ap = por_ip.get(e.get("interno_ip") or "")
            nome = (ap.get("apelido") or f"{ap.get('fabricante') or 'Aparelho'} · {ap['ip']}") if ap else e.get("interno_ip")
            out.append({k: v.isoformat() if isinstance(v, datetime) else v for k, v in e.items()} | {"nome": nome})
        return out

    @mks.get("/firewalls/{id}/saude")
    async def saude_fw(id: str, horas: int = Query(24, ge=1, le=24 * 30)) -> dict:
        await _fw(id)
        amostras = await store.amostras_fw(db, id, datetime.now(UTC) - timedelta(hours=horas))
        bruto = await r.get(f"fw:tuneis:{id}")
        iso = lambda d: d.isoformat()  # noqa: E731
        atual = amostras[-1] if amostras else None
        return {"atual": {k: (iso(v) if k == "em" else v) for k, v in atual.items() if k not in ("fw_id", "interfaces")}
                if atual else None,
                "serie": [{"em": iso(a["em"]), "cpu": a.get("cpu"), "ram": a.get("ram"), "conexoes": a.get("conexoes")}
                          for a in amostras],
                "interfaces": [i | {"serie": [p | {"em": iso(p["em"])} for p in i["serie"]]}
                               for i in fw_snmp.banda(amostras)],
                "tuneis": json.loads(bruto) if bruto else [],
                "conflitos_ip": json.loads(await r.get(f"fw:conflitos:{id}") or "[]")}

    def _proprio_fw(d: dict) -> bool:
        return d["ip_interno"] == d["ip_publico"] or d["ip_interno"] in settings.ips_publicos_sede

    def _liberado_para(regras: list[dict] | None, destinos: list[dict]) -> list[str] | None:
        """Origem permitida pelas regras lidas da API (casadas pelo nome); None = sem leitura ou sem regra casada."""
        nomes = {d["regra"] for d in destinos}
        casadas = [r for r in regras or [] if r["nome"] in nomes]
        if not casadas:
            return None
        if any(r["origens"] is None for r in casadas):
            return ["qualquer"]
        return sorted({o for r in casadas for o in r["origens"]})

    @mks.get("/firewalls/{id}/portas")
    async def portas_fw(id: str, horas: int = Query(24, ge=1, le=168)) -> dict:
        """Portas que recebem entrada pela WAN: conexões completas, sem resposta e bloqueios (entradas_fw)."""
        regras = (await _fw(id)).get("regras_entrada")
        linhas = await store.somar_portas(db, id, datetime.now(UTC) - timedelta(hours=horas))
        portas = []
        for x in linhas:
            paises = Counter(p.cc for ip in x["ips"] if (p := geoip.pais(ip)))
            portas.append({
                "proto": x["proto"], "porta": x["porta"],
                "destinos": sorted(({"ip_interno": d["ip_interno"], "porta_interna": d["porta_interna"],
                                     "regra": d["regra"], "proprio_fw": _proprio_fw(d)} for d in x["destinos"]),
                                   key=lambda d: (d["ip_interno"], d["porta_interna"] or 0, d["regra"] or "")),
                **{k: x[k] for k in ("conectou", "sem_resposta", "bloqueado", "bytes")},
                "origens": len(x["ips"]), "paises": [cc for cc, _ in paises.most_common(3)],
                "liberado_para": _liberado_para(regras, x["destinos"])})
        portas.sort(key=lambda p: (-(p["conectou"] + p["sem_resposta"] + p["bloqueado"]), p["porta"]))
        soma = lambda k: sum(p[k] for p in portas)  # noqa: E731
        return {"resumo": {"portas": len(portas), "conectou": soma("conectou"), "sem_resposta": soma("sem_resposta"),
                           "bloqueado": soma("bloqueado"), "origens": len({ip for x in linhas for ip in x["ips"]})},
                "portas": portas}

    @mks.get("/firewalls/{id}/portas/{proto}/{porta}")
    async def origens_porta_fw(id: str, proto: str, porta: int, horas: int = Query(24, ge=1, le=168)) -> list[dict]:
        await _fw(id)
        out = await store.origens_porta(db, id, proto, porta, datetime.now(UTC) - timedelta(hours=horas))
        for o in out:
            p = geoip.pais(o["ip_externo"])
            o["pais"] = p.cc if p else None
            o["ultimo"] = o["ultimo"].isoformat()
        return out

    async def _barrados(id: str, horas: int) -> list[dict]:
        desde = datetime.now(UTC) - timedelta(hours=horas)
        # shortcut: ataques_sonicwall não guarda fw_id (só existe o SonicWall da sede); com um 2º firewall, gravar fw_id lá
        janelas = await store.janelas_sonicwall(db, desde)
        portas = await store.portas_bloqueadas(db, id, desde)
        clientes = set(await db.mks.distinct("ip_publico", {"ip_publico": {"$nin": ["", None]}}))
        return await asyncio.to_thread(classificacao.barrados, janelas, portas, clientes)

    @mks.get("/firewalls/{id}/barrados")
    async def barrados_fw(id: str, horas: int = 24) -> dict:
        """IPs que o SonicWall barrou no período, com portas, comportamento e ação sugerida."""
        if horas not in (24, 168):
            raise HTTPException(422, "Período deve ser 24 ou 168 horas")
        await _fw(id)
        ips = await _barrados(id, horas)
        return {"horas": horas, "ips": [x | {"primeiro": x["primeiro"].isoformat(), "ultimo": x["ultimo"].isoformat()}
                                        for x in ips]}

    @mks.get("/firewalls/{id}/bloqueados.{formato}")
    async def exportar_bloqueados_fw(id: str, formato: Literal["csv", "pdf"],
                                     horas: int = Query(24, ge=1, le=720)) -> Response:
        """IPs que o SonicWall barrou (GEO-IP/BOTNET) no período, com as portas que tentaram e a ação sugerida."""
        fw = await _fw(id)
        linhas = [[d["ip"], _nome_pais(d["ip"]), ", ".join(t.upper().replace("GEOIP", "GEO-IP") for t in d["tipos"]),
                   d["n"], _hora(d["primeiro"]), _hora(d["ultimo"]), ", ".join(d["portas"]),
                   (d["classificacao"] or {}).get("acao", "")] for d in await _barrados(id, horas)]
        return await _arquivo(
            formato, f"ips-bloqueados-firewall-{datetime.now(SP):%Y-%m-%d}", "IPs bloqueados pelo firewall",
            f"{fw['nome']} · {_periodo(horas)} · {len(linhas)} IPs · gerado em {_hora(datetime.now(UTC))}",
            ["IP", "País", "Tipo", "Tentativas", "Primeira vez", "Última vez", "Portas atacadas", "Ação sugerida"], linhas)

    @mks.get("/seguranca/bloqueados.{formato}")
    async def exportar_bloqueados_mks(formato: Literal["csv", "pdf"]) -> Response:
        """IPs na lista de bloqueio do NodeBeat em cada MK, na última verificação de segurança."""
        linhas = []
        for mk in sorted(await store.list_mks(db), key=lambda m: m["nome"].casefold()):
            s = await history.ler_seguranca(r, mk["id"]) or {}
            info = {b["ip"]: b for b in s.get("bloqueados_info", [])}  # leitura anterior ao campo: sem quem/quando
            lido = _hora(datetime.fromisoformat(s["verificado_em"])) if s.get("verificado_em") else None
            for ip in sorted(s.get("bloqueados", [])):
                b = info.get(ip, {})
                m = re.fullmatch(r"NodeBeat \((.+)\)", b.get("comentario") or "")
                linhas.append([ip, _nome_pais(ip), mk["nome"], m[1] if m else b.get("comentario"), b.get("criado"), lido])
        return await _arquivo(
            formato, f"ips-bloqueados-mks-{datetime.now(SP):%Y-%m-%d}", "IPs bloqueados nas MKs",
            f"lista nodebeat-bloqueio · {len(linhas)} bloqueios · gerado em {_hora(datetime.now(UTC))}",
            ["IP", "País", "MK", "Bloqueado por", "Bloqueado em", "Lido em"], linhas)

    @mks.get("/firewalls/{id}/vpn")
    async def vpn_fw(id: str) -> list[dict]:
        await _fw(id)
        bruto = await r.get(f"fw:vpn:{id}")
        return json.loads(bruto) if bruto else []

    @mks.delete("/firewalls/{id}", status_code=204)
    async def apagar_fw(id: str) -> Response:
        await _fw(id)
        await store.apagar_firewall(db, id)
        await store.apagar_dados_fw(db, id)  # senão os alertas órfãos deixam o contador da barra aceso
        await r.delete(*(f"fw:{k}:{id}" for k in ("snmp", "api", "vpn", "tuneis", "visto", "c7d", "arp", "conflitos")))
        return Response(status_code=204)

    @mks.get("/atendimentos")
    async def listar_atendimentos() -> list[dict]:
        return await atendimentos.listar(db, datetime.now(UTC))

    @mks.get("/atendimentos/abertos")
    async def atendimentos_abertos() -> dict:
        return {"total": await atendimentos.contar_abertos(db)}

    @mks.post("/atendimentos/{origem}/{id}/mover", status_code=204)
    async def mover_atendimento(origem: Literal["mk", "firewall"], id: str, body: MoverIn,
                                user: dict = Depends(auth.current_user)) -> Response:
        res = await atendimentos.mover(db, origem, id, body.coluna, user["usuario"], datetime.now(UTC),
                                       body.motivo, body.nota)
        if res == "nao_existe":
            raise HTTPException(404, "Atendimento não encontrado")
        if res == "ja_finalizado":
            raise HTTPException(409, "Atendimento já finalizado")
        return Response(status_code=204)

    @mks.post("/atendimentos/{origem}/{id}/notas", status_code=204)
    async def anotar_atendimento(origem: Literal["mk", "firewall"], id: str, body: NotaIn,
                                 user: dict = Depends(auth.current_user)) -> Response:
        if not await atendimentos.anotar(db, origem, id, user["usuario"], body.texto, datetime.now(UTC)):
            raise HTTPException(404, "Atendimento não encontrado")
        return Response(status_code=204)

    app.include_router(mks)
    app.include_router(tv)
    return app


def app_from_env() -> FastAPI:
    """Fábrica para `uvicorn --factory nodebeat.api:app_from_env`."""
    import redis.asyncio
    from motor.motor_asyncio import AsyncIOMotorClient

    from nodebeat.config import load_settings

    s = load_settings()
    db = AsyncIOMotorClient(s.mongo_url).get_default_database("nodebeat")
    return create_app(db, redis.asyncio.Redis.from_url(s.redis_url, decode_responses=True), s)
