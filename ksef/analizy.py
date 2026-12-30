"""Wspólne dla raportu Excel, wykazu CSV i filtra: okres, dane z faktury, sumy w PLN i układ arkuszy.

Zasady wspólne:
- Sumy w PLN: faktura w walucie jest liczona po kursie zapisanym na niej, a bez kursu nie wchodzi do sumy, o czym raport
  mówi (nigdy nie dodajemy EUR do PLN).
- Okres i miesiące według daty przyjęcia w KSeF, czyli daty otrzymania faktury (tak jak foldery archiwum).
- Korekta ma w polach P_13/P_14/P_15 różnicę, więc zwykłe sumowanie daje wartości po korektach.
- Netto w PLN faktury to suma stawek, każda zaokrąglona do grosza, żeby wszystkie zakładki dawały te same sumy.
- Program nie zna wpłat. Opłacone są faktury z takim oznaczeniem wystawcy (oznaczenia.py).
"""
from __future__ import annotations

import datetime as dt
import re
from decimal import ROUND_HALF_UP, Decimal

from openpyxl.styles import Alignment, Border, Font as _Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from . import csv_faktura
from .csv_faktura import _dec, _t, _xp

GROSZ = Decimal("0.01")
KWOTA, DATA = "#,##0.00", "yyyy-mm-dd"
SZARY = "666666"
NAGLOWEK = PatternFill("solid", fgColor="DDE4EE")


def Font(**k):
    """Bez nazwy i rozmiaru Excel i LibreOffice podstawiają różne czcionki."""
    return _Font(**{"name": "Calibri", "size": 11, **k})


# ------------------------------------------------------------------ okres
def okres_poprawny(o) -> str | None:
    """'RRRR', 'RRRR-MM', 'RRRR-MM-DD..RRRR-MM-DD' albo None (wszystko)."""
    if not o:
        return None
    o = str(o)
    try:
        od, do = granice(o)
    except ValueError:
        raise ValueError("Okres podaj jako RRRR, RRRR-MM albo RRRR-MM-DD..RRRR-MM-DD") from None
    if od > do:
        raise ValueError("Data początkowa jest późniejsza niż końcowa")
    return o


def granice(okres: str | None) -> tuple[dt.date | None, dt.date | None]:
    if not okres:
        return None, None
    if m := re.fullmatch(r"(\d{4}-\d{2}-\d{2})\.\.(\d{4}-\d{2}-\d{2})", okres, re.ASCII):
        return dt.date.fromisoformat(m[1]), dt.date.fromisoformat(m[2])
    if re.fullmatch(r"\d{4}-\d{2}", okres, re.ASCII):
        od = dt.date.fromisoformat(okres + "-01")
        return od, _nastepny_miesiac(od) - dt.timedelta(days=1)
    if re.fullmatch(r"\d{4}", okres, re.ASCII):
        return dt.date(int(okres), 1, 1), dt.date(int(okres), 12, 31)
    raise ValueError(okres)


def _nastepny_miesiac(d: dt.date) -> dt.date:
    return dt.date(d.year + d.month // 12, d.month % 12 + 1, 1)


def _data(v) -> dt.date | None:
    try:
        return dt.date.fromisoformat((v or "")[:10])
    except ValueError:
        return None


# ------------------------------------------------------------------ dane jednej faktury
def _kurs(fa, waluta) -> Decimal | None:
    if waluta == "PLN":
        return Decimal(1)
    k = _dec(_t(fa, "KursWalutyZ"))
    if k and k > 0:
        return k
    kursy = [(_dec(_t(p, "KursWaluty")), abs(csv_faktura.kwoty_pozycji(p)[0] or Decimal(0))) for p in _xp(fa, "FaWiersz")]
    kursy = [(k, w) for k, w in kursy if k and k > 0]
    if kursy:                                   # różne kursy pozycji -> średnia ważona wartością
        waga = sum(w for _, w in kursy)
        return sum(k * w for k, w in kursy) / waga if waga else kursy[0][0]
    v = csv_faktura._suma(fa, csv_faktura.VAT)      # kurs wynikający z VAT podanego w obu walutach
    w = csv_faktura._suma(fa, [f"P_14_{i}W" for i in range(1, 5)])
    return w / v if v and w and w / v > 0 else None


def _kontrahent(p) -> tuple[str, str, str]:
    """(klucz, identyfikator do pokazania, nazwa)"""
    d = "DaneIdentyfikacyjne/"
    nazwa = _t(p, d + "Nazwa")
    ident = _t(p, d + "NIP") or (_t(p, d + "KodUE") + _t(p, d + "NrVatUE")) or _t(p, d + "NrID")
    return ident or "nazwa:" + " ".join(nazwa.casefold().split()), ident, nazwa


def _forma(fa) -> str:
    """Pusta, gdy nie ma jej na fakturze."""
    pl = _xp(fa, "Platnosc")
    if not pl:
        return ""
    f = _t(pl[0], "FormaPlatnosci") or _t(pl[0], "ZaplataCzesciowa/FormaPlatnosci")
    if f:
        nazwa = csv_faktura.FORMY_PLATNOSCI.get(f, f)
        return nazwa + " (faktoring)" if f == "6" and _xp(pl[0], "RachunekBankowyFaktora") else nazwa
    if _t(pl[0], "PlatnoscInna"):
        opis = " ".join(_t(pl[0], "OpisPlatnosci").split())
        return f"inna: {opis[:60]}" if opis else "inna"
    return ""


def netto_w_pln(fa, kurs: Decimal | None) -> Decimal | None:
    """Suma stawek przeliczonych i zaokrąglonych osobno, tak jak w zakładkach Stawki VAT i Odebrane."""
    kwoty = [k for p in csv_faktura.NETTO if (k := _dec(_t(fa, p)))]
    if kurs is None:
        return None if kwoty else Decimal("0.00")
    return sum(((k * kurs).quantize(GROSZ, ROUND_HALF_UP) for k in kwoty), Decimal("0.00"))


def dane_faktury(doc, fa) -> dict:
    """Pola wspólne dla raportu, wykazu i filtra; kontrahentem jest sprzedawca.
    zostalo: ile jest do zapłaty (na minus: zwrot albo nadpłata), nadplata: kwota z pola DoRozliczenia,
    zaliczka: kwota faktury zaliczkowej bez oznaczenia zapłaty, zaplacona: status Opłacona."""
    waluta = _t(fa, "KodWaluty") or "PLN"
    kurs = _kurs(fa, waluta)
    brutto = _dec(_t(fa, "P_15")) or Decimal(0)
    klucz, ident, nazwa = _kontrahent(_xp(doc, "Podmiot1")[0])
    pln = lambda v: (v * kurs).quantize(GROSZ, ROUND_HALF_UP) if kurs is not None else None
    # do zapłaty: kwota po rozliczeniach z faktury minus zapłaty zapisane na niej
    czesc = sum((_dec(t.text) or Decimal(0) for t in _xp(fa, "Platnosc/ZaplataCzesciowa/KwotaZaplatyCzesciowej")), Decimal(0))
    zaplacona = _t(fa, "Platnosc/Zaplacono") == "1" or _t(fa, "Platnosc/ZnacznikZaplatyCzesciowej") == "2"
    do_zaplaty = _dec(_t(fa, "Rozliczenie/DoZaplaty"))
    nadplata = _dec(_t(fa, "Rozliczenie/DoRozliczenia")) if do_zaplaty is None and not zaplacona else None
    rodzaj = _t(fa, "RodzajFaktury")
    korekta = rodzaj.startswith("KOR")
    if zaplacona:
        zostalo = Decimal(0)
    elif nadplata is not None:                  # wystawca napisał, że dostał więcej, niż wynosi faktura
        zostalo = -nadplata
    else:
        zostalo = (brutto if do_zaplaty is None else do_zaplaty) - czesc
    terminy = sorted(d for t in _xp(fa, "Platnosc/TerminPlatnosci/Termin") if (d := _data(t.text)))
    opis = " ".join(x for x in (_t(fa, "Platnosc/TerminPlatnosci/TerminOpis/" + k)
                                for k in ("Ilosc", "Jednostka", "ZdarzeniePoczatkowe")) if x)
    # P_15 faktury zaliczkowej to zapłata, którą ona dokumentuje, więc do zapłaty jest tylko wtedy, gdy podano termin
    zaliczka = None
    if rodzaj in ("ZAL", "KOR_ZAL") and do_zaplaty is None and nadplata is None and zostalo > 0:
        zaliczka = zostalo
        if not terminy and not opis:
            zostalo = Decimal(0)
    zaplacona = zaplacona or (nadplata is not None and not korekta) or (not zostalo and bool(brutto) and zaliczka is None)
    return {"klucz": klucz, "ident": ident, "nazwa": nazwa, "waluta": waluta, "kurs": kurs, "forma": _forma(fa),
            "brutto": brutto, "brutto_pln": pln(brutto), "netto_pln": netto_w_pln(fa, kurs),
            "zostalo": zostalo, "zostalo_pln": pln(zostalo), "nadplata": nadplata, "zaliczka": zaliczka, "zaplacona": zaplacona,
            "termin": terminy[0] if terminy else None, "terminow": len(terminy), "termin_opis": opis,
            "korekta": korekta, "przyczyna": " ".join(_t(fa, "PrzyczynaKorekty").split())}


# ------------------------------------------------------------------ obliczenia (bez Excela, łatwe do sprawdzenia)
def _w_pln(faktury):
    return [f for f in faktury if f["a"]["kurs"] is not None]


def sumy_walut(faktury) -> list[tuple]:
    """(waluta, liczba faktur, brutto w walucie), najpierw PLN"""
    s = {}
    for f in faktury:
        s.setdefault(f["a"]["waluta"], []).append(f["a"]["brutto"])
    return [(w, len(l), sum(l)) for w, l in sorted(s.items(), key=lambda x: (x[0] != "PLN", x[0]))]


def suma_pln(faktury) -> dict:
    """Razem w PLN: netto, VAT (z faktury, a gdy go tam nie ma, po kursie) i brutto; bez faktur bez kursu."""
    l = [f["w"] for f in _w_pln(faktury)]
    return {**{k: sum((w[n] or 0 for w in l), Decimal(0)) for k, n in (("netto", "Netto w PLN"), ("vat", "VAT w PLN"), ("brutto", "Brutto w PLN"))},
            "bez_kursu": len(faktury) - len(l)}


# ------------------------------------------------------------------ arkusze
def _wart(v):
    return float(v) if isinstance(v, Decimal) else v


def _tytul(ws, tytul, opisy):
    ws["A1"] = tytul
    ws["A1"].font = Font(bold=True, size=14)
    for o in opisy:
        ws.append([o])
        ws.cell(ws.max_row, 1).font = Font(color=SZARY)


def _tabela(ws, wiersz, kolumny, wiersze, tytul=None, suma=None) -> int:
    """kolumny: [(nagłówek, format albo None)]. Zwraca numer wiersza nagłówka; dane zaczynają się wiersz niżej."""
    if tytul:
        ws.cell(wiersz, 1, tytul).font = Font(bold=True, size=12)
        wiersz += 1
    for i, (n, fmt) in enumerate(kolumny, 1):
        c = ws.cell(wiersz, i, n)
        c.font, c.fill = Font(bold=True), NAGLOWEK
        c.alignment = Alignment(wrap_text=True, vertical="center", horizontal="right" if fmt else "left",
                                indent=1 if not fmt and i > 1 and kolumny[i - 2][1] else 0)
    for j, w in enumerate([*wiersze, *([suma] if suma else [])], wiersz + 1):
        for i, v in enumerate(w, 1):
            c = ws.cell(j, i, _wart(v))
            if isinstance(v, str) and v[:1] == "=":
                c.data_type = "s"                    # tekst z faktury nigdy nie staje się formułą
            fmt = kolumny[i - 1][1]
            if fmt:
                c.number_format = fmt
                c.alignment = Alignment(horizontal="right")
            elif i > 1 and kolumny[i - 2][1]:
                c.alignment = Alignment(horizontal="left", indent=1)      # odstęp po kolumnie z kwotą
    if suma:
        for i in range(1, len(kolumny) + 1):
            c = ws.cell(wiersz + len(wiersze) + 1, i)
            c.font, c.border = Font(bold=True), Border(top=Side(style="thin", color="808080"))
    return wiersz


def _szerokosci(ws, *szer):
    for i, s in enumerate(szer, 1):
        ws.column_dimensions[get_column_letter(i)].width = s


def _pusto(ws, tekst="Brak faktur w tym okresie."):
    ws.cell(ws.max_row + 2, 1, tekst)
