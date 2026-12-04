"""API REST do SonicOS (6.5.4+/7), só leitura e opcional: usuários de VPN, licenças e versão do firmware.

Uma sessão por consulta, com usuário administrador só leitura: entra, lê e sempre sai (o SonicOS limita sessões).
"""
from __future__ import annotations

from collections.abc import Awaitable, Callable
from datetime import date

import httpx

# shortcut: caminhos do SonicOS 7 pela documentação; conferir no SonicWall real (versão da Task 3) e ajustar aqui
CAMINHOS = {
    "auth": "/api/sonicos/auth",
    "gerencia": "/api/sonicos/start-management",
    "versao": "/api/sonicos/version",
    "licencas": "/api/sonicos/reporting/licenses",
    "usuarios_vpn": "/api/sonicos/reporting/ssl-vpn/sessions",
    # shortcut: caminho e formato pela documentação do SonicOS 7; conferir quando o login da API funcionar
    "regras": "/api/sonicos/access-rules/ipv4",
}


class ApiIndisponivel(Exception):
    """A API não respondeu ou recusou; o texto é o motivo mostrado no painel (sem segredo)."""


def _lista(dados) -> list[dict]:
    """O SonicOS embrulha listas num objeto ({"sessions": [...]}) que muda de nome entre versões."""
    if isinstance(dados, list):
        return [x for x in dados if isinstance(x, dict)]
    if isinstance(dados, dict):
        for v in dados.values():
            if isinstance(v, list):
                return [x for x in v if isinstance(x, dict)]
    return []


def _campo(d: dict, *nomes: str):
    return next((d[n] for n in nomes if d.get(n) not in (None, "")), None)


def _data(v) -> date | None:
    try:
        return date.fromisoformat(str(v)[:10])
    except ValueError:
        return None


class Sessao:
    def __init__(self, ip: str, usuario: str, senha: str, client: httpx.AsyncClient, porta: int = 443) -> None:
        self.base, self.usuario, self.senha, self.client = f"https://{ip}:{porta}", usuario, senha, client
        self.cab: dict[str, str] = {}  # Authorization: Bearer, quando o SonicOS devolve token

    async def _pedir(self, metodo: str, chave: str, **kw) -> httpx.Response:
        try:
            return await self.client.request(metodo, self.base + CAMINHOS[chave], headers=self.cab, **kw)
        except httpx.HTTPError as e:
            raise ApiIndisponivel(f"Sem resposta ({type(e).__name__})") from None

    async def _json(self, chave: str):
        resp = await self._pedir("GET", chave)
        if resp.status_code != 200:
            raise ApiIndisponivel(f"{chave}: HTTP {resp.status_code}")
        try:
            return resp.json()
        except ValueError:
            raise ApiIndisponivel(f"{chave}: resposta inválida") from None

    async def entrar(self) -> None:
        resp = await self._pedir("POST", "auth", auth=(self.usuario, self.senha), json={"override": False})
        if resp.status_code in (401, 403):
            raise ApiIndisponivel("Login recusado")
        if resp.status_code == 404:
            raise ApiIndisponivel("API desligada ou versão sem API")
        if resp.status_code != 200:
            raise ApiIndisponivel(f"Login: HTTP {resp.status_code}")
        info = self._info(resp)
        if info.get("bearer_token"):  # SonicOS 7: as leituras seguintes só valem com o token
            self.cab = {"Authorization": f"Bearer {info['bearer_token']}"}
        if info.get("auth_code") == "API_AUTH_USER_CAN_MGMT":  # entrou "como usuário": sem isso tudo volta 401
            g = await self._pedir("POST", "gerencia")
            if g.status_code != 200:
                await self.sair()  # senão a sessão fica presa até expirar, a cada 5 min
                raise ApiIndisponivel(f"Modo de gerenciamento: HTTP {g.status_code}")

    @staticmethod
    def _info(resp: httpx.Response) -> dict:
        try:
            info = resp.json()["status"]["info"][0]
        except (ValueError, KeyError, IndexError, TypeError):
            return {}
        return info if isinstance(info, dict) else {}

    async def sair(self) -> None:
        try:
            await self.client.request("DELETE", self.base + CAMINHOS["auth"], headers=self.cab)
        except httpx.HTTPError:
            pass  # a sessão expira sozinha no SonicWall

    async def versao(self) -> str | None:
        d = await self._json("versao")
        return _campo(d, "firmware_version", "firmware", "version") if isinstance(d, dict) else None

    async def licencas(self) -> list[dict]:
        return [{"servico": str(_campo(x, "name", "service", "feature") or "?"),
                 "vence_em": _data(_campo(x, "expiration", "expires", "expiration_date"))}
                for x in _lista(await self._json("licencas"))]

    async def regras_entrada(self) -> list[dict]:
        return regras_entrada(await self._json("regras"))

    async def usuarios_vpn(self) -> list[dict]:
        return [{"usuario": _campo(x, "user_name", "username", "user", "name"),
                 "ip": _campo(x, "client_ip", "remote_ip", "ip"),
                 "desde": _campo(x, "login_time", "logged_in", "start_time")}
                for x in _lista(await self._json("usuarios_vpn"))]


def regras_entrada(dados) -> list[dict]:
    """Regras de acesso vindas da WAN: [{nome, origens}]; origens None = qualquer origem.
    Regra sem origem legível fica de fora (melhor "—" na tela do que "qualquer" errado)."""
    out = []
    for item in _lista(dados):
        r = item.get("ipv4") if isinstance(item.get("ipv4"), dict) else None
        if not r or r.get("from") != "WAN" or not r.get("name"):
            continue
        end = (r.get("source") or {}).get("address") if isinstance(r.get("source"), dict) else None
        if not isinstance(end, dict):
            continue
        if end.get("any"):
            out.append({"nome": str(r["name"]), "origens": None})
        elif (v := _campo(end, "host", "name", "group")) is not None:
            out.append({"nome": str(r["name"]), "origens": [str(v)]})
    return out


async def consultar(ip: str, usuario: str, senha: str, client: httpx.AsyncClient,
                    fn: Callable[[Sessao], Awaitable], porta: int = 443):
    s = Sessao(ip, usuario, senha, client, porta)
    await s.entrar()
    try:
        return await fn(s)
    finally:
        await s.sair()
