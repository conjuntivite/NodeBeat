"""Cliente RouterOS (API-SSL, somente leitura) com certificado fixado por SHA-256."""
from __future__ import annotations

import asyncio
import hashlib
import ssl
from collections.abc import Callable
import re
from dataclasses import dataclass, field
from typing import TypeVar

import librouteros
from librouteros.exceptions import LibRouterosError, MultiTrapError, TrapError


@dataclass(frozen=True)
class Snapshot:
    version: str
    cpu: float
    mem: float
    uptime: str
    ifaces: dict[str, bool]  # TODAS as interfaces da MK
    rb: dict | None = None  # ficha: modelo, serie, firmware, upgrade, versao
    tuneis: list[dict] = field(default_factory=list)  # ler_tuneis


class RouterOsError(Exception):
    def __init__(self, detalhe: str):
        super().__init__(detalhe)
        self.detalhe = detalhe


T = TypeVar("T")


class SemConexao(RouterOsError):
    """Falha de rede (timeout, conexão recusada): outro caminho até a MK pode funcionar."""


class CertMismatch(RouterOsError):
    def __init__(self):
        super().__init__("certificado mudou")


def pinned_wrap(ctx: ssl.SSLContext, sock, expected: str | None, seen: list[str]) -> ssl.SSLSocket:
    """Handshake + SHA-256 do certificado em `seen`; fecha o socket se falhar ou não bater com `expected`."""
    try:
        wrapped = ctx.wrap_socket(sock)
    except BaseException:
        sock.close()
        raise
    sha = hashlib.sha256(wrapped.getpeercert(binary_form=True)).hexdigest()
    seen.append(sha)
    if expected is not None and sha != expected:
        wrapped.close()
        raise CertMismatch()
    return wrapped


def _login(api, username: str, password: str) -> None:
    """Login plain (>= 6.43). Resposta com `ret` = desafio do login antigo (< 6.43)."""
    for reply in api("/login", name=username, password=password):
        if "ret" in reply:
            raise RouterOsError("RouterOS anterior a 6.43, atualizar")


def _ctx() -> ssl.SSLContext:
    c = ssl.create_default_context()
    c.check_hostname = False  # a confiança vem do pin SHA-256, não da CA
    c.verify_mode = ssl.CERT_NONE
    return c


def _erro(e: Exception, logando: bool) -> RouterOsError:
    """Traduz exceções de rede/API em RouterOsError; nunca inclui a senha."""
    if isinstance(e, UnicodeEncodeError):
        return RouterOsError("Senha com caractere não ASCII")
    if isinstance(e, (TrapError, MultiTrapError)):  # a MK respondeu: nunca e falha de rede
        return RouterOsError("Login recusado (usuário ou senha)" if logando else f"Erro da API: {e}")
    if isinstance(e, TimeoutError):
        return SemConexao("API sem resposta (timeout)")
    if isinstance(e, ssl.SSLError):
        return RouterOsError(f"Falha no TLS: {getattr(e, "reason", None) or e.args[-1]}")
    if isinstance(e, (OSError, LibRouterosError)):
        return SemConexao("Conexão com a API recusada")
    raise e


def _com_api(host, user, password, pinned_sha256, timeout, usar, porta=8729, encoding="ASCII"):
    """Conecta (TLS fixado), roda usar(api, seen) e sempre fecha a conexão."""
    seen: list[str] = []
    ctx = _ctx()
    api = None
    logando = True
    try:
        api = librouteros.connect(
            host, user, password, port=porta, timeout=timeout,
            ssl_wrapper=lambda s: pinned_wrap(ctx, s, pinned_sha256, seen),
            login_method=_login, encoding=encoding)
        logando = False
        return usar(api, seen)
    except RouterOsError:  # inclui CertMismatch e "anterior a 6.43"
        raise
    except Exception as e:
        raise _erro(e, logando) from None  # from None: não vaza args da exceção original
    finally:
        if api is not None:
            api.close()


def _ifaces(api) -> dict[str, bool]:
    return {i["name"]: bool(i["running"]) for i in api("/interface/print")}


def fetch(host: str, user: str, password: str, pinned_sha256: str | None,
          timeout: float = 5.0) -> tuple[Snapshot, str]:
    """Síncrono; o worker chama via asyncio.to_thread. Devolve (snapshot, sha256 visto)."""
    def usar(api, seen):
        r = next(iter(api("/system/resource/print")))
        snap = Snapshot(
            version=r["version"].split(" (")[0],
            cpu=float(r["cpu-load"]),
            mem=100.0 * (1 - r["free-memory"] / r["total-memory"]),
            uptime=r["uptime"],
            ifaces=_ifaces(api),
            rb=_ficha(api, r),
            tuneis=ler_tuneis(api))
        return snap, (seen[0] if seen else "")
    return _com_api(host, user, password, pinned_sha256, timeout, usar)


_DURACAO = re.compile(r"(\d+)(ms|w|d|h|m|s)")
_UNIDADE = {"w": 604800, "d": 86400, "h": 3600, "m": 60, "s": 1, "ms": 0}
WG_DE_PE_S = 180  # o WireGuard renova o contato a cada 2 min com tráfego/keepalive


def segundos_ros(texto: str | None) -> int | None:
    """Duração do RouterOS ("1w2d3h4m5s", "500ms") em segundos; texto que não é duração vira None."""
    if not texto or not re.fullmatch(r"(\d+(ms|w|d|h|m|s))+", str(texto)):
        return None
    return sum(int(n) * _UNIDADE[u] for n, u in _DURACAO.findall(str(texto)))


def _menu(api, cmd: str) -> list[dict]:
    try:
        return list(api(cmd))
    except (TrapError, MultiTrapError):  # menu ausente (v6 sem WireGuard), sem permissão: só não mostra
        return []  # erro de conexão sobe: lista vazia apagaria os avisos em andamento


def _txt(v) -> str | None:
    """O librouteros converte "123" em int e "yes"/"no" em bool: volta a texto."""
    if v is None or v == "":
        return None
    return {True: "yes", False: "no"}[v] if isinstance(v, bool) else str(v)


def _int(v) -> int | None:
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def ler_tuneis(api) -> list[dict]:
    """Peers WireGuard (habilitados) e IPsec ativos. Menu ausente = vazio; erro de conexão sobe."""
    out, vistos = [], {}
    for p in _menu(api, "/interface/wireguard/peers/print"):
        if p.get("disabled") in (True, "true", "yes"):
            continue
        nome = (_txt(p.get("name")) or _txt(p.get("comment"))
                or f"{_txt(p.get('interface')) or ''} {_txt(p.get('endpoint-address')) or ''}".strip() or "peer")
        chave = _txt(p.get("public-key"))
        vistos[nome] = vistos.get(nome, 0) + 1
        if vistos[nome] > 1:
            nome = f"{nome} ({vistos[nome]})"
        contato = segundos_ros(p.get("last-handshake"))
        out.append({"tipo": "wireguard", "nome": nome, "chave": chave or nome, "contato_s": contato, "rx": _int(p.get("rx")), "tx": _int(p.get("tx")),
                    "situacao": "nunca" if contato is None else ("de_pe" if contato <= WG_DE_PE_S else "caido")})
    ipsec = {}  # um por endereço: na renovação a sessão antiga fica "expired" ao lado da nova
    for p in _menu(api, "/ip/ipsec/active-peers/print"):
        nome = _txt(p.get("remote-address")) or "peer"
        if nome in ipsec and (ipsec[nome].get("state") == "established" or p.get("state") != "established"):
            continue
        ipsec[nome] = p
    for p in ipsec.values():
        out.append({"tipo": "ipsec", "nome": _txt(p.get("remote-address")) or "peer",
                    "situacao": "de_pe" if p.get("state") == "established" else "caido",
                    "contato_s": segundos_ros(p.get("uptime")), "rx": _int(p.get("rx-bytes")), "tx": _int(p.get("tx-bytes"))})
    return out


def _ficha(api, resource: dict) -> dict:
    """/system/routerboard (CHR e x86 não têm); falha aqui não derruba o monitoramento."""
    try:
        rb = next(iter(api("/system/routerboard/print")), {})
    except Exception:
        rb = {}
    txt = lambda v: str(v) if v not in (None, "", False) else None
    return {"modelo": txt(rb.get("model")) or txt(resource.get("board-name")), "serie": txt(rb.get("serial-number")),
            "firmware": txt(rb.get("current-firmware")), "upgrade": txt(rb.get("upgrade-firmware")),
            "versao": resource["version"].split(" (")[0]}


def list_interfaces(host, user, password, pinned_sha256) -> list[tuple[str, bool]]:
    return _com_api(host, user, password, pinned_sha256, 5.0,
                    lambda api, seen: list(_ifaces(api).items()))


_MENUS_INVENTARIO = {
    "address": "/ip/address/print", "dhcp_network": "/ip/dhcp-server/network/print",
    "pool": "/ip/pool/print", "ipsec_policy": "/ip/ipsec/policy/print",
    "nat": "/ip/firewall/nat/print", "service": "/ip/service/print",
    "lease": "/ip/dhcp-server/lease/print", "arp": "/ip/arp/print"}


_MENUS_OPCIONAIS = {  # menu ausente/sem permissão (TrapError) vira lista vazia
    "bridge_host": "/interface/bridge/host/print",
    "bridge_port": "/interface/bridge/port/print",
    "neighbor": "/ip/neighbor/print"}


def fetch_inventario(host: str, user: str, password: str, pinned_sha256: str | None,
                     timeout: float = 10.0) -> dict:
    """Síncrono, só leitura: uma lista de linhas por menu, numa única sessão."""
    def usar(api, seen):
        out = {k: list(api(cmd)) for k, cmd in _MENUS_INVENTARIO.items()}
        for k, cmd in _MENUS_OPCIONAIS.items():
            try:
                out[k] = list(api(cmd))
            except TrapError:
                out[k] = []
        return out
    return _com_api(host, user, password, pinned_sha256, timeout, usar)


PORTA_API_ALT = 18729  # operadora que bloqueia a 8729: NAT na WAN da MK leva a 18729 para a 8729


def reboot(host: str, user: str, password: str, pinned_sha256: str | None, porta: int = 8729) -> None:
    """Síncrono. Exige a policy `reboot` no grupo do usuário (continua sem `write`)."""
    def usar(api, seen):
        try:
            list(api("/system/reboot"))
        except TrapError as e:
            if "permission" in str(e):
                raise RouterOsError("Usuário da MK sem permissão de reinício") from None
            raise
        except (OSError, LibRouterosError):
            pass  # a MK derruba a conexão ao reiniciar, às vezes antes de responder
    _com_api(host, user, password, pinned_sha256, 5.0, usar, porta)


def sessao(host: str, user: str, password: str, pinned_sha256: str | None, usar,
           porta: int = 8729, timeout: float = 10.0, encoding: str = "ASCII"):
    """Síncrono: abre a sessão e devolve usar(api). Sem permissão do nodebeat-rw vira mensagem própria.
    encoding="latin-1" faz ida e volta byte a byte: quem reescreve comentário não perde acento (ASCII os apaga)."""
    def _usar(api, seen):
        try:
            return usar(api)
        except (TrapError, MultiTrapError) as e:
            if user == "nodebeat-rw" and "permission" in str(e):
                raise RouterOsError("Usuário nodebeat-rw sem permissão de escrita") from None
            raise RouterOsError(str(e)) from None  # texto da propria MK (ex.: place-before recusado)
    return _com_api(host, user, password, pinned_sha256, timeout, _usar, porta, encoding)


async def na_mk(mk: dict, chamar: Callable[..., T], publico_primeiro: bool = False, executor=None) -> tuple[T, str]:
    """Tenta túnel, IP público e porta alternativa; só SemConexao pula para o próximo caminho.
    executor: pool próprio para chamadas longas (backup), sem ocupar o pool padrão das sondas."""
    passos = [("tunel", mk["ip_tunel"], {})]
    if mk.get("ip_publico"):
        passos += [("publico", mk["ip_publico"], {}), ("publico", mk["ip_publico"], {"porta": PORTA_API_ALT})]
    if publico_primeiro:
        passos.sort(key=lambda p: p[0] != "publico")
    erros: dict[str, str] = {}
    for rotulo, host, kw in passos:
        try:
            if executor is None:
                return await asyncio.to_thread(chamar, host, **kw), rotulo
            return await asyncio.get_running_loop().run_in_executor(executor, lambda: chamar(host, **kw)), rotulo
        except SemConexao as e:
            erros[rotulo] = e.detalhe
        except RouterOsError as e:
            erros[rotulo] = e.detalhe
            break
    nomes = {"tunel": "Túnel", "publico": "IP público"}
    raise RouterOsError(
        ". ".join(f"{nomes[k]}: {v}" for k, v in erros.items()) if len(erros) > 1 else next(iter(erros.values())))
