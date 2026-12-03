from nodebeat import relatorio


def test_csv_abre_no_excel():
    b = relatorio.csv_bytes(["IP", "País"], [["179.238.105.35", "Chile"], ["77.91.71.30", None]])
    assert b.startswith(b"\xef\xbb\xbf")  # BOM: o Excel lê os acentos
    assert b.decode("utf-8-sig").splitlines() == ["IP;País", "179.238.105.35;Chile", "77.91.71.30;"]


def test_csv_neutraliza_formula():
    # comentário da MK vem de fora: não pode virar fórmula na planilha
    linha = relatorio.csv_bytes(["c"], [["=HYPERLINK(1)"], ["+1"], ["-1"], ["@x"]]).decode("utf-8-sig").splitlines()
    assert linha[1:] == ["'=HYPERLINK(1)", "'+1", "'-1", "'@x"]


def test_pdf_com_acentos_e_simbolos():
    b = relatorio.pdf_bytes("IPs bloqueados", "últimas 24 h · 2 IPs", ["IP", "Tipo"],
                            [["179.238.105.35", "GEO-IP — ↗ 日本"], ["77.91.71.30", None]])
    assert b.startswith(b"%PDF")
