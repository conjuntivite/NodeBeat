"""Exportação de listas em CSV (Excel pt-BR) e PDF."""
import csv
import io

from fpdf import FPDF

_FORMULA = ("=", "+", "-", "@")


def _txt(v) -> str:
    return "" if v is None else str(v)


def csv_bytes(colunas: list[str], linhas: list[list]) -> bytes:
    """CSV com ';' e BOM, que o Excel em pt-BR abre direto; texto com cara de fórmula ganha um ' na frente."""
    buf = io.StringIO()
    w = csv.writer(buf, delimiter=";", lineterminator="\r\n")
    w.writerow(colunas)
    for linha in linhas:
        w.writerow(["'" + s if (s := _txt(v)).startswith(_FORMULA) else s for v in linha])
    return buf.getvalue().encode("utf-8-sig")


def _latin1(s: str) -> str:
    # as fontes padrão do PDF são latin-1: acentos passam, travessão vira hífen, o resto vira "?"
    return s.replace("—", "-").replace("–", "-").encode("latin-1", "replace").decode("latin-1")


class _Pdf(FPDF):
    def footer(self):
        self.set_y(-12)
        self.set_font("Helvetica", size=7)
        self.cell(0, 8, f"NodeBeat · página {self.page_no()}/{{nb}}", align="R")


def pdf_bytes(titulo: str, subtitulo: str, colunas: list[str], linhas: list[list]) -> bytes:
    """Tabela simples em A4 paisagem; o cabeçalho da tabela se repete em cada página."""
    pdf = _Pdf(orientation="L", format="A4")
    pdf.set_auto_page_break(True, margin=15)
    pdf.add_page()
    pdf.set_font("Helvetica", "B", 14)
    pdf.cell(0, 8, _latin1(titulo), new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Helvetica", size=9)
    pdf.cell(0, 6, _latin1(subtitulo), new_x="LMARGIN", new_y="NEXT")
    pdf.ln(3)
    pdf.set_font("Helvetica", size=8)
    with pdf.table(text_align="LEFT", line_height=5, repeat_headings=1) as tabela:
        for linha in [colunas, *linhas]:
            celulas = tabela.row()
            for v in linha:
                celulas.cell(_latin1(_txt(v)))
    return bytes(pdf.output())
