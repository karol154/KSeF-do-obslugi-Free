"""Arkusze raportu Excel z sumami i wykresami: Podsumowanie, Stawki VAT, Dostawcy, Alerty, Terminy płatności, Przelewy, Metody płatności, Korekty.

Były w raporcie do wersji 1q, od wersji 2 każdy włącza się ptaszkiem (zestawy.py). Kwoty są w PLN, a zasady liczenia takie
jak w analizy.py: faktura w walucie bez kursu nie wchodzi do sum i jest wymieniona pod tytułem arkusza. Przelewy są od wersji 2b i mają kwoty w walucie faktury."""
from __future__ import annotations

import datetime as dt
from decimal import ROUND_HALF_UP, Decimal

from openpyxl.chart import BarChart, Reference
from openpyxl.chart.label import DataLabelList
from openpyxl.chart.shapes import GraphicalProperties
from openpyxl.chart.text import RichText
from openpyxl.drawing.line import LineProperties
from openpyxl.drawing.text import CharacterProperties, Paragraph, ParagraphProperties, RichTextProperties
from openpyxl.styles import Alignment, PatternFill
from openpyxl.utils import get_column_letter

from . import antyscam, odebrane
from .analizy import DATA, GROSZ, KWOTA, SZARY, Font, _data, _pusto, _szerokosci, _tabela, _tytul, _w_pln, granice, suma_pln, sumy_walut

PROCENT = "0.0%"
ZAKUP = "F47230"                              # ten sam kolor co zakup w pełnej wersji programu
SIATKA = "E3E3E3"
ZLE = PatternFill("solid", fgColor="F8D7DA")
ILE_NA_WYKRESIE = 10
Z_ARCHIWUM = {"Dostawcy", "Alerty"}             # liczone z całego programu, nie tylko z okresu raportu


def _etykiety() -> DataLabelList:
    """Same wartości, w pełnych złotych, bez zer. openpyxl nie zapisuje sourceLinked="0", a bez tego LibreOffice
    bierze format z komórek (z groszami), więc atrybut jest dopisywany przy zapisie."""
    e = DataLabelList(showVal=True, showSerName=False, showCatName=False, showLegendKey=False, showPercent=False,
                      numFmt="#,##0;-#,##0;", txPr=_tekst(kolor="191919"))
    zapis = e.to_tree

    def to_tree(*a, **k):
        drzewo = zapis(*a, **k)
        for x in drzewo:
            if x.tag.endswith("numFmt"):
                x.set("sourceLinked", "0")
        return drzewo
    e.to_tree = to_tree
    return e


# ------------------------------------------------------------------ obliczenia (bez Excela, łatwe do sprawdzenia)
def stawki_vat(faktury) -> tuple[list[str], list[tuple], list[tuple]]:
    """(użyte stawki, sumy stawek [(stawka, faktur, netto, vat)], miesiące [(miesiąc, {stawka: [netto, vat]})]) w PLN,
    miesiąc według daty przyjęcia w KSeF."""
    razem, mies = {}, {}
    for f in _w_pln(faktury):
        w = f["odebrane"]["_pln"]
        m = mies.setdefault(f["przyjeta"][:7], {})
        for _, _, n, _ in odebrane.STAWKI:
            netto, vat = w.get(f"Netto {n}"), w.get(f"VAT {n}")
            if netto is None and vat is None:
                continue
            r, x = razem.setdefault(n, [0, Decimal(0), Decimal(0)]), m.setdefault(n, [Decimal(0), Decimal(0)])
            r[0] += 1
            for l, i in ((r, 1), (x, 0)):
                l[i] += netto or 0
                l[i + 1] += vat or 0
    uzyte = [n for _, _, n, _ in odebrane.STAWKI if n in razem]
    return uzyte, [(n, *razem[n]) for n in uzyte], sorted(mies.items())


def ranking(faktury) -> list[dict]:
    """Kontrahenci od największego obrotu netto. Średnia faktura liczona bez korekt (ani w kwocie, ani w liczbie)."""
    s = {}
    for f in sorted(_w_pln(faktury), key=lambda f: f["data"]):
        a = f["a"]
        w = s.setdefault(a["klucz"], {"klucz": a["klucz"], "ident": a["ident"], "faktur": 0, "korekt": 0, "netto": Decimal(0), "brutto": Decimal(0),
                                      "zwykle": Decimal(0)})
        w["nazwa"] = a["nazwa"] or w.get("nazwa", "")           # najnowsza nazwa
        w["korekt" if a["korekta"] else "faktur"] += 1
        w["netto"] += a["netto_pln"]; w["brutto"] += a["brutto_pln"]
        if not a["korekta"]:
            w["zwykle"] += a["netto_pln"]
    lista = sorted(s.values(), key=lambda w: (-w["netto"], w["nazwa"]))
    razem, narast = sum(w["netto"] for w in lista), Decimal(0)
    for w in lista:
        narast += w["netto"]
        w["udzial"] = w["netto"] / razem if razem > 0 else None
        w["narastajaco"] = narast / razem if razem > 0 else None
        w["srednia"] = (w["zwykle"] / w["faktur"]).quantize(GROSZ, ROUND_HALF_UP) if w["faktur"] else None
    return lista


KOSZYKI = ["Termin minął", "Dziś i 7 dni", "8–14 dni", "15–30 dni", "Ponad 30 dni", "Bez daty terminu"]


def koszyk(termin: dt.date | None, dzis: dt.date) -> str:
    if not termin:
        return KOSZYKI[5]
    n = (termin - dzis).days
    return KOSZYKI[0] if n < 0 else KOSZYKI[1] if n <= 7 else KOSZYKI[2] if n <= 14 else KOSZYKI[3] if n <= 30 else KOSZYKI[4]


def terminy(faktury, dzis: dt.date) -> dict:
    """Kwoty do zapłaty dostawcom (w PLN) według dni do terminu i według miesiąca terminu."""
    kosz, mies = {k: [0, Decimal(0)] for k in KOSZYKI}, {}
    for f in _w_pln(faktury):
        a = f["a"]
        if not a["zostalo"]:
            continue
        m = f"{a['termin']:%Y-%m}" if a["termin"] else KOSZYKI[5]
        for w in (kosz[koszyk(a["termin"], dzis)], mies.setdefault(m, [0, Decimal(0)])):
            w[0] += 1; w[1] += a["zostalo_pln"]
    return {"koszyki": [(k, *w) for k, w in kosz.items()], "miesiace": [(k, *mies[k]) for k in sorted(mies)]}


def metody(faktury) -> list[tuple]:
    s = {}
    for f in _w_pln(faktury):
        w = s.setdefault(f["a"]["forma"] or "nie podano na fakturze", [0, Decimal(0)])
        w[0] += 1; w[1] += f["a"]["brutto_pln"]
    razem = sum(w[1] for w in s.values())
    return [(k, *w, w[1] / razem if razem > 0 else None) for k, w in sorted(s.items(), key=lambda x: (-x[1][1], x[0]))]


def korekty(faktury) -> dict:
    fs = _w_pln(faktury)
    kor = [f["a"]["netto_pln"] for f in fs if f["a"]["korekta"]]
    zwykle = [f["a"]["netto_pln"] for f in fs if not f["a"]["korekta"]]
    s = sum(zwykle, Decimal(0))
    return {"faktur": len(zwykle), "netto": s, "korekt": len(kor),
            "minus": sum((k for k in kor if k < 0), Decimal(0)), "plus": sum((k for k in kor if k > 0), Decimal(0)),
            "razem": sum(kor, Decimal(0)), "udzial_liczby": len(kor) / len(zwykle) if zwykle else None,
            "udzial_kwoty": sum(kor, Decimal(0)) / s if s > 0 else None, "po": s + sum(kor, Decimal(0))}


# ------------------------------------------------------------------ aktywność kontrahentów i alerty
def aktywnosc(historia, stan: dt.date, dni: int, spadek: int) -> dict[str, dict]:
    """Klucz kontrahenta -> ostatnia faktura, obrót w dwóch ostatnich okresach po `dni` dni i alert. Liczone z całego
    archiwum do dnia `stan`, niezależnie od okresu raportu (inaczej dostawca, od którego nic już nie przychodzi, byłby niewidoczny).
    - brak nowych: co najmniej 2 dni z fakturami w historii i od ostatniej faktury minęło co najmniej `dni` dni,
    - mniejsze zakupy: obrót netto z ostatnich `dni` dni niższy o co najmniej `spadek`% niż w poprzednich `dni` dniach;
      tylko gdy historia obejmuje oba okresy i wszystkie ich faktury mają kwotę w PLN."""
    teraz_od, przed_od = stan - dt.timedelta(days=dni), stan - dt.timedelta(days=2 * dni)
    s = {}
    for f in sorted(historia, key=lambda f: f["data"]):
        a, d = f["a"], _data(f["data"])
        if not d or d > stan:
            continue
        w = s.setdefault(a["klucz"], {"klucz": a["klucz"], "ident": a["ident"], "nazwa": "", "dni_z": set(), "netto": Decimal(0),
                                      "teraz": Decimal(0), "przed": Decimal(0), "bez_kursu": False, "faktur": 0, "korekt": 0})
        w["nazwa"] = a["nazwa"] or w["nazwa"]
        w["korekt" if a["korekta"] else "faktur"] += 1
        if not a["korekta"]:
            w["dni_z"].add(d)
        if a["kurs"] is None:
            w["bez_kursu"] |= d > przed_od
            continue
        w["netto"] += a["netto_pln"]
        if d > przed_od:
            w["teraz" if d > teraz_od else "przed"] += a["netto_pln"]
    for w in s.values():
        z = w.pop("dni_z")
        w["ostatnia"], w["pierwsza"] = (max(z), min(z)) if z else (None, None)
        w["dni"] = (stan - w["ostatnia"]).days if z else None
        w["zmiana"] = w["teraz"] / w["przed"] - 1 if w["przed"] > 0 else None
        w["alert"] = ""
        if len(z) > 1 and w["dni"] >= dni:
            w["alert"] = "Brak nowych faktur"
        elif z and w["dni"] < dni and w["pierwsza"] <= przed_od + dt.timedelta(days=1) and not w["bez_kursu"] \
                and w["zmiana"] is not None and w["zmiana"] * 100 <= -spadek:
            w["alert"] = "Mniejsze zakupy"
    return s


# ------------------------------------------------------------------ arkusze
def _tekst(rozmiar=900, kolor=SZARY, pogrub=False, obrot=None):
    cp = CharacterProperties(sz=rozmiar, b=pogrub, solidFill=kolor)
    return RichText(bodyPr=RichTextProperties(rot=obrot) if obrot is not None else RichTextProperties(),
                    p=[Paragraph(pPr=ParagraphProperties(defRPr=cp), endParaRPr=cp)])


def _wykres(ws, gdzie, tytul, kolumny, naglowek, ile, kolory, poziomy=False, wys=8.5, szer=24, etykiety=False, kat=1):
    """Wykres słupkowy z tabeli arkusza. kolumny: numery kolumn z seriami, nazwa serii z nagłówka tabeli."""
    ch = BarChart()
    ch.type, ch.grouping = ("bar" if poziomy else "col"), "clustered"
    for k, kolor in zip(kolumny, kolory):
        ch.add_data(Reference(ws, min_col=k, min_row=naglowek, max_row=naglowek + ile), titles_from_data=True)
        s = ch.series[-1]
        s.graphicalProperties = GraphicalProperties(solidFill=kolor, ln=LineProperties(noFill=True))
        s.invertIfNegative = False
    ch.set_categories(Reference(ws, min_col=kat, min_row=naglowek + 1, max_row=naglowek + ile))
    ch.gapWidth, ch.overlap = 60, -5 if len(kolumny) > 1 else 0
    ch.title = tytul
    ch.title.overlay = False
    for p in ch.title.tx.rich.p:
        p.pPr = ParagraphProperties(defRPr=CharacterProperties(sz=1200, b=True, solidFill="191919"))
        for r in p.r or []:
            r.rPr = CharacterProperties(sz=1200, b=True, solidFill="191919")
    if len(kolumny) > 1:
        ch.legend.position, ch.legend.overlay = "t", False
        ch.legend.txPr = _tekst()
    else:
        ch.legend = None
    ch.x_axis.delete = ch.y_axis.delete = False
    ch.x_axis.tickLblPos = "low"                         # opisy zostają na dole także przy wartościach ujemnych
    ch.x_axis.majorTickMark = ch.y_axis.majorTickMark = "none"
    ch.x_axis.txPr, ch.y_axis.txPr = _tekst(), _tekst()
    ch.x_axis.graphicalProperties = GraphicalProperties(ln=LineProperties(solidFill="B0B0B0"))
    ch.y_axis.graphicalProperties = GraphicalProperties(ln=LineProperties(noFill=True))
    ch.y_axis.majorGridlines.spPr = GraphicalProperties(ln=LineProperties(solidFill=SIATKA))
    ch.y_axis.number_format, ch.y_axis.numFmt.sourceLinked = "#,##0", False
    if poziomy:
        ch.x_axis.scaling.orientation = "maxMin"         # największy na górze
        ch.y_axis.crosses = "max"
    if etykiety:
        ch.dataLabels = _etykiety()
    ch.roundedCorners = False
    ch.graphical_properties = GraphicalProperties(solidFill="FFFFFF", ln=LineProperties(solidFill=SIATKA))
    ch.height, ch.width = wys, szer
    ws.add_chart(ch, gdzie)


def _ark_vat(wb, faktury, wspolne):
    ws = wb.create_sheet("Stawki VAT")
    _tytul(ws, "VAT na odebranych fakturach według stawek", wspolne + [
        "Miesiąc według daty przyjęcia w KSeF. Kwoty w PLN, po uwzględnieniu korekt; VAT z faktur w walucie taki, jak podał wystawca w PLN.",
        "To suma VAT z faktur, a nie kwota do odliczenia: nie od każdego zakupu wolno odliczyć VAT i nie zawsze w tym samym miesiącu."])
    _szerokosci(ws, 28, 14, *[16] * 30)
    uzyte, razem, mies = stawki_vat(faktury)
    if not razem:
        return _pusto(ws)
    w0 = ws.max_row + 2
    h = _tabela(ws, w0 + 19, [("Stawka", None), ("Faktury", "0"), ("Netto PLN", KWOTA), ("VAT PLN", KWOTA)], razem, tytul="Razem w okresie",
                suma=("Razem", len(_w_pln(faktury)), sum(x[2] for x in razem), sum(x[3] for x in razem)))
    z_vat = [n for n in uzyte if any(x[0] == n and x[3] for x in razem)]
    kol = [("Miesiąc", None), ("Razem netto", KWOTA), ("Razem VAT", KWOTA)]
    for n in uzyte:
        kol += [(f"Netto {n}", KWOTA), *([(f"VAT {n}", KWOTA)] if n in z_vat else [])]
    wiersze = []
    for m, s in mies:
        w = [m, sum((x[0] for x in s.values()), Decimal(0)), sum((x[1] for x in s.values()), Decimal(0))]
        for n in uzyte:
            x = s.get(n, [Decimal(0), Decimal(0)])
            w += [x[0], *([x[1]] if n in z_vat else [])]
        wiersze.append(tuple(w))
    h = _tabela(ws, h + len(razem) + 4, kol, wiersze, tytul="Miesięcznie", suma=("Razem", *(sum(w[i] for w in wiersze) for i in range(1, len(kol)))))
    ws.row_dimensions[h].height = 30
    _wykres(ws, f"A{w0}", "VAT na odebranych fakturach według miesięcy (PLN)", [3], h, len(wiersze), [ZAKUP], etykiety=len(wiersze) <= 12)


def _ark_dostawcy(wb, faktury, wspolne, akt):
    nazwa = "Dostawcy"
    ws = wb.create_sheet(nazwa)
    _tytul(ws, f"{nazwa} według obrotu", wspolne + [
        "Kwoty w PLN, po uwzględnieniu korekt. Średnia faktura liczona bez korekt.",
        "Udział narastająco pokazuje, ilu dostawców daje np. 80% zakupów (zasada Pareto).",
        "Ostatnia faktura i alert pochodzą z całej historii w programie, nie tylko z wybranego okresu."])
    l = ranking(faktury)
    if not l:
        return _pusto(ws)
    w0, n = ws.max_row + 2, min(len(l), ILE_NA_WYKRESIE)
    wys = 3 + 0.75 * n
    z = lambda k, p: akt.get(k["klucz"], {}).get(p) or (0 if p == "dni" and k["klucz"] in akt else None)
    _szerokosci(ws, 44, 18, 10, 10, 18, 18, 12, 14, 23, 18, 10, 22)
    h = _tabela(
        ws, w0 + int(wys / 0.52) + 2,
        [("Dostawca", None), ("NIP / nr VAT", None), ("Faktury", "0"), ("Korekty", "0"), ("Netto PLN", KWOTA), ("Brutto PLN", KWOTA), ("Udział", PROCENT),
         ("Udział narastająco", PROCENT), ("Średnia faktura netto", KWOTA), ("Ostatnia faktura", DATA), ("Dni temu", "0"), ("Alert", None)],
        [(k["nazwa"], k["ident"], k["faktur"], k["korekt"], k["netto"], k["brutto"], k["udzial"], k["narastajaco"], k["srednia"],
          z(k, "ostatnia"), z(k, "dni"), z(k, "alert")) for k in l],
        suma=("Razem", None, sum(k["faktur"] for k in l), sum(k["korekt"] for k in l), sum(k["netto"] for k in l),
         sum(k["brutto"] for k in l), None, None,
         (sum(k["zwykle"] for k in l) / sum(k["faktur"] for k in l)).quantize(GROSZ, ROUND_HALF_UP)
         if any(k["faktur"] for k in l) else None, None, None, None))
    _zaznacz_alerty(ws, h, len(l), 12)
    tyt = f"{nazwa} o największym obrocie netto (PLN)" + (f", pierwsze {n} z {len(l)}" if len(l) > n else "")
    _wykres(ws, f"A{w0}", tyt, [5], h, n, [ZAKUP], poziomy=True, wys=wys, etykiety=True)


def _zaznacz_alerty(ws, naglowek, ile, kolumna):
    for i in range(naglowek + 1, naglowek + 1 + ile):
        c = ws.cell(i, kolumna)
        if c.value:
            c.fill, c.font = ALERT, Font(bold=True)


def _ark_alerty(wb, wspolne, akt, progi, stan):
    ws = wb.create_sheet("Alerty")
    n, sp = progi["dni"], progi["spadek"]
    _tytul(ws, "Alerty: dostawcy", [wspolne[0], f"Stan na {stan}, na podstawie wszystkich faktur w programie do tego dnia (nie tylko z wybranego okresu).",
        f"„Brak nowych faktur”: co najmniej dwa dni zakupów w historii i co najmniej {n} dni od ostatniej faktury. Może brakować faktury, na którą czekasz.",
        f"„Mniejsze zakupy”: obrót netto z ostatnich {n} dni niższy o co najmniej {sp}% niż w poprzednich {n} dniach."])
    _szerokosci(ws, 44, 18, 22, 16, 12, 20, 20, 12, 20)
    # najpierw najwięksi
    l = sorted((x for x in akt.values() if x["alert"]), key=lambda x: (-x["netto"], x["nazwa"]))
    w0 = ws.max_row + 2
    if not l:
        ws.cell(w0, 1, "Brak alertów.")
        return
    wyk = min(len(l), ILE_NA_WYKRESIE) if any(x["teraz"] or x["przed"] for x in l[:ILE_NA_WYKRESIE]) else 0
    wys = 3.6 + 1.1 * wyk
    h = _tabela(ws, w0 + (int(wys / 0.52) + 2 if wyk else 0),
                [("Dostawca", None), ("NIP / nr VAT", None), ("Alert", None), ("Ostatnia faktura", DATA), ("Dni temu", "0"),
                 (f"Ostatnie {n} dni", KWOTA), (f"Poprzednie {n} dni", KWOTA), ("Zmiana", PROCENT), ("Obrót w całej historii", KWOTA)],
                [(x["nazwa"], x["ident"], x["alert"], x["ostatnia"], x["dni"], x["teraz"], x["przed"], x["zmiana"], x["netto"]) for x in l])
    _zaznacz_alerty(ws, h, len(l), 3)
    if wyk:
        _wykres(ws, f"A{w0}", "Dostawcy z alertem: obrót netto (PLN)", [7, 6], h, wyk, ["A6A6A6", ZAKUP], poziomy=True, wys=wys, etykiety=True)


def _ark_terminy(wb, faktury, wspolne, dzis):
    ws = wb.create_sheet("Terminy płatności")
    _tytul(ws, "Terminy płatności", wspolne + [
        f"Stan na {dzis}. Faktury z wybranego okresu, kwoty brutto w PLN, bez opłaconych.",
        "Program nie zna przelewów z banku. Opłacone są tylko faktury, które tak oznaczył wystawca."])
    _szerokosci(ws, 28, 34, 18, 16, 18, 9, 18, 34, 60)
    if not faktury:
        return _pusto(ws)
    t = terminy(faktury, dzis)
    kol = lambda n: [(n, None), ("Faktury", "0"), ("Do zapłaty PLN", KWOTA)]
    razem = lambda l: ("Razem", sum(x[1] for x in l), sum(x[2] for x in l))
    w0 = ws.max_row + 2
    h = _tabela(ws, w0 + 19, kol("Termin"), t["koszyki"], tytul="Według dni do terminu", suma=razem(t["koszyki"]))
    _wykres(ws, f"A{w0}", "Do zapłaty dostawcom według terminu (PLN brutto)", [3], h, len(t["koszyki"]), [ZAKUP], etykiety=True)
    w = h + len(t["koszyki"]) + 4
    if t["miesiace"]:
        w = _tabela(ws, w, kol("Miesiąc"), t["miesiace"], tytul="Według miesiąca terminu", suma=razem(t["miesiace"])) + len(t["miesiace"]) + 4
    lista = []
    for f in faktury:
        a = f["a"]
        if not a["zostalo"]:
            continue
        uwagi = ["korekta"] if a["korekta"] else []
        if a["terminow"] > 1:
            uwagi.append(f"{a['terminow']} terminy na fakturze, liczony pierwszy")
        if a["nadplata"]:
            uwagi.append("nadpłata wpisana na fakturze")
        elif a["zaliczka"]:
            uwagi.append("faktura zaliczkowa, sprawdź, czy nie jest już zapłacona")
        elif a["zostalo"] != a["brutto"]:
            uwagi.append("po zapłatach i rozliczeniach z faktury")
        if a["kurs"] is None:
            uwagi.append("brak kursu, nie wchodzi do sum")
        if not a["termin"] and a["termin_opis"]:
            uwagi.append("termin opisowy: " + a["termin_opis"])
        lista.append((a["termin"] or dt.date.max, (f["numer"], a["nazwa"], a["termin"], (a["termin"] - dzis).days if a["termin"] else None,
                      a["zostalo"], a["waluta"], a["zostalo_pln"], f["w"]["Rachunek bankowy"], "; ".join(uwagi))))
    lista.sort(key=lambda x: (x[0], x[1][0]))
    if lista:
        h = _tabela(ws, w, tytul="Faktury według terminu", wiersze=[x[1] for x in lista], kolumny=[("Numer faktury", None), ("Dostawca", None), ("Termin", DATA), ("Dni do terminu", "0"),
                    ("Do zapłaty", KWOTA), ("Waluta", None), ("Do zapłaty PLN", KWOTA), ("Rachunek bankowy", None), ("Uwagi", None)])
        ws.auto_filter.ref = f"A{h}:I{h + len(lista)}"


def do_przelewu(faktury) -> tuple[list[dict], list[tuple]]:
    """(faktury do zapłacenia przelewem według terminu, [(faktura, powód)] niezapłacone, których nie płaci się przelewem).
    Faktura bez formy płatności zostaje na liście przelewów, bo nic nie mówi, że płaci się ją inaczej."""
    lista, inne = [], []
    for f in sorted(faktury, key=lambda f: (f["a"]["termin"] or dt.date.max, f["a"]["nazwa"], f["numer"], f["numer_ksef"])):
        a = f["a"]
        if a["nadplata"] and not a["korekta"]:
            inne.append((f, "Nadpłata wpisana na fakturze: nic nie płacisz, dostawca rozlicza ją albo zwraca"))
        elif a["zaliczka"]:
            inne.append((f, "Faktura zaliczkowa zwykle potwierdza pieniądze już wpłacone. Zapłać tylko, jeśli zaliczki jeszcze nie było"))
        elif a["zostalo"] < 0:
            inne.append((f, "Kwota na minus: dostawca zwraca albo odliczasz ją od przelewu, uzgodnij z dostawcą"))
        elif a["zostalo"] and not f["rachunki"] and a["forma"] and not a["forma"].startswith(("przelew", "inna")):
            inne.append((f, "Na fakturze jest inna forma płatności i nie ma rachunku"))
        elif a["zostalo"]:
            lista.append(f)
    return lista, inne


def _vat_przelewu(f) -> tuple[Decimal | None, list[str]]:
    """(VAT w PLN do podzielonej płatności, uwagi). Nie więcej niż kwota przelewu; ile VAT już zapłacono, na fakturze nie ma."""
    a, w = f["a"], f["w"]
    if a["kurs"] is None:
        return None, [f"Podzielona płatność: VAT {w['Razem VAT']:.2f} {a['waluta']}, brak kursu na fakturze".replace(".", ",")]
    vat, uwagi = min(w["VAT w PLN"], a["zostalo_pln"]), []
    if a["waluta"] != "PLN":
        uwagi.append("Kwota VAT jest w PLN")
    if a["zostalo"] != a["brutto"]:
        uwagi.append(f"VAT z całej faktury: {w['VAT w PLN']:.2f} PLN. Sprawdź, ile VAT już zapłacono".replace(".", ",", 1))
    return vat, uwagi


def _rachunek(f) -> tuple[str, bool, list[str]]:
    """(rachunek do przelewu, czy to rachunek faktora, pozostałe rachunki). Przy faktoringu płaci się faktorowi."""
    r = sorted(f["rachunki"], key=lambda x: not x[1])
    return (r[0][0], r[0][1], [n + (" (faktor)" if faktor else "") for n, faktor in r[1:]]) if r else ("", False, [])


def _ostrzezenie(f, filtr, filtr_od) -> str:
    x = filtr.get(f["numer_ksef"])
    if x and x.get("alerty"):
        return "\n".join(f"{antyscam.KRYTERIA[k]}. {powod}" for k, powod in x["alerty"].items())
    if x and x.get("sprawdzona"):
        return "Sprawdzona"
    return "Nie sprawdzana, starsza niż okres filtra" if not x or antyscam.starsza(f["numer_ksef"], filtr_od) else ""


PRZELEWY = (("Termin płatności", DATA, 12), ("Dni do terminu", "0", 10), ("Odbiorca", None, 34), ("Rachunek bankowy", None, 32), ("Kwota przelewu", KWOTA, 14),
            ("Waluta", None, 9), ("Tytuł przelewu (numer KSeF)", None, 39), ("Numer faktury", None, 26), ("W tym VAT (podzielona płatność)", KWOTA, 15),
            ("Anty-scam", None, 56), ("Uwagi", None, 56), ("NIP odbiorcy", None, 15), ("Adres odbiorcy", None, 46), ("Bank", None, 30))


def _ark_przelewy(wb, faktury, opis, uwaga, dzis, filtr, filtr_od):
    ws = wb.create_sheet("Przelewy")
    lista, inne = do_przelewu(faktury)
    ostrz = [_ostrzezenie(f, filtr, filtr_od) for f in lista]
    # razem tyle samo, ile pozycji z ostrzeżeniem ma Zestawienie za ten okres
    ile, do_wyj, razem = (sum(bool((filtr.get(f["numer_ksef"]) or {}).get("alerty")) for f in x) for x in (lista, [f for f, _ in inne], faktury))
    czesci = [f"{n} {opis_n}" for n, opis_n in ((do_wyj, "do wyjaśnienia, na dole"), (razem - ile - do_wyj, "bez kwoty do zapłaty, tylko w Zestawieniu")) if n]
    _tytul(ws, "Przelewy: dane do zapłaty według terminu", [
        opis, *([f"UWAGA: {uwaga}"] if uwaga else []),
        f"Stan na {dzis}. Dane są z faktur przyjętych w tym okresie, bez tych, które wystawca oznaczył jako opłacone.",
        "Program nie widzi przelewów z banku. Zanim zapłacisz, sprawdź, czy faktura nie jest już opłacona.",
        "Od 1 stycznia 2027 czynny podatnik VAT, który płaci za fakturę z KSeF innemu czynnemu podatnikowi VAT, podaje w tytule przelewu jej numer KSeF. "
        "Jeden przelew za kilka faktur wymaga identyfikatora zbiorczego z KSeF, dlatego tutaj każda faktura to osobny przelew.",
        f"Przelewów: {len(lista)}. Faktur z ostrzeżeniem Anty-scam: {razem}{', w tym ' + ' i '.join(czesci) if czesci else ''}." + (" Zadzwoń do dostawcy na numer, który już znasz, zanim zapłacisz." if razem else ""),
        f"Kolory: cała pozycja pomarańczowa = ostrzeżenie Anty-scam, termin czerwony = minął (stan na {dzis}), rachunek czerwony = inny niż wcześniej albo go brak."])
    _szerokosci(ws, *(k[2] for k in PRZELEWY))
    w = ws.max_row + 2
    if not lista:
        _pusto(ws, "Nie ma faktur do zapłacenia przelewem.")
        w = ws.max_row + 2
    else:
        minus = {f["a"]["klucz"]: f["numer"] for f, _ in reversed(inne) if f["a"]["zostalo"] < 0}
        wiersze = []
        for f, o in zip(lista, ostrz):
            a, p, (nr, faktor, reszta) = f["a"], f["przelew"], _rachunek(f)
            uwagi = [] if nr else ["Brak rachunku na fakturze"]
            if faktor:
                uwagi.append("Rachunek firmy faktoringowej, a nie dostawcy")
            if reszta:
                uwagi.append("Inne rachunki na fakturze: " + ", ".join(reszta))
            if a["forma"] and not a["forma"].startswith("przelew"):
                uwagi.append("Forma płatności na fakturze: " + a["forma"])
            if len(p["terminy"]) > 1:
                uwagi.append(f"Kilka terminów: {', '.join(p['terminy'])}. Kwoty rat nie ma na fakturze, tu jest całość")
            if not a["termin"]:
                uwagi.append("Termin opisowy: " + a["termin_opis"] if a["termin_opis"] else "Brak terminu na fakturze")
            if a["zostalo"] != a["brutto"]:
                uwagi.append(f"Kwota po zapłatach i rozliczeniach z faktury, brutto {a['brutto']:.2f}".replace(".", ","))
            if p["skonto"]:
                uwagi.append("Skonto: " + p["skonto"])
            if a["klucz"] in minus:
                uwagi.append(f"Od tej firmy jest też kwota na minus, {minus[a['klucz']]}, zobacz niżej")
            vat, o_vat = _vat_przelewu(f) if p["mpp"] else (None, [])
            uwagi += o_vat
            wiersze.append((a["termin"], (a["termin"] - dzis).days if a["termin"] else None, a["nazwa"], nr or None, a["zostalo"], a["waluta"], f["numer_ksef"], f["numer"],
                            vat, o or None, "\n".join(uwagi) or None, a["ident"], p["adres"] or None, p["banki"].get(nr) or None))
        h = _tabela(ws, w, [k[:2] for k in PRZELEWY], wiersze)
        ws.row_dimensions[h].height = 45
        for i, (f, x) in enumerate(zip(lista, wiersze), h + 1):
            for c in ws[i]:
                c.alignment = Alignment(horizontal=c.alignment.horizontal, indent=c.alignment.indent, vertical="top", wrap_text=c.column in (3, 8, 10, 11, 13, 14))
            alerty = (filtr.get(f["numer_ksef"]) or {}).get("alerty") or {}
            if alerty:
                antyscam.zaznacz(ws, i, len(PRZELEWY))
            if not x[3] or "konto" in alerty:
                ws.cell(i, 4).fill = ZLE
            if x[1] is not None and x[1] < 0:
                ws.cell(i, 1).fill = ws.cell(i, 2).fill = ZLE
            # Excel nie dopasuje sam wysokości wiersza zapisanego przez program
            linie = lambda tekst, szer: sum(-(-max(len(l), 1) // szer) for l in str(tekst or "").split("\n"))
            ws.row_dimensions[i].height = 15 * max(linie(x[k - 1], PRZELEWY[k - 1][2]) for k in (3, 8, 10, 11, 13, 14)) + 3
        ws.auto_filter.ref = f"A{h}:{get_column_letter(len(PRZELEWY))}{h + len(lista)}"
        ws.freeze_panes = ws.cell(h + 1, 1)
        w = h + len(lista) + 3
        sumy = {}
        for f in lista:
            s = sumy.setdefault(f["a"]["waluta"], [0, Decimal(0), Decimal(0)])
            s[0] += 1
            s[1] += f["a"]["zostalo"]
            s[2] += f["a"]["zostalo"] if f["a"]["termin"] and f["a"]["termin"] < dzis else 0
        for waluta, (n, razem, po) in sorted(sumy.items(), key=lambda x: (x[0] != "PLN", x[0])):
            for tekst, kwota in ((f"Razem {waluta}, przelewów: {n}", razem), *([("w tym po terminie", po)] if po else [])):
                ws.cell(w, 3, tekst).font = ws.cell(w, 5, float(kwota)).font = Font(bold=kwota is razem)
                ws.cell(w, 5).number_format, ws.cell(w, 6).value = KWOTA, waluta
                ws.cell(w, 3).alignment = ws.cell(w, 6).alignment = Alignment(horizontal="left", indent=1)
                w += 1
        w += 2
    if inne:
        ws.cell(w, 1, "Do wyjaśnienia, nie do przelewu").font = Font(bold=True, size=12)
        _tabela(ws, w + 1, [("Termin płatności", DATA), ("", None), ("Dostawca", None), ("Powód", None), ("Kwota", KWOTA), ("Waluta", None), ("Numer KSeF", None), ("Numer faktury", None)],
                [(f["a"]["termin"], None, f["a"]["nazwa"], powod, f["a"]["zaliczka"] or f["a"]["zostalo"], f["a"]["waluta"], f["numer_ksef"], f["numer"]) for f, powod in inne])
        for i, (f, _) in enumerate(inne, w + 2):
            if (filtr.get(f["numer_ksef"]) or {}).get("alerty"):
                antyscam.zaznacz(ws, i, 8)
            for c in ws[i][:8]:
                c.alignment = Alignment(horizontal=c.alignment.horizontal, indent=1 if c.column == 3 else c.alignment.indent, vertical="top", wrap_text=c.column in (3, 4, 8))
            ws.row_dimensions[i].height = 48


def _ark_metody(wb, faktury, wspolne):
    ws = wb.create_sheet("Metody płatności")
    _tytul(ws, "Metody płatności", wspolne + ["Metoda wpisana na fakturze, nie faktyczna zapłata. Kwoty brutto w PLN, po uwzględnieniu korekt."])
    _szerokosci(ws, 34, 12, 18, 12)
    m = metody(faktury)
    if not m:
        return _pusto(ws)
    w0, n = ws.max_row + 2, min(len(m), ILE_NA_WYKRESIE)
    wys = 3 + 0.75 * n
    h = _tabela(ws, w0 + int(wys / 0.52) + 2, [("Metoda", None), ("Faktury", "0"), ("Brutto PLN", KWOTA), ("Udział", PROCENT)], m,
                suma=("Razem", sum(x[1] for x in m), sum(x[2] for x in m), None))
    _wykres(ws, f"A{w0}", "Metody płatności na fakturach (PLN brutto)", [3], h, n, [ZAKUP], poziomy=True, wys=wys, etykiety=True)


def _ark_korekty(wb, faktury, wspolne):
    ws = wb.create_sheet("Korekty")
    _tytul(ws, "Korekty", wspolne + ["Kwoty netto w PLN. Korekta liczy się w okresie, w którym została przyjęta w KSeF."])
    _szerokosci(ws, 34, 26, 38, 36, 36, 38, 34, 16, 9, 16)
    k = korekty(faktury)
    w0 = ws.max_row + 2
    lista = [(f["data"], f["numer"], f["numer_ksef"], f["a"]["nazwa"], "\n".join(n for n, _ in f["korygowane"]), "\n".join(k for _, k in f["korygowane"]), f["a"]["przyczyna"],
              f["netto"], f["a"]["waluta"], f["a"]["netto_pln"]) for f in faktury if f["a"]["korekta"]]
    wiersze = [("Faktury (bez korekt), liczba", "faktur", "0"), ("Wartość faktur", "netto", KWOTA), ("Korekty, liczba", "korekt", "0"),
               ("Korekty zmniejszające", "minus", KWOTA), ("Korekty zwiększające", "plus", KWOTA), ("Korekty razem", "razem", KWOTA),
               ("Liczba korekt do liczby faktur", "udzial_liczby", PROCENT), ("Wartość korekt do wartości faktur", "udzial_kwoty", PROCENT),
               ("Wartość po korektach", "po", KWOTA)]
    h = _tabela(ws, w0 + (17 if lista else 0), [("", None), ("Zakup", KWOTA)], [(n, k[x]) for n, x, _ in wiersze])
    for i, (_, _, fmt) in enumerate(wiersze, h + 1):
        ws.cell(i, 2).number_format = fmt
    if not lista:
        return _pusto(ws, "Brak korekt w tym okresie.")
    # wykres czyta trzy wiersze tabeli: zmniejszające, zwiększające, razem
    _wykres(ws, f"A{w0}", "Wartość korekt (PLN netto)", [2], h, len(wiersze), [ZAKUP], wys=7.5, etykiety=True)
    ser = ws._charts[-1].series[0]
    ser.val.numRef.f = f"'{ws.title}'!$B${h + 4}:$B${h + 6}"
    ser.cat.numRef.f = f"'{ws.title}'!$A${h + 4}:$A${h + 6}"
    h = _tabela(ws, h + len(wiersze) + 3, tytul="Lista korekt", wiersze=sorted(lista), kolumny=[("Data wystawienia", None), ("Numer korekty", None), ("Numer KSeF korekty", None),
            ("Dostawca", None), ("Korygowana faktura", None), ("Numer KSeF korygowanej", None), ("Przyczyna", None), ("Netto", KWOTA), ("Waluta", None), ("Netto PLN", KWOTA)])
    for w in ws.iter_rows(min_row=h + 1, max_row=h + len(lista)):      # korekta kilku faktur: każda w osobnej linii
        ile = max(str(w[i].value or "").count("\n") + 1 for i in (4, 5))
        if ile > 1:
            ws.row_dimensions[w[0].row].height = min(15 * ile, 400)
            for c in w:
                c.alignment = Alignment(horizontal=c.alignment.horizontal, indent=c.alignment.indent, vertical="top", wrap_text=c.column in (5, 6))


def podsumowanie(wb, faktury, okres_opis: str, firma_opis: str, srodowisko: str, uwaga: str, dzis: dt.date):
    """Najważniejsze liczby w dwóch kolumnach i zasady, według których są liczone."""
    ws = wb.create_sheet("Podsumowanie")
    r, t = suma_pln(faktury), {k: (n, kw) for k, n, kw in terminy(faktury, dzis)["koszyki"]}
    minal, tydzien = t[KOSZYKI[0]], t[KOSZYKI[1]]
    daty, waluty = sorted(f["przyjeta"] for f in faktury), sumy_walut(faktury)
    for w in [
        ("Odebrane faktury z KSeF", ""), ("Okres", okres_opis), ("Wygenerowano", f"{dt.datetime.now():%Y-%m-%d %H:%M}"), ("Firma", firma_opis),
        *([("Środowisko KSeF", f"{srodowisko} (to nie są prawdziwe faktury)")] if srodowisko != "prod" else []), *([("UWAGA", uwaga)] if uwaga else []), ("", ""),
        ("Faktury odebrane", len(faktury)), ("  w tym korekty", sum(f["a"]["korekta"] for f in faktury)), ("  dostawcy", len({f["a"]["klucz"] for f in faktury})),
        ("  pierwsza i ostatnia data przyjęcia w KSeF", f"{daty[0]} do {daty[-1]}" if daty else ""),
        ("Razem w PLN" + (f" (pominięte bez kursu: {r['bez_kursu']})" if r["bez_kursu"] else ""), ""),
        ("  netto", float(r["netto"])), ("  VAT", float(r["vat"])), ("  brutto", float(r["brutto"])),
        *([("Brutto według walut", ""), *((f"  {wal} (faktur: {ile})", float(kw)) for wal, ile, kw in waluty)] if any(w[0] != "PLN" for w in waluty) else []),
        ("Do zapłaty dostawcom, brutto w PLN", ""),
        (f"  termin minął (faktur: {minal[0]})", float(minal[1])), (f"  dziś i w ciągu 7 dni (faktur: {tydzien[0]})", float(tydzien[1])),
        ("Kontrola", ""), ("  pliki inne niż w KSeF (SHA-256)", sum(f["sha_zgodny"] == "NIE" for f in faktury)),
        ("", ""), ("Zasady", ""),
        ("Co jest w raporcie", "Faktury odebrane z KSeF, według daty przyjęcia w KSeF. Bez paragonów i faktur spoza KSeF."),
        ("Do zapłaty", "Według terminów i oznaczeń zapłaty na fakturach. Program nie widzi przelewów z banku."),
        ("Waluty", "Sumy są w PLN, po kursie wpisanym na fakturze."),
    ]:
        ws.append(list(w))
        c = ws.cell(ws.max_row, 2)
        c.alignment = Alignment(horizontal="left" if isinstance(w[1], str) else "right", vertical="top", wrap_text=True)
        if isinstance(w[1], float):
            c.number_format = KWOTA
        if isinstance(w[1], str):
            c.data_type = "s"
        if w[0] and not w[0].startswith(" "):
            ws.cell(ws.max_row, 1).font = Font(bold=True)
    ws["A1"].font = Font(bold=True, size=14)
    ws.column_dimensions["A"].width, ws.column_dimensions["B"].width = 50, 70
    bez_kursu = [f for f in faktury if f["a"]["kurs"] is None]
    if bez_kursu:
        ws.append([])
        ws.append(["Faktury w walucie bez kursu, pominięte w sumach w PLN"])
        ws.cell(ws.max_row, 1).font = Font(bold=True)
        for f in bez_kursu:
            ws.append([f"  {f['numer']}, {f['a']['nazwa']}", f"{f['brutto']:.2f} {f['waluta']}"])
            for c in ws[ws.max_row]:
                c.fill, c.data_type = ZLE, "s"
    return ws


def dodaj(wb, nazwy, faktury, archiwum, okres: str | None, opis: str, progi: dict, uwaga: str = "", dzis: dt.date | None = None, filtr: dict | None = None, filtr_od: dt.date | None = None,
          bez_stawek: str = ""):
    """Arkusze o podanych nazwach. archiwum: faktury z całego programu, potrzebne tylko w Dostawcy i Alerty.
    filtr: {numer KSeF: faktura po antyscam.filtruj()} i początek okresu filtra, potrzebne tylko w Przelewy. bez_stawek: uwaga o fakturach bez netto i VAT."""
    dzis = dzis or dt.date.today()
    stan = min(granice(okres)[1] or dzis, dzis)
    bez = [f["numer"] for f in faktury if f["a"]["kurs"] is None]
    wspolne = [opis] + ([f"UWAGA: {uwaga}"] if uwaga else []) + (
        [f"UWAGA: faktury w walucie bez kursu nie wchodzą do sum: {len(bez)} ({', '.join(bez[:5])}{' i inne' if len(bez) > 5 else ''})."] if bez else [])
    z_netto = wspolne + ([f"UWAGA: {bez_stawek}"] if bez_stawek else [])
    akt = aktywnosc(archiwum, stan, progi["dni"], progi["spadek"]) if set(nazwy) & Z_ARCHIWUM else {}
    buduj = {
        "Stawki VAT": lambda: _ark_vat(wb, faktury, z_netto),
        "Dostawcy": lambda: _ark_dostawcy(wb, faktury, z_netto, akt),
        "Alerty": lambda: _ark_alerty(wb, wspolne, akt, progi, stan),
        "Terminy płatności": lambda: _ark_terminy(wb, faktury, wspolne, dzis),
        "Przelewy": lambda: _ark_przelewy(wb, faktury, opis, uwaga, dzis, filtr or {}, filtr_od),
        "Metody płatności": lambda: _ark_metody(wb, faktury, wspolne),
        "Korekty": lambda: _ark_korekty(wb, faktury, wspolne),
    }
    for n in nazwy:
        if n in buduj:
            buduj[n]()
            ws = wb[n]
            ws.sheet_view.showGridLines = False
            ws.page_setup.orientation, ws.page_setup.fitToHeight = "landscape", 0
            ws.sheet_properties.pageSetUpPr.fitToPage = True
