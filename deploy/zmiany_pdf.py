#!/usr/bin/env python3
"""PDF ze zmianami we wszystkich wersjach Free, od najnowszej, z pliku ZMIANY.md. Uruchamia go deploy/wydaj.sh:
  python3 deploy/zmiany_pdf.py PLIK.pdf"""
import os
import re
import sys
from xml.sax.saxutils import escape

TU = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, TU)
from reportlab.lib import colors  # noqa: E402
from reportlab.lib.pagesizes import A4  # noqa: E402
from reportlab.lib.styles import ParagraphStyle  # noqa: E402
from reportlab.lib.units import mm  # noqa: E402
from reportlab.platypus import CondPageBreak, Paragraph, SimpleDocTemplate, Table, TableStyle  # noqa: E402

from ksef import NAZWA, pdf, wersje  # noqa: E402

MIESIACE = "stycznia lutego marca kwietnia maja czerwca lipca sierpnia września października listopada grudnia".split()
NIEBIESKI, SZARY = colors.HexColor("#0b3d78"), colors.HexColor("#56606e")


def data(d: str) -> str:
    r, m, dz = d.split("-")
    return f"{int(dz)} {MIESIACE[int(m) - 1]} {r}"


def tekst(t: str) -> str:
    return re.sub(r"`([^`]+)`", r"<b>\1</b>", escape(t))


def main(cel: str):
    zwykla, gruba = pdf._czcionki()
    if zwykla == "Helvetica":
        sys.exit("Brak czcionek DejaVu (pakiet fonts-dejavu-core): w PDF nie byłoby polskich liter.")
    styl = lambda n, **k: ParagraphStyle(n, **{"fontName": zwykla, "fontSize": 9.5, "leading": 14, **k})
    tytul = styl("t", fontName=gruba, fontSize=20, leading=25, textColor=NIEBIESKI)
    pod, punkt = styl("p", fontSize=10.5, textColor=SZARY, spaceAfter=8), styl("b", leftIndent=11, bulletIndent=1, spaceAfter=3)
    naglowek, prawy = styl("n", fontName=gruba, fontSize=12.5, leading=16, textColor=NIEBIESKI), styl("d", textColor=SZARY, alignment=2, leading=16)
    lista = wersje.zmiany(TU)
    najnowsza = next(iter(lista.values()))
    dok = SimpleDocTemplate(cel, pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm, topMargin=16 * mm, bottomMargin=18 * mm,
                            title="Zmiany w programie Free", author="Free", lang="pl")
    szer = dok.width - 12                              # ramka strony ma po 6 pt marginesu
    tresc = [Paragraph("Zmiany w programie Free", tytul),
             Paragraph(f"Wszystkie wersje od najnowszej. Najnowsza: {NAZWA}, {data(najnowsza['data'])}.", pod)]
    for n, w in lista.items():
        tresc.append(CondPageBreak(32 * mm))            # nagłówek nie zostaje sam na dole strony
        tresc.append(Table([[Paragraph(escape(wersje.nazwa(n)), naglowek), Paragraph(data(w["data"]), prawy)]], colWidths=[szer * .6, szer * .4],
                           spaceBefore=9, spaceAfter=5, style=TableStyle([("LINEBELOW", (0, 0), (-1, -1), 1, NIEBIESKI), ("LEFTPADDING", (0, 0), (-1, -1), 0),
                                                                          ("RIGHTPADDING", (0, 0), (-1, -1), 0), ("BOTTOMPADDING", (0, 0), (-1, -1), 3)])))
        tresc += [Paragraph(tekst(o), punkt, bulletText="•") for o in w["opis"]]

    def stopka(c, d):
        c.setFont(zwykla, 8)
        c.setFillColor(SZARY)
        c.drawString(18 * mm, 10 * mm, NAZWA)
        c.drawRightString(A4[0] - 18 * mm, 10 * mm, f"strona {d.page}")
    dok.build(tresc, onFirstPage=stopka, onLaterPages=stopka)


if __name__ == "__main__":
    main(sys.argv[1])
