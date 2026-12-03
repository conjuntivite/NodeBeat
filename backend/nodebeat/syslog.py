"""Receptor de syslog UDP das MKs (via IPsec): IP de origem -> MK, filtra ruído, grava em lotes no Mongo."""
from __future__ import annotations

import asyncio
import logging
import time
from collections import Counter
from collections.abc import Callable
from datetime import UTC, datetime

import redis.asyncio
from motor.motor_asyncio import AsyncIOMotorClient

from . import dell, sonicwall, store
from .config import load_settings
from .eventos import evento, ruido

log = logging.getLogger(__name__)

MAX_DESCONHECIDOS = 50  # IPs distintos contados por minuto; o resto vai para "outros"
MAX_CHAVES_SONICWALL = 5000  # (tipo, IP) distintos por lote: varredura distribuída não estoura a memória
MAX_CHAVES_ENTRADA = 5000  # chaves de entrada da WAN por lote de 1 min (portas de entrada)
MAX_BLOQUEIOS_RECENTES = 20_000  # (IP, porta de origem) bloqueados lembrados para não contar o 537 que vem junto
LEMBRA_BLOQUEIO_S = 60
PORTA = 5514  # o compose publica 514 -> 5514 (container não-root, sem cap)


async def mapa_ips(db) -> dict[str, str | None]:
    """ip_tunel -> mk_id, ip -> eq:<id> para equipamentos, ip -> fw:<id> para firewalls; None quando o IP é de mais
    de uma MK (ou de mais de um equipamento). IP de MK e de equipamento ao mesmo tempo fica com a MK; firewall vence
    equipamento."""
    def montar(fontes) -> dict[str, str | None]:
        m: dict[str, str | None] = {}
        for ip, dono in fontes:
            m[ip] = None if ip in m else dono
        return m

    mks = montar((mk["ip_tunel"], mk["id"]) for mk in await store.list_mks(db))
    eqs = montar((eq["ip"], f"eq:{eq['id']}") for eq in await store.listar_equipamentos(db))
    fws = montar((fw["ip"], f"fw:{fw['id']}") for fw in await store.listar_firewalls(db))
    return eqs | fws | mks


class Receptor(asyncio.DatagramProtocol):
    def __init__(self, mapa: dict[str, str | None], fila: asyncio.Queue, pedir_recarga: Callable[[], None],
                 ip_origem: str | None = None, limite_por_s: int = 50,
                 relogio: Callable[[], float] = time.monotonic, redes: list[str] = [],
                 captura: bool = False, limite_fw_por_s: int = 200, ips_sede: list[str] = []) -> None:
        self.mapa = mapa
        self.fila = fila
        self.pedir_recarga = pedir_recarga
        self.ip_origem = ip_origem
        self.limite_por_s = limite_por_s
        self.relogio = relogio
        self.redes = redes
        self.captura = captura
        self.limite_fw_por_s = limite_fw_por_s
        self.ips_sede = ips_sede
        self.visto: dict[str, datetime] = {}  # fw_id -> último datagrama (de segurança ou não): vigia do firewall mudo
        self.descartes: Counter = Counter()
        self.sonicwall: Counter = Counter()  # (tipo, IP de origem) -> n desde o último lote (gravar_sonicwall)
        # (fw_id, proto, porta, ip_publico, ip_interno, porta_interna, ip_externo, regra, resultado) -> n / bytes
        self.entradas_n: Counter = Counter()
        self.entradas_bytes: Counter = Counter()
        self.bloqueios_recentes: dict[tuple, float] = {}  # ordem de inserção: o mais antigo sai primeiro
        self._janela: dict[str, tuple[int, int]] = {}

    def datagram_received(self, data: bytes, addr) -> None:
        if not data:
            return
        ip = addr[0]
        if ip not in self.mapa:
            # ponytail: varre as chaves (<= 51); contador à parte se a varredura pesar. Teto contra origem forjada.
            chave = ("desconhecido", ip)
            if chave not in self.descartes and sum(1 for k in self.descartes if k[0] == "desconhecido") >= MAX_DESCONHECIDOS:
                chave = ("desconhecido", "outros")
            self.descartes[chave] += 1
            self.pedir_recarga()
            return
        mk_id = self.mapa[ip]
        if mk_id is None:
            self.descartes["ambiguo", ip] += 1
            return
        if mk_id.startswith("fw:"):
            fw_id = mk_id[3:]
            self.visto[fw_id] = datetime.now(UTC)
            self._entrada(fw_id, data)
            m = sonicwall.codigo(data)
            if m in sonicwall.AGREGADOS or (m in sonicwall.RUIDO and not self.captura):
                if (a := sonicwall.ataque(data)) is None:
                    self.descartes["nao_seguranca", fw_id] += 1
                elif a in self.sonicwall or len(self.sonicwall) < MAX_CHAVES_SONICWALL:
                    self.sonicwall[a] += 1
                else:
                    self.descartes["sonicwall_teto", ""] += 1
                return
            ev = sonicwall.evento(data, fw_id, datetime.now(UTC), self.redes, self.captura, self.ips_sede)
            if ev is None:
                self.descartes["nao_seguranca", fw_id] += 1
                return
            if not self._cabe(mk_id, self.limite_fw_por_s):
                self.descartes["limite_fw", fw_id] += 1
                return
        else:
            if mk_id.startswith("eq:"):  # só o Dell manda syslog; o UniFi vem pela API
                ev = dell.evento(data, mk_id, datetime.now(UTC))
                if ev is None:
                    return
            else:
                ev = evento(data, mk_id, datetime.now(UTC))
                if ruido(ev, self.ip_origem):
                    return
            if not self._cabe(mk_id, self.limite_por_s):
                self.descartes["limite", mk_id] += 1
                return
        try:
            self.fila.put_nowait(ev)
        except asyncio.QueueFull:
            self.descartes["fila_cheia", ""] += 1

    def _entrada(self, fw_id: str, data: bytes) -> None:
        """Soma a linha de entrada da WAN; o 537 sem resposta que ecoa um bloqueio recente não conta."""
        e = sonicwall.entrada(data)
        if e is None:
            return
        agora, origem = self.relogio(), (e["ip_externo"], e["src_porta"])
        if e["resultado"] == "bloqueado":
            self.bloqueios_recentes.pop(origem, None)
            if len(self.bloqueios_recentes) >= MAX_BLOQUEIOS_RECENTES:
                del self.bloqueios_recentes[next(iter(self.bloqueios_recentes))]
            self.bloqueios_recentes[origem] = agora
        elif e["resultado"] == "sem_resposta":
            visto = self.bloqueios_recentes.pop(origem, None)
            if visto is not None and agora - visto <= LEMBRA_BLOQUEIO_S:
                return
        chave = (fw_id, e["proto"], e["porta"], e["ip_publico"], e["ip_interno"], e["porta_interna"],
                 e["ip_externo"], e["regra"], e["resultado"])
        if chave not in self.entradas_n and len(self.entradas_n) >= MAX_CHAVES_ENTRADA:
            self.descartes["entrada_teto", ""] += 1
            return
        self.entradas_n[chave] += 1
        self.entradas_bytes[chave] += e["bytes"]

    def _cabe(self, dono: str, limite: int) -> bool:
        # ponytail: janela fixa; token bucket se rajada legítima se perder
        seg = int(self.relogio())
        s, n = self._janela.get(dono, (seg, 0))
        if s != seg:
            n = 0
        if n >= limite:
            return False
        self._janela[dono] = (seg, n + 1)
        return True


async def gravar(db, fila: asyncio.Queue, intervalo_s: float = 1.0, lote: int = 500) -> None:
    loop = asyncio.get_running_loop()
    while True:
        docs = [await fila.get()]
        fim = loop.time() + intervalo_s
        while len(docs) < lote and (resto := fim - loop.time()) > 0:
            try:
                docs.append(await asyncio.wait_for(fila.get(), resto))
            except TimeoutError:
                break
        try:
            await store.inserir_eventos(db, [d for d in docs if "fw_id" not in d])
            await store.inserir_eventos_fw(db, [d for d in docs if "fw_id" in d])
        except Exception as e:  # ponytail: lote perdido se o Mongo cair; o UDP já é com perda
            log.warning("gravação de eventos falhou: %s", type(e).__name__)


async def gravar_sonicwall(db, rec: Receptor, intervalo_s: float = 10.0) -> None:
    """A cada `intervalo_s`, grava um doc por (tipo, IP) com o total do intervalo (ataques_sonicwall, TV)."""
    while True:
        await asyncio.sleep(intervalo_s)
        lote, rec.sonicwall = rec.sonicwall, Counter()
        agora = datetime.now(UTC)
        try:
            await store.inserir_ataques_sonicwall(
                db, [{"ip": ip, "tipo": tipo, "n": n, "quando": agora} for (tipo, ip), n in lote.items()])
        except Exception as e:  # ponytail: lote perdido se o Mongo cair, como em gravar
            log.warning("gravação dos ataques do SonicWall falhou: %s", type(e).__name__)


_CAMPOS_ENTRADA = ("fw_id", "proto", "porta", "ip_publico", "ip_interno", "porta_interna", "ip_externo", "regra",
                   "resultado")


async def gravar_entradas(db, rec: Receptor, intervalo_s: float = 60.0) -> None:
    """A cada `intervalo_s`, grava um doc por chave de entrada da WAN com o total do minuto (entradas_fw)."""
    while True:
        await asyncio.sleep(intervalo_s)
        ns, bs = rec.entradas_n, rec.entradas_bytes
        rec.entradas_n, rec.entradas_bytes = Counter(), Counter()
        agora = datetime.now(UTC)
        try:
            await store.inserir_entradas_fw(db, [dict(zip(_CAMPOS_ENTRADA, k)) | {"quando": agora, "n": n, "bytes": bs[k]}
                                                 for k, n in ns.items()])
        except Exception as e:  # ponytail: lote perdido se o Mongo cair, como em gravar
            log.warning("gravação das entradas do SonicWall falhou: %s", type(e).__name__)


async def main() -> None:
    logging.basicConfig(level=logging.INFO)
    s = load_settings()
    r = redis.asyncio.Redis.from_url(s.redis_url, decode_responses=True)
    db = AsyncIOMotorClient(s.mongo_url).get_default_database("nodebeat")
    await store.garantir_indices_eventos(db, s.syslog_dias)
    await store.garantir_indices_eventos_fw(db, s.syslog_dias)
    await store.garantir_indices_sonicwall(db, s.syslog_dias)
    await store.garantir_indices_entradas(db, s.entradas_dias)
    fila: asyncio.Queue = asyncio.Queue(maxsize=10_000)
    recarga = asyncio.Event()
    rec = Receptor(await mapa_ips(db), fila, recarga.set, s.ip_origem, redes=s.sede_redes, captura=s.fw_captura,
                   ips_sede=s.ips_publicos_sede)
    loop = asyncio.get_running_loop()
    await loop.create_datagram_endpoint(lambda: rec, local_addr=("0.0.0.0", PORTA))

    async def recarregar() -> None:
        ultima = loop.time()
        while True:
            try:
                await asyncio.wait_for(recarga.wait(), 60)
            except TimeoutError:
                pass
            espera = 10 - (loop.time() - ultima)  # intervalo mínimo entre recargas
            if espera > 0:
                await asyncio.sleep(espera)
            recarga.clear()
            ultima = loop.time()
            try:
                rec.mapa = await mapa_ips(db)
            except Exception as e:
                log.warning("recarga do mapa falhou: %s", type(e).__name__)

    async def vivo() -> None:
        while True:
            try:
                await r.set("syslog:vivo", datetime.now(UTC).isoformat(), ex=90)
                for fw_id, quando in list(rec.visto.items()):
                    await r.set(f"fw:visto:{fw_id}", quando.isoformat(), ex=86400)
            except Exception as e:
                log.warning("syslog:vivo falhou: %s", type(e).__name__)
            await asyncio.sleep(30)

    async def log_descartes() -> None:
        while True:
            await asyncio.sleep(60)
            if rec.descartes:
                log.info("descartes no último minuto: %s", dict(rec.descartes))
                rec.descartes.clear()

    tarefas = [asyncio.create_task(c) for c in (gravar(db, fila), gravar_sonicwall(db, rec), gravar_entradas(db, rec),
                                                recarregar(), vivo(), log_descartes())]
    await asyncio.gather(*tarefas)  # qualquer tarefa que morra derruba o processo (restart do compose)


if __name__ == "__main__":
    asyncio.run(main())
