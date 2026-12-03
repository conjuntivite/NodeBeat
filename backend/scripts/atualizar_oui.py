"""Gera nodebeat/dados/oui.csv.gz (prefixo de 6, 7 ou 9 hex,fabricante) dos registros MA-L, MA-M e MA-S da IEEE.

Roda à mão, fora do container, de tempos em tempos; o arquivo gerado é commitado.
Uso: python scripts/atualizar_oui.py [oui.csv mam.csv oui36.csv baixados antes, ex. com curl, se o TLS atrapalhar]
"""
import csv
import gzip
import io
import sys
import urllib.request
from pathlib import Path

DESTINO = Path(__file__).resolve().parent.parent / "nodebeat" / "dados" / "oui.csv.gz"
URLS = ["https://standards-oui.ieee.org/oui/oui.csv", "https://standards-oui.ieee.org/oui28/mam.csv",
        "https://standards-oui.ieee.org/oui36/oui36.csv"]


def main() -> None:
    textos = [Path(a).read_text("utf-8", errors="replace") for a in sys.argv[1:]]
    for url in URLS[len(textos):]:
        req = urllib.request.Request(url, headers={"User-Agent": "oui-atualizar/1.0"})
        with urllib.request.urlopen(req, timeout=120) as r:
            textos.append(r.read().decode("utf-8", errors="replace"))
    linhas = sorted({(row["Assignment"].upper(), row["Organization Name"].strip())
                     for texto in textos for row in csv.DictReader(io.StringIO(texto))
                     if len(row.get("Assignment") or "") in (6, 7, 9)})
    out = io.StringIO()
    csv.writer(out, lineterminator="\n").writerows(linhas)
    DESTINO.write_bytes(gzip.compress(out.getvalue().encode(), mtime=0))
    print(f"{len(linhas)} prefixos -> {DESTINO}")


if __name__ == "__main__":
    main()
