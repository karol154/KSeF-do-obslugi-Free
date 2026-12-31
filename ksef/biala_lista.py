"""Zakładka „Biała lista VAT”: sprzedawcy z faktur i ich rachunki sprawdzone w Wykazie podatników VAT Ministerstwa Finansów.

Jedyne miejsce w programie, które pyta serwis inny niż KSeF i poczta. Wysyła tylko NIP-y sprzedawców, a gdy firma ma w wykazie rachunki wirtualne,
także numer jej rachunku z faktury. Pyta wyłącznie wtedy, gdy ta zakładka jest zaznaczona w tworzonym raporcie.

API (specyfikacja 1.6.2 z 5.11.2026, gov.pl/web/kas/api-wykazu-podatnikow-vat), adres obowiązuje od 15.10.2026:
  /search/nips/{do 30 NIP}?date=      100 zapytań na dobę: nazwa, status, rachunki rozliczeniowe, hasVirtualAccounts
  /check/nip/{nip}/bank-account/{nrb} TAK albo NIE, także dla rachunków wirtualnych, których search nie wymienia
Po przekroczeniu limitu adres IP bywa zablokowany do północy. Dlatego wyniki z danego dnia zostają w dane/biala_lista.json i następny raport tego dnia
nie pyta drugi raz, a po pierwszym błędzie program przestaje pytać. Błąd nigdy nie zatrzymuje raportu ani nie wygląda jak wynik: jest „NIE SPRAWDZONO”."""
from __future__ import annotations

import datetime as dt
import os
import re
import time

import requests
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.styles import Alignment, PatternFill
from openpyxl.utils import get_column_letter

from . import analizy
from . import nip as nipmod
from .analizy import DATA
from .antyscam import konto

PLIK, TYTUL = "biala_lista.json", "Biała lista VAT"
ADRES = {"prod": "https://wykazpodatnikowvat.mf.gov.pl/api", "test": "https://wykazpodatnikowvat-test.mf.gov.pl/api"}
NA_RAZ, PRZERWA, CZAS = 30, 1.0, (10, 25)       # NIP-ów w zapytaniu; sekundy między zapytaniami; limit czasu połączenia i odpowiedzi
MAKS_RACHUNKOW = 60                             # zapytań /check na jeden raport, żeby nie czekać na niego bez końca; reszta przy następnym
UWAGA, OK, INFO, BRAK = "UWAGA", "OK", "Bez uwag, zobacz opis", "NIE SPRAWDZONO"
KOLORY = {UWAGA: PatternFill("solid", fgColor="F8D7DA"), BRAK: PatternFill("solid", fgColor="FFF2CC")}


def _tekst(v) -> str:
    """Tekst z cudzej odpowiedzi: bez znaków sterujących, których Excel nie przyjmuje, i ograniczonej długości."""
    return "" if v is None else ILLEGAL_CHARACTERS_RE.sub("", str(v))[:500]


class Blad(Exception):
    """dzis: limit wyczerpany, do północy nie ma sensu pytać."""
    def __init__(self, opis, dzis=False):
        super().__init__(_tekst(opis))
        self.dzis = dzis


# ------------------------------------------------------------------ zapytania
def _adres(srodowisko: str) -> str:
    return os.environ.get("KSEF_WYKAZ_URL") or ADRES["prod" if srodowisko == "prod" else "test"]


def _pytaj(sesja, url: str, dzien: str) -> dict:
    for proba in (1, 2):
        try:
            r = sesja.get(url, params={"date": dzien}, timeout=CZAS)
        except requests.RequestException as e:
            if proba == 1:
                time.sleep(PRZERWA)
                continue
            raise Blad("brak połączenia z serwisem Ministerstwa Finansów") from e
        try:
            d = r.json()
        except ValueError:                      # strona zabezpieczeń zamiast danych, także z kodem 200
            d = None
        if not isinstance(d, dict):
            if r.status_code == 429:
                raise Blad("dzienny limit zapytań do wykazu jest wyczerpany, następne możliwe jutro", True)
            raise Blad(f"serwis Ministerstwa Finansów nie przyjął zapytania (HTTP {r.status_code}, odpowiedź bez danych)")
        if r.status_code == 200 and isinstance(d.get("result"), dict):
            return d["result"]
        if d.get("code") == "WL-195" and proba == 1:            # baza właśnie się zaktualizowała, serwis prosi o powtórzenie
            time.sleep(PRZERWA)
            continue
        if d.get("code") == "WL-191" or r.status_code == 429:
            raise Blad("dzienny limit zapytań do wykazu jest wyczerpany, następne możliwe jutro", True)
        raise Blad(f"serwis Ministerstwa Finansów odpowiedział: {str(d.get('message') or 'błąd')[:200]} ({d.get('code') or r.status_code})")


def _firma(wpis: dict, wynik: dict) -> dict:
    """Z odpowiedzi tylko to, co trafia do raportu: bez adresów, PESEL i osób."""
    s = (wpis.get("subjects") or [None])[0]
    d = {"kiedy": _tekst(wynik.get("requestDateTime")), "id": _tekst(wynik.get("requestId")), "jest": bool(s)}
    if s:
        d.update(nazwa=_tekst(s.get("name")), status=_tekst(s.get("statusVat")), od=_tekst(s.get("registrationLegalDate")), wykreslony=_tekst(s.get("removalDate")),
                 rachunki=[_tekst(x) for x in s.get("accountNumbers") or []], wirtualne=bool(s.get("hasVirtualAccounts")))
    return d


def _z_pamieci(p, dzien: str, adres: str) -> dict:
    """Odpowiedzi zapisane dzisiaj. Wpis uszkodzony albo ze znakami, których Excel nie przyjmie, jest pomijany, więc program zapyta o niego jeszcze raz."""
    if not isinstance(p, dict) or p.get("dzien") != dzien or p.get("adres") != adres:
        p = {}
    czysty = lambda x: isinstance(x, str) and x == _tekst(x)
    slownik = lambda k: p[k] if isinstance(p.get(k), dict) else {}

    def firma(x):
        return isinstance(x, dict) and isinstance(x.get("jest"), bool) and all(czysty(x.get(k)) for k in ("kiedy", "id")) and (not x["jest"] or (
            all(czysty(x.get(k)) for k in ("nazwa", "status", "od", "wykreslony")) and isinstance(x.get("wirtualne"), bool)
            and isinstance(x.get("rachunki"), list) and all(czysty(r) for r in x["rachunki"])))

    def rachunek(x):
        return isinstance(x, dict) and x.get("jest") in ("TAK", "NIE") and all(czysty(x.get(k)) for k in ("kiedy", "id"))
    return {"dzien": dzien, "adres": adres, "firmy": {n: x for n, x in slownik("firmy").items() if firma(x)},
            "rachunki": {n: x for n, x in slownik("rachunki").items() if rachunek(x)}, "blokada": _tekst(p.get("blokada") or ""), "blad": ""}


def _nrb(nr: str) -> str:
    """26 cyfr albo pusty tekst, gdy to rachunek zagraniczny lub błędny zapis."""
    n = konto(nr)
    return n if re.fullmatch(r"\d{26}", n) else ""


def _pary(faktury) -> dict:
    """(NIP albo klucz sprzedawcy, rachunek, czy rachunek faktora) -> faktury. Faktura bez rachunku ma rachunek ''."""
    pary = {}
    for f in faktury:
        firma = f["sprzedawca_nip"] or f["a"]["klucz"]
        for nr, faktor in {(konto(n), x) for n, x in f["rachunki"]} or {("", False)}:
            pary.setdefault((firma, nr, faktor), []).append(f)
    return pary


def sprawdz(faktury, pamiec, srodowisko: str, dzis: dt.date) -> dict:
    """Pyta o to, czego nie ma w pamięci z dzisiaj. Zwraca nową pamięć: {"dzien", "adres", "firmy": {NIP: dane}, "rachunki": {"NIP-NRB": TAK/NIE}, "blad", "blokada"}."""
    adres, dzien = _adres(srodowisko), f"{dzis}"
    p = _z_pamieci(pamiec, dzien, adres)
    pary = _pary(faktury)
    nipy = sorted({n for n, _, _ in pary if nipmod.czy_poprawny(n)} - set(p["firmy"]))
    if p["blokada"]:
        p["blad"] = p["blokada"]
        return p
    pierwsze = True

    def zapytanie(sciezka):
        nonlocal pierwsze
        if not pierwsze:
            time.sleep(PRZERWA)
        pierwsze = False
        return _pytaj(sesja, adres + sciezka, dzien)
    with requests.Session() as sesja:
        sesja.headers.update({"Accept": "application/json", "User-Agent": "ksef-app-darmowa/1"})
        try:
            for i in range(0, len(nipy), NA_RAZ):
                paczka = nipy[i:i + NA_RAZ]
                w = zapytanie("/search/nips/" + ",".join(paczka))
                for e in w.get("entries") or []:
                    if e.get("identifier") in paczka and not e.get("error"):
                        p["firmy"][e["identifier"]] = _firma(e, w)
            # rachunek wirtualny (np. osobny dla każdego klienta u operatora) nie jest wymieniony w wykazie, odpowiada o nim tylko /check
            wirtualne = sorted({(n, r) for n, r, faktor in pary if not faktor and _nrb(r) and f"{n}-{r}" not in p["rachunki"] and (x := p["firmy"].get(n)) and x["jest"]
                                and x["status"] == "Czynny" and x["wirtualne"] and r not in x["rachunki"]})
            for n, r in wirtualne[:MAKS_RACHUNKOW]:
                w = zapytanie(f"/check/nip/{n}/bank-account/{r}")
                if w.get("accountAssigned") in ("TAK", "NIE"):
                    p["rachunki"][f"{n}-{r}"] = {"jest": w["accountAssigned"], "id": _tekst(w.get("requestId")), "kiedy": _tekst(w.get("requestDateTime"))}
            if len(wirtualne) > MAKS_RACHUNKOW:
                p["blad"] = f"rachunków wirtualnych jest więcej niż {MAKS_RACHUNKOW}, resztę sprawdzi następny raport"
        except Blad as e:
            p["blad"] = str(e)
            p["blokada"] = str(e) if e.dzis else ""
        except (AttributeError, KeyError, TypeError) as e:      # odpowiedź w innym kształcie niż w specyfikacji
            p["blad"] = f"nieznana odpowiedź serwisu Ministerstwa Finansów ({type(e).__name__})"
    return p


# ------------------------------------------------------------------ ocena
def _rachunek(firma: str, nr: str, faktor: bool, x: dict, p: dict) -> tuple[str, str, dict]:
    """(co wpisać w kolumnie rachunku na liście, poziom, dane zapytania o rachunek)"""
    if not nr:
        return "Brak rachunku na fakturze", OK, {}
    if faktor:
        return "Rachunek faktora, należy do innej firmy niż sprzedawca. Sprawdź go z NIP faktora", INFO, {}
    if not _nrb(nr):
        return "Rachunek zagraniczny albo w innym zapisie, wykaz ma tylko polskie rachunki", INFO, {}
    if x["jest"] and nr in x["rachunki"]:
        return "TAK", OK, {}
    if x["jest"] and x["wirtualne"]:
        if c := p["rachunki"].get(f"{firma}-{nr}"):
            return ("TAK (rachunek wirtualny)", OK, c) if c["jest"] == "TAK" else ("NIE", UWAGA, c)
        return "Nie udało się ustalić, firma ma też rachunki wirtualne", BRAK, {}
    return "NIE", UWAGA, {}


def ocen(faktury, p: dict) -> list[dict]:
    """Jeden wiersz na sprzedawcę i rachunek. Najpierw UWAGA, potem niesprawdzone, na końcu dobre."""
    wynik = []
    for (firma, nr, faktor), fs in _pary(faktury).items():
        fs = sorted(fs, key=lambda f: (f["przyjeta"], f["numer_ksef"]))
        nip, x = fs[-1]["sprzedawca_nip"], p["firmy"].get(firma)
        w = {"nip": nip or fs[-1]["a"]["ident"], "nazwa": fs[-1]["sprzedawca"], "rachunek": nr, "status": "", "na_liscie": "", "firma": x or {}, "zapytania": [], "faktury": fs, "opis": []}
        if not nip:
            w.update(wynik=INFO, opis=["Sprzedawca bez polskiego NIP, wykaz takich firm nie obejmuje."])
        elif not nipmod.czy_poprawny(nip):
            w.update(wynik=UWAGA, opis=["NIP na fakturze jest błędny (zła cyfra kontrolna)."])
        elif not x:
            w.update(wynik=BRAK, opis=[f"Powód: {p['blad'] or 'serwis nie podał danych o tym NIP'}."])
        else:
            na_liscie, poziom, c = _rachunek(firma, nr, faktor, x, p)
            poziomy, w["status"], w["na_liscie"], w["zapytania"] = [poziom], x.get("status") or "Nie figuruje w rejestrze VAT", na_liscie, [y for y in (x, c) if y]
            if not x["jest"] or x["status"] != "Czynny":
                z_vat = [f["numer"] for f in fs if f["vat"] > 0]
                if x["jest"] and x["status"] == "Zwolniony" and not z_vat:
                    poziomy.append(INFO)
                    w["opis"].append("Firma zwolniona z VAT, na fakturach nie ma podatku.")
                else:
                    poziomy.append(UWAGA)
                    w["opis"].append("Sprzedawca nie jest dziś czynnym podatnikiem VAT" + (f", a na fakturach jest VAT ({len(z_vat)})." if z_vat else "."))
            if poziom == UWAGA:
                w["opis"].append("Rachunku z faktury nie ma w wykazie przy tej firmie. Potwierdź go, zanim zapłacisz.")
            if poziom == BRAK and p["blad"]:
                w["opis"].append(f"Rachunek niesprawdzony. Powód: {p['blad']}.")
            w["wynik"] = next(s for s in (UWAGA, BRAK, INFO, OK) if s in poziomy)
        wynik.append(w)
    return sorted(wynik, key=lambda w: ((UWAGA, BRAK, INFO, OK).index(w["wynik"]), w["nazwa"].casefold(), w["nip"], w["rachunek"]))


# ------------------------------------------------------------------ arkusz
KOLUMNY = (("Wynik", None, 17), ("Dostawca", None, 34), ("NIP", None, 14), ("Status VAT", None, 18), ("Rachunek z faktury", None, 32), ("Rachunek w wykazie", None, 27),
           ("Opis", None, 48), ("Nazwa w wykazie", None, 34), ("Podatnik VAT od", DATA, 13), ("Wykreślony z VAT", DATA, 13), ("Faktur", "0", 8), ("Numery faktur", None, 34),
           ("Sprawdzono", None, 19), ("Identyfikator zapytania", None, 24))
ZAWIJANE = (2, 4, 6, 7, 8, 12, 13, 14)


def arkusz(wb, faktury, p: dict | None, opis: str, uwaga: str = "", srodowisko: str = "prod"):
    """p: wynik sprawdz(); None, gdy raport powstał bez pytania wykazu."""
    ws, p = wb.create_sheet(TYTUL), p or {"firmy": {}, "rachunki": {}, "blad": "raport powstał bez pytania wykazu", "dzien": ""}
    w = ocen(faktury, p)
    ile = {s: sum(x["wynik"] == s for x in w) for s in (UWAGA, BRAK, INFO, OK)}
    analizy._tytul(ws, "Biała lista: sprzedawcy i rachunki w Wykazie podatników VAT", [
        opis, *([f"UWAGA: {uwaga}"] if uwaga else []),
        *(["To testowy wykaz Ministerstwa Finansów, dane w nim nie są prawdziwe."] if srodowisko != "prod" else []),
        f"Stan w wykazie na {p['dzien'] or 'dzień raportu'}. W dniu przelewu sprawdź rachunek jeszcze raz, jeżeli raport jest z innego dnia.",
        "Jeden wiersz to sprzedawca i jego rachunek z faktur z tego okresu. Identyfikator zapytania potwierdza sprawdzenie, dlatego zachowaj raport.",
        f"Uwagi: {ile[UWAGA]}. Niesprawdzone: {ile[BRAK]}. Bez uwag: {ile[INFO] + ile[OK]}.",
        *([f"UWAGA: nie wszystko sprawdzono, {p['blad']}. Pobierz raport jeszcze raz później."] if ile[BRAK] and p["blad"] else [])])
    analizy._szerokosci(ws, *(k[2] for k in KOLUMNY))
    ws.sheet_view.showGridLines = False
    ws.page_setup.orientation, ws.page_setup.fitToHeight = "landscape", 0
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    if not w:
        analizy._pusto(ws)
        return ws
    wiersze = []
    for x in w:
        numery, f = [y["numer"] for y in x["faktury"]], x["firma"]
        wiersze.append((x["wynik"], x["nazwa"], x["nip"], x["status"] or None, x["rachunek"] or None, x["na_liscie"] or None, "\n".join(x["opis"]) or None, f.get("nazwa") or None,
                        analizy._data(f.get("od")), analizy._data(f.get("wykreslony")) if f.get("status") != "Czynny" else None, len(numery),
                        ", ".join(numery[:5]) + (f" i inne ({len(numery) - 5})" if len(numery) > 5 else ""),
                        "\n".join(z["kiedy"] for z in x["zapytania"]) or None, "\n".join(z["id"] for z in x["zapytania"]) or None))
    h = analizy._tabela(ws, ws.max_row + 2, [k[:2] for k in KOLUMNY], wiersze)
    ws.row_dimensions[h].height = 32
    linie = lambda tekst, szer: sum(-(-max(len(l), 1) // szer) for l in str(tekst or "").split("\n"))
    for i, (x, dane) in enumerate(zip(w, wiersze), h + 1):
        for c in ws[i]:
            c.alignment = Alignment(horizontal=c.alignment.horizontal, indent=c.alignment.indent, vertical="top", wrap_text=c.column in ZAWIJANE)
        if x["wynik"] in KOLORY:
            ws.cell(i, 1).fill = KOLORY[x["wynik"]]
        # Excel nie dopasuje sam wysokości wiersza zapisanego przez program
        ws.row_dimensions[i].height = 15 * max(linie(dane[k - 1], KOLUMNY[k - 1][2] - 2) for k in ZAWIJANE) + 3
    ws.auto_filter.ref = f"A{h}:{get_column_letter(len(KOLUMNY))}{h + len(w)}"
    ws.freeze_panes = ws.cell(h + 1, 1)
    return ws
