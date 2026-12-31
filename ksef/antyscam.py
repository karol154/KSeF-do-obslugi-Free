"""Anty-scam: filtr niezapłaconych faktur, którego wynik trafia do raportu Excel. Kryteria:
nowe firmy, zmiana NIP istniejącej firmy, podmiana konta istniejącej firmy, od 1u możliwy duplikat, a od 1z znowu (jak w 1k–1q) podejrzane kwoty i opisy.
Wszystko wynika z porównania faktury z resztą archiwum, bez pytania zewnętrznych baz.

dane/antyscam.json (zna go też wersja 1e i nowsze):
  dostawcy   {NIP z numeru KSeF: dzień, w którym użytkownik potwierdził, że zna dostawcę}
  odbior     {numer KSeF: dzień}: potwierdzenia odbioru z wersji do 1j; filtr ich nie używa, ale zostają
dane/antyscam_filtr.json (osobno, bo starsza wersja zapisuje tamten plik bez nieznanych pól):
  filtr      {kryterium: czy włączone} oraz krotnosc, kwota_od i slowa: progi i zwroty „podejrzanych kwot i opisów” (wersje 1r–1y
             ich nie używały, ale zostawiały w pliku); okres (od 1x): z ilu ostatnich miesięcy filtr bierze faktury, 0 = całe archiwum
  sprawdzone {numer KSeF: dzień}: użytkownik sprawdził fakturę

Okres filtra skraca czytanie dużego archiwum. Pierwszą fakturę firmy program zna z nazw
plików, a do porównania NIP i konta czyta też najstarszą fakturę każdej firmy (i następne, aż trafi na konto) oraz faktury sprawdzone, więc zmiana u rzadkiego
dostawcy nie ginie. Ostrzeżenia mają tylko faktury z okresu, a duplikatu starszej faktury filtr może wtedy nie zobaczyć.

Nowa firma: między jej pierwszą a ostatnią fakturą w programie jest mniej niż 30 dni i użytkownik nie potwierdził, że ją
zna. Nie liczy się dzień dzisiejszy: przy długim terminie ostrzeżenie znikłoby samo tuż przed przelewem.
Z tego samego powodu zmienione konto albo NIP nie przestaje być podejrzane po drugiej fakturze, tylko po sprawdzeniu.

Możliwy duplikat: ten sam sprzedawca, numer faktury, kwota i waluta, ale inny numer KSeF. Ostrzeżenie ma faktura przyjęta później.
Wcześniejsza ma je tylko wtedy, gdy późniejsza jest oznaczona jako opłacona: tej filtr nie pokazuje, a zapłacić można by było pierwszą."""
from __future__ import annotations

import datetime as dt
import json
import os
import re
import statistics
import unicodedata
from decimal import Decimal

from openpyxl.styles import Alignment, Border, PatternFill, Side
from openpyxl.utils import get_column_letter

from . import analizy
from .analizy import DATA, KWOTA
from .oznaczenia import OPLACONA

PLIK, PLIK_FILTRA, TYTUL = "antyscam.json", "antyscam_filtr.json", "Anty-scam"
DNI_NOWY = 30
MIN_FAKTUR = 3                      # z tylu wcześniejszych faktur wiadomo, jaka kwota jest u dostawcy zwykła
KRYTERIA = {"nowe": "Nowa firma", "nip": "Zmiana NIP", "konto": "Zmiana konta", "duplikat": "Możliwy duplikat", "kwoty": "Kwota lub opis"}
# podejrzane opisy: grupy i zwroty; kod -> (nazwa, domyślne zwroty)
GRUPY = {
    "rejestry": ("Podszywanie się pod rejestry i urzędy", [
        "wpis do rejestru", "rejestr przedsiębiorców", "aktualizacja danych", "opłata rejestracyjna", "opłata administracyjna", "opłata ewidencyjna", "publikacja danych",
        "baza krajowa", "baza europejska", "baza przedsiębiorców", "katalog firm", "znak towarowy", "zdolność patentowa", "urząd patentowy", "CEIDG", "KRS"]),
    "it": ("Fałszywe usługi IT i domeny", [
        "domena", "certyfikat SSL", "wizytówka Google", "wizytówka w mapach", "pozycjonowanie", "utrzymanie serwera", "hosting", "archiwizacja danych",
        "aktualizacja oprogramowania", "licencja antywirusowa"]),
    "puste": ("Ogólnikowe usługi", [
        "usługi doradcze", "usługi konsultingowe", "doradztwo", "badanie rynku", "analiza marketingowa", "usługi marketingowe", "szkolenie online", "platforma edukacyjna",
        "e-book", "ebook", "audyt RODO", "audyt BHP", "audyt cyberbezpieczeństwa"]),
    "presja": ("Presja czasu i rzekome zaległości", [
        "windykacja", "opłata windykacyjna", "nota odsetkowa", "wezwanie do zapłaty", "wznowienie usługi", "opłata aktywacyjna", "zaległa rata", "zaległa opłata", "zaległość", "dopłata"]),
    "jezyk": ("Dziwny język, jak z tłumacza", ["wsparcie biznesowe", "subskrypcja katalogu", "usługa premium"]),
    "wlasne": ("Inne", ["kryptowaluty", "bitcoin", "karta podarunkowa"])}
OKRESY = (3, 6, 12, 0)                                  # miesiące; 0 = całe archiwum
FILTR = {**{k: True for k in KRYTERIA}, "okres": 0, "krotnosc": 3, "kwota_od": 15000, "slowa": {k: z for k, (_, z) in GRUPY.items()}}
_MIESIAC = r"(?:stycz|lut|marz|marc|kwie|maj|czerw|lip|sierp|wrzes|pazdz|listop|grud)[a-z]*"
UMOWA = re.compile(r"\b(?:umow|zlecen|zamowien)[a-z]* (?:[a-z]+ ){0,3}[a-z]*\d|\bpo (?:nr )?\d")
OKRES = re.compile(rf"\b(?:0?[1-9]|1[0-2]) 20\d\d\b|\b20\d\d (?:0?[1-9]|1[0-2])\b|\b{_MIESIAC} 20\d\d\b")
STRONA = re.compile(r"(?:https?://|www\.)\S+", re.I)
OGOLNE = {"usluga", "uslugi", "towar", "towary", "oplata", "sprzedaz", "faktura", "inne", "rozne", "zgodnie z umowa", "wg umowy", "wedlug umowy", "zgodnie z zamowieniem",
          "wg zamowienia", "usluga zgodnie z umowa", "uslugi zgodnie z umowa"}
UWAGA = PatternFill("solid", fgColor="FFF2CC")          # kryterium, które zadziałało, w zakładce Anty-scam
POZYCJA = PatternFill("solid", fgColor="FFF0DA")        # cała pozycja z ostrzeżeniem w Zestawieniu i Przelewach: jeden kolor dla każdego kryterium
KRESKA = Border(bottom=Side(style="thin", color="FFFFFF"))


def zaznacz(ws, wiersz: int, kolumny: int):
    """Cała pozycja na pomarańczowo; biała kreska oddziela sąsiednie."""
    for kol in range(1, kolumny + 1):
        ws.cell(wiersz, kol).fill, ws.cell(wiersz, kol).border = POZYCJA, KRESKA
KOLUMNY = [*((n, None, 12) for n in KRYTERIA.values()), ("Powód", None, 62), ("Numer faktury", None, 28), ("Dostawca", None, 34), ("NIP", None, 14),
           ("Pierwsza faktura z tym NIP", DATA, 15), ("Data wpływu do KSeF", DATA, 13), ("Kwota brutto", KWOTA, 15), ("Waluta", None, 9),
           ("Termin płatności", DATA, 13), ("Status", None, 13), ("Rachunek bankowy na fakturze", None, 34), ("Numer KSeF", None, 38)]


# ------------------------------------------------------------------ zapisane dane
def _dni(x, wzor) -> dict:
    return {k: v for k, v in x.items() if re.fullmatch(wzor, k) and isinstance(v, str) and re.fullmatch(r"\d{4}-\d\d-\d\d", v)} if isinstance(x, dict) else {}


NUMER, DOSTAWCA = r"[0-9A-Za-z-]{10,60}", r"[0-9A-Za-z]{1,30}"


def poprawne(d) -> dict:
    """Z pliku albo z kopii .konf: tylko wpisy klucz -> dzień."""
    d = d if isinstance(d, dict) else {}
    return {"odbior": _dni(d.get("odbior"), NUMER), "dostawcy": _dni(d.get("dostawcy"), DOSTAWCA), "sprawdzone": _dni(d.get("sprawdzone"), NUMER)}


def sprawdz_filtr(z) -> dict:
    """Z okna, pliku albo kopii: włączone kryteria, okres, progi kwot i zwroty. Brakujące domyślne, nieznane pominięte, błędne: ValueError."""
    z = {**FILTR, **{k: v for k, v in (z if isinstance(z, dict) else {}).items() if k in FILTR}}
    if any(not isinstance(z[k], bool) for k in KRYTERIA) or type(z["okres"]) is not int or z["okres"] not in OKRESY:
        raise ValueError("Niepoprawne ustawienie filtra")
    for k, od, do, opis in (("krotnosc", 2, 100, "Ile razy kwota ma być większa: liczba od 2 do 100"), ("kwota_od", 0, 10 ** 9, "Kwotę podaj w pełnych złotych, 0 wyłącza to sprawdzanie")):
        if type(z[k]) is not int or not od <= z[k] <= do:
            raise ValueError(opis)
    if not isinstance(z["slowa"], dict):
        raise ValueError("Niepoprawna lista zwrotów")
    return {**z, "slowa": {k: _zwroty(z["slowa"].get(k, domyslne)) for k, (_, domyslne) in GRUPY.items()}}


def _zwroty(lista) -> list[str]:
    if not isinstance(lista, list) or any(not isinstance(x, str) for x in lista):
        raise ValueError("Niepoprawna lista zwrotów")
    wynik = {}
    for s in (" ".join(x.split()) for x in lista):
        if s and not 3 <= len(_uprosc(s)) <= 60:
            raise ValueError(f"Słowo albo zwrot musi mieć od 3 do 60 znaków: {s[:60]}")
        if s:
            wynik.setdefault(_uprosc(s), s)
    if len(wynik) > 100:
        raise ValueError("Najwyżej 100 zwrotów w jednej grupie")
    return list(wynik.values())


def _json(katalog_danych, plik):
    try:
        with open(os.path.join(katalog_danych, plik), encoding="utf-8") as fh:
            return json.load(fh)
    except FileNotFoundError:
        return {}


def wczytaj(katalog_danych: str) -> dict:
    """{"odbior", "dostawcy", "sprawdzone", "filtr", "dawne"} z obu plików; dawne: pola filtra, których ta wersja nie zna."""
    d = _json(katalog_danych, PLIK_FILTRA)
    return {**poprawne({**_json(katalog_danych, PLIK), "sprawdzone": d.get("sprawdzone")}), "filtr": sprawdz_filtr(d.get("filtr")),
            "dawne": {k: v for k, v in d["filtr"].items() if k not in FILTR} if isinstance(d.get("filtr"), dict) else {}}


def pliki(stan: dict) -> dict:
    """Plik -> zawartość do zapisania."""
    return {PLIK: {k: stan[k] for k in ("odbior", "dostawcy")}, PLIK_FILTRA: {"filtr": {**stan["dawne"], **stan["filtr"]}, "sprawdzone": stan["sprawdzone"]}}


def polacz(obecne: dict, z_kopii) -> dict:
    """Wczytanie kopii .konf uzupełnia braki w potwierdzeniach, a ustawienia filtra bierze z kopii."""
    k = poprawne(z_kopii)
    try:
        # kopia z wersji 1r–1y ma progi i zwroty osobno, w "dawne"; czego kopia nie ma, to zostaje jak w programie
        dawne = z_kopii.get("dawne")
        filtr = sprawdz_filtr({**obecne["filtr"], **(dawne if isinstance(dawne, dict) else {}), **z_kopii["filtr"]})
    except (AttributeError, KeyError, TypeError, ValueError):             # kopia z wersji do 1j
        filtr = obecne["filtr"]
    return {**{x: {**k[x], **obecne[x]} for x in k}, "filtr": filtr, "dawne": obecne["dawne"]}


# ------------------------------------------------------------------ dostawcy
def _dzien(tekst: str) -> dt.date | None:
    try:
        return dt.datetime.strptime(tekst, "%Y%m%d").date()
    except ValueError:                                   # plik z nazwą spoza KSeF
        return None


def nip_i_dzien(numer_ksef: str) -> tuple[str, dt.date | None]:
    """Numer KSeF zaczyna się od NIP sprzedawcy i dnia przyjęcia."""
    nip, dzien = (numer_ksef.split("-") + [""])[:2]
    return nip, _dzien(dzien)


def pierwsze(numery) -> dict[str, tuple[dt.date, dt.date]]:
    """NIP -> dzień pierwszej i ostatniej faktury w programie."""
    wynik = {}
    for nr in numery:
        nip, d = nip_i_dzien(nr)
        if d:
            od, do = wynik.get(nip, (d, d))
            wynik[nip] = min(d, od), max(d, do)
    return wynik


def poczatek(miesiecy: int, dzis: dt.date) -> dt.date | None:
    """Pierwszy dzień okresu filtra; None = całe archiwum."""
    if not miesiecy:
        return None
    rok, mies = divmod(dzis.year * 12 + dzis.month - 1 - miesiecy, 12)
    return dt.date(rok, mies + 1, min(dzis.day, 28))


def starsza(numer_ksef: str, od: dt.date | None) -> bool:
    dzien = nip_i_dzien(numer_ksef)[1]
    return bool(od and dzien and dzien < od)


def do_przeczytania(numery, od: dt.date | None, sprawdzone) -> tuple[set, int]:
    """(numery faktur potrzebnych filtrowi, ile starszych od okresu nie dostanie ostrzeżeń)."""
    numery, wzory = set(numery), {}
    for nr in sorted(numery, key=lambda n: (nip_i_dzien(n)[1] or dt.date.max, n)):
        wzory.setdefault(nip_i_dzien(nr)[0], nr)                 # najstarsza faktura firmy
    starsze = {nr for nr in numery if starsza(nr, od)}
    return (numery - starsze) | set(wzory.values()) | (numery & set(sprawdzone)), len(starsze)


def do_doczytania(faktury, pominiete, od: dt.date | None) -> list[str]:
    """Pominięte numery w kolejności czytania, od najstarszej. Tylko firmy, które mają w okresie fakturę z kontem: przy innych nie ma czego
    porównać. Dzięki temu ostrzeżenie o zmianie konta jest takie samo jak przy całym archiwum."""
    if not od:
        return []
    firmy = {f["klucz_dostawcy"] for f in faktury if f["rachunki"] and not starsza(f["numer_ksef"], od)}
    return sorted((n for n in pominiete if nip_i_dzien(n)[0] in firmy), key=lambda n: (nip_i_dzien(n)[1] or dt.date.max, n))


def naloz(f: dict, stan: dict, pierwszy: dict):
    """f: faktura z raport.zbierz."""
    nip = nip_i_dzien(f["numer_ksef"])[0]
    od, do = pierwszy.get(nip, (None, None))
    f["klucz_dostawcy"], f["pierwsza_faktura"] = nip, od
    f["nowy_dostawca"] = (od is None or (do - od).days < DNI_NOWY) and nip not in stan["dostawcy"]
    f["do_zaplacenia"] = f["status"] != OPLACONA


# ------------------------------------------------------------------ filtr
def _uprosc(s: str) -> str:
    """Małe litery bez polskich znaków i znaków przestankowych."""
    s = unicodedata.normalize("NFKD", s.casefold().replace("ł", "l"))
    return " ".join(re.sub(r"[^a-z0-9]+", " ", "".join(c for c in s if not unicodedata.combining(c))).split())


_FORMA = re.compile(r" (?:spolka z ograniczona odpowiedzialnoscia|spolka akcyjna|spolka cywilna|spolka jawna|spolka komandytowa|prosta spolka akcyjna"
                    r"|sp z o ?o|spzoo|s a|sa|s c|sc|sp j|spj|sp k|spk|p s a|psa)(?= |$)")


def nazwa_firmy(s: str) -> str:
    """Do porównań: bez formy prawnej, więc „Alfa Sp. z o.o.” i „ALFA spółka z ograniczoną odpowiedzialnością” to ta sama firma."""
    u = _uprosc(s)
    return _FORMA.sub("", " " + u).strip() or u


def konto(nr: str) -> str:
    n = re.sub(r"[^0-9A-Z]", "", nr.upper())
    return n[2:] if re.fullmatch(r"PL\d{26}", n) else n


def _ta_sama(f) -> tuple:
    """Klucz do szukania duplikatów. Wielkość liter i znaki w numerze nie mają znaczenia (FV/1/26 = fv 1-26)."""
    return f["klucz_dostawcy"], _uprosc(f["numer"]) or f["numer"], round(f["brutto"], 2), f["waluta"]


def _wzor(zwroty: list[str]) -> re.Pattern | None:
    """Zwroty także w innej odmianie i z najwyżej dwoma słowami w środku: „przedłużenie domeny” znajdzie „przedłużenie ważności domen”,
    a „znak towarowy” „znaku towarowego”. Tekst ma być po _uprosc."""
    def slowo(w):
        return re.escape(w) if len(w) < 3 else re.escape(re.sub(r"[aeiouy]$", "", w) if len(w) > 3 else w) + "[a-z0-9]*"
    return re.compile(r"\b(?:" + "|".join(" (?:[a-z0-9]+ ){0,2}".join(slowo(w) for w in _uprosc(z).split()) for z in zwroty) + r")\b") if zwroty else None


def _trafienia(f, wzory: dict) -> dict:
    """Grupa -> opis z faktury, który do niej pasuje."""
    if "trafienia" not in f:
        czyste = [_uprosc(x) for x in f["opisy"]]
        f["trafienia"] = {k: o for k, w in wzory.items() if w and (o := next((o for o, c in zip(f["opisy"], czyste) if w.search(c)), None))}
    return f["trafienia"]


def _zl(v, waluta="PLN") -> str:
    return f"{Decimal(v):,.2f}".replace(",", "\u00a0").replace(".", ",") + f"\u00a0{waluta}"


def _brutto(f) -> Decimal:
    return Decimal(f["a"]["brutto"])


def _kiedy(f) -> str:
    return f"faktura {f['numer']} z {f['przyjeta'][:10]}"


def _kwota_i_opis(f, wczesniejsze: list, filtr: dict, wzory: dict, sprawdzone: dict, od: dt.date | None) -> list[str]:
    """wczesniejsze: faktury tej firmy bez korekt. od: przy krótszym okresie filtra starszych faktur tu nie ma i powód to mówi."""
    if f["a"]["korekta"]:
        return []
    powody, brutto, waluta = [], _brutto(f), f["a"]["waluta"]
    for g in reversed(wczesniejsze):
        if _ta_sama(g) == _ta_sama(f):                  # to kryterium „Możliwy duplikat”
            continue
        if _uprosc(g["numer"]) == _uprosc(f["numer"]):
            powody.append(f"Ten sam numer faktury przyszedł już wcześniej ({g['przyjeta'][:10]}, {_zl(_brutto(g), g['a']['waluta'])}).")
            break
        if g["data"] == f["data"] and _brutto(g) == brutto and g["a"]["waluta"] == waluta:
            powody.append(f"Ta sama kwota i data wystawienia co {_kiedy(g)}.")
            break
    zwykle = [_brutto(g) for g in wczesniejsze if g["a"]["waluta"] == waluta and _brutto(g) > 0]
    if len(zwykle) >= MIN_FAKTUR and brutto >= filtr["krotnosc"] * (m := statistics.median(zwykle)):
        powody.append(f"Kwota {_zl(brutto, waluta)}, a zwykle u tej firmy ok. {_zl(m, waluta)}.")
    pln = f["a"]["brutto_pln"]
    # tylko pierwsza taka u dostawcy: stałe duże zakupy zasłoniłyby resztę ostrzeżeń
    if filtr["kwota_od"] and pln is not None and pln >= filtr["kwota_od"] and not any((g["a"]["brutto_pln"] or 0) >= filtr["kwota_od"] for g in wczesniejsze):
        powody.append(f"Wysoka kwota: {_zl(brutto, waluta)}. Ta firma nie miała wcześniej faktury od {_zl(filtr['kwota_od'])}{f' (sprawdzone od {od})' if od else ''}.")
    opisy, czyste = f["opisy"], [_uprosc(x) for x in f["opisy"]]
    z_umowa = f["z_umowa"] or any(UMOWA.search(x) for x in czyste)
    # firma od hostingu co miesiąc wystawia fakturę za hosting: wystarczy raz ją sprawdzić
    zaakceptowane = {k for g in wczesniejsze if g["numer_ksef"] in sprawdzone for k in _trafienia(g, wzory)}
    trafione = {k: o for k, o in _trafienia(f, wzory).items() if k not in zaakceptowane and not (k == "puste" and z_umowa)}
    for k, o in trafione.items():
        nowosc = len(wczesniejsze) >= MIN_FAKTUR and not any(k in _trafienia(g, wzory) for g in wczesniejsze)
        powody.append(f"{GRUPY[k][0]}: „{o[:80]}”." + (f" Na wcześniejszych fakturach tej firmy ({len(wczesniejsze)}) nie było takich pozycji." if nowosc else ""))
    ogolny = bool(opisy) and any(czyste) and all(x in OGOLNE or len(x) < 3 for x in czyste)
    if not any(czyste):
        powody.append("Na fakturze nie ma opisu towaru ani usługi.")
    elif ogolny:
        powody.append(f"Opis nie mówi, za co jest faktura: „{opisy[0][:60]}”.")
    if (trafione or ogolny) and not z_umowa and not f["z_okresem"] and not any(OKRES.search(x) for x in czyste):
        powody.append("Brak konkretów: nie ma numeru umowy ani zamówienia, ani okresu.")
    if link := next((m[0] for o in opisy if (m := STRONA.search(o))), None):
        powody.append(f"W opisie jest adres strony: {link[:80]}.")
    return powody


def filtruj(faktury: list[dict], stan: dict, od: dt.date | None = None):
    """f["alerty"] = {kryterium: powód} dla niezapłaconych i niesprawdzonych faktur przyjętych od dnia od.
    faktury: całe archiwum albo do_przeczytania()."""
    filtr, sprawdzone = stan["filtr"], stan["sprawdzone"]
    wzory = {k: _wzor(z) for k, z in filtr["slowa"].items()}
    lista = sorted(faktury, key=lambda f: (f["przyjeta"], f["numer_ksef"]))
    firmy, nazwy, konta = {}, {}, {}      # NIP -> faktury; nazwa albo konto -> NIP-y od najstarszego
    kopie = {}                            # sprzedawca, numer i kwota -> faktury od najstarszej
    for f in lista:
        nip = f["klucz_dostawcy"]
        firmy.setdefault(nip, []).append(f)
        if f["numer_ksef"] not in (x["numer_ksef"] for x in kopie.setdefault(_ta_sama(f), [])):      # nie druga kopia pliku tej samej faktury
            kopie[_ta_sama(f)].append(f)
        nazwy.setdefault(nazwa_firmy(f["sprzedawca"]), {}).setdefault(nip, f)
        for nr, faktor in f["rachunki"]:
            if not faktor:                              # konto faktora jest wspólne dla wielu firm
                konta.setdefault(konto(nr), {}).setdefault(nip, f)
    for nip, fs in firmy.items():
        # konto z pierwszej faktury i konta z faktur sprawdzonych przez użytkownika
        wzorzec = next((f for f in fs if f["rachunki"]), None)
        znane = {konto(nr) for f in fs if f is wzorzec or f["numer_ksef"] in sprawdzone for nr, _ in f["rachunki"]}
        znany_nip = nip in stan["dostawcy"] or any(f["numer_ksef"] in sprawdzone for f in fs)
        for i, f in enumerate(fs):
            f["sprawdzona"], f["alerty"] = sprawdzone.get(f["numer_ksef"], ""), {}
            if f["sprawdzona"] or not f["do_zaplacenia"] or starsza(f["numer_ksef"], od):
                continue
            al = {}
            if f["nowy_dostawca"]:
                al["nowe"] = f"Pierwsza faktura od tej firmy: {f['pierwsza_faktura'] or 'brak daty'}."
            if not znany_nip:
                wczesniej = lambda grupa: next(((n, g) for n, g in grupa.items() if n != nip and (g["przyjeta"], g["numer_ksef"]) < (fs[0]["przyjeta"], fs[0]["numer_ksef"])), None)
                if x := wczesniej(nazwy[nazwa_firmy(f["sprzedawca"])]):
                    al["nip"] = f"Firma o tej nazwie miała wcześniej NIP {x[0]} ({_kiedy(x[1])})."
                elif x := next((y for nr, faktor in f["rachunki"] if not faktor and (y := wczesniej(konta[konto(nr)]))), None):
                    al["nip"] = f"To samo konto miała wcześniej firma {x[1]['sprzedawca']}, NIP {x[0]} ({_kiedy(x[1])})."
            if obce := [nr + (" (faktor)" if faktor else "") for nr, faktor in f["rachunki"] if konto(nr) not in znane]:
                al["konto"] = f"Inne konto: {', '.join(obce)}. Wcześniej: {', '.join(nr for nr, _ in wzorzec['rachunki'])} ({_kiedy(wzorzec)})."
            te_same = kopie[_ta_sama(f)]
            if x := te_same[0] if f["numer_ksef"] != te_same[0]["numer_ksef"] else next((y for y in te_same[1:] if not y["do_zaplacenia"]), None):
                al["duplikat"] = (f"Ten sam numer i kwota są na innej fakturze tej firmy{'' if x['do_zaplacenia'] else ', oznaczonej jako opłacona'}: "
                                  f"wystawiona {x['data']}, w KSeF od {x['przyjeta'][:10]}, numer KSeF {x['numer_ksef']}. Nie zapłać dwa razy.")
            if filtr["kwoty"] and (p := _kwota_i_opis(f, [g for g in fs[:i] if not g["a"]["korekta"] and g["numer_ksef"] != f["numer_ksef"]], filtr, wzory, sprawdzone, od)):
                al["kwoty"] = " ".join(p)
            f["alerty"] = {k: al[k] for k in KRYTERIA if k in al and filtr[k]}


def do_sprawdzenia(faktury) -> list[dict]:
    """Zmieniony NIP, konto i duplikat na górze, dalej według liczby powodów i terminu."""
    return sorted((f for f in faktury if f.get("alerty")),
                  key=lambda f: (not {"nip", "konto", "duplikat"} & set(f["alerty"]), -len(f["alerty"]), f["a"]["termin"] or dt.date.max, f["przyjeta"], f["numer_ksef"]))


def liczby(lista) -> dict:
    return {k: sum(k in f["alerty"] for f in lista) for k in KRYTERIA}


def uwaga_poczatek(faktury, dzis: dt.date) -> str:
    """Program działa krócej niż 30 dni: stali dostawcy też wyglądają na nowych, a zmian nie ma z czym porównać."""
    od = min((f["pierwsza_faktura"] for f in faktury if f["pierwsza_faktura"]), default=None)
    if od is None or (dzis - od).days >= DNI_NOWY:
        return ""
    return f"Program ma faktury dopiero od {od}, więc stali dostawcy też są pokazani jako nowe firmy, a zmianę NIP i konta widać tylko od tego dnia."


def arkusz(wb, faktury, z_okresu, opis: str, dzis: dt.date, filtr: dict | None = None, uwagi: str = ""):
    """faktury: po filtruj(), do porównań z całego okresu filtra. Na liście są tylko te z okresu raportu, czyli z_okresu (od 2n)."""
    ws, filtr = wb.create_sheet(TYTUL), filtr or FILTR
    od, numery = poczatek(filtr.get("okres", 0), dzis), {f["numer_ksef"] for f in z_okresu}
    lista = do_sprawdzenia(f for f in faktury if f["numer_ksef"] in numery)
    starsze = sum(f["do_zaplacenia"] and starsza(f["numer_ksef"], od) for f in z_okresu)
    uwaga, ile = uwaga_poczatek(faktury, dzis), liczby(lista)
    analizy._tytul(ws, "Anty-scam: faktury do sprawdzenia przed przelewem", [
        f"{opis} Stan na {dzis}. Niezapłacone faktury z okresu raportu, porównane z wcześniejszymi.",
        "Ostrzeżenie nie znaczy, że faktura jest fałszywa. Zadzwoń do dostawcy na numer, który już znasz, nie na numer z faktury.",
        "Filtr ustawia się w oknie programu, dział Anty-scam. Sprawdzoną fakturę oznacza się na liście w dziale Faktury i raport i wtedy stąd znika.",
        *([uwaga] if uwaga and filtr["nowe"] else []),
        *([f"UWAGA: filtr sprawdza faktury przyjęte w KSeF od {od}. Starszych, niezapłaconych i niesprawdzonych w tym raporcie: {starsze}."] if starsze else []),
        *([f"UWAGA: {uwagi}"] if uwagi else []),
        f"Do sprawdzenia: {len(lista)}. " + ", ".join(f"{n[0].lower() + n[1:]}: {ile[k] if filtr[k] else 'wyłączone'}" for k, n in KRYTERIA.items()) + "."])
    analizy._szerokosci(ws, *(k[2] for k in KOLUMNY))
    ws.sheet_view.showGridLines = False
    ws.page_setup.orientation, ws.page_setup.fitToHeight = "landscape", 0
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    if not lista:
        analizy._pusto(ws, "Nie ma faktur do sprawdzenia.")
        return ws
    h = analizy._tabela(ws, ws.max_row + 2, [k[:2] for k in KOLUMNY], [
        (*("TAK" if k in f["alerty"] else None for k in KRYTERIA), "\n".join(f["alerty"].values()), f["numer"], f["a"]["nazwa"], f["a"]["ident"], f["pierwsza_faktura"],
         analizy._data(f["przyjeta"]), f["w"]["Razem brutto"], f["a"]["waluta"], f["a"]["termin"] or f["a"]["termin_opis"] or None,
         f["status"], f["w"]["Rachunek bankowy"] or None, f["numer_ksef"]) for f in lista])
    ws.row_dimensions[h].height = 32
    for i, f in enumerate(lista, h + 1):
        for kol, k in enumerate(KRYTERIA, 1):
            if k in f["alerty"]:
                ws.cell(i, kol).fill = UWAGA
        for kol in range(1, len(KOLUMNY) + 1):
            c = ws.cell(i, kol)
            c.alignment = Alignment(horizontal=c.alignment.horizontal, indent=c.alignment.indent, vertical="top", wrap_text=kol in (len(KRYTERIA) + 1, len(KRYTERIA) + 2))
        # Excel nie dopasuje sam wysokości wiersza zapisanego przez program
        ws.row_dimensions[i].height = 15 * sum(-(-len(p) // 62) for p in f["alerty"].values()) + 3
    ws.auto_filter.ref = f"A{h}:{get_column_letter(len(KOLUMNY))}{h + len(lista)}"
    ws.freeze_panes = ws.cell(h + 1, 1)
    return ws
