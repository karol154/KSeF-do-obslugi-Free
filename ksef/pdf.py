"""Wizualizacja PDF: faktura FA(2)/FA(3) z kodem QR KSeF (KOD I)."""
from __future__ import annotations

import base64
import hashlib
import os
from xml.sax.saxutils import escape

from lxml import etree
from reportlab.graphics import renderPDF
from reportlab.graphics.barcode.qr import QrCodeWidget
from reportlab.graphics.shapes import Drawing
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import Flowable, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

QR_URL = {"test": "https://qr-test.ksef.mf.gov.pl", "demo": "https://qr-demo.ksef.mf.gov.pl",
          "prod": "https://qr.ksef.mf.gov.pl"}
_FONT_DIRS = ["/usr/share/fonts/truetype/dejavu", "/usr/share/fonts/dejavu", "/usr/share/fonts/TTF",
              "C:/Windows/Fonts"]
_font = None


def _czcionki():
    """DejaVu Sans – polskie znaki (Debian: pakiet fonts-dejavu-core)."""
    global _font
    if _font:
        return _font
    for d in _FONT_DIRS:
        z, b = os.path.join(d, "DejaVuSans.ttf"), os.path.join(d, "DejaVuSans-Bold.ttf")
        if os.path.exists(z) and os.path.exists(b):
            pdfmetrics.registerFont(TTFont("DV", z))
            pdfmetrics.registerFont(TTFont("DV-B", b))
            _font = ("DV", "DV-B")
            return _font
    _font = ("Helvetica", "Helvetica-Bold")  # bez polskich znaków – zainstaluj fonts-dejavu-core
    return _font


def link_weryfikacyjny(xml: bytes, srodowisko="test") -> str:
    """KOD I: <qr>/invoice/<NIP sprzedawcy>/<P_1 DD-MM-RRRR>/<SHA-256 Base64URL pliku>."""
    d = _Dane(xml)
    rrrr, mm_, dd = d.t("Fa/P_1").split("-")
    skrot = base64.urlsafe_b64encode(hashlib.sha256(xml).digest()).decode().rstrip("=")
    return f"{QR_URL[srodowisko]}/invoice/{d.t('Podmiot1/DaneIdentyfikacyjne/NIP')}/{dd}-{mm_}-{rrrr}/{skrot}"


class _Dane:
    def __init__(self, xml: bytes):
        self.doc = etree.fromstring(xml, etree.XMLParser(no_network=True, resolve_entities=False))

    def _xp(self, sciezka, el=None):
        kroki = "/".join(f"*[local-name()='{k}']" for k in sciezka.split("/"))
        return (el if el is not None else self.doc).xpath(("./" if el is not None else "/*/") + kroki)

    def t(self, sciezka, el=None, dom=""):
        r = self._xp(sciezka, el)
        return (r[0].text or "").strip() if r else dom

    def wszystkie(self, sciezka):
        return self._xp(sciezka)


class _QR(Flowable):
    def __init__(self, url, etykieta, rozmiar=32 * mm):
        super().__init__()
        self.url, self.etykieta, self.r = url, etykieta, rozmiar
        self.width, self.height = rozmiar + 40 * mm, rozmiar + 6 * mm

    def draw(self):
        w = QrCodeWidget(self.url, barLevel="M")
        b = w.getBounds()
        d = Drawing(self.r, self.r, transform=[self.r / (b[2] - b[0]), 0, 0, self.r / (b[3] - b[1]), 0, 0])
        d.add(w)
        renderPDF.draw(d, self.canv, 0, 6 * mm)
        self.canv.setFont(_czcionki()[1], 7)
        self.canv.drawString(0, 2 * mm, self.etykieta)


def _kw(v):
    try:
        return f"{float(v):,.2f}".replace(",", " ").replace(".", ",")
    except (TypeError, ValueError):
        return v or ""


def generuj_pdf(xml: bytes, sciezka_pdf: str, numer_ksef: str | None = None, srodowisko="test"):
    """Tworzy PDF z XML faktury. Pod kodem QR: numer KSeF albo 'OFFLINE' (gdy numeru jeszcze nie ma)."""
    zw, gr = _czcionki()
    d = _Dane(xml)
    e = lambda *arg, **kw: escape(d.t(*arg, **kw))      # w Paragraph: znaki < > & z faktury to tekst, a nie znaczniki
    s = ParagraphStyle("n", fontName=zw, fontSize=8.5, leading=11)
    sb = ParagraphStyle("b", parent=s, fontName=gr)
    tyt = ParagraphStyle("t", parent=s, fontName=gr, fontSize=15, leading=19)
    el = []
    waluta = d.t("Fa/KodWaluty", dom="PLN")
    el.append(Paragraph(f"Faktura {e('Fa/RodzajFaktury')} nr {e('Fa/P_2')}", tyt))
    el.append(Paragraph(f"Data wystawienia: {e('Fa/P_1')}"
                        + (f", miejsce: {e('Fa/P_1M')}" if e("Fa/P_1M") else "")
                        + (f" &nbsp;&nbsp; Data dostawy/usługi: {e('Fa/P_6')}" if e("Fa/P_6") else ""), s))
    el.append(Paragraph(f"Numer KSeF: <b>{numer_ksef or 'nie nadano (OFFLINE)'}</b>", s))
    el.append(Spacer(1, 5 * mm))

    def podmiot(tag, nagl):
        a1, a2 = e(f"{tag}/Adres/AdresL1"), e(f"{tag}/Adres/AdresL2")
        return [Paragraph(nagl, sb), Paragraph(e(f"{tag}/DaneIdentyfikacyjne/Nazwa"), s),
                Paragraph(f"NIP: {e(f'{tag}/DaneIdentyfikacyjne/NIP')}", s), Paragraph(a1, s), Paragraph(a2, s)]
    t = Table([[podmiot("Podmiot1", "Sprzedawca"), podmiot("Podmiot2", "Nabywca")]], colWidths=[90 * mm, 90 * mm])
    t.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("BOX", (0, 0), (0, 0), .5, colors.grey),
                           ("BOX", (1, 0), (1, 0), .5, colors.grey), ("LEFTPADDING", (0, 0), (-1, -1), 6)]))
    el += [t, Spacer(1, 5 * mm)]

    wiersze = [["Lp", "Nazwa", "J.m.", "Ilość", "Cena netto", "Wartość netto", "VAT %"]]
    for w in d.wszystkie("Fa/FaWiersz"):
        wiersze.append([d.t("NrWierszaFa", w), Paragraph(e("P_7", w), s), d.t("P_8A", w), d.t("P_8B", w),
                        _kw(d.t("P_9A", w)), _kw(d.t("P_11", w)), d.t("P_12", w)])
    tw = Table(wiersze, colWidths=[9 * mm, 71 * mm, 14 * mm, 16 * mm, 24 * mm, 28 * mm, 16 * mm], repeatRows=1)
    tw.setStyle(TableStyle([("FONTNAME", (0, 0), (-1, -1), zw), ("FONTNAME", (0, 0), (-1, 0), gr),
                            ("FONTSIZE", (0, 0), (-1, -1), 8), ("GRID", (0, 0), (-1, -1), .3, colors.grey),
                            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#eeeeee")),
                            ("ALIGN", (3, 1), (-1, -1), "RIGHT"), ("VALIGN", (0, 0), (-1, -1), "MIDDLE")]))
    el += [tw, Spacer(1, 4 * mm)]

    stawki = [("23", "P_13_1", "P_14_1"), ("8", "P_13_2", "P_14_2"), ("5", "P_13_3", "P_14_3"),
              ("4 (ryczałt taxi)", "P_13_4", "P_14_4"), ("OSS", "P_13_5", "P_14_5"),
              ("0 (kraj)", "P_13_6_1", None), ("0 (WDT)", "P_13_6_2", None), ("0 (eksport)", "P_13_6_3", None),
              ("zw", "P_13_7", None), ("np (poza krajem)", "P_13_8", None), ("np (usługi UE, art. 100)", "P_13_9", None),
              ("odwrotne obciążenie", "P_13_10", None), ("marża", "P_13_11", None)]
    podsum = [["Stawka", "Netto", "VAT"]]
    for st, pn, pv in stawki:
        if d.t(f"Fa/{pn}"):
            podsum.append([st, _kw(d.t(f"Fa/{pn}")), _kw(d.t(f"Fa/{pv}")) if pv and d.t(f"Fa/{pv}") else "-"])
    podsum.append(["Razem brutto", "", f"{_kw(d.t('Fa/P_15'))} {waluta}"])
    tp = Table(podsum, colWidths=[42 * mm, 30 * mm, 35 * mm], hAlign="RIGHT")
    tp.setStyle(TableStyle([("FONTNAME", (0, 0), (-1, -1), zw), ("FONTNAME", (0, -1), (-1, -1), gr),
                            ("FONTNAME", (0, 0), (-1, 0), gr), ("FONTSIZE", (0, 0), (-1, -1), 8.5),
                            ("GRID", (0, 0), (-1, -1), .3, colors.grey), ("ALIGN", (1, 0), (-1, -1), "RIGHT")]))
    el += [tp, Spacer(1, 4 * mm)]
    if d.t("Fa/Platnosc/TerminPlatnosci/Termin"):
        nrb = e("Fa/Platnosc/RachunekBankowy/NrRB")
        el.append(Paragraph(f"Termin płatności: {e('Fa/Platnosc/TerminPlatnosci/Termin')}"
                            + (f", rachunek: {nrb}" if nrb else ""), s))
    el.append(Spacer(1, 6 * mm))
    try:
        url = link_weryfikacyjny(xml, srodowisko)
        el.append(Paragraph("Sprawdź fakturę w KSeF:", sb))
        el.append(_QR(url, numer_ksef or "OFFLINE"))
        el.append(Paragraph(f'<font size="6">{url}</font>', s))
    except Exception:  # noqa: BLE001 – brak danych do kodu QR nie blokuje PDF
        pass
    el.append(Spacer(1, 3 * mm))
    el.append(Paragraph('<font size="6" color="grey">Wizualizacja pliku XML faktury ustrukturyzowanej '
                        'wygenerowana przez ksef-app. Dokumentem źródłowym jest plik XML w KSeF.</font>', s))
    tmp = sciezka_pdf + ".tmp"
    try:
        SimpleDocTemplate(tmp, pagesize=A4, leftMargin=14 * mm, rightMargin=14 * mm, topMargin=14 * mm,
                          bottomMargin=14 * mm, title=f"Faktura {d.t('Fa/P_2')}").build(el)
        os.replace(tmp, sciezka_pdf)
    finally:                            # np. pełny dysk
        if os.path.exists(tmp):
            os.remove(tmp)
    return sciezka_pdf


# ------------------------------------------------------------------ UPO
