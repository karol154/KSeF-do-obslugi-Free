"""Główny arkusz raportu: jeden wiersz na odebraną fakturę, z tym, co potrzebne do decyzji o zapłacie i do kosztów.

Kolumny: numery, data wpływu do KSeF, dostawca, kategoria kosztu, netto, VAT, brutto, termin i status.
Kwoty są w walucie faktury, sumy osobno dla każdej waluty, podział na kategorie i statusy w PLN."""
from __future__ import annotations

import datetime as dt
from decimal import Decimal

from openpyxl.styles import Alignment, PatternFill

from . import analizy, antyscam
from .analizy import DATA, KWOTA
from .oznaczenia import BEZ_KATEGORII, DO_ZAPLATY, OPLACONA

TYTUL = "Zestawienie"
KOLUMNY = [("Numer KSeF", None, 38), ("Numer faktury", None, 26), ("Data wpływu do KSeF", DATA, 13), ("Dostawca", None, 36), ("NIP", None, 15),
           ("Kategoria kosztu", None, 20), ("Kwota netto", KWOTA, 15), ("Kwota VAT", KWOTA, 14), ("Kwota brutto", KWOTA, 15), ("Waluta", None, 9),
           ("Termin płatności", DATA, 13), ("Status", None, 13), ("Do terminu", None, 20)]
PO_TERMINIE = PatternFill("solid", fgColor="F8D7DA")


def po_terminie(f, dzis: dt.date) -> bool:
    return f["status"] == DO_ZAPLATY and f["a"]["termin"] is not None and f["a"]["termin"] < dzis


def do_terminu(f, dzis: dt.date) -> str:
    """Ile dni zostało albo minęło. Tylko dla faktur do zapłaty z datą terminu."""
    if f["status"] != DO_ZAPLATY or f["a"]["termin"] is None:
        return ""
    n = (f["a"]["termin"] - dzis).days
    dni = "1 dzień" if abs(n) == 1 else f"{abs(n)} dni"
    return "dziś" if n == 0 else f"za {dni}" if n > 0 else f"po terminie {dni}"


def _pln(faktury):
    w = [f["w"] for f in faktury]
    return tuple(sum((x[n] or 0 for x in w), Decimal(0)) for n in ("Netto w PLN", "VAT w PLN", "Brutto w PLN"))


def podzial(faktury, klucz, brak, kolejnosc=()) -> list[tuple]:
    """(nazwa, liczba faktur, netto, VAT, brutto) w PLN, bez faktur bez kursu."""
    grupy = {k: [] for k in kolejnosc}
    for f in analizy._w_pln(faktury):
        grupy.setdefault(f[klucz] or brak, []).append(f)
    wynik = [(k, len(l), *_pln(l)) for k, l in grupy.items()]
    return wynik if kolejnosc else sorted(wynik, key=lambda x: (x[0] == brak, -x[2], x[0]))


def arkusz(wb, faktury, opis: str, dzis: dt.date, uwaga: str = "", ostrzezenia: set | None = None, filtr_od: dt.date | None = None):
    """ostrzezenia: numery KSeF znalezione przez filtr Anty-scam (od 2p; w 2o tylko duplikaty); None, gdy filtr jest wyłączony. Jeden kolor dla wszystkich kryteriów, także nowego dostawcy (od 2q)."""
    ws, zle = wb.create_sheet(TYTUL), sum(f["sha_zgodny"] == "NIE" for f in faktury)
    analizy._tytul(ws, "Zestawienie odebranych faktur", [
        f"{opis} Kwoty w walucie faktury.",
        "Kategorię wybiera się w oknie programu, dział Faktury i raport. Status wynika z faktury: Opłacona, gdy tak oznaczył ją wystawca albo wpisał nadpłatę, Do zapłaty, gdy jest termin, a nie ma oznaczenia zapłaty. Puste pole: faktura nie podaje ani terminu, ani zapłaty, albo jej kwota to 0.",
        f"Kolory: termin czerwony = minął (stan na {dzis})"
        + (f", cała pozycja pomarańczowa = ostrzeżenie Anty-scam{f' (sprawdzane faktury od {filtr_od})' if filtr_od else ''}, powód jest w zakładce Anty-scam i na liście faktur w oknie." if ostrzezenia is not None else "."),
        *([f"UWAGA: pliki faktur na serwerze inne niż w KSeF: {zle}. Zobacz listę w dziale Faktury i raport, oznaczenie NIEZGODNA."] if zle else []),
        *([f"UWAGA: {uwaga}"] if uwaga else [])])
    analizy._szerokosci(ws, *(k[2] for k in KOLUMNY))
    ws.sheet_view.showGridLines = False
    ws.page_setup.orientation, ws.page_setup.fitToHeight = "landscape", 0
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    if not faktury:
        analizy._pusto(ws)
        return ws
    lista = sorted(faktury, key=lambda f: (f["przyjeta"], f["numer_ksef"]), reverse=True)
    wiersze = [(f["numer_ksef"], f["numer"], analizy._data(f["przyjeta"]), f["a"]["nazwa"], f["a"]["ident"], f["kategoria"] or None, f["w"]["Razem netto"],
                f["w"]["Razem VAT"], f["w"]["Razem brutto"], f["a"]["waluta"], f["a"]["termin"] or f["a"]["termin_opis"] or None, f["status"],
                do_terminu(f, dzis) or None) for f in lista]
    h = analizy._tabela(ws, ws.max_row + 2, [k[:2] for k in KOLUMNY], wiersze)
    ws.row_dimensions[h].height = 32
    for i, f in enumerate(lista, h + 1):
        if f["numer_ksef"] in (ostrzezenia or ()):
            antyscam.zaznacz(ws, i, len(KOLUMNY))
        for kol, kolor, czy in ((11, PO_TERMINIE, po_terminie(f, dzis)), (13, PO_TERMINIE, po_terminie(f, dzis))):
            if czy:
                ws.cell(i, kol).fill = kolor
    kon = h + len(lista)
    ws.auto_filter.ref = f"A{h}:M{kon}"
    ws.freeze_panes = ws.cell(h + 1, 3)

    def suma(nr, nazwa, kwoty, waluta):
        for i, v in ((1, nazwa), (7, kwoty[0]), (8, kwoty[1]), (9, kwoty[2]), (10, waluta)):
            c = ws.cell(nr, i, analizy._wart(v))
            if i in (7, 8, 9):
                c.number_format, c.alignment = KWOTA, Alignment(horizontal="right")
            elif i == 10:
                c.alignment = Alignment(horizontal="left", indent=1)
        for i in range(1, len(KOLUMNY) + 1):
            ws.cell(nr, i).font, ws.cell(nr, i).fill = analizy.Font(bold=True), PatternFill("solid", fgColor="F2F2F2")
    nr = kon + 1                                     # pusty wiersz: filtr i sortowanie nie ruszają sum
    waluty = sorted({f["a"]["waluta"] for f in lista}, key=lambda x: (x != "PLN", x))
    for wal in waluty:
        l = [f["w"] for f in lista if f["a"]["waluta"] == wal]
        nr += 1
        suma(nr, f"Razem {wal}, faktur: {len(l)}", [sum(x[n] for x in l) for n in ("Razem netto", "Razem VAT", "Razem brutto")], wal)
    z_kursem = analizy._w_pln(lista)
    if waluty != ["PLN"]:
        nr, bez = nr + 1, len(lista) - len(z_kursem)
        suma(nr, "Razem w przeliczeniu na PLN" + (f" (bez kursu, pominięte: {bez})" if bez else ""), _pln(z_kursem), "PLN")
    for tytul, naglowek, dane in (("Według kategorii kosztu (PLN)", "Kategoria kosztu", podzial(lista, "kategoria", BEZ_KATEGORII)),
                                  ("Według statusu (PLN)", "Status", podzial(lista, "status", "brak danych na fakturze", (DO_ZAPLATY, OPLACONA)))):
        # te same kolumny kwot co w wykazie wyżej
        nr += 3
        ws.cell(nr - 1, 4, tytul).font = analizy.Font(bold=True, size=12)
        for j, w in enumerate([(naglowek, "Faktury", "Kwota netto", "Kwota VAT", "Kwota brutto"), *dane, ("Razem", len(z_kursem), *_pln(z_kursem))]):
            for i, v in zip((4, 6, 7, 8, 9), w):
                c = ws.cell(nr + j, i, analizy._wart(v))
                if isinstance(v, str) and v[:1] == "=":
                    c.data_type = "s"
                if i > 4:
                    c.alignment, c.number_format = Alignment(horizontal="right"), KWOTA if i > 6 else "0"
            for i in range(4, 10):
                if j == 0:
                    ws.cell(nr, i).font, ws.cell(nr, i).fill = analizy.Font(bold=True), analizy.NAGLOWEK
                elif j == len(dane) + 1:
                    ws.cell(nr + j, i).font = analizy.Font(bold=True)
        nr += len(dane) + 1
    return ws
