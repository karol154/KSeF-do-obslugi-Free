"""Status płatności z faktury i kategoria kosztu, którą użytkownik wybiera w oknie (w KSeF jej nie ma).

Status wynika tylko z faktury. Do wersji 1m można go było ustawić ręcznie.
Kategorie były na liście do 1k, w raporcie do 1q i wróciły w 2a.
dane/oznaczenia.json, także w kopii .konf:
  kategorie   lista do wyboru
  dostawcy    {klucz dostawcy: kategoria}: dotyczy wszystkich jego faktur, także przyszłych
  faktury     {numer KSeF: {"kategoria", "klucz", "status"}}: wyjątki dla pojedynczych faktur; status z wersji do 1m nie jest używany"""
from __future__ import annotations

import os

PLIK = "oznaczenia.json"
DO_ZAPLATY, OPLACONA = "Do zapłaty", "Opłacona"
STATUSY_ZAPISANE = (DO_ZAPLATY, "Wstrzymana", OPLACONA)       # w pliku ze starszych wersji
KATEGORIE = ["Towar/Materiały", "Biuro", "Marketing", "Flota", "IT/Abonamenty", "Podwykonawcy"]
BEZ_KATEGORII = "bez kategorii"


def wczytaj(katalog_danych: str) -> dict:
    import json
    try:
        with open(os.path.join(katalog_danych, PLIK), encoding="utf-8") as fh:
            d = json.load(fh)
    except FileNotFoundError:
        d = {}
    return {"kategorie": d.get("kategorie", list(KATEGORIE)), "dostawcy": d.get("dostawcy", {}), "faktury": d.get("faktury", {})}


def status(a: dict) -> str:
    """a = analizy.dane_faktury. Pusty, gdy faktura nie podaje ani terminu, ani zapłaty, i przy kwocie 0 (np. korekta samych danych)."""
    return OPLACONA if a["zaplacona"] else DO_ZAPLATY if a["zostalo"] and (a["termin"] or a["termin_opis"]) else ""


def naloz(f: dict, ozn: dict):
    """Uzupełnia fakturę o kategorię: własną albo dostawcy."""
    wpis = ozn["faktury"].get(f["numer_ksef"], {})
    f["wlasna_kategoria"] = "kategoria" in wpis
    f["kategoria"] = wpis["kategoria"] if f["wlasna_kategoria"] else ozn["dostawcy"].get(f["a"]["klucz"], "")


def ustaw_kategorie(ozn: dict, f: dict, kategoria: str, dostawca: bool):
    """dostawca: kategoria dla wszystkich faktur tego dostawcy (także przyszłych), inaczej tylko dla tej jednej."""
    if kategoria and kategoria not in ozn["kategorie"] and kategoria != f["kategoria"]:
        raise ValueError("Tej kategorii nie ma już na liście. Odśwież stronę.")
    klucz, nr = f["a"]["klucz"], f["numer_ksef"]
    if dostawca:
        for w in ozn["faktury"].values():
            if w.get("klucz") == klucz:
                w.pop("kategoria", None); w.pop("klucz", None)
        ozn["faktury"] = {n: w for n, w in ozn["faktury"].items() if w}
        ozn["dostawcy"].pop(klucz, None)
        if kategoria:
            ozn["dostawcy"][klucz] = kategoria
        return
    wpis = ozn["faktury"].setdefault(nr, {})
    wpis.pop("kategoria", None); wpis.pop("klucz", None)
    if kategoria != ozn["dostawcy"].get(klucz, ""):
        wpis.update(kategoria=kategoria, klucz=klucz)
    if not wpis:
        ozn["faktury"].pop(nr)


def ustaw_liste(ozn: dict, lista):
    """Usunięcie kategorii z listy nie zmienia faktur, które już ją mają."""
    if not isinstance(lista, list) or any(not isinstance(x, str) for x in lista):
        raise ValueError("Niepoprawna lista kategorii")
    nowe = {}
    for x in (" ".join(x.split()) for x in lista):
        if len(x) > 60:
            raise ValueError("Nazwa kategorii może mieć najwyżej 60 znaków")
        if x and x.casefold() != BEZ_KATEGORII:
            nowe.setdefault(x.casefold(), x)
    if not 1 <= len(nowe) <= 50:
        raise ValueError("Wpisz od 1 do 50 kategorii")
    ozn["kategorie"] = list(nowe.values())


def polacz(obecne: dict, z_kopii) -> dict:
    """Wczytanie kopii .konf uzupełnia brakujące oznaczenia. To, co jest w programie, jest nowsze i zostaje."""
    k = z_kopii if isinstance(z_kopii, dict) else {}
    tekst = lambda d: {a: b for a, b in d.items() if isinstance(b, str)} if isinstance(d, dict) else {}
    fakt = k.get("faktury") if isinstance(k.get("faktury"), dict) else {}
    fakt = {n: tekst(w) for n, w in fakt.items() if isinstance(w, dict) and w.get("status", DO_ZAPLATY) in STATUSY_ZAPISANE}
    wynik = {"kategorie": list(obecne["kategorie"]), "dostawcy": {**tekst(k.get("dostawcy")), **obecne["dostawcy"]},
             "faktury": {**fakt, **obecne["faktury"]}}
    if isinstance(k.get("kategorie"), list):
        ustaw_liste(wynik, (wynik["kategorie"] + [x for x in k["kategorie"] if x not in wynik["kategorie"]])[:50])
    return wynik
