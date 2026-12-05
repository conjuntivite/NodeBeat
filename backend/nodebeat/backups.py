"""Backup diário das MKs (lote 5c): guardar cifrado, girar 3 dias e comparar o .rsc."""
from __future__ import annotations

import difflib
import hashlib
from datetime import datetime
from pathlib import Path

from cryptography.fernet import Fernet

from nodebeat.rules import SP

MANTER = 3
NOMES = {"backup": "nb-backup.backup", "rsc": "nb-export.rsc"}


def dia_de(agora: datetime) -> str:
    return agora.astimezone(SP).date().isoformat()


def _arq(raiz: Path, mk_id: str, dia: str, formato: str) -> Path:
    return Path(raiz) / mk_id / f"{dia}.{formato}.enc"


async def guardar(db, raiz: Path, chave: str, mk_id: str, dia: str, arquivos: dict[str, bytes], agora: datetime) -> None:
    """Cifra e grava o dia (sobrescreve o mesmo dia); só depois apaga os dias além dos MANTER mais recentes."""
    f = Fernet(chave.encode())
    (Path(raiz) / mk_id).mkdir(parents=True, exist_ok=True)
    for formato, dados in arquivos.items():
        destino = _arq(raiz, mk_id, dia, formato)
        tmp = destino.with_suffix(".tmp")
        tmp.write_bytes(f.encrypt(dados))
        tmp.replace(destino)
    await db.backups.update_one({"_id": f"{mk_id}:{dia}"}, {"$set": {
        "mk_id": mk_id, "dia": dia, "em": agora,
        "tamanhos": {k: len(v) for k, v in arquivos.items()},
        "sha256": {k: hashlib.sha256(v).hexdigest() for k, v in arquivos.items()}}}, upsert=True)
    for velho in (await listar(db, mk_id))[MANTER:]:
        for formato in NOMES:
            _arq(raiz, mk_id, velho["dia"], formato).unlink(missing_ok=True)
        await db.backups.delete_one({"_id": f"{mk_id}:{velho['dia']}"})


async def listar(db, mk_id: str) -> list[dict]:
    return [d async for d in db.backups.find({"mk_id": mk_id}, {"_id": 0}).sort("dia", -1)]


def ler(raiz: Path, chave: str, mk_id: str, dia: str, formato: str) -> bytes:
    return Fernet(chave.encode()).decrypt(_arq(raiz, mk_id, dia, formato).read_bytes())


def _corpo(texto: str) -> list[str]:
    linhas = texto.splitlines()
    i = 0
    while i < len(linhas) and linhas[i].startswith("#"):
        i += 1
    return linhas[i:]


def mudancas(antes: str, depois: str) -> list[tuple[str, str]]:
    """Só as linhas que entraram (+) ou saíram (-), sem o cabeçalho de comentários (data, software id...)."""
    return [(l[0], l[1:]) for l in difflib.unified_diff(_corpo(antes), _corpo(depois), lineterm="", n=0)
            if l[:1] in "+-" and not l.startswith(("+++", "---"))]
