"""Arkusz Odebrane w raporcie Excel: pełny wykaz faktur z kwotami według stawek VAT, a pod nim sumy okresu.

Kwoty w kolumnach stawek są w walucie faktury, więc sumy są osobno dla każdej waluty;
ostatni wiersz to całość w PLN. VAT w PLN bierzemy z faktury (P_14_xW), a gdy go brak, liczymy po kursie z faktury.
Wykaz CSV dla księgowości ma inne kolumny i jest w wykaz.py."""
from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal

from openpyxl.styles import Alignment, Border, PatternFill, Side
from openpyxl.utils import get_column_letter

from . import csv_faktura, wykaz
from .analizy import DATA, GROSZ, KWOTA, SZARY, Font, _data
from .csv_faktura import _dec, _t, _xp

TYTUL = "Odebrane"
ZLE = PatternFill("solid", fgColor="F8D7DA")
RODZAJE = {"VAT": "podstawowa", "KOR": "korygująca", "ZAL": "zaliczkowa", "ROZ": "rozliczeniowa", "UPR": "uproszczona",
           "KOR_ZAL": "korygująca zaliczkową", "KOR_ROZ": "korygująca rozliczeniową"}
# pole netto, pole VAT, nazwa stawki, czy kolumna jest w arkuszu także wtedy, gdy nikt jej nie użył
STAWKI = [("P_13_1", "P_14_1", "23%", True), ("P_13_2", "P_14_2", "8%", True), ("P_13_3", "P_14_3", "5%", True),
          ("P_13_4", "P_14_4", "ryczałt taxi", False), ("P_13_5", "P_14_5", "OSS", False),
          ("P_13_6_1", None, "0% kraj", True), ("P_13_6_2", None, "0% WDT", False), ("P_13_6_3", None, "0% eksport", False),
          ("P_13_7", None, "zw.", True), ("P_13_8", None, "np. (poza krajem)", True), ("P_13_9", None, "np. (usługi UE, art. 100)", False),
          ("P_13_10", None, "odwrotne obciążenie", False), ("P_13_11", None, "marża", False)]
KURS = "0.0000"
_ID, _DATY, _STRONY, _KWOTY, _PLN, _PLATNOSC, _PLIK = (
    "Identyfikacja dokumentu", "Kluczowe daty", "Strony transakcji", "Kwoty w walucie faktury, według stawek VAT",
    "Waluta i przeliczenie na PLN", "Płatność", "Plik faktury")


def kolumny(uzyte=None) -> list[tuple]:
    """(grupa, nagłówek, format, szerokość). uzyte: pola stawek występujące w fakturach; None = wszystkie."""
    stawki = [k for pn, pv, n, zawsze in STAWKI if uzyte is None or zawsze or pn in uzyte
              for k in ((f"Netto {n}", 13), *([(f"VAT {n}", 12)] if pv else []))]
    return [(_ID, "Numer KSeF", None, 38), (_ID, "Numer faktury", None, 28), (_ID, "Rodzaj faktury", None, 16),
            (_DATY, "Data wystawienia", DATA, 12), (_DATY, "Data nadania numeru KSeF", DATA, 13), (_DATY, "Data sprzedaży", DATA, 13),
            (_STRONY, "Sprzedawca", None, 34), (_STRONY, "NIP sprzedawcy", None, 13),
            *((_KWOTY, n, KWOTA, s) for n, s in stawki),
            (_KWOTY, "Razem netto", KWOTA, 14), (_KWOTY, "Razem VAT", KWOTA, 13), (_KWOTY, "Razem brutto", KWOTA, 14),
            (_PLN, "Waluta", None, 8), (_PLN, "Kurs", KURS, 9), (_PLN, "Netto w PLN", KWOTA, 14), (_PLN, "VAT w PLN", KWOTA, 13),
            (_PLN, "Brutto w PLN", KWOTA, 14),
            (_PLATNOSC, "Termin płatności", DATA, 13), (_PLATNOSC, "Do zapłaty według faktury", KWOTA, 14),
            (_PLATNOSC, "Forma płatności", None, 16), (_PLATNOSC, "Rachunek bankowy", None, 34), (_PLIK, "Plik", None, 70)]


SUMOWANE = {n for _, n, fmt, _ in kolumny() if fmt == KWOTA}


def _data_albo_tekst(v: str):
    return _data(v) if v and len(v) == 10 else v or None


def wiersz(fa, numer_ksef: str, a: dict, w: dict) -> dict:
    """Pola jednej faktury; a = analizy.dane_faktury, w = wykaz.kwoty. "_pln": kwoty w PLN do ostatniego wiersza sum i arkusza Stawki VAT."""
    kurs = a["kurs"]
    pln = lambda v: None if v is None else (v * kurs).quantize(GROSZ, ROUND_HALF_UP) if kurs is not None else None if v else Decimal("0.00")
    rodzaj = _t(fa, "RodzajFaktury")
    terminy = list(dict.fromkeys(x for t in _xp(fa, "Platnosc/TerminPlatnosci/Termin") if (x := (t.text or "").strip())))
    r = {"Numer KSeF": numer_ksef, "Numer faktury": _t(fa, "P_2"), "Rodzaj faktury": RODZAJE.get(rodzaj, rodzaj),
         "Data wystawienia": _data_albo_tekst(_t(fa, "P_1")), "Data nadania numeru KSeF": _data_albo_tekst(csv_faktura.data_z_numeru(numer_ksef)),
         "Data sprzedaży": _data_albo_tekst(wykaz._data_sprzedazy(fa)), "Sprzedawca": a["nazwa"], "NIP sprzedawcy": a["ident"],
         "Waluta": a["waluta"], "Kurs": round(kurs, 6) if a["waluta"] != "PLN" and kurs is not None else None, **w,
         "Termin płatności": _data_albo_tekst(", ".join(terminy)) or a["termin_opis"] or None, "Do zapłaty według faktury": a["zostalo"],
         "Forma płatności": a["forma"] or "nie podano na fakturze"}
    w_pln, uzyte = {}, set()
    for pn, pv, n, _ in STAWKI:
        netto, vat = _dec(_t(fa, pn)), _dec(_t(fa, pv)) if pv else None
        if netto is None and vat is None:
            continue
        uzyte.add(pn)
        r[f"Netto {n}"], w_pln[f"Netto {n}"] = netto, pln(netto)
        if vat is not None:
            z_faktury = _dec(_t(fa, pv + "W")) if a["waluta"] != "PLN" else None
            r[f"VAT {n}"], w_pln[f"VAT {n}"] = vat, z_faktury if z_faktury is not None else pln(vat)
    for n in ("netto", "VAT", "brutto"):
        w_pln[f"Razem {n}"] = w_pln[f"{n[0].upper()}{n[1:]} w PLN"] = w[f"{n[0].upper()}{n[1:]} w PLN"]
    w_pln["Do zapłaty według faktury"] = a["zostalo_pln"]
    return {**r, "_pln": w_pln, "_uzyte": uzyte, "_kurs": kurs}


def sumy(wiersze: list[dict]) -> list[tuple[str, dict]]:
    """Wiersze sum: po jednym na walutę i całość w PLN (faktury bez kursu są w sumie swojej waluty, a w PLN nie)."""
    waluty = {}
    for w in wiersze:
        waluty.setdefault(w["Waluta"], []).append(w)
    wynik = []
    for wal in sorted(waluty, key=lambda x: (x != "PLN", x)):
        l = waluty[wal]
        s = {k: sum((w[k] for w in l if w.get(k) is not None), Decimal(0)) for k in SUMOWANE if any(w.get(k) is not None for w in l)}
        wynik.append((f"Razem {wal}, dokumentów: {len(l)}", s))
    if set(waluty) - {"PLN"}:
        z = [w for w in wiersze if w["_kurs"] is not None]
        bez = len(wiersze) - len(z)
        s = {k: sum((w["_pln"][k] for w in z if w["_pln"].get(k) is not None), Decimal(0)) for k in SUMOWANE
             if any(w["_pln"].get(k) is not None for w in z)}
        wynik.append((f"RAZEM w PLN, dokumentów: {len(z)}" + (f" (pominięte bez kursu: {bez})" if bez else ""), s))
    return wynik


GRUPY = {_ID: "D6E4F5", _DATY: "E3EFDA", _STRONY: "FFF2CC", _KWOTY: "DDE4EE", _PLN: "E4DFEC", _PLATNOSC: "FCE4D6", _PLIK: "EDEDED"}


def arkusz(wb, faktury: list[dict], opis: str, uwaga: str = ""):
    """Wykaz z dwupoziomowym nagłówkiem. Czerwony wiersz: plik na serwerze jest inny niż faktura w KSeF."""
    ws, wiersze = wb.create_sheet(TYTUL), [f["odebrane"] for f in faktury]
    zle = [f["sha_zgodny"] == "NIE" for f in faktury]
    kol = kolumny(set().union(*(w["_uzyte"] for w in wiersze)))
    ws["A1"] = "Wykaz odebranych faktur"
    ws["A1"].font = Font(bold=True, size=14)
    ws["A2"] = (f"{opis} Kwoty w walucie faktury, sumy okresu na końcu. Pusta data sprzedaży oznacza, że wystawca nie podał innej niż data wystawienia."
                + (" Czerwony wiersz: plik na serwerze różni się od faktury w KSeF." if any(zle) else ""))
    ws["A3"] = f"UWAGA: {uwaga}" if uwaga else None
    ws["A2"].font = ws["A3"].font = Font(color=SZARY)
    G, H = 4, 5                                             # wiersz grup i wiersz nagłówków
    for i, (grupa, nazwa, _, szer) in enumerate(kol, 1):
        ws.column_dimensions[get_column_letter(i)].width = szer
        g, c = ws.cell(G, i), ws.cell(H, i, nazwa)
        if i == 1 or kol[i - 2][0] != grupa:
            g.value = grupa
        g.fill = c.fill = PatternFill("solid", fgColor=GRUPY[grupa])
        g.font = c.font = Font(bold=True)
        c.alignment = Alignment(wrap_text=True, vertical="center")
    ws.row_dimensions[H].height = 46

    def wpisz(nr, w):
        for i, (_, nazwa, fmt, _) in enumerate(kol, 1):
            v = w.get(nazwa)
            if v is None or v == "":
                continue
            c = ws.cell(nr, i, float(v) if isinstance(v, Decimal) else v)
            if isinstance(v, str):
                c.data_type = "s"                           # tekst z faktury nigdy nie staje się formułą
            elif fmt:
                c.number_format = fmt
            if fmt == DATA or nazwa == "Waluta":            # inaczej data i kwota zlewają się z tekstem obok
                c.alignment = Alignment(horizontal="center")
    nr = H
    for w, zly in zip(wiersze, zle):
        nr += 1
        wpisz(nr, w)
        if zly:
            for i in range(1, len(kol) + 1):
                ws.cell(nr, i).fill = ZLE
    if not wiersze:
        ws.cell(H + 1, 1, "Brak faktur w tym okresie.")
        return ws
    ws.auto_filter.ref = f"A{H}:{get_column_letter(len(kol))}{nr}"
    # sumy pod filtrem, oddzielone pustym wierszem, żeby sortowanie i filtr ich nie ruszały
    nr += 1
    for j, (nazwa, s) in enumerate(sumy(wiersze)):
        nr += 1
        wpisz(nr, s)
        ws.cell(nr, 1, nazwa)
        for i in range(1, len(kol) + 1):
            c = ws.cell(nr, i)
            c.font, c.fill = Font(bold=True), PatternFill("solid", fgColor="F2F2F2")
            if j == 0:
                c.border = Border(top=Side(style="medium", color="808080"))
    ws.freeze_panes = ws.cell(H + 1, 3)
    ws.page_setup.orientation, ws.page_setup.fitToHeight = "landscape", 0
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.print_title_rows = f"{G}:{H}"
    return ws
