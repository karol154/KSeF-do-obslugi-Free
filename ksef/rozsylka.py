"""Odbiorcy e-maili: każdy ma własną zawartość (raport, raport i faktury, same faktury; PDF / XML / CSV) i własny termin.

Źródłem jest archiwum (ODEBRANE_ZAKUP), a nie sam odbiór, więc nic nie ginie po awarii poczty albo
wyłączeniu serwera: dla każdego odbiorcy zapisane jest, które faktury ma już załatwione, a reszta czeka.
Pliki w katalogu danych (600): PLIK – odbiorcy samych faktur, PLIK_RAPORTU – odbiorcy raportu (także z fakturami),
PLIK_STANU – załatwione faktury i wynik ostatniej próby jednych i drugich.
Dwa pliki, bo wersje do 1i czytają PLIK i każdemu z niego wysyłają faktury, więc po powrocie do nich ktoś,
kto miał dostawać sam raport, zacząłby dostawać faktury. Na zewnątrz tego modułu to jedna lista.
Pola "wyslane" i "nip" odbiorcy pochodzą z pełnej wersji programu: tutaj nic nie zmieniają, ale zostają w pliku.
"""
from __future__ import annotations

import contextlib
import datetime as dt
import fcntl
import glob
import io
import os
import re
import secrets
import tempfile
import zipfile
from decimal import Decimal

from . import analizy, csv_faktura, faktura, pdf, poczta, raport, zestawy

PLIK, PLIK_RAPORTU, PLIK_STANU = "rozsylka.json", "odbiorcy_raportu.json", "rozsylka_stan.json"
FORMATY = ("pdf", "xml", "csv")
KIEDY = {"od_razu": "Od razu po odebraniu faktury", "codziennie": "Codziennie", "co_tydzien": "Co tydzień",
         "co_miesiac": "Co miesiąc", "nie": "Tylko ręcznie"}
DOMYSLNE = {"adres": "", "co": "faktury", "pdf": True, "xml": True, "csv": False, "odebrane": True, "wyslane": False, "nip": None, "kiedy": "od_razu", "excel": zestawy.DOMYSLNA,
            "okres": "", "okres_od": "", "okres_do": "",
            **{x: poczta.AUTO_DOMYSLNE[x] for x in ("godzina", "dzien_tygodnia", "dzien_miesiaca")}}
OKRESY = {**poczta.OKRESY, "dni": "Od dnia do dnia"}
MAKS_ODBIORCOW = 30
CO_S = 60
LUZEM = 10                          # więcej faktur w jednym e-mailu: jeden plik ZIP zamiast dziesiątek załączników
MAKS_FAKTUR, MAKS_BAJTOW = 200, 10 * 1024 * 1024        # na jeden e-mail; reszta idzie w następnych
PRZERWA_DLUGA_H = 6                 # po poczta.PROBY nieudanych próbach; faktury czekają dalej
ZAPAS_DNI = 31                      # faktura z numerem KSeF sprzed dodania odbiorcy, ale odebrana później, też jest nowa


def _jedna_linia(s, maks=200) -> str:
    """Tekst z cudzej faktury w treści listu: bez znaków sterujących i nowych wierszy, ograniczona długość."""
    s = " ".join("".join(c if c.isprintable() else " " for c in str(s or "")).split())
    return s if len(s) <= maks else s[:maks - 1] + "…"


# ------------------------------------------------------------------ odbiorcy i stan
def _p(k, cfg, nazwa):
    return os.path.join(k.app._abs(cfg, "katalog_danych"), nazwa)


@contextlib.contextmanager
def _blokada(k, cfg, nazwa, czekaj=True):
    """Oddaje True, gdy blokada jest nasza (czekaj=False: False, gdy trzyma ją ktoś inny)."""
    os.makedirs(k.app._abs(cfg, "katalog_danych"), mode=0o700, exist_ok=True)
    fd = os.open(_p(k, cfg, nazwa), os.O_RDONLY | os.O_CREAT, 0o644)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | (0 if czekaj else fcntl.LOCK_NB))
            moja = True
        except BlockingIOError:
            moja = False
        yield moja
    finally:
        os.close(fd)


def _czytaj(k, cfg) -> list[dict]:
    """Odbiorca zapisany w wersji do 1z nie ma wybranej wersji raportu: dostaje Excel_1, czyli te same zakładki co dotąd.
    Zapisany w wersji do 2s nie ma okresu raportu: dostaje ten, który wynikał z częstotliwości."""
    l = [{**o, "co": "faktury"} for o in k.app.czytaj_json(_p(k, cfg, PLIK), [])] + k.app.czytaj_json(_p(k, cfg, PLIK_RAPORTU), [])
    return [{"excel": zestawy.DOMYSLNA, "okres_od": "", "okres_do": "", **o, "okres": o.get("okres") or poczta.okres_domyslny(o["kiedy"])} for o in l]


def _zapisz_plik(k, cfg, nazwa, dane):
    k.app.zapisz_json(_p(k, cfg, nazwa), dane, prywatny=True)
    k.wlasciciel(_p(k, cfg, nazwa))


def odbiorcy(k, cfg) -> list[dict]:
    _przejscie(k, cfg)
    return _czytaj(k, cfg)


def z_poczty(u: dict | None) -> list[dict]:
    """Odbiorcy raportu zapisani w poczta.json przez wersje do 1i (wspólna zawartość i wspólny termin) jako osobni odbiorcy."""
    if not u:
        return []
    a = poczta.sprawdz_auto(u.get("auto") or {})
    if a["kiedy"] == "nie" and u["odbiorcy"] == [u["adres"]]:           # nic nie było ustawione: to wartość domyślna
        return []
    if a["kiedy"] == "nie":
        a["co"] = "raport"
    return [{**sprawdz_odbiorce({**a, "adres": x}), "id": secrets.token_hex(4)} for x in u["odbiorcy"]]


def _przejscie(k, cfg):
    """Jednorazowo, przy pierwszym użyciu listy: przenosi odbiorców raportu z wersji do 1i. Termin, który właśnie minął, nie ginie,
    a faktury wysłane przez poprzednią wersję nie idą drugi raz. Obecność PLIK_RAPORTU znaczy, że przejście już było."""
    if os.path.exists(_p(k, cfg, PLIK_RAPORTU)):
        return
    with _blokada(k, cfg, ".blokada_rozsylki_zapis"):
        if os.path.exists(_p(k, cfg, PLIK_RAPORTU)):
            return
        u, s = k.poczta_wczytaj(cfg), k.app.czytaj_json(_p(k, cfg, PLIK_STANU), {})
        nowi, stare = z_poczty(u), k.app.czytaj_json(_p(k, cfg, poczta.PLIK_STANU), {})
        ostatni = stare.get("zalatwiony") or ""
        for o in nowi:
            od_dnia = (ostatni[:8] + "01" if o["kiedy"] == "co_miesiac" else ostatni[:10]) if ostatni else _poczatek(k, cfg, {**o, "co": "raport_faktury"})
            s[o["id"]] = {**_nowy_stan(k, cfg, o, od_dnia), "od": u.get("od") or _iso(k, cfg), "zalatwiony": ostatni,
                          "wyslano": stare.get("wyslano", ""), "blad": stare.get("blad", "")}
        lista = k.app.czytaj_json(_p(k, cfg, PLIK), []) + [o for o in nowi if o["co"] == "faktury"]
        _zapisz_plik(k, cfg, PLIK_STANU, s)
        _zapisz_plik(k, cfg, PLIK, lista)
        if any(o["co"] == "faktury" for o in nowi):     # są już w PLIK, więc po powrocie do 1i nie mogą iść także stąd
            _zapisz_plik(k, cfg, poczta.PLIK, {**u, "auto": {**u["auto"], "kiedy": "nie"}})
        _zapisz_plik(k, cfg, PLIK_RAPORTU, [o for o in nowi if o["co"] != "faktury"])


@contextlib.contextmanager
def _zmiana(k, cfg):
    """Krótka zmiana listy i stanu: okno i usługa zapisują te same pliki."""
    _przejscie(k, cfg)
    czesci = lambda l, s: {PLIK_STANU: s, PLIK: [o for o in l if o["co"] == "faktury"], PLIK_RAPORTU: [o for o in l if o["co"] != "faktury"]}
    with _blokada(k, cfg, ".blokada_rozsylki_zapis"):
        l, s = _czytaj(k, cfg), k.app.czytaj_json(_p(k, cfg, PLIK_STANU), {})
        przed = {nazwa: repr(dane) for nazwa, dane in czesci(l, s).items()}
        yield l, s
        for nazwa, dane in czesci(l, s).items():
            if repr(dane) != przed[nazwa]:
                _zapisz_plik(k, cfg, nazwa, dane)


def sprawdz_odbiorce(z: dict) -> dict:
    o = {x: z.get(x, d) for x, d in DOMYSLNE.items()}
    o["adres"] = str(o["adres"] or "").strip()
    if not poczta.adres_ok(o["adres"]):
        raise ValueError("Podaj jeden poprawny adres e-mail odbiorcy")
    for x in (*FORMATY, "odebrane", "wyslane"):
        o[x] = o[x] is True
    if not isinstance(o["co"], str) or o["co"] not in poczta.CO:
        raise ValueError("Nieznana zawartość e-maila")
    if o["co"] != "raport" and not any(o[x] for x in FORMATY):
        raise ValueError("Zaznacz co najmniej jeden rodzaj pliku: PDF, XML albo CSV")
    if o["kiedy"] not in KIEDY:
        raise ValueError("Nieznany termin wysyłania")
    if o["co"] != "faktury" and o["kiedy"] == "od_razu":
        raise ValueError("Raport wychodzi codziennie, co tydzień, co miesiąc albo ręcznie. Od razu po odebraniu można wysyłać same faktury")
    o["excel"], o["nip"] = zestawy.wersja(o["excel"]), o["nip"] or None
    if o["nip"] and not re.fullmatch(r"\d{10}", str(o["nip"]), re.ASCII):
        raise ValueError("Niepoprawny NIP firmy")
    try:
        t = poczta.sprawdz_auto({"godzina": o["godzina"], "dzien_tygodnia": o["dzien_tygodnia"], "dzien_miesiaca": o["dzien_miesiaca"]})
    except ValueError as e:
        raise ValueError(str(e).replace("raportu", "wysyłania")) from None
    o["okres"] = o["okres"] if o["co"] != "faktury" and o["okres"] else poczta.okres_domyslny(o["kiedy"])       # same faktury nie mają okresu
    if not isinstance(o["okres"], str) or o["okres"] not in OKRESY:
        raise ValueError("Nieznany okres raportu")
    if o["okres"] != "dni":
        o["okres_od"] = o["okres_do"] = ""
    elif not all(isinstance(o[x], str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", o[x], re.ASCII) for x in ("okres_od", "okres_do")):
        raise ValueError("Podaj okres raportu: od dnia i do dnia")
    else:
        analizy.okres_poprawny(f"{o['okres_od']}..{o['okres_do']}")
    return {**o, **{x: t[x] for x in ("godzina", "dzien_tygodnia", "dzien_miesiaca")}}


def zapisz(k, cfg, z) -> dict:
    """Nowy odbiorca albo zmiana istniejącego (id). Faktury, które już są w archiwum, a dotąd go nie dotyczyły, nie idą same."""
    o = sprawdz_odbiorce(z)
    with _blokada(k, cfg, ".blokada") as _, _zmiana(k, cfg) as (l, s):       # .blokada: nie w środku odbioru faktur
        ident = str(z.get("id") or "")
        stary = next((x for x in l if x["id"] == ident), None)
        if ident and not stary:
            raise ValueError("Tego odbiorcy już nie ma na liście")
        if not stary and len(l) >= MAKS_ODBIORCOW:
            raise ValueError(f"Najwyżej {MAKS_ODBIORCOW} odbiorców")
        o["id"], o["odebrane"] = ident or secrets.token_hex(4), True
        if stary:
            o.update(wyslane=stary["wyslane"], nip=stary["nip"])
        if stary:
            st = s.get(ident) or _nowy_stan(k, cfg, stary)
            ten_sam = stary["adres"] == o["adres"]
            nowy_zakres = o["co"] != "faktury" != stary["co"] and any(stary[x] != o[x] for x in ("okres", "okres_od", "okres_do", "kiedy", "dzien_tygodnia", "dzien_miesiaca"))
            dotad = {f["klucz"] for f in _nowe(k, cfg, stary, st)}
            czekaja = set() if not ten_sam or stary["kiedy"] == "nie" != o["kiedy"] else dotad
            if not ten_sam or stary["co"] != o["co"]:
                n = _nowy_stan(k, cfg, o)
                st = {**n, "wyslano": st["wyslano"], "ile": st["ile"], "zrobione": sorted((set(st["zrobione"]) | set(n["zrobione"])) - czekaja),
                      **{x: st[x] for x in ("ujete", "ujete_od") if x in st and stary["co"] != "faktury"}} if ten_sam else n
            elif o["co"] == "faktury":
                st["zrobione"] += [f["klucz"] for f in _nowe(k, cfg, o, st) if f["klucz"] not in czekaja]
            elif o["co"] == "raport_faktury" and nowy_zakres:       # szerszy okres nie wysyła sam faktur, które dotąd go nie dotyczyły
                st["zrobione"] += [f["klucz"] for f in _nowe(k, cfg, o, st) if f["klucz"] not in dotad]
            if ten_sam and nowy_zakres:                             # ani nie daje dodatkowego raportu z dni, których dotąd raporty nie dotyczyły
                od = _ujete_od(st)
                poza = _faktury(k, cfg, DOMYSLNE, lambda f: f["data"] and f["data"] >= od and not poczta.w_zakresie(stary, f["data"]))
                st["ujete"] = sorted({*(st.get("ujete") or []), *(f["numer_ksef"] for f in poza)})
            if any(stary[x] != o[x] for x in ("kiedy", "godzina", "dzien_tygodnia", "dzien_miesiaca")):
                st.setdefault("ujete_od", _ujete_od(st))
                st["od"] = _iso(k, cfg)
            if stary["kiedy"] == "nie" != o["kiedy"]:               # raportów z czasu, gdy nic nie wychodziło samo, nie nadrabiamy
                st["ujete_od"] = _iso(k, cfg)[:10]
            st.update(prob=0, proba="", blad="")
            l[l.index(stary)] = o
        else:
            st = _nowy_stan(k, cfg, o)
            l.append(o)
        s[o["id"]] = st
    return o


def od_nowa(k, cfg):
    """Po pierwszym odbiorze firmy: odbiorcy zostają, ale dostają dopiero to, co przyjdzie od teraz. Bez tego odbiorca ustawiony wcześniej,
    np. w czasie prób, dostałby od razu zaległy raport i wszystkie faktury z pierwszego odbioru."""
    with _zmiana(k, cfg) as (l, s):
        for o in l:
            s[o["id"]] = {**_nowy_stan(k, cfg, o), **{x: s.get(o["id"], {}).get(x, d) for x, d in (("wyslano", ""), ("ile", 0))}}


def usun(k, cfg, ident):
    with _zmiana(k, cfg) as (l, s):
        if not any(x["id"] == ident for x in l):
            raise ValueError("Tego odbiorcy już nie ma na liście")
        l[:] = [x for x in l if x["id"] != ident]
        s.pop(ident, None)


def do_kopii(k, cfg) -> dict:
    """Dwa klucze z tego samego powodu co dwa pliki: wersja do 1i wczyta z kopii tylko odbiorców samych faktur."""
    l = odbiorcy(k, cfg)
    return {"rozsylka": [o for o in l if o["co"] == "faktury"], "odbiorcy_raportu": [o for o in l if o["co"] != "faktury"]}


def wczytaj_z_kopii(k, cfg, paczka):
    """Lista z kopii .konf zastępuje obecną. Odbiorca bez stanu zaczyna od teraz, więc nie dostanie starych faktur.
    Kopia z wersji do 1i ma odbiorców raportu w ustawieniach poczty."""
    raportu = paczka["odbiorcy_raportu"] if "odbiorcy_raportu" in paczka else z_poczty(paczka.get("poczta"))
    lista = [{**o, "co": o.get("co") or "faktury"} for o in paczka.get("rozsylka") or []] + raportu
    if not lista:
        return
    nowa = [{**sprawdz_odbiorce(x), "id": str(x["id"])} for x in lista[:MAKS_ODBIORCOW] if re.fullmatch(r"[0-9a-f]{8}", str(x.get("id")))]
    with _zmiana(k, cfg) as (l, s):
        l[:] = nowa
        for ident in set(s) - {x["id"] for x in nowa}:
            del s[ident]
        for x in nowa:
            s.setdefault(x["id"], _nowy_stan(k, cfg, x))


def _iso(k, cfg) -> str:
    return k._teraz(cfg).isoformat(timespec="seconds")


def _poczatek(k, cfg, o) -> str | None:
    """Od którego dnia faktury należą się nowemu odbiorcy: z raportem od początku okresu pierwszego raportu, bez raportu None (dopiero nowe)."""
    if o["co"] != "raport_faktury":
        return None
    teraz = k._teraz(cfg)
    od = analizy.granice(poczta.okres_raportu(o, poczta.nastepny_termin(o, teraz) or teraz + dt.timedelta(days=1)))[0]
    return str(od or "2000-01-01")                  # wszystkie faktury: całe archiwum


def _nowy_stan(k, cfg, o, od_dnia=None) -> dict:
    od_dnia = od_dnia or _poczatek(k, cfg, o)
    st = {"start": _iso(k, cfg), "od": _iso(k, cfg), "zrobione": [], "zalatwiony": "", "prob": 0, "proba": "", "blad": "", "wyslano": "", "ile": 0}
    if od_dnia:
        st["od_faktur"] = min(od_dnia, _z_zapasem(st))
    st["ujete_od"] = od_dnia or st["od"][:10]
    st["zrobione"] = [f["klucz"] for f in _nowe(k, cfg, o, st) if not od_dnia or (f["data"] or od_dnia) < od_dnia]
    return st


def _z_zapasem(st) -> str:
    return (dt.datetime.fromisoformat(st["start"]) - dt.timedelta(days=ZAPAS_DNI)).date().isoformat()


# ------------------------------------------------------------------ faktury, których nie było w żadnym raporcie
# Raport według harmonogramu obejmuje faktury odebrane do chwili, w której powstał. Faktura, która przyszła później, a należy do okresu już
# zamkniętego (koniec miesiąca, wieczór po raporcie dziennym, przerwa w pracy serwera), trafia do dodatkowego raportu za tamten okres.
# st["ujete"]: numery KSeF z raportów tej pozycji, st["ujete_od"]: od którego dnia program tego pilnuje.
UJETE_DNI = 100


def ostatni_odbior(k, cfg) -> str:
    n = k.moja_firma(cfg)
    return n and k.app.czytaj_json(os.path.join(k.app._abs(cfg, "katalog_danych"), "firmy", n, "stan.json"), {}).get("ostatni_odbior") or ""


def _ujete_od(st) -> str:
    """Stan z wersji do 2f nie ma tego pola: liczy się od ostatniego raportu."""
    return st.get("ujete_od") or max(st["od"], st["zalatwiony"])[:10]


def po_nowym_odbiorze(st, odbior: str) -> bool:
    """Między terminami: czy od ostatniego sprawdzenia był odbiór, więc mogły dojść spóźnione faktury. Po błędzie czeka na zwykły termin."""
    return bool(st["zalatwiony"] and odbior and odbior != st.get("po_odbiorze") and not st["prob"])


def zamkniete_do(okres: str | None, termin: dt.datetime, w_terminie: bool) -> str:
    """Pierwszy dzień, którego nie dotyczą dodatkowe raporty. W terminie: początek okresu, bo sam raport obejmie resztę. Między terminami:
    także cały okres ostatniego raportu, jeśli już się skończył."""
    od, do = analizy.granice(okres)
    if not od:
        return ""
    return str(od if w_terminie or do >= termin.date() else do + dt.timedelta(days=1))


def pominiete(k, cfg, st, koniec: str, o: dict | None = None) -> list[tuple[str, str]]:
    """[(dzień, numer KSeF)] faktur sprzed dnia koniec, których nie było w żadnym raporcie tej pozycji. o: odbiorca, liczą się tylko dni
    z okresów jego raportów. Stały zakres dni nic nie nadrabia, bo każdy następny raport obejmuje go w całości."""
    if o and o["okres"] == "dni":
        return []
    ujete, od = set(st.get("ujete") or []), _ujete_od(st)
    return [(f["data"], f["numer_ksef"]) for f in _faktury(k, cfg, DOMYSLNE, lambda f: f["data"] and od <= f["data"] < koniec and f["numer_ksef"] not in ujete and (not o or poczta.w_zakresie(o, f["data"])))]


def ujmij(st, numery, okres: str | None):
    """Po raporcie. Starsze niż UJETE_DNI przed okresem raportu już nie czekają, żeby plik stanu nie rósł bez końca."""
    od = _ujete_od(st)
    if poczatek := analizy.granice(okres)[0]:
        od = max(od, str(poczatek - dt.timedelta(days=UJETE_DNI)))
    st.update(ujete_od=od, ujete=sorted(x for x in {*(st.get("ujete") or []), *numery} if csv_faktura.data_z_numeru(x) >= od))


def raport_czeka(k, cfg) -> str:
    """Najpóźniejszy termin raportu e-mailem, który minął, a raport jeszcze nie wyszedł."""
    if not k.poczta_wczytaj(cfg):
        return ""
    s = k.app.czytaj_json(_p(k, cfg, PLIK_STANU), {})
    return max((_termin(o, s[o["id"]], k._teraz(cfg)) or "" for o in odbiorcy(k, cfg) if o["co"] != "faktury" and o["id"] in s), default="")


# ------------------------------------------------------------------ faktury z archiwum
_DANE: dict = {}                    # ścieżka -> ((rozmiar, data pliku), dane faktury); uszkodzony plik może zostać naprawiony


def _dane(f) -> dict | None:
    try:
        s = os.stat(f["plik"])
        wersja = s.st_size, s.st_mtime_ns
    except OSError:
        return None
    if _DANE.get(f["plik"], (None,))[0] != wersja:
        try:
            with open(f["plik"], "rb") as fh:
                xml = fh.read()
            nipy = [re.search(rb"<(?:\w+:)?NIP>\s*(\d{10})\s*<", c) for c in re.findall(rb"<(?:\w+:)?Podmiot[12]>.*?</(?:\w+:)?Podmiot[12]>", xml, re.S)[:2]]
            _DANE[f["plik"]] = wersja, {**faktura.podsumowanie(xml), "nipy": [n and n[1].decode() for n in nipy] + [None, None]}
        except Exception as e:  # noqa: BLE001 – uszkodzony plik w archiwum nie może zatrzymać pozostałych
            print(f"Faktury e-mailem: pominięty plik {os.path.basename(f['plik'])}: {type(e).__name__}", flush=True)
            _DANE[f["plik"]] = wersja, None
    return _DANE[f["plik"]][1]


def _faktury(k, cfg, o, pasuje) -> list[dict]:
    """Faktury odbiorcy spełniające pasuje(f), od najstarszej. XML jest czytany dopiero po tym wyborze."""
    wynik, moja = [], k.moja_firma(cfg)
    if not o["odebrane"]:                   # odbiorca z pełnej wersji, który dostawał tylko faktury wysłane
        return []
    for p in glob.glob(os.path.join(glob.escape(os.path.join(k.app._abs(cfg, "katalog_odebrane"), cfg["foldery"]["zakup"])), "*", "*", "XML", "*.xml")):
        nr = os.path.basename(p)[:-4].rsplit("_", 1)[-1]
        f = {"klucz": f"o:{nr}", "rodzaj": "odebrane", "numer_ksef": nr, "plik": p, "data": csv_faktura.data_z_numeru(nr)}
        if not pasuje(f) or not (d := _dane(f)):
            continue
        if not moja or d["nipy"][1] == moja:
            wynik.append({**f, "f": d})
    return sorted(wynik, key=lambda f: (f["data"], f["numer_ksef"]))


def _nowe(k, cfg, o, st) -> list[dict]:
    if o["co"] == "raport":
        return []
    zrobione, od = set(st["zrobione"]), st.get("od_faktur") or _z_zapasem(st)
    return _faktury(k, cfg, o, lambda f: f["klucz"] not in zrobione and (not f["data"] or f["data"] >= od and poczta.w_zakresie(o, f["data"])))


def _z_okresu(k, cfg, o, okres) -> list[dict]:
    """Jak w raporcie: według daty przyjęcia w KSeF."""
    od, do = analizy.granice(analizy.okres_poprawny(okres))
    return [f for f in _faktury(k, cfg, o, lambda f: raport.w_okresie(od, do, f["plik"])) if not od
            or f["data"] or f"{od}" <= (f["f"]["data"] or "")[:10] <= f"{do}"]


def _zalaczniki(k, cfg, o, f) -> tuple[list, str]:
    """([(rodzaj, nazwa, bajty)], uwaga). Plik z archiwum, a gdy go tam nie ma (np. CSV wyłączone w ustawieniach), tworzony na miejscu."""
    baza = os.path.basename(f["plik"])[:-4]
    with open(f["plik"], "rb") as fh:
        xml = fh.read()
    wynik, uwaga = [], ""
    for r in FORMATY:
        if not o[r]:
            continue
        p = os.path.join(os.path.dirname(os.path.dirname(f["plik"])), r.upper(), f"{baza}.{r}")
        try:
            if r == "xml":
                dane = xml
            elif os.path.isfile(p):
                with open(p, "rb") as fh:
                    dane = fh.read()
            elif r == "csv":
                dane = csv_faktura.faktura_do_csv(xml, f["numer_ksef"], f["data"], **k.app._csv_opcje(cfg))
            else:
                with tempfile.TemporaryDirectory() as t:
                    pdf.generuj_pdf(xml, os.path.join(t, "f.pdf"), f["numer_ksef"], cfg["srodowisko"])
                    with open(os.path.join(t, "f.pdf"), "rb") as fh:
                        dane = fh.read()
            wynik.append((r, f"{baza}.{r}", dane))
        except Exception as e:  # noqa: BLE001 – brak PDF nie może zatrzymać faktury
            print(f"Faktury e-mailem: brak {r.upper()} dla {baza}: {type(e).__name__}", flush=True)
            uwaga = f"nie udało się utworzyć {r.upper()}, w załączniku jest XML"
    if uwaga and not o["xml"]:
        wynik.append(("xml", f"{baza}.xml", xml))
    return wynik, uwaga


# ------------------------------------------------------------------ wysyłanie
def _opis(f, uwaga="") -> str:
    """Tylko data wystawienia, od kogo i kwota; reszta jest w załączonych plikach."""
    d = f["f"]
    kto = re.sub(r" \(NIP [^()]*\)$", "", f"od: {d['sprzedawca']}")
    try:
        kwota = f"{Decimal(d['brutto']):,.2f}".replace(",", " ").replace(".", ",")
    except (TypeError, ArithmeticError):
        kwota = d["brutto"] or ""
    return _jedna_linia(f"{d['data']}, {kto}, {kwota} {d['waluta'] or ''}", 300) + (f" ({uwaga})" if uwaga else "")


def temat(teraz) -> str:
    return f"FAKTURY z dnia {teraz:%Y-%m-%d}, godzina {teraz:%H:%M}"


def _pliki_listu(paczka) -> list:
    """Do LUZEM faktur osobne załączniki, powyżej jeden ZIP."""
    pliki = [p for _, pp, _ in paczka for p in pp]
    if len(paczka) <= LUZEM:
        return [(nazwa, dane) for _, nazwa, dane in pliki]
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w", zipfile.ZIP_DEFLATED) as z:
        for r, nazwa, dane in pliki:
            z.writestr(f"odebrane/{r.upper()}/{nazwa}", dane)
    return [(f"faktury_{len(paczka)}.zip", b.getvalue())]


def _list(cfg, paczka, teraz, czesc=1) -> tuple[str, str, list]:
    """(temat, treść, załączniki) dla [(faktura, pliki, uwaga)]."""
    tytul = temat(teraz) + (f", część {czesc}" if czesc > 1 else "")
    czesci = ["\n".join(_opis(x, uw) for x, _, uw in paczka)]
    if cfg["srodowisko"] != "prod":
        czesci.append(f"Środowisko KSeF: {cfg['srodowisko']}")
    return tytul, "\n\n".join(czesci) + "\n", _pliki_listu(paczka)


def _paczki(k, cfg, o, faktury, zajete=0):
    """Kolejne [(faktura, pliki, uwaga)] na jeden e-mail. zajete: bajty innego załącznika w pierwszym z nich."""
    paczka, rozmiar = [], zajete
    for f in faktury:
        try:
            pliki, uwaga = _zalaczniki(k, cfg, o, f)
        except FileNotFoundError:           # ktoś usunął plik z archiwum po zrobieniu listy
            continue
        b = sum(len(p[2]) for p in pliki)
        if paczka and (len(paczka) >= MAKS_FAKTUR or rozmiar + b > MAKS_BAJTOW):
            yield paczka
            paczka, rozmiar = [], 0
        paczka.append((f, pliki, uwaga))
        rozmiar += b
    if paczka:
        yield paczka


def _wyslij(k, cfg, u, o, faktury) -> int:
    """Wysyła faktury w jednym albo kilku e-mailach. Po każdym zapisuje, co poszło, więc ponowienie nie zdubluje reszty."""
    ile, teraz = 0, k._teraz(cfg)
    for czesc, paczka in enumerate(_paczki(k, cfg, o, faktury), 1):
        poczta.wyslij({**u, "odbiorcy": [o["adres"]]}, *_list(cfg, paczka, teraz, czesc))
        klucze = [f["klucz"] for f, _, _ in paczka]
        _poszlo(k, cfg, o, klucze)
        ile += len(klucze)
    return ile


def _poszlo(k, cfg, o, klucze, raport_z=None, ujete=None):
    """Po każdym e-mailu: te faktury i raport z tego terminu są załatwione. ujete: (numery faktur w raporcie, jego okres)."""
    with _zmiana(k, cfg) as (_, s):
        if st := s.get(o["id"]):
            zrobione = set(st["zrobione"])
            st["zrobione"] += [x for x in klucze if x not in zrobione]
            if raport_z:
                st["raport"] = raport_z
            if ujete:
                ujmij(st, *ujete)


def _wyslij_z_raportem(k, cfg, o, faktury, okres, termin="", bez_raportu=False, pamiec=None, pom=()) -> dict:
    """termin i pamiec tylko przy wysyłce według harmonogramu, pom: spóźnione faktury, które ten raport nadrabia."""
    def po(klucze, byl_raport):
        ujete = ([*pamiec[okres, o["excel"]][3], *pom], okres) if byl_raport and pamiec is not None else None
        _poszlo(k, cfg, o, klucze, termin if byl_raport else None, ujete)
    return k.wyslij_raport(cfg, okres, o, [o["adres"]], faktury=faktury, bez_raportu=bez_raportu, pamiec=pamiec, po=po)


def faktury_okresu(k, cfg, okres, zawartosc) -> list[dict]:
    """Faktury, które idą razem z raportem albo zamiast niego (poczta.ZAWARTOSC): te same co w raporcie za ten okres."""
    with _blokada(k, cfg, ".blokada"):              # nie w środku odbioru: PDF może jeszcze powstawać
        return _z_okresu(k, cfg, _jak_odbiorca(zawartosc), okres)


def _jak_odbiorca(zawartosc) -> dict:
    return {**DOMYSLNE, "pdf": zawartosc["pdf"], "xml": zawartosc["xml"], "csv": zawartosc["csv"]}


def paczki_z_raportem(k, cfg, faktury, zawartosc, raport_bajty=0):
    """Dla raportu e-mailem: (lista faktur do treści, załączniki, klucze) na kolejne wiadomości."""
    for paczka in _paczki(k, cfg, _jak_odbiorca(zawartosc), faktury, raport_bajty):
        yield "\n".join(_opis(f, uw) for f, _, uw in paczka), _pliki_listu(paczka), [f["klucz"] for f, _, _ in paczka]


def _wynik(k, cfg, o, ile=0, blad="", termin="", wyszlo=None, po_odbiorze=""):
    with _zmiana(k, cfg) as (_, s):
        st = s.get(o["id"])
        if not st:
            return
        if blad:
            st.update(prob=st["prob"] + 1, proba=_iso(k, cfg), blad=f"{k._teraz(cfg):%Y-%m-%d %H:%M}: {blad[:500]}")
            return
        st.update(prob=0, proba="", blad="")
        if po_odbiorze:
            st["po_odbiorze"] = po_odbiorze
        if termin:
            st["zalatwiony"] = termin
        if wyszlo or ile:
            st.update(wyslano=f"{k._teraz(cfg):%Y-%m-%d %H:%M}", ile=ile)
    if termin and o["co"] != "faktury":         # po powrocie do wersji 1i jej raport automatyczny nie powtórzy tego terminu
        p = _p(k, cfg, poczta.PLIK_STANU)
        stare = k.app.czytaj_json(p, {})
        if (stare.get("zalatwiony") or "") < termin:
            _zapisz_plik(k, cfg, poczta.PLIK_STANU, {**stare, "zalatwiony": termin, "blad": ""})


def _termin(o, st, teraz) -> str | None:
    """'' = wysyłaj od razu, data = minął termin z harmonogramu, None = jeszcze nie pora."""
    if o["kiedy"] == "nie":
        return None
    t = ""
    if o["kiedy"] != "od_razu":
        t = poczta._termin(o, teraz, -1)
        t = t and t.isoformat()
        if not t or t <= max(st["od"], st["zalatwiony"]):
            return None
    if st["proba"]:
        przerwa = dt.timedelta(minutes=poczta.PRZERWA_MIN) if st["prob"] < poczta.PROBY else dt.timedelta(hours=PRZERWA_DLUGA_H)
        if teraz < dt.datetime.fromisoformat(st["proba"]) + przerwa:
            return None
    return t


def sprawdz(k, cfg):
    """Wywoływane przez usługę co minutę. Ustawienia czytane za każdym razem, więc zmiana w oknie działa bez restartu."""
    u = k.poczta_wczytaj(cfg)
    if not u or all(o["kiedy"] == "nie" for o in odbiorcy(k, cfg)):
        return
    with _blokada(k, cfg, ".blokada_rozsylki", czekaj=False) as moja:
        if not moja:
            return
        with _blokada(k, cfg, ".blokada", czekaj=False) as moja2:       # trwa odbiór: PDF może jeszcze powstawać
            if not moja2:
                return
            do_zrobienia, pamiec, odbior = [], {}, ostatni_odbior(k, cfg)
            with _zmiana(k, cfg) as (l, s):
                for o in l:
                    st = s.setdefault(o["id"], None) or _nowy_stan(k, cfg, o)
                    s[o["id"]] = st
                    t = _termin(o, st, k._teraz(cfg))
                    pom = []
                    if o["co"] != "faktury" and (t or o["kiedy"] != "nie" and po_nowym_odbiorze(st, odbior)):
                        chwila = dt.datetime.fromisoformat(t or st["zalatwiony"])
                        pom = pominiete(k, cfg, st, zamkniete_do(poczta.okres_raportu(o, chwila), chwila, bool(t)), o)
                        if not t and not pom:
                            st["po_odbiorze"] = odbior
                    if pom or t is not None and ((f := _nowe(k, cfg, o, st)) or t):
                        do_zrobienia.append((o, t or "", _nowe(k, cfg, o, st) if pom else f, bool(t) and st.get("raport") == t, pom))
        for o, t, f, raport_byl, pom in do_zrobienia:
            try:
                if o["co"] == "faktury":
                    ile = _wyslij(k, cfg, u, o, f)
                else:
                    glowny, ile = poczta.okres_raportu(o, dt.datetime.fromisoformat(t)) if t else "", 0
                    for okres in poczta.okresy_dodatkowe(o, [d for d, _ in pom]) + [glowny] * bool(t):       # najpierw okresy, do których doszły spóźnione faktury
                        koniec = str(analizy.granice(okres)[1] or "9999")        # faktury z następnego okresu pójdą z jego raportem
                        teraz_ida, f = [x for x in f if x["data"] <= koniec], [x for x in f if x["data"] > koniec]
                        byl = raport_byl and okres == glowny
                        ile += _wyslij_z_raportem(k, cfg, o, teraz_ida, okres, t if okres == glowny else "", byl, pamiec, [n for d, n in pom if d <= koniec] if okres != glowny else [])["faktur"]
                        if not byl:
                            print(f"[{k._teraz(cfg):%Y-%m-%d %H:%M}] raport {okres} wysłany e-mailem -> {o['adres']}", flush=True)
                _wynik(k, cfg, o, ile, termin=t, wyszlo=o["co"] != "faktury", po_odbiorze=odbior)
                if ile:
                    print(f"[{k._teraz(cfg):%Y-%m-%d %H:%M}] faktury e-mailem: {ile} -> {o['adres']}", flush=True)
            except Exception as e:  # noqa: BLE001 – jeden odbiorca nie może zatrzymać pozostałych
                _wynik(k, cfg, o, blad=str(e) or type(e).__name__)
                print(f"[{k._teraz(cfg):%Y-%m-%d %H:%M}] e-mail do {o['adres']} nie wyszedł: {e}", flush=True)


def wyslij_teraz(k, cfg, ident, okres=None, nowe=True, okres_odbiorcy=False) -> tuple[int, dict]:
    """Przycisk w oknie: raport (i wszystkie faktury) za okres, a przy samych fakturach jeszcze niewysłane temu odbiorcy albo wszystkie z okresu.
    okres_odbiorcy: raport za okres ustawiony u odbiorcy, taki jak z dzisiejszego terminu. Zwraca (liczba faktur, odbiorca)."""
    u = k._poczta_gotowa(cfg)
    with _blokada(k, cfg, ".blokada_rozsylki"):
        with _blokada(k, cfg, ".blokada"), _zmiana(k, cfg) as (l, s):
            o = next((x for x in l if x["id"] == ident), None)
            if not o:
                raise ValueError("Tego odbiorcy już nie ma na liście")
            if okres_odbiorcy and o["co"] != "faktury":
                okres = poczta.okres_raportu(o, k._teraz(cfg))
            st = s[ident] = s.get(ident) or _nowy_stan(k, cfg, o)
            f = [] if o["co"] == "raport" else _nowe(k, cfg, o, st) if nowe and o["co"] == "faktury" else _z_okresu(k, cfg, o, okres)
        try:
            ile = _wyslij(k, cfg, u, o, f) if o["co"] == "faktury" else _wyslij_z_raportem(k, cfg, o, f, okres)["faktur"]
        except ValueError as e:
            _wynik(k, cfg, o, blad=str(e))
            raise
        if ile or o["co"] != "faktury":
            _wynik(k, cfg, o, ile, wyszlo=True)
    return ile, o


def info(k, cfg) -> list[dict]:
    """Dla okna: odbiorcy z liczbą czekających faktur, następnym terminem i wynikiem ostatniej wysyłki."""
    l, s, wynik = odbiorcy(k, cfg), k.app.czytaj_json(_p(k, cfg, PLIK_STANU), {}), []
    for o in l:
        st = s.get(o["id"]) or {}
        t = poczta.nastepny_termin(o, k._teraz(cfg))
        wynik.append({**o, "czeka": len(_nowe(k, cfg, o, st)) if st else 0, "nastepny": f"{t:%Y-%m-%d %H:%M}" if t else "",
                      "nastepny_okres": poczta.okres_raportu(o, t) or "" if t else "", "okres_teraz": poczta.okres_raportu(o, k._teraz(cfg)) or "",
                      **{x: st.get(x, "") for x in ("wyslano", "ile", "blad")}})
    return wynik
