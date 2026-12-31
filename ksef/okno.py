"""Zaplecze okna KSeF w Cockpicie: `konf_ksef api` – jedno żądanie JSON na stdin, jedna odpowiedź JSON na stdout.

Żądanie: {"akcja": "...", ...parametry}. Odpowiedź: {"ok": true, ...} albo {"ok": false, "blad": "..."}.
Tokeny i hasła przychodzą wyłącznie przez stdin (nie widać ich w liście procesów ani w dzienniku) i nigdy nie wracają
do przeglądarki. Kopie i pliki importu leżą w folderze KOPIA_IMPORT udziału ksef_odebrane. Zapisują do niego także
użytkownicy SMB, więc plik stamtąd jest traktowany jak obcy: tylko zwykły plik (bez dowiązań), podgląd przed wczytaniem
i wczytanie dokładnie tej treści, którą pokazał podgląd (SHA-256).
Cała logika jest w konf_ksef – tutaj tylko sprawdzanie danych wejściowych i składanie odpowiedzi.
"""
from __future__ import annotations

import base64
import datetime as dt
import glob
import hashlib
import io
import json
import logging
import os
import re
import shutil
import stat as st
import subprocess
import sys
import time
from contextlib import redirect_stderr, redirect_stdout

from . import (ENVIRONMENTS, NAZWA, analizy, antyscam, backup, certyfikat, nip as nipmod, nosnik, oznaczenia, poczta, raport, raporty_auto, rozsylka,
               synchronizacja, zestawienie, zestawy)

# ustawienia zmieniane w oknie; katalog faktur i nazwy folderów celowo nie (wymagają zmian w usłudze i Sambie)
Z_OKNA = ("srodowisko", "harmonogram", "odbior_dni_wstecz", "pdf", "csv_separator", "csv_kodowanie", "csv_bom",
          "csv_kolumny_dodatkowe")
CSV_KLUCZE = {"csv_separator", "csv_kodowanie", "csv_bom", "csv_przecinek_dziesietny", "csv_kolumny_dodatkowe"}
MAKS_WEJSCIE = 20 * 1024 * 1024
MAKS_PLIK = 10 * 1024 * 1024
KOPIE = "KOPIA_IMPORT"
ROZSZERZENIA = (".konf", ".json")      # .json: ustawienia zapisane w wersji Free 1, nowe powstają tylko w menu tekstowym
AKCJE: dict = {}


def akcja(fn):
    AKCJE[fn.__name__] = fn
    return fn


def _nip(k, cfg, z, istnieje=True) -> str:
    n = re.sub(r"[\s-]", "", str(z.get("nip", ""))).upper().removeprefix("PL")
    if not nipmod.czy_poprawny(n):
        raise ValueError(f"Niepoprawny NIP: {z.get('nip', '')}")
    if istnieje and not os.path.exists(os.path.join(k.app._abs(cfg, "katalog_danych"), "firmy", n, "firma.json")):
        raise ValueError(f"Nie ma firmy o NIP {n}")
    return n


def _b64(dane: bytes) -> str:
    return base64.b64encode(dane).decode()


def _usluga_po_zmianie(k, cfg, bylo_firm: int) -> str:
    """Działająca usługa czyta ustawienia tylko przy starcie, więc po zmianie restart. Zatrzymanej ręcznie nie ruszamy."""
    stan, jest = k.usluga(), len(k.app.lista_nip(cfg))
    if stan in ("brak systemd", "niedostępna"):
        return ""
    if not jest:
        if stan != "zatrzymana":
            k.usluga("stop")
            return "Usługa zatrzymana, bo w programie nie ma firmy."
        return ""
    if stan == "zatrzymana" and bylo_firm:
        return "Usługa jest zatrzymana, zmiany zadziałają po jej uruchomieniu."
    w = k.usluga("restart")
    return "Usługa działa z nowymi ustawieniami." if w == "OK" else f"Nie udało się uruchomić usługi: {w}"


def _nastepne(cfg) -> dict:
    from zoneinfo import ZoneInfo
    teraz = dt.datetime.now(ZoneInfo(cfg["strefa_czasowa"]))
    wynik = {"czas_serwera": teraz.strftime("%Y-%m-%d %H:%M")}
    g = sorted(cfg["harmonogram"].get("odbior", []))
    dzis = [x for x in g if x > teraz.strftime("%H:%M")]
    wynik["odbior"] = f"dziś {dzis[0]}" if dzis else (f"jutro {g[0]}" if g else "")
    return wynik


def _odbior(k, cfg) -> dict:
    """Ostatni udany odbiór, błąd ostatniej próby, faktury do ponownego pobrania i odłożone pobieranie (limit KSeF), zapisane przez ksef_app.odbierz."""
    n = k.moja_firma(cfg)
    s = k.app.czytaj_json(os.path.join(k.app._abs(cfg, "katalog_danych"), "firmy", n, "stan.json"), {}) if n else {}
    blad, ostatni = s.get("blad") or {}, s.get("ostatni_odbior") or ""
    if blad and ostatni > blad.get("czas", ""):         # późniejszy udany odbiór wykonała starsza wersja
        blad = {}
    return {"ostatni": ostatni[:16].replace("T", " "), "blad": blad.get("opis", ""), "blad_czas": blad.get("czas", "")[:16].replace("T", " "),
            "zalegle": [{"numer": m.get("invoiceNumber", ""), "numer_ksef": nr, "opis": m.get("opis", "")} for nr, m in (s.get("zalegle") or {}).items()],
            "pierwszy": bool(n) and k.app.przed_pierwszym(s),
            "wznowienie": k.app.data_i_godzina(cfg, s["wznow_po"]) if s.get("wznow_po") else ""}


def _kopie_kat(k, cfg) -> str:
    kat = os.path.join(k.app._abs(cfg, "katalog_odebrane"), KOPIE)
    if not os.path.isdir(kat):
        os.makedirs(kat, exist_ok=True)
        os.chmod(kat, 0o2770)       # grupa ksef-faktury może dodawać i usuwać pliki
    return kat


def _kopie_plik(k, cfg, nazwa) -> str:
    n = str(nazwa or "")
    if n != os.path.basename(n) or n.startswith(".") or not n.lower().endswith(ROZSZERZENIA):
        raise ValueError("Niedozwolona nazwa pliku")
    p = os.path.join(_kopie_kat(k, cfg), n)
    if not os.path.lexists(p):
        raise ValueError(f"Nie ma już pliku {n}")
    if not st.S_ISREG(os.lstat(p).st_mode):
        raise ValueError(f"{n} nie jest zwykłym plikiem")
    return p


def _kopie_lista(k, cfg) -> list[dict]:
    wynik = []
    with os.scandir(_kopie_kat(k, cfg)) as it:
        for e in it:
            if e.name.startswith((".", "~$")) or e.name.lower() in ("thumbs.db", "desktop.ini") or not e.is_file(follow_symlinks=False):
                continue
            s = e.stat(follow_symlinks=False)
            wynik.append({"nazwa": e.name, "rozmiar": s.st_size, "czas": s.st_mtime,
                          "obslugiwany": e.name.lower().endswith(ROZSZERZENIA),      # np. .xlsx: okno mówi, co z nim zrobić
                          "data": dt.datetime.fromtimestamp(s.st_mtime).strftime("%Y-%m-%d %H:%M")})
    return sorted(wynik, key=lambda x: -x.pop("czas"))


def _kopie_czytaj(k, cfg, nazwa) -> bytes:
    fd = os.open(_kopie_plik(k, cfg, nazwa), os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as fh:
        if not st.S_ISREG(os.fstat(fd).st_mode):
            raise ValueError("To nie jest zwykły plik")
        dane = fh.read(MAKS_PLIK + 1)
    if len(dane) > MAKS_PLIK:
        raise ValueError("Plik jest za duży (najwyżej 10 MB)")
    return dane


def _kopie_zapisz(k, cfg, nazwa, dane: bytes, tryb=0o640) -> dict:
    k.app.zapisz_plik(os.path.join(_kopie_kat(k, cfg), nazwa), dane, tryb)
    return {"info": f"Zapisano plik {nazwa} w folderze {KOPIE}."}


def _kopie_usun(k, cfg, nazwa):
    p = _kopie_plik(k, cfg, nazwa)
    try:                                # kopia z tokenem: nadpisanie zerami, o ile prawa pliku na to pozwalają
        fd = os.open(p, os.O_WRONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "wb") as fh:
            fh.write(b"\0" * os.fstat(fd).st_size)
            fh.flush()
            os.fsync(fd)
    except OSError:
        pass
    os.remove(p)


def _stan(k, cfg) -> dict:
    kf = k.app._abs(cfg, "katalog_odebrane")
    jest = nosnik.podlaczony(kf)
    try:
        if not jest:                    # bez dysku pod tą ścieżką widać pamięć systemową
            raise OSError
        d = shutil.disk_usage(kf)
        dysk = {"wolne_mb": d.free // 2 ** 20, "razem_mb": d.total // 2 ** 20}
    except OSError:
        dysk = None
    mies = _nastepne(cfg)["czas_serwera"][:7]
    ile = len(glob.glob(os.path.join(kf, cfg["foldery"]["zakup"], mies[:4], mies, "XML", "*.xml")))
    moja, wszystkie = k.moja_firma(cfg), k.firmy(cfg)
    return {"wersja": NAZWA, "srodowisko": cfg["srodowisko"], "srodowiska": list(ENVIRONMENTS), "usluga": k.usluga(),
            "firma": next(({x: f.get(x, "") for x in ("nip", "nazwa", "adres1", "adres2", "token", "certyfikat", "certyfikat_ksef", "logowanie")}
                           for f in wszystkie if f["nip"] == moja), None),
            "inne_firmy": [{"nip": f["nip"], "nazwa": f.get("nazwa", "")} for f in wszystkie if f["nip"] != moja],     # po pełnej wersji
            "ustawienia": {x: cfg.get(x) for x in Z_OKNA}, "nastepne": _nastepne(cfg), "miesiac": mies,
            "ile": ile, "odbior": _odbior(k, cfg),
            "katalog_odebrane": kf, "folder": cfg["foldery"]["zakup"], "dysk": dysk,
            "kopie": {"folder": KOPIE, "pliki": _kopie_lista(k, cfg) if jest else []},
            "raport": {**k.raport_zestawy(cfg), "zakladki": zestawy.ZAKLADKI},
            "raporty": raporty_auto.info(k, cfg, jest),
            "poczta": {"ustawienia": poczta.bez_hasla(k.poczta_wczytaj(cfg)), "dostawcy": poczta.DOSTAWCY,
                       "co": poczta.CO,
                       "rozsylka": {"odbiorcy": rozsylka.info(k, cfg), "kiedy": rozsylka.KIEDY, "okresy": rozsylka.OKRESY, "domyslne": rozsylka.DOMYSLNE}},
            "backup": (b := _backup_info(k, cfg)), "nosnik": _nosnik_info(k, cfg, b["trwa"])}


@akcja
def stan(k, cfg, z):
    return {}


# ------------------------------------------------------------------ firmy i tokeny
@akcja
def firma_zapisz(k, cfg, z):
    n = _nip(k, cfg, z, istnieje=False)
    nazwa = str(z.get("nazwa", "")).strip()
    if not nazwa:
        raise ValueError("Podaj nazwę firmy")
    jest = {f["nip"]: f for f in k.firmy(cfg)}
    if z.get("nowa") and n in jest:
        raise ValueError(f"Firma o NIP {n} już jest na liście")
    if z.get("cert_testowy") and cfg["srodowisko"] != "test":
        raise ValueError("Certyfikat testowy działa tylko w środowisku testowym")
    bylo = len(k.app.lista_nip(cfg))
    a1, a2 = str(z.get("adres1", "")).strip(), str(z.get("adres2", "")).strip()
    k.firma_dodaj(cfg, n, nazwa, a1, a2, bool(z.get("cert_testowy")))
    p = os.path.join(k.app.kat_firmy(cfg, n), "firma.json")     # w oknie puste pole adresu oznacza skasowanie adresu
    dane = k.app.czytaj_json(p)
    if (dane["adres1"], dane["adres2"]) != (a1, a2):
        dane.update(adres1=a1, adres2=a2)
        k.app.zapisz_json(p, dane)
    info = _usluga_po_zmianie(k, cfg, bylo) if n not in jest else ""
    return {"info": f"Zapisano dane firmy (NIP {n}). {info}".strip()}


@akcja
def firma_usun(k, cfg, z):
    n, bylo = _nip(k, cfg, z), len(k.app.lista_nip(cfg))
    k.firma_usun(cfg, n)
    return {"info": f"Usunięto firmę {n} z tokenem i certyfikatem. Faktury zostały. {_usluga_po_zmianie(k, cfg, bylo)}".strip()}


@akcja
def firma_wybierz(k, cfg, z):
    n, bylo = _nip(k, cfg, z), len(k.app.lista_nip(cfg))
    k.firma_wybierz(cfg, n)
    return {"info": f"Program odbiera teraz faktury firmy {n}. {_usluga_po_zmianie(k, cfg, bylo)}".strip()}


@akcja
def token_ustaw(k, cfg, z):
    n, token = _nip(k, cfg, z), str(z.get("token", "")).strip()
    if any(c.isspace() for c in token):
        raise ValueError("W tokenie są spacje albo nowe wiersze. Skopiuj go jeszcze raz w całości.")
    k.token_ustaw(cfg, n, token, "wprowadzony w oknie")
    if not z.get("sprawdz"):
        return {"info": "Token zapisany."}
    ok, opis = k.token_sprawdz(cfg, n)
    return {"info": "Token zapisany, logowanie do KSeF działa."} if ok else \
        {"ostrzezenie": f"Token zapisany, ale logowanie do KSeF się nie udało: {opis}"}


@akcja
def token_sprawdz(k, cfg, z):
    return _logowanie(k, cfg, _nip(k, cfg, z))


def _logowanie(k, cfg, n, poczatek="") -> dict:
    ok, opis = k.logowanie_sprawdz(cfg, n)
    czym = "certyfikatem" if k.app.sposob_logowania(cfg, n) == certyfikat.CERTYFIKAT else "tokenem"
    return {"info": f"{poczatek}Logowanie {czym} do KSeF działa (środowisko {cfg['srodowisko']})."} if ok else \
        {"ostrzezenie": f"{poczatek}Logowanie {czym} do KSeF się nie udało: {opis}"}


@akcja
def certyfikat_ustaw(k, cfg, z):
    n = _nip(k, cfg, z)
    try:
        crt, key = (base64.b64decode(str(z.get(x) or ""), validate=True) for x in ("crt_b64", "key_b64"))
    except ValueError:
        raise ValueError("Nie udało się odczytać plików z komputera") from None
    k.certyfikat_ustaw(cfg, n, crt, key, str(z.get("haslo") or ""))
    return {"info": "Certyfikat zapisany, logowanie do KSeF działa. Program loguje się teraz certyfikatem."}


@akcja
def certyfikat_usun(k, cfg, z):
    n = _nip(k, cfg, z)
    k.certyfikat_zapisz(cfg, n, None)
    return {"info": "Certyfikat usunięty z programu. " + ("Program loguje się tokenem." if k.app.sposob_logowania(cfg, n) else "Dodaj token albo nowy certyfikat, inaczej program nie odbierze faktur.")}


@akcja
def logowanie_wybierz(k, cfg, z):
    n = _nip(k, cfg, z)
    k.logowanie_wybierz(cfg, n, z.get("sposob"))
    return _logowanie(k, cfg, n, "Zapisano. ")


@akcja
def token_generuj(k, cfg, z):
    n = _nip(k, cfg, z)
    k.app.token_utworz(cfg, n)
    k.wlasciciel(k.app.kat_firmy(cfg, n))
    return {"info": "KSeF wydał nowy token, jest zapisany."}


# ------------------------------------------------------------------ ustawienia
@akcja
def ustawienia(k, cfg, z):
    zmiany = z.get("zmiany")
    if not isinstance(zmiany, dict) or set(zmiany) - set(Z_OKNA):
        raise ValueError("Nieznane ustawienie")
    zmiany = dict(zmiany)
    nowe, bledy, _ = k.waliduj_ustawienia(zmiany)
    if bledy:
        raise ValueError("; ".join(bledy))
    zm = k.ustawienia_zastosuj(cfg, nowe)
    info = ["Zapisano." if zm else "Bez zmian."]
    if zm:
        info.append(_usluga_po_zmianie(k, cfg, len(k.app.lista_nip(cfg))))
    if z.get("przelicz_csv"):
        info.append(f"Przeliczone pliki CSV: {k.app.csv_uzupelnij(cfg, odswiez=True)}.")
    k.wlasciciel(k.app._abs(cfg, "katalog_odebrane"))
    return {"info": " ".join(x for x in info if x)}


# ------------------------------------------------------------------ faktury, raport, wysyłka
def _okres(z):
    return analizy.okres_poprawny(z.get("okres"))


@akcja
def faktury(k, cfg, z):
    d = raport.zbierz(k.app._abs(cfg, "katalog_odebrane"), cfg["foldery"], k.app._abs(cfg, "katalog_danych"), _okres(z), k.moja_firma(cfg))
    pola = ("numer", "data", "przyjeta", "waluta", "sprzedawca", "netto", "vat", "brutto", "numer_ksef", "sha_zgodny", "status", "kategoria", "wlasna_kategoria")
    dzis = dt.date.today()
    return {"dane": {"nieczytelne": d["nieczytelne"], "kategorie": oznaczenia.wczytaj(k.app._abs(cfg, "katalog_danych"))["kategorie"],
                     "odebrane": [{**{p: f.get(p) for p in pola}, "klucz": f["a"]["klucz"], "nip": f["a"]["ident"],
                                   "termin": f["a"]["termin"].isoformat() if f["a"]["termin"] else f["a"]["termin_opis"] or "",
                                   "do_terminu": zestawienie.do_terminu(f, dzis), "po_terminie": zestawienie.po_terminie(f, dzis)} for f in d["odebrane"]]}}


@akcja
def kategoria_ustaw(k, cfg, z):
    """zakres "dostawca": wszystkie jego faktury, także przyszłe; "faktura": tylko ta jedna."""
    nr = str(z.get("numer_ksef") or "")
    f = raport.jedna(k.app._abs(cfg, "katalog_odebrane"), cfg["foldery"], nr)
    if not f:
        raise ValueError("Nie ma już tej faktury w programie. Odśwież listę.")
    ozn = oznaczenia.wczytaj(k.app._abs(cfg, "katalog_danych"))
    oznaczenia.naloz(f, ozn)
    oznaczenia.ustaw_kategorie(ozn, f, str(z.get("kategoria") or ""), z.get("zakres") == "dostawca")
    k.oznaczenia_zapisz(cfg, ozn)
    return {}


@akcja
def kategorie_zapisz(k, cfg, z):
    ozn = oznaczenia.wczytaj(k.app._abs(cfg, "katalog_danych"))
    oznaczenia.ustaw_liste(ozn, z.get("kategorie"))
    k.oznaczenia_zapisz(cfg, ozn)
    return {"info": "Lista kategorii zapisana."}


def _antyscam_stan(k, cfg) -> dict:
    """Ustawienia filtra i jego wynik: liczby dla działu Anty-scam, powody dla listy faktur."""
    d = raport.zbierz(k.app._abs(cfg, "katalog_odebrane"), cfg["foldery"], k.app._abs(cfg, "katalog_danych"), None, k.moja_firma(cfg), do_filtra=True)
    lista = antyscam.do_sprawdzenia(d["odebrane"])
    return {"nieczytelne": len(d["nieczytelne"]), "filtr": d["filtr"], "kryteria": antyscam.KRYTERIA, "grupy": {x: n for x, (n, _) in antyscam.GRUPY.items()}, "od": f"{d['filtr_od'] or ''}", "starsze": d["starsze"], "uwaga": antyscam.uwaga_poczatek(d["odebrane"], dt.date.today()),
            "liczby": antyscam.liczby(lista), "razem": len(lista), "nowe_firmy": len(_do_poznania(lista)),
            "faktury": {f["numer_ksef"]: {"alerty": f["alerty"], "sprawdzona": f["sprawdzona"]} for f in d["odebrane"] if f["alerty"] or f["sprawdzona"]}}


def _do_poznania(lista) -> set:
    """Bez firm ze zmienionym NIP: tych nie wolno uznać za znane hurtem."""
    return {f["klucz_dostawcy"] for f in lista if "nowe" in f["alerty"]} - {f["klucz_dostawcy"] for f in lista if "nip" in f["alerty"]}


@akcja
def antyscam_stan(k, cfg, z):
    return {"dane": _antyscam_stan(k, cfg)}


@akcja
def antyscam_filtr(k, cfg, z):
    k.antyscam_zapisz(cfg, {**antyscam.wczytaj(k.app._abs(cfg, "katalog_danych")), "filtr": antyscam.sprawdz_filtr(z.get("filtr"))})
    d = _antyscam_stan(k, cfg)
    return {"dane": d, "info": f"Filtr zapisany. Faktury do sprawdzenia: {d['razem']}. Są na liście w dziale Faktury i raport, a w raporcie Excel te z okresu raportu."}


@akcja
def antyscam_oznacz(k, cfg, z):
    """Faktura sprawdzona (tak) albo cofnięcie. Sprawdzona faktura znaczy też, że firma i konto z tej faktury są znane."""
    nr, tak = z.get("numer_ksef"), z.get("tak")
    if not isinstance(tak, bool) or not isinstance(nr, str) or not re.fullmatch(antyscam.NUMER, nr):
        raise ValueError("Niepoprawne oznaczenie faktury")
    if nr not in raport.numery(k.app._abs(cfg, "katalog_odebrane"), cfg["foldery"]):
        raise ValueError("Nie ma już tej faktury w programie. Odśwież listę.")
    stan, nip = antyscam.wczytaj(k.app._abs(cfg, "katalog_danych")), antyscam.nip_i_dzien(nr)[0]
    if tak:
        for gdzie, klucz in (("sprawdzone", nr), ("dostawcy", nip)):
            stan[gdzie].setdefault(klucz, f"{dt.date.today()}")
    else:
        stan["sprawdzone"].pop(nr, None)
        if not any(antyscam.nip_i_dzien(n)[0] == nip for n in stan["sprawdzone"]):
            stan["dostawcy"].pop(nip, None)
    k.antyscam_zapisz(cfg, stan)
    return {"dane": _antyscam_stan(k, cfg)}


@akcja
def antyscam_znam(k, cfg, z):
    """Po instalacji: wszystkie dotychczasowe nowe firmy naraz. Pozostałe ostrzeżenia zostają."""
    f = raport.zbierz(k.app._abs(cfg, "katalog_odebrane"), cfg["foldery"], k.app._abs(cfg, "katalog_danych"), None, k.moja_firma(cfg), do_filtra=True)["odebrane"]
    stan, nowe = antyscam.wczytaj(k.app._abs(cfg, "katalog_danych")), _do_poznania(antyscam.do_sprawdzenia(f))
    for nip in nowe:
        stan["dostawcy"].setdefault(nip, f"{dt.date.today()}")
    k.antyscam_zapisz(cfg, stan)
    return {"dane": _antyscam_stan(k, cfg), "info": f"Firmy oznaczone jako znane: {len(nowe)}."}


@akcja
def raport_zestawy(k, cfg, z):
    k.raport_zestawy_zapisz(cfg, z.get("raport"))
    return {"info": "Zapisano zakładki raportu."}


@akcja
def raport_excel(k, cfg, z):
    plik, d = k.zrob_raport(cfg, _okres(z), excel=zestawy.wersja(z.get("excel")))
    with open(plik, "rb") as fh:
        return {"plik": {"nazwa": os.path.basename(plik), "b64": _b64(fh.read())},
                "info": f"Raport gotowy, okres: {_opis_okresu(_okres(z))}. Kopia jest też w {os.path.dirname(plik)}."}


def _opis_okresu(okres) -> str:
    od, _, do = (okres or "wszystkie faktury").partition("..")
    return od if do in ("", od) else f"{od} do {do}"


@akcja
def raporty_zapisz(k, cfg, z):
    p = raporty_auto.zapisz(k, cfg, z.get("harmonogram"))
    if k.usluga() != "działa":
        return {"ostrzezenie": "Zapisano, ale usługa KSeF nie działa, więc raport nie powstanie sam, dopóki jej nie uruchomisz (dział Usługa)."}
    t = poczta.nastepny_termin(p, k._teraz(cfg))
    return {"info": f"Zapisano. Najbliższy raport {p['excel']}: {t:%Y-%m-%d %H:%M}, okres: {_opis_okresu(raporty_auto.okres(p, t))}."}


@akcja
def raporty_usun(k, cfg, z):
    raporty_auto.usun(k, cfg, z.get("id"))
    return {"info": "Usunięto harmonogram. Zapisane raporty zostały w folderze RAPORTY."}


@akcja
def wykaz_csv(k, cfg, z):
    plik, opis = k.zrob_wykaz_csv(cfg, _okres(z))
    with open(plik, "rb") as fh:
        return {"plik": {"nazwa": os.path.basename(plik), "b64": _b64(fh.read())},
                "info": f"Wykaz gotowy. {opis} Kopia jest też w {os.path.dirname(plik)}."}


@akcja
def raport_email(k, cfg, z):
    w = k.wyslij_raport(cfg, _okres(z), z, z.get("odbiorcy"))
    if not w["maili"]:
        return {"ostrzezenie": "Nic nie wysłano, bo w tym okresie nie ma faktur."}
    co = " i ".join(x for x in (f"raport {zestawy.wersja(z.get('excel'))}" if w["plik"] else "", f"faktury ({w['faktur']})" if w["faktur"] else "") if x)
    return {"info": f"Wysłano {co} do: {', '.join(w['odbiorcy'])}." + (f" Wiadomości: {w['maili']}." if w["maili"] > 1 else "")
            + (f" Kopia raportu jest też w {os.path.dirname(w['plik'])}." if w["plik"] else "")}


@akcja
def poczta_zapisz(k, cfg, z):
    stare = k.poczta_wczytaj(cfg) or {}
    poczta.sprawdz_haslo_gmail(z, stare)
    # listę odbiorców prowadzi dział Faktury i raport; pole w pliku poczty zostaje dla wersji do 1i
    odb = stare.get("odbiorcy") or z.get("adres")
    k.poczta_zapisz(cfg, {**{x: z.get(x) for x in (*poczta.POLA, "haslo")}, "odbiorcy": odb})
    if not z.get("probna"):
        return {"info": "Zapisano ustawienia poczty."}
    try:
        return {"info": f"Zapisano. Wiadomość próbna wysłana do: {', '.join(k.poczta_probna(cfg))}."}
    except ValueError as e:
        return {"ostrzezenie": f"Zapisano, ale wiadomość próbna nie wyszła. {e}"}


@akcja
def poczta_usun(k, cfg, z):
    k.poczta_usun(cfg)
    return {"info": "Usunięto skrzynkę i jej hasło z programu. Lista odbiorców została."}


@akcja
def rozsylka_zapisz(k, cfg, z):
    k._poczta_gotowa(cfg)
    o = z.get("odbiorca")
    if not isinstance(o, dict):
        raise ValueError("Brak danych odbiorcy")
    o = rozsylka.zapisz(k, cfg, o)
    if o["kiedy"] == "nie":
        return {"info": f"Zapisano. Do {o['adres']} wyślesz przyciskiem Wyślij teraz."}
    if k.usluga() != "działa":
        return {"ostrzezenie": "Zapisano, ale usługa KSeF nie działa, więc nic nie wyjdzie samo, dopóki jej nie uruchomisz (dział Usługa)."}
    if o["kiedy"] == "od_razu":
        return {"info": f"Zapisano. Nowe faktury będą wychodzić do {o['adres']} od razu po ich odebraniu. Starsze wyślesz przyciskiem Wyślij teraz."}
    t = poczta.nastepny_termin(o, k._teraz(cfg))
    return {"info": f"Zapisano. Pierwszy e-mail do {o['adres']}: {t:%Y-%m-%d %H:%M}" + (f", okres raportu: {_opis_okresu(poczta.okres_raportu(o, t))}." if o["co"] != "faktury" else ".")
            + (" Starsze faktury wyślesz przyciskiem Wyślij teraz." if o["co"] == "faktury" else "")}


@akcja
def rozsylka_usun(k, cfg, z):
    rozsylka.usun(k, cfg, z.get("id"))
    return {"info": "Usunięto odbiorcę. Nic już do niego nie wyjdzie."}


@akcja
def rozsylka_teraz(k, cfg, z):
    ile, o = rozsylka.wyslij_teraz(k, cfg, z.get("id"), _okres(z), z.get("nowe") is True, z.get("okres_odbiorcy") is True)
    if o["co"] != "faktury":
        return {"info": f"Wysłano raport {o['excel']} do {o['adres']}" + (f", faktur: {ile}." if o["co"] == "raport_faktury" else ".")}
    return {"info": f"Wysłano do {o['adres']}, faktur: {ile}."} if ile else {"ostrzezenie": "Nie ma faktur do wysłania dla tego odbiorcy, więc nic nie wysłano."}


@akcja
def teraz(k, cfg, z):
    n = k.moja_firma(cfg)
    if not n:
        raise ValueError("Najpierw dodaj firmę oraz token albo certyfikat")
    print(f"Odbiór, NIP {n}")
    zle = False
    try:
        k.app.odbierz(cfg, n)
    except (Exception, SystemExit) as e:  # noqa: BLE001 – opis błędu ma trafić do okna razem z tym, co już się pobrało
        print(f"  Błąd: {str(e)[:500]}")
        zle = True
    k.wlasciciel(k.app._abs(cfg, "katalog_odebrane"), k.app._abs(cfg, "katalog_danych"))
    return {"ostrzezenie": "Odbiór się nie udał. Szczegóły poniżej."} if zle else {"info": "Odbiór zakończony. Szczegóły poniżej."}


# ------------------------------------------------------------------ usługa
@akcja
def usluga(k, cfg, z):
    a = z.get("polecenie")
    if a not in ("start", "stop", "restart"):
        raise ValueError("Nieznane polecenie")
    if a != "stop" and not k.app.lista_nip(cfg):
        raise ValueError("Najpierw dodaj firmę. Bez niej usługa nie ma czego robić.")
    w = k.usluga(a)
    if w != "OK":
        raise ValueError(w)
    return {"info": {"start": "Usługa uruchomiona.", "stop": "Usługa zatrzymana. Faktury nie będą odbierane.",
                     "restart": "Usługa uruchomiona ponownie."}[a]}


@akcja
def dziennik(k, cfg, z):
    with k.jako("root"):
        r = subprocess.run(["journalctl", "-u", "ksef-harmonogram", "-n", "200", "--no-pager", "-o", "short-iso"],
                           capture_output=True, text=True)
    return {"tekst": r.stdout or r.stderr}


# ------------------------------------------------------------------ synchronizacja z NAS i USB (cała praca w ksef/synchronizacja.py, jako root)
def _backup_info(k, cfg) -> dict:
    with k.jako("root"):
        return backup.info(cfg)


def _cel_sync(z) -> str:
    if z.get("cel") not in synchronizacja.CO:
        raise ValueError("Wybierz, z czym synchronizować")
    return z["cel"]


@akcja
def sync_zapisz(k, cfg, z):
    cel = _cel_sync(z)
    with k.jako("root"):
        u = synchronizacja.zapisz(cfg, z, cel)
        try:
            wolne = synchronizacja.probuj(u)
        except ValueError as e:
            return {"ostrzezenie": f"Zapisano, ale synchronizacja teraz się nie uda. {e}"}
        i = backup.info(cfg)
    nastepna = i["sync"][cel]["nastepna"]
    return {"info": f"Zapisano, miejsce działa (wolne {wolne}). " + (f"Następna synchronizacja: {nastepna}." if nastepna else "Harmonogram jest wyłączony.")}


def _w_tle(k, ustawienia, tryb: str, brak: str, info: str) -> dict:
    with k.jako("root"):
        if not ustawienia():
            raise ValueError(brak)
        if backup.trwa():
            raise ValueError("Synchronizacja albo przenoszenie folderu już trwa. Poczekaj, aż się skończy.")
        if not os.path.isdir("/run/systemd/system"):
            raise ValueError("Na tym komputerze nie działa systemd, więc nie da się tego uruchomić z okna")
        r = subprocess.run(["systemctl", "start", "--no-block", f"ksef-backup@{tryb}.service"], capture_output=True, text=True)
        if r.returncode:
            raise ValueError(f"Nie udało się tego uruchomić: {r.stderr.strip()[:300]}")
        for _ in range(20):             # usługa startuje chwilę; okno ma od razu pokazać postęp
            if backup.trwa():
                break
            time.sleep(.25)
    return {"info": info}


@akcja
def sync_teraz(k, cfg, z):
    cel = _cel_sync(z)
    return _w_tle(k, lambda: synchronizacja.wczytaj(cel), f"synchronizuj-{cel}", "Najpierw zapisz ustawienia synchronizacji",
                  "Synchronizacja ruszyła. Możesz zamknąć okno, zrobi się w tle.")


@akcja
def backup_postep(k, cfg, z):
    with k.jako("root"):
        return {"trwa": backup.trwa()}


@akcja
def backup_przerwij(k, cfg, z):
    with k.jako("root"):
        t = backup.trwa()
        backup.przerwij()
    return {"info": "Przerywam. Faktury zostają tam, gdzie były." if (t or {}).get("co") == nosnik.CO else "Przerywam. Skopiowane już pliki zostają."}


@akcja
def sync_usun(k, cfg, z):
    cel = _cel_sync(z)
    with k.jako("root"):
        if backup.trwa():
            raise ValueError("Synchronizacja właśnie trwa. Najpierw ją przerwij.")
        synchronizacja.usun(cel)
    return {"info": "Synchronizacja wyłączona, jej ustawienia usunięte z programu. Skopiowane pliki zostają."}


@akcja
def sync_przywroc(k, cfg, z):
    with k.jako("root"):
        w = synchronizacja.przywroc({**cfg, "katalog_odebrane": k.app._abs(cfg, "katalog_odebrane")}, _cel_sync(z), "ksef" if k._PRZYW else None)
    return {"info": f"Przywrócone pliki: {w['nowe']}. Naprawione uszkodzone: {w['naprawione']}. Były już na serwerze i zostały bez zmian: {w['byly']}."}


# ------------------------------------------------------------------ przeniesienie folderu faktur na inny dysk (ksef/nosnik.py, jako root)
def _nosnik_info(k, cfg, trwa) -> dict:
    with k.jako("root"):
        return nosnik.info(cfg, trwa)


@akcja
def nosnik_przenies(k, cfg, z):
    return _w_tle(k, lambda: nosnik.zapisz(cfg, str(z.get("dokad") or "")), "przenies", "Najpierw wybierz dysk",
                  "Przenoszenie ruszyło. Możesz zamknąć okno. Nie odłączaj dysku i nie wyłączaj serwera.")


@akcja
def nosnik_usun_stary(k, cfg, z):
    with k.jako("root"):
        wolne = nosnik.usun_stary(cfg, z.get("nazwa"))
    return {"info": f"Stary folder usunięty. Wolne miejsce na dysku systemowym: {wolne}."}


# ------------------------------------------------------------------ kopia i import
def _haslo(z):
    h = str(z.get("haslo", ""))
    if len(h) < 8:
        raise ValueError("Hasło musi mieć co najmniej 8 znaków")
    return h


def _wolna_nazwa(k, cfg, nazwa: str) -> str:
    (rdzen, rozsz), i = os.path.splitext(nazwa), 2
    while os.path.lexists(os.path.join(_kopie_kat(k, cfg), nazwa)):
        nazwa, i = f"{rdzen}_{i}{rozsz}", i + 1
    return nazwa


@akcja
def eksport(k, cfg, z):
    dane, _ = k.eksport_dane(cfg, _haslo(z), z.get("z_kluczami", True) is True)
    return _kopie_zapisz(k, cfg, f"ksef_konfiguracja_{dt.datetime.now():%Y%m%d_%H%M%S}.konf", json.dumps(dane, indent=1).encode())


@akcja
def kopia_wgraj(k, cfg, z):
    """Plik wybrany w przeglądarce trafia do KOPIA_IMPORT (nigdy nie nadpisuje istniejącego), potem zwykły podgląd."""
    try:
        dane = base64.b64decode(z.get("b64", ""), validate=True)
    except ValueError:
        raise ValueError("Uszkodzony plik") from None
    if not dane:
        raise ValueError("Plik jest pusty")
    if len(dane) > MAKS_PLIK:
        raise ValueError("Plik jest za duży (najwyżej 10 MB)")
    rdzen, rozsz = os.path.splitext(k.app.bezpieczna_nazwa(str(z.get("nazwa", ""))))
    if rozsz.lower() not in ROZSZERZENIA:
        raise ValueError("Wybierz plik kopii (.konf).")
    nazwa = _wolna_nazwa(k, cfg, rdzen + rozsz)
    return {**_kopie_zapisz(k, cfg, nazwa, dane, 0o660), "nazwa": nazwa}


@akcja
def kopia_usun(k, cfg, z):
    _kopie_usun(k, cfg, z.get("plik"))
    return {"info": f"Usunięto plik {z.get('plik')}."}


@akcja
def import_pliku(k, cfg, z):
    """Bez "zastosuj": podgląd zawartości. Rodzaj pliku rozpoznawany po treści, nie po nazwie."""
    tresc = _kopie_czytaj(k, cfg, z.get("plik"))
    suma = hashlib.sha256(tresc).hexdigest()
    if z.get("zastosuj") is True and z.get("sha256") != suma:
        raise ValueError("Plik zmienił się od czasu podglądu. Otwórz go jeszcze raz.")
    wynik = _import(k, cfg, z, tresc)
    if "podglad" in wynik:
        wynik["podglad"]["sha256"] = suma
    return wynik


def _import(k, cfg, z, tresc: bytes) -> dict:
    zastosuj, bylo = z.get("zastosuj") is True, len(k.app.lista_nip(cfg))
    nadpisz, z_ust = z.get("nadpisz", True) is True, z.get("z_ustawieniami", True) is True
    j = None
    if tresc.removeprefix(b"\xef\xbb\xbf").lstrip()[:1] == b"{":
        try:
            j = json.loads(tresc.decode("utf-8-sig"))
        except ValueError:
            raise ValueError("Plik jest uszkodzony (niepoprawny JSON)") from None
    if j is not None and j.get("format") == k.FORMAT:
        if not z.get("haslo"):
            return {"podglad": {"rodzaj": "konf", "wymaga_hasla": True}}
        p = k.odszyfruj(j, str(z["haslo"]))
        ust = {x: v for x, v in p.get("ustawienia", {}).items() if v is not None}
        w = k.firma_z_kopii(cfg, p)
        if not zastosuj:
            return {"podglad": {"rodzaj": "konf", "utworzono": p.get("utworzono"), "srodowisko": ust.get("srodowisko"),
                                "poczta": (p.get("poczta") or {}).get("adres"), "pominiete_firmy": len(p["firmy"]) - bool(w),
                                "firma": {"nip": w["firma"]["nip"], "nazwa": w["firma"].get("nazwa"), "token": bool(w.get("token")), "certyfikat": bool(w.get("certyfikat_ksef"))} if w else None}}
        r = k.importuj(cfg, p, nadpisz, z_ust)
    elif j is not None:
        nowe, bledy, ostrz, dane = k.ustawienia_z_tresci(tresc.decode("utf-8-sig"))
        zm = k.ustawienia_zmiany(cfg, nowe)
        if not zastosuj:
            return {"podglad": {"rodzaj": "ustawienia", "utworzono": dane.get("utworzono"), "bledy": bledy, "ostrzezenia": ostrz,
                                "srodowisko": nowe.get("srodowisko"),
                                "zmiany": [[a, k._krotko(b), k._krotko(c)] for a, b, c in zm]}}
        k.ustawienia_zastosuj(cfg, nowe)
        return {"info": f"Wczytano {len(zm)} zmian ustawień. {_usluga_po_zmianie(k, cfg, bylo)}".strip()}
    else:
        raise ValueError("To nie jest plik tego programu. Wczytać można kopię .konf.")
    co = " ".join(x for x in ("Wczytano firmę." if r["firmy"] else "", "Wczytano token." if r["tokeny"] else "", "Wczytano certyfikat." if r["certyfikaty"] else "",
                              "Firma z pliku pominięta, bo już jest w programie." if r["pominiete"] else "") if x)
    return {"info": f"{co or 'Wczytano kopię.'} {_usluga_po_zmianie(k, cfg, bylo)}".strip()}


# ------------------------------------------------------------------ wejście
BEZ_DYSKU = {"stan", "raport_zestawy", "firma_zapisz", "firma_usun", "firma_wybierz", "token_ustaw", "token_sprawdz", "token_generuj", "certyfikat_ustaw", "certyfikat_usun", "logowanie_wybierz", "poczta_zapisz", "poczta_usun",
             "rozsylka_zapisz", "rozsylka_usun", "raporty_zapisz", "raporty_usun", "dziennik", "backup_postep", "backup_przerwij", "sync_zapisz", "sync_usun"}
W_TRAKCIE = {"stan", "dziennik", "backup_postep", "backup_przerwij", "faktury", "antyscam_stan"}


def _wolno(k, cfg, z):
    """Odłączony dysk z fakturami albo trwające przenoszenie: nic nie może teraz pisać do folderu ani uruchomić usługi."""
    a = z["akcja"]
    with k.jako("root"):
        if a not in W_TRAKCIE and (backup.trwa() or {}).get("co") == nosnik.CO:
            raise ValueError("Trwa przenoszenie folderu z fakturami. Poczekaj, aż się skończy.")
    if a not in BEZ_DYSKU and not (a == "usluga" and z.get("polecenie") == "stop") and not nosnik.podlaczony(k.app._abs(cfg, "katalog_odebrane")):
        raise ValueError(nosnik.ODLACZONY)


def obsluz(k, zadanie) -> dict:
    bufor = io.StringIO()
    h = logging.StreamHandler(bufor)
    h.setFormatter(logging.Formatter("  %(message)s"))
    logging.basicConfig(level=logging.INFO, handlers=[h], force=True)
    with redirect_stdout(bufor), redirect_stderr(bufor):
        try:
            fn = AKCJE.get(zadanie.get("akcja")) if isinstance(zadanie, dict) else None
            if not fn:
                raise ValueError("Nieznana akcja (odśwież stronę po aktualizacji programu)")
            cfg = k.cfg_wczytaj()
            _wolno(k, cfg, zadanie)
            wynik = {"ok": True, **fn(k, cfg, zadanie)}
        except (Exception, SystemExit) as e:  # noqa: BLE001 – okno pokazuje każdy błąd
            wynik = {"ok": False, "blad": str(e)[:1000] or type(e).__name__}
        if fn not in (faktury, antyscam_stan, antyscam_filtr, antyscam_oznacz, antyscam_znam, dziennik, backup_postep):
            try:
                wynik["stan"] = _stan(k, k.cfg_wczytaj())
            except Exception as e:  # noqa: BLE001
                wynik.setdefault("blad", f"Nie można odczytać stanu: {e}")
    if isinstance(zadanie, dict) and zadanie.get("akcja") in ("teraz", "token_generuj"):
        wynik["log"] = bufor.getvalue()
    return wynik


def main(k):
    wyjscie = sys.stdout
    try:
        tekst = sys.stdin.buffer.read(MAKS_WEJSCIE + 1)
        if len(tekst) > MAKS_WEJSCIE:
            raise ValueError
        zadanie = json.loads(tekst)
    except ValueError:
        wynik = {"ok": False, "blad": "Niepoprawne żądanie albo za duży plik"}
    else:
        wynik = obsluz(k, zadanie)
    json.dump(wynik, wyjscie)
    wyjscie.write("\n")
