"""Wykaz faktur za okres dla księgowości, w jednym pliku CSV: jeden wiersz na fakturę.

Nazwy i kolejność kolumn są stałe. Wszystko pochodzi z faktury: czego wystawca nie podał (data sprzedaży,
kurs, GTU, procedury, zapłata), tego w wykazie nie ma. Kwoty są w walucie faktury.
"""
from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal

from . import csv_faktura
from .analizy import GROSZ
from .csv_faktura import _dec, _t, _xp
from .oznaczenia import OPLACONA, status

# pole netto, pole VAT, końcówka nazwy kolumny; pierwsze sześć jest w pliku zawsze, reszta tylko, gdy występuje na którejś fakturze
STAWKI = [("P_13_1", "P_14_1", "23"), ("P_13_2", "P_14_2", "8"), ("P_13_3", "P_14_3", "5"),
          ("P_13_6_1", None, "0"), ("P_13_7", None, "ZW"), ("P_13_8", None, "NP"),
          ("P_13_6_2", None, "0_WDT"), ("P_13_6_3", None, "0_EKSPORT"), ("P_13_9", None, "NP_UE"), ("P_13_10", None, "OO"),
          ("P_13_11", None, "MARZA"), ("P_13_4", "P_14_4", "TAXI"), ("P_13_5", "P_14_5", "OSS")]
ZAWSZE = 6
TYPY = {"VAT": "FV"}                    # pozostałe tak jak w KSeF: KOR, ZAL, ROZ, UPR, KOR_ZAL, KOR_ROZ
OPIS_ZNAKOW = 300


def kolumny(wiersze=()) -> list[str]:
    kwoty = [n for i, (_, pv, s) in enumerate(STAWKI) for n in ([f"Netto_{s}", f"VAT_{s}"] if pv else [f"Netto_{s}"])
             if i < ZAWSZE or any(f"Netto_{s}" in w or f"VAT_{s}" in w for w in wiersze)]
    return ["Numer_KSeF", "Numer_Faktury", "Typ_Dokumentu", "Numer_Faktury_Korygowanej", "Numer_KSeF_Korygowanej",
            "Data_Wystawienia", "Data_Sprzedazy", "Data_Wplywu_KSeF", "NIP_Kontrahenta", "Nazwa_Kontrahenta", "Kod_Kraju",
            *kwoty, "Brutto", "Waluta", "Kurs_Waluty", "Kody_GTU", "Procedury_JPK", "Opis", "Forma_i_Status_Platnosci"]


def _data_sprzedazy(fa) -> str:
    """Pusta, gdy wystawca nie podał innej niż data wystawienia."""
    if v := _t(fa, "P_6"):
        return v
    if v := _t(fa, "OkresFa/P_6_Od"):
        return f"{v} do {_t(fa, 'OkresFa/P_6_Do')}"
    z_pozycji = sorted({_t(p, "P_6A") for p in _xp(fa, "FaWiersz")} - {""})
    return "" if not z_pozycji else z_pozycji[0] if len(z_pozycji) == 1 else f"{z_pozycji[0]} do {z_pozycji[-1]}"


def _teksty(fa, *sciezki) -> list[str]:
    """Różne, niepuste wartości w kolejności z faktury."""
    return list(dict.fromkeys(t for s in sciezki for x in _xp(fa, s) if (t := " ".join((x.text or "").split()))))


def _opis(fa) -> str:
    """Nazwy pozycji. Korekta danych nie ma pozycji, wtedy przyczyna korekty."""
    nazwy = _teksty(fa, "FaWiersz/P_7") or _teksty(fa, "Zamowienie/ZamowienieWiersz/P_7Z") or _teksty(fa, "PrzyczynaKorekty")
    ile = next((i for i in range(1, len(nazwy)) if len(" | ".join(nazwy[:i + 1])) > OPIS_ZNAKOW), len(nazwy))
    return " | ".join(nazwy[:ile]) + (f" | i inne: {len(nazwy) - ile}" if ile < len(nazwy) else "")


def _platnosc(fa, a) -> str:
    st = status(a)
    if st != OPLACONA and _xp(fa, "Platnosc/ZaplataCzesciowa"):
        st = "Opłacona częściowo"
    return " / ".join(x for x in (a["forma"][:1].upper() + a["forma"][1:], st) if x)


def wiersz(doc, fa, numer_ksef: str, a: dict) -> dict:
    """Pola jednej faktury do CSV; a = analizy.dane_faktury."""
    p1, d = _xp(doc, "Podmiot1")[0], "DaneIdentyfikacyjne/"
    rodzaj, kor = _t(fa, "RodzajFaktury"), _xp(fa, "DaneFaKorygowanej")
    r = {"Numer_KSeF": numer_ksef, "Numer_Faktury": _t(fa, "P_2"), "Typ_Dokumentu": TYPY.get(rodzaj, rodzaj),
         "Numer_Faktury_Korygowanej": ", ".join(_t(k, "NrFaKorygowanej") for k in kor),
         "Numer_KSeF_Korygowanej": ", ".join(_t(k, "NrKSeFFaKorygowanej") or "poza KSeF" for k in kor),
         "Data_Wystawienia": _t(fa, "P_1"), "Data_Sprzedazy": _data_sprzedazy(fa), "Data_Wplywu_KSeF": csv_faktura.data_z_numeru(numer_ksef),
         "NIP_Kontrahenta": _t(p1, "PrefiksPodatnika") + a["ident"], "Nazwa_Kontrahenta": " ".join(a["nazwa"].split()),
         "Kod_Kraju": _t(p1, "Adres/KodKraju") or _t(p1, d + "KodUE") or _t(p1, d + "KodKraju"),
         "Brutto": a["brutto"], "Waluta": a["waluta"],
         "Kurs_Waluty": " | ".join(_teksty(fa, "KursWalutyZ") or _teksty(fa, "FaWiersz/KursWaluty")) if a["waluta"] != "PLN" else "",
         "Kody_GTU": ", ".join(_teksty(fa, "FaWiersz/GTU", "Zamowienie/ZamowienieWiersz/GTUZ")),
         "Procedury_JPK": ", ".join([*(["MPP"] if _t(fa, "Adnotacje/P_18A") == "1" else []), *(["TP"] if _t(fa, "TP") == "1" else []),
                                     *_teksty(fa, "FaWiersz/Procedura", "Zamowienie/ZamowienieWiersz/ProceduraZ")]),
         "Opis": _opis(fa), "Forma_i_Status_Platnosci": _platnosc(fa, a)}
    for pn, pv, s in STAWKI:
        for pole, n in ((pn, f"Netto_{s}"), (pv, f"VAT_{s}")):
            if pole and (k := _dec(_t(fa, pole))) is not None:
                r[n] = k
    return r


def niezgodne(wiersze: list[dict]) -> tuple[list[str], list[str]]:
    """Numery faktur (bez żadnej kwoty według stawek, z sumą stawek inną niż brutto). Pierwsze to zwykle faktury uproszczone."""
    bez, inne = [], []
    for w in wiersze:
        kwoty = [v for k, v in w.items() if k.startswith(("Netto_", "VAT_"))]
        if sum(kwoty) != w["Brutto"]:
            (inne if kwoty else bez).append(w["Numer_Faktury"])
    return bez, inne


def bez_stawek(wiersze: list[dict]) -> str:
    """Zdanie do raportu Excel: przy tych fakturach netto i VAT to 0, choć brutto nie jest zerem."""
    n = niezgodne(wiersze)[0]
    return f"Faktury bez kwot netto i VAT, bo wystawca podał tylko brutto: {len(n)} ({', '.join(n[:5])}{' i inne' if len(n) > 5 else ''}). W sumach netto i VAT ich nie ma." if n else ""


def kwoty(fa, a: dict) -> dict:
    """Sumy faktury do raportu Excel: w walucie faktury i w PLN. VAT w PLN z faktury (P_14_xW), a gdy go brak, po kursie."""
    kurs = a["kurs"]
    pln = lambda v: (v * kurs).quantize(GROSZ, ROUND_HALF_UP) if kurs is not None else None if v else Decimal("0.00")
    netto, vat, vat_pln = csv_faktura._suma(fa, csv_faktura.NETTO), csv_faktura._suma(fa, csv_faktura.VAT), Decimal("0.00")
    for pole in csv_faktura.VAT:
        if (v := _dec(_t(fa, pole))) is not None:
            z_faktury = _dec(_t(fa, pole + "W")) if a["waluta"] != "PLN" else None
            w = z_faktury if z_faktury is not None else pln(v)
            vat_pln = None if vat_pln is None or w is None else vat_pln + w
    rachunki = [_t(b, "NrRB") for b in _xp(fa, "Platnosc/RachunekBankowy")] + \
               [_t(b, "NrRB") + " (faktor)" for b in _xp(fa, "Platnosc/RachunekBankowyFaktora")]
    return {"Razem netto": netto, "Razem VAT": vat, "Razem brutto": a["brutto"], "Netto w PLN": a["netto_pln"] if kurs is not None else pln(netto), "VAT w PLN": vat_pln,
            "Brutto w PLN": pln(a["brutto"]), "Rachunek bankowy": ", ".join(dict.fromkeys(rachunki))}


# ------------------------------------------------------------------ CSV
def zapisz_csv(wiersze: list[dict], sciezka: str, separator=";", kodowanie="utf-8", bom=True, przecinek_dziesietny=True, **_):
    """Bez wierszy sum: program, który wczytuje plik, policzyłby je jako faktury."""
    przecinek = przecinek_dziesietny and separator == ";"

    def tekst(n, v):
        if v is None:
            return ""
        if isinstance(v, Decimal):
            v = f"{v:.2f}"
            return v.replace(".", ",") if przecinek else v
        if n == "Kurs_Waluty" and przecinek:
            return v.replace(".", ",")
        if n in ("Numer_Faktury", "Numer_Faktury_Korygowanej", "Nazwa_Kontrahenta", "Opis"):
            return csv_faktura.bez_formul(v)
        return v
    kol = kolumny(wiersze)
    return csv_faktura._zapisz(sciezka, kol, [{n: tekst(n, w.get(n)) for n in kol} for w in wiersze], separator, kodowanie, bom)
