"""Comportamento de um IP atacante e a ação que a pessoa deve tomar (puro). O NodeBeat só sugere: não bloqueia nada."""
from __future__ import annotations

from datetime import date, datetime, timedelta

from .rules import SP

RAJADA_N, RAJADA_JANELA = 10, timedelta(minutes=10)
PORTAS_SCAN = 10
DIAS_RECORRENTE = 2
MESMA_PORTA_MIN = 2

# (comportamento, ação): a primeira regra que bater vence; cliente vem antes de tudo (nunca sugerir bloquear cliente)
CLIENTE = ("Cliente validado", "Monitoramento de disponibilidade")
BOTNET = ("Botnet", "Bloqueio pelo SonicWall")
FLOOD = ("Possível flood", "Investigar possível flood")
PORT_SCAN = ("Possível port scan", "Alerta de possível port scan")
ESTRANGEIRO = ("Estrangeiro recorrente", "Alerta de segurança")
MESMA_PORTA = ("Mesma porta", "Verificar possível equipamento de cliente")


def dia_br(d: datetime) -> date:
    return d.astimezone(SP).date()


def rajada(tempos: list[datetime]) -> bool:
    """Algum intervalo de RAJADA_JANELA com RAJADA_N tentativas ou mais; `tempos` em ordem."""
    return any(tempos[i + RAJADA_N - 1] - tempos[i] <= RAJADA_JANELA for i in range(len(tempos) - RAJADA_N + 1))


def classificar(*, cliente: bool, botnet: bool, rajada: bool, portas: set[str], pais: str | None, dias: set[date],
                tentativas: int) -> dict | None:
    regras = (
        (cliente, CLIENTE),
        (botnet, BOTNET),
        (rajada, FLOOD),
        (len(portas) >= PORTAS_SCAN, PORT_SCAN),
        (pais is not None and pais != "BR" and len(dias) >= DIAS_RECORRENTE, ESTRANGEIRO),
        (pais == "BR" and len(portas) == 1 and tentativas >= MESMA_PORTA_MIN, MESMA_PORTA),
    )
    for bateu, (comportamento, acao) in regras:
        if bateu:
            return {"comportamento": comportamento, "acao": acao}
    return None
