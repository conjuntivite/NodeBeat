"""Gera nodebeat/dados/oui.csv.gz (prefixo de 6 hex,fabricante) a partir do registro MA-L da IEEE.

Roda à mão, fora do container, de tempos em tempos; o arquivo gerado é commitado.
Uso: python scripts/atualizar_oui.py [oui.csv baixado antes, ex. com curl, se o TLS da rede atrapalhar]
"""
import csv
import gzip
import io
import sys
import urllib.request
from pathlib import Path

DESTINO = Path(__file__).resolve().parent.parent / "nodebeat" / "dados" / "oui.csv.gz"
URL = "https://standards-oui.ieee.org/oui/oui.csv"


def main() -> None:
    if len(sys.argv) > 1:
        texto = Path(sys.argv[1]).read_text("utf-8", errors="replace")
    else:
        req = urllib.request.Request(URL, headers={"User-Agent": "oui-atualizar/1.0"})
        with urllib.request.urlopen(req, timeout=120) as r:
            texto = r.read().decode("utf-8", errors="replace")
    linhas = sorted({(row["Assignment"].upper(), row["Organization Name"].strip())
                     for row in csv.DictReader(io.StringIO(texto)) if len(row.get("Assignment") or "") == 6})
    out = io.StringIO()
    csv.writer(out, lineterminator="\n").writerows(linhas)
    DESTINO.write_bytes(gzip.compress(out.getvalue().encode(), mtime=0))
    print(f"{len(linhas)} prefixos -> {DESTINO}")


if __name__ == "__main__":
    main()
