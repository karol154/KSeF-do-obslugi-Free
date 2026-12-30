#!/usr/bin/env python3
"""ksef_app – odbiór faktur zakupowych z KSeF 2.0 dla jednej firmy (wersja Free, domyślnie środowisko PRODUKCYJNE).

Program tylko pobiera faktury. Nie zawiera kodu, który wysyła cokolwiek do KSeF.

Polecenia:
  odbierz           pobiera faktury zakupowe -> ODEBRANE_ZAKUP/RRRR/RRRR-MM/{XML,PDF,CSV}
  weryfikuj         sprawdza SHA-256 zapisanych faktur względem KSeF
  csv-uzupelnij     tworzy brakujące CSV dla faktur zakupowych pobranych wcześniej
  harmonogram       działa w tle: odbiór o godzinach z config.json
  autotest          test offline (bez sieci): NIP, certyfikat, XAdES, szyfrowanie tokena, PDF, CSV
  firma-utworz      tylko środowisko testowe: fikcyjna firma (losowy NIP) + testowy certyfikat
  token-utworz      loguje się certyfikatem (XAdES) i generuje token KSeF tylko do odczytu faktur
"""
from __future__ import annotations

import argparse
import datetime as dt
import errno
import functools
import glob
import json
import logging
import os
import re
import sys
import time
from decimal import Decimal

import requests

from ksef import ENVIRONMENTS, certyfikat, crypto, csv_faktura, faktura, nip as nipmod, pdf, weryfikacja
from ksef.client import KsefBlad, KsefClient

BAZA = os.path.dirname(os.path.abspath(__file__))
log = logging.getLogger("ksef")


# ------------------------------------------------------------------ konfiguracja i pliki
FOLDERY = {"zakup": "ODEBRANE_ZAKUP"}


def wczytaj_config(sciezka):
    domyslna = {"srodowisko": "prod", "firma_nip": None, "katalog_danych": "dane",
                "katalog_odebrane": "/srv/ksef_odebrane", "foldery": dict(FOLDERY),
                "strefa_czasowa": "Europe/Warsaw", "pdf": True,
                "csv": True, "csv_separator": ";", "csv_kodowanie": "utf-8", "csv_kolumny_dodatkowe": False, "csv_przecinek_dziesietny": True, "csv_bom": True,
                "harmonogram": {"odbior": ["09:00", "15:00"]},
                "odbior_dni_wstecz": 30}
    if sciezka and os.path.exists(sciezka):
        with open(sciezka, encoding="utf-8") as f:
            domyslna.update(json.load(f))
    # nazwy folderów i godziny wysyłki z pełnej wersji zostają w pliku, żeby po powrocie do niej działała jak przedtem
    domyslna["foldery"] = {**FOLDERY, **domyslna.get("foldery", {})}
    domyslna["_plik"] = sciezka
    return domyslna


def _abs(cfg, klucz):
    p = cfg[klucz]
    return p if os.path.isabs(p) else os.path.join(BAZA, p)


def kat_firmy(cfg, nip):
    """Prywatne dane firmy (klucz, certyfikat, token, stan, dziennik) – NIE w udziale SMB."""
    k = os.path.join(_abs(cfg, "katalog_danych"), "firmy", nip)
    os.makedirs(k, mode=0o700, exist_ok=True)
    return k


def kat(cfg, rodzaj, data: dt.date | None = None, pod: str | None = None):
    """ksef_odebrane/<FOLDER>[/RRRR/RRRR-MM[/XML|PDF|CSV]]"""
    k = os.path.join(_abs(cfg, "katalog_odebrane"), cfg["foldery"][rodzaj])
    if data:
        k = os.path.join(k, f"{data:%Y}", f"{data:%Y-%m}")
    if pod:
        k = os.path.join(k, pod)
    os.makedirs(k, exist_ok=True)
    return k


def przygotuj_foldery(cfg):
    for r in FOLDERY:
        kat(cfg, r)


def data_lokalna(cfg, iso: str | None) -> dt.date:
    """Data (czas polski) z ISO-8601 zwróconego przez KSeF; brak -> dziś."""
    from zoneinfo import ZoneInfo
    tz = ZoneInfo(cfg["strefa_czasowa"])
    if not iso:
        return dt.datetime.now(tz).date()
    if len(iso) == 10:
        return dt.date.fromisoformat(iso)
    iso = re.sub(r"(\.\d{6})\d+", r"\1", iso.replace("Z", "+00:00"))
    return dt.datetime.fromisoformat(iso).astimezone(tz).date()


def bezpieczna_nazwa(s: str) -> str:
    """Nazwa pliku zgodna z Windows/SMB (bez / \\ : * ? " < > |)."""
    return _przytnij(re.sub(r'[\\/:*?"<>|\s]+', "_", s).strip("._")[:120], 200) or "faktura"


def _przytnij(s: str, bajty: int) -> str:
    """Skrót do podanej liczby bajtów UTF-8: system plików dopuszcza 255 bajtów, a polska litera zajmuje 2."""
    return s.encode("utf-8")[:bajty].decode("utf-8", "ignore")


def zapisz_plik(sciezka, dane: bytes, tryb: int | None = None):
    """Zapis atomowy: plik tymczasowy o losowej nazwie (O_EXCL – nie podąży za podłożonym dowiązaniem
    symbolicznym, np. w folderze zapisywalnym przez użytkowników SMB), potem os.replace – klient SMB
    nie zobaczy połowy pliku. tryb=None: prawa wg umask procesu (usługa: 0027 -> 640)."""
    import tempfile
    if tryb is None:
        stary = os.umask(0)
        os.umask(stary)
        tryb = 0o666 & ~stary
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(os.path.abspath(sciezka)), prefix=".", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(dane)
            f.flush()
            os.fsync(f.fileno())        # inaczej po zaniku prądu mógłby zostać pusty plik uznany za zapisany
        os.chmod(tmp, tryb)
        os.replace(tmp, sciezka)
        k = os.open(os.path.dirname(os.path.abspath(sciezka)), os.O_RDONLY)
        try:
            os.fsync(k)                 # faktury i stan.json mogą leżeć na różnych dyskach: najpierw na pewno faktura, potem stan
        except OSError:                 # niektóre systemy plików nie pozwalają na to dla katalogu
            pass
        finally:
            os.close(k)
    except BaseException:
        if os.path.exists(tmp):
            os.remove(tmp)
        raise


def zapisz_json(sciezka, dane, prywatny=False):
    zapisz_plik(sciezka, json.dumps(dane, ensure_ascii=False, indent=2).encode("utf-8"), 0o600 if prywatny else None)


def czytaj_json(sciezka, domyslnie=None):
    if not os.path.exists(sciezka):
        return domyslnie
    with open(sciezka, encoding="utf-8") as f:
        return json.load(f)


def lista_nip(cfg, nip_cli=None):
    """Zawsze najwyżej jedna firma. W config.json po pełnej wersji może być ich kilka: działa pierwsza, reszta czeka."""
    if nip_cli:
        return [nip_cli]
    n = cfg.get("firma_nip")
    return (n if isinstance(n, list) else [n] if n else [])[:1]


def klient(cfg):
    if cfg["srodowisko"] not in ENVIRONMENTS:
        sys.exit(f"Nieznane środowisko: {cfg['srodowisko']}")
    return KsefClient(ENVIRONMENTS[cfg["srodowisko"]])


def certyfikat_ksef(cfg, nip) -> dict | None:
    """Zapisany certyfikat KSeF dla obecnego środowiska."""
    return czytaj_json(certyfikat.sciezka(kat_firmy(cfg, nip), cfg["srodowisko"]))


def sposob_logowania(cfg, nip) -> str:
    """'token', 'certyfikat' albo '' (nie ma żadnego)."""
    c, tok = certyfikat_ksef(cfg, nip), os.path.exists(os.path.join(kat_firmy(cfg, nip), "token.json"))
    return certyfikat.CERTYFIKAT if c and (c.get("uzywaj") or not tok) else certyfikat.TOKEN if tok else ""


def zaloguj(cfg, kl: KsefClient, nip):
    """Tym, co wybrano w oknie: tokenem albo certyfikatem KSeF. Gdy wybrany sposób zawiedzie, drugi nie jest próbowany,
    żeby błąd było widać od razu, a nie dopiero gdy przestaną działać oba."""
    k, sposob = kat_firmy(cfg, nip), sposob_logowania(cfg, nip)
    tok = czytaj_json(os.path.join(k, "token.json"))
    if sposob == certyfikat.CERTYFIKAT:
        key, cert = certyfikat.para(certyfikat_ksef(cfg, nip))
        log.info("Logowanie certyfikatem KSeF (NIP %s)", nip)
        return kl.zaloguj_certyfikatem(nip, key, cert), "certyfikat KSeF"
    if tok:
        log.info("Logowanie tokenem KSeF (NIP %s)", nip)
        return kl.zaloguj_tokenem(nip, tok["token"]), "token KSeF"
    if cfg["srodowisko"] != "test" or not os.path.exists(os.path.join(k, "klucz.pem")):
        raise KsefBlad("Brak tokenu i certyfikatu KSeF. Dodaj jeden z nich w dziale Firma i token.")
    key, cert = crypto.wczytaj_klucz_i_cert(k)
    log.info("Logowanie certyfikatem XAdES (NIP %s)", nip)
    return kl.zaloguj_certyfikatem(nip, key, cert), "certyfikat XAdES"


def _pdf(cfg, xml, sciezka, numer_ksef=None):
    if not cfg.get("pdf", True) or not csv_faktura.czy_fa(xml):     # PEF ma inny układ, PDF byłby pusty
        return None
    try:
        return pdf.generuj_pdf(xml, sciezka, numer_ksef, cfg["srodowisko"])
    except Exception as e:  # noqa: BLE001 – brak PDF nie może zatrzymać obiegu faktur
        log.warning("Nie udało się wygenerować PDF %s: %s", sciezka, e)
        return None


def _csv(cfg, xml, sciezka, numer_ksef="", data_ksef=""):
    if not cfg.get("csv", True) or not csv_faktura.czy_fa(xml):
        return None
    try:
        data_ksef = data_lokalna(cfg, data_ksef).isoformat() if data_ksef else ""
        return csv_faktura.zapisz_csv(xml, sciezka, numer_ksef, data_ksef,
                                      **_csv_opcje(cfg))
    except Exception as e:  # noqa: BLE001 – brak CSV nie może zatrzymać obiegu faktur
        log.warning("Nie udało się wygenerować CSV %s: %s", sciezka, e)
        return None


def _csv_opcje(cfg) -> dict:
    return {"przecinek_dziesietny": cfg.get("csv_przecinek_dziesietny", True), "bom": cfg.get("csv_bom", True),
            "separator": cfg.get("csv_separator", ";"), "kodowanie": cfg.get("csv_kodowanie", "utf-8"),
            "dodatkowe": cfg.get("csv_kolumny_dodatkowe", False)}


def _csv_zbiorcze(cfg, katalogi_csv):
    """Odświeża zestawienie miesiąca: CSV/faktury_, stawki_vat_, pozycje_RRRR-MM.csv."""
    baza = _abs(cfg, "katalog_odebrane")
    for kc in katalogi_csv:
        km = os.path.dirname(kc)
        miesiac = os.path.basename(km)
        try:
            o = _csv_opcje(cfg)
            # pliki pojedynczych faktur w starym układzie kolumn przeliczamy z XML
            xml_kat = os.path.join(km, "XML")
            for f in os.listdir(kc) if os.path.isdir(kc) else []:
                pc = os.path.join(kc, f)
                if f.endswith(".csv") and not f.startswith(csv_faktura.PREFIKSY_ZBIORCZE) \
                        and not csv_faktura.aktualny_uklad(pc, o["dodatkowe"]):
                    px = os.path.join(xml_kat, f[:-4] + ".xml")
                    if os.path.exists(px):
                        csv_faktura.zapisz_csv(open(px, "rb").read(), pc, f[:-4].rsplit("_", 1)[-1],
                                               csv_faktura.data_ksef_z_csv(pc), **o)
            for p in csv_faktura.zbiorczy_miesiac(km, miesiac, o["bom"], o["separator"], o["kodowanie"],
                                                  o["przecinek_dziesietny"], baza):
                print(f"  CSV zbiorczy: {os.path.relpath(p, baza)}")
        except Exception as e:  # noqa: BLE001
            log.warning("Nie udało się zbudować CSV zbiorczego w %s: %s", kc, e)


# ------------------------------------------------------------------ operacje
def firma_utworz(cfg, nazwa, nip=None):
    if cfg["srodowisko"] != "test":
        sys.exit("Fikcyjną firmę można utworzyć tylko w środowisku testowym")
    nip = nip or nipmod.losowy_nip()
    if not nipmod.czy_poprawny(nip):
        sys.exit(f"Niepoprawny NIP: {nip}")
    k = kat_firmy(cfg, nip)
    key, cert = crypto.certyfikat_testowy_osoby(nip, "Jan", "Testowy")
    crypto.zapisz_klucz_i_cert(key, cert, k)
    dane = {"nip": nip, "nazwa": nazwa, "adres1": "ul. Testowa 1", "adres2": "00-001 Warszawa",
            "utworzono": dt.datetime.now().isoformat(timespec="seconds"),
            "certyfikat_subject": cert.subject.rfc4514_string()}
    zapisz_json(os.path.join(k, "firma.json"), dane)
    print(f"Utworzono firmę testową: {nazwa}, NIP {nip}\n  certyfikat: {dane['certyfikat_subject']}\n  katalog: {k}")
    return dane


def token_utworz(cfg, nip, kl=None):
    kl = kl or klient(cfg)
    k = kat_firmy(cfg, nip)
    key, cert = crypto.wczytaj_klucz_i_cert(k)
    kl.zaloguj_certyfikatem(nip, key, cert)
    t = kl.utworz_token_ksef(f"ksef-app {nip}", ("InvoiceRead",))
    zapisz_json(os.path.join(k, "token.json"), {"token": t["token"], "referenceNumber": t["referenceNumber"],
                                                "utworzono": dt.datetime.now().isoformat(timespec="seconds"),
                                                "uprawnienia": ["InvoiceRead"]}, prywatny=True)
    print(f"Token KSeF utworzony i aktywny (ref {t['referenceNumber']}), zapisany w {k}/token.json")
    return t


def _pojedynczo(fn):
    """Dwa odbiory (harmonogram + „teraz" z okna) ani odbiór i zmiana środowiska nie mogą iść równolegle."""
    @functools.wraps(fn)
    def owiniete(cfg, *a, **kw):
        import fcntl
        k = _abs(cfg, "katalog_danych")
        os.makedirs(k, mode=0o700, exist_ok=True)
        fd = os.open(os.path.join(k, ".blokada"), os.O_RDONLY | os.O_CREAT, 0o644)   # odczyt wystarcza do flock
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            return fn(cfg, *a, **kw)
        finally:
            os.close(fd)
    return owiniete


# limity KSeF na produkcji i demo: 16 faktur na minutę i 64 na godzinę (na teście 10 razy więcej); mały zapas
NA_MINUTE, NA_GODZINE = 15, 60


def _przerwa_limitu(cfg, pobrania: list) -> float:
    """Ile sekund trzeba poczekać przed pobraniem następnej faktury. Czasy pobrań z ostatniej godziny leżą w stan.json,
    więc kilka kliknięć „Odbierz teraz” pod rząd też mieści się w limicie."""
    if cfg["srodowisko"] == "test":
        return 0
    teraz = time.time()
    pobrania[:] = [t for t in pobrania if 0 <= teraz - t < 3600]
    if len(pobrania) >= NA_GODZINE:
        return pobrania[-NA_GODZINE] + 3601 - teraz
    if len(pobrania) >= NA_MINUTE:
        return max(0, pobrania[-NA_MINUTE] + 61 - teraz)
    return 0


# po tylu błędach połączenia pod rząd dalsze pobieranie nie ma sensu (awaria KSeF albo sieci)
BLEDY_POD_RZAD = 3
ZALEGLA = ("ksefNumber", "invoiceNumber", "invoiceHash", "invoicingMode", "grossAmount", "currency", "permanentStorageDate", "acquisitionDate", "seller")


def przejsciowy(e) -> bool:
    """Awaria sieci albo KSeF, którą warto ponowić, zanim przyjdzie następna godzina odbioru."""
    return isinstance(e, requests.RequestException) or isinstance(e, KsefBlad) and (e.status or 0) >= 500


def opis_bledu(e) -> str:
    """Jedno zdanie dla działu Start."""
    if isinstance(e, requests.RequestException):
        return "Nie ma połączenia z KSeF. Sprawdź internet, jeśli to się powtarza."
    if isinstance(e, KsefBlad) and (e.status or 0) >= 500:
        return f"KSeF ma awarię albo przerwę techniczną (HTTP {e.status})."
    if isinstance(e, OSError) and e.errno in (errno.ENOSPC, errno.EDQUOT):
        return "Na dysku z fakturami nie ma miejsca."
    return (str(e) or type(e).__name__)[:400]


def _zapisz_wynik(cfg, nip, poczatek: float, e=None):
    """Wynik odbioru dla działu Start i harmonogramu. Starsze wersje tych pól nie znają i ich nie ruszają."""
    p = os.path.join(kat_firmy(cfg, nip), "stan.json")
    try:
        stan = czytaj_json(p, {})
        stan["ostatnia_proba"] = poczatek
        stan.pop("blad", None)
        if e is not None:
            stan["blad"] = {"czas": dt.datetime.now().isoformat(timespec="seconds"), "opis": opis_bledu(e)}
        zapisz_json(p, stan)
    except (OSError, ValueError) as x:      # pełny dysk systemowy: pierwotny błąd i tak idzie do dziennika
        log.error("Nie można zapisać %s: %s", p, x)


def plik_dobry(xml: bytes, skrot: str | None) -> bool:
    """Zgodny ze skrótem z KSeF, a gdy skrótu nie ma, przynajmniej kompletny XML."""
    return weryfikacja.sprawdz(xml, skrot)["zgodne"] if skrot else csv_faktura.czy_xml(xml)


def _czytaj_plik(p) -> bytes | None:
    try:
        with open(p, "rb") as f:
            return f.read()
    except FileNotFoundError:
        return None


def _miejsce_faktury(cfg, m) -> str:
    """Ścieżka pliku XML. Miesiąc według daty z numeru KSeF, tej samej, którą pokazują lista, raport i wykaz.
    Do 1x był to dzień zapisania w KSeF, czasem o miesiąc późniejszy: fakturę już tam zapisaną program znajduje."""
    if m.get("plik"):
        return os.path.join(_abs(cfg, "katalog_odebrane"), m["plik"])
    nr, dawna = m["ksefNumber"], data_lokalna(cfg, m.get("permanentStorageDate") or m.get("acquisitionDate"))
    nazwa = f"{bezpieczna_nazwa(m['invoiceNumber'])}_{nr}.xml"
    data = dt.date.fromisoformat(csv_faktura.data_z_numeru(nr) or dawna.isoformat())
    if f"{dawna:%Y-%m}" != f"{data:%Y-%m}":
        p = os.path.join(_abs(cfg, "katalog_odebrane"), cfg["foldery"]["zakup"], f"{dawna:%Y}", f"{dawna:%Y-%m}", "XML", nazwa)
        if os.path.exists(p):
            return p
    return os.path.join(kat(cfg, "zakup", data, "XML"), nazwa)


def _obok(p_xml, rodzaj) -> str:
    """Plik PDF albo CSV tej samej faktury."""
    k = os.path.join(os.path.dirname(os.path.dirname(p_xml)), rodzaj)
    os.makedirs(k, exist_ok=True)
    return os.path.join(k, os.path.basename(p_xml)[:-4] + "." + rodzaj.lower())


def _ostatnie_xml(cfg) -> list[str]:
    """Faktury z bieżącego i poprzedniego miesiąca."""
    dzis = data_lokalna(cfg, None)
    z = os.path.join(glob.escape(_abs(cfg, "katalog_odebrane")), cfg["foldery"]["zakup"])
    return [p for d in (dzis, dzis.replace(day=1) - dt.timedelta(days=1)) for p in sorted(glob.glob(os.path.join(z, f"{d:%Y}", f"{d:%Y-%m}", "XML", "*.xml")))]


def _uszkodzone(cfg, hashe) -> list[dict]:
    """Faktury do ponownego pobrania: puste pliki w całym archiwum, a z dwóch ostatnich miesięcy także niezgodne ze skrótem z KSeF.
    Usuniętych faktur nie szuka."""
    baza, wynik = _abs(cfg, "katalog_odebrane"), []
    ostatnie = set(_ostatnie_xml(cfg))
    for p in glob.glob(os.path.join(glob.escape(os.path.join(baza, cfg["foldery"]["zakup"])), "*", "*", "XML", "*.xml")):
        nazwa, _, nr = os.path.basename(p)[:-4].rpartition("_")
        try:
            if hashe.get(nr) and (not os.path.getsize(p) or p in ostatnie and not plik_dobry(_czytaj_plik(p) or b"", hashe[nr])):
                wynik.append({"ksefNumber": nr, "invoiceNumber": nazwa, "invoiceHash": hashe[nr], "plik": os.path.relpath(p, baza)})
        except OSError as e:
            log.warning("Nie można odczytać %s: %s", p, e)
    return wynik


def _brakujace_pdf_csv(cfg, moje) -> set[str]:
    """PDF i CSV, które się nie zapisały (np. brak miejsca na dysku). Wynik: foldery CSV do odświeżenia."""
    foldery = set()
    for p in _ostatnie_xml(cfg):
        nr = os.path.basename(p)[:-4].rsplit("_", 1)[-1]
        brak = [r for r in ("PDF", "CSV") if cfg.get(r.lower(), True) and not os.path.exists(_obok(p, r))] if nr in moje else []
        xml = _czytaj_plik(p) if brak else None
        if not xml or not csv_faktura.czy_fa(xml):
            continue
        if "PDF" in brak:
            _pdf(cfg, xml, _obok(p, "PDF"), nr)
        if "CSV" in brak and _csv(cfg, xml, _obok(p, "CSV"), nr, csv_faktura.data_z_numeru(nr)):
            foldery.add(os.path.dirname(_obok(p, "CSV")))
    return foldery


def przed_pierwszym(stan: dict) -> bool:
    """Czy ta firma nie ma jeszcze za sobą pełnego pierwszego odbioru w tym środowisku. Do tego czasu nie wychodzą raporty ani e-maile."""
    return not stan.get("ostatni_odbior") or bool(stan.get("pierwszy_trwa"))


def _raporty_od_nowa(cfg):
    import konf_ksef
    from ksef import raporty_auto, rozsylka
    for co in (raporty_auto, rozsylka):
        try:
            co.od_nowa(konf_ksef, cfg)
        except Exception as e:  # noqa: BLE001 – faktury są już zapisane, uszkodzony plik odbiorców nie może tego cofnąć
            log.error("Harmonogram raportów i e-maili: %s: %s", type(e).__name__, e)


@_pojedynczo
def odbierz(cfg, nip, kl=None, czekaj_na=None, limit_s=0):
    """Pobiera faktury zakupowe (firma = nabywca, Subject2).
    Wynik: ODEBRANE_ZAKUP/RRRR/RRRR-MM/{XML,PDF,CSV}/ (miesiąc wg daty przyjęcia faktury przez KSeF, z numeru KSeF).
    Skrót SHA-256 pobranego pliku porównywany z invoiceHash z KSeF.
    Stan jest zapisywany po każdej fakturze: przerwany odbiór zaczyna następnym razem od miejsca, w którym skończył.
    Faktura, której KSeF nie wydał albo wydał uszkodzoną, trafia do stan["zalegle"] i jest pobierana przy każdym następnym odbiorze,
    a pozostałe są pobierane normalnie. Nieudany odbiór zostawia stan["blad"] dla działu Start.
    Gdy KSeF każe czekać dłużej niż 2 minuty (limit na godzinę), reszta zostaje na później (stan["wznow_po"])."""
    if cfg.get("_plik") and os.path.exists(cfg["_plik"]) and wczytaj_config(cfg["_plik"])["srodowisko"] != cfg["srodowisko"]:
        raise KsefBlad("Środowisko KSeF zostało właśnie zmienione. Odbiór ruszy po ponownym uruchomieniu usługi.")
    poczatek = time.time()
    try:
        pobrane = _odbierz(cfg, nip, kl, czekaj_na, limit_s)
    except (Exception, SystemExit) as e:
        _zapisz_wynik(cfg, nip, poczatek, e)
        raise
    _zapisz_wynik(cfg, nip, poczatek)
    return pobrane


def _odbierz(cfg, nip, kl, czekaj_na, limit_s):
    kl = kl or klient(cfg)
    from ksef import nosnik
    if not nosnik.podlaczony(_abs(cfg, "katalog_odebrane")):
        raise RuntimeError(nosnik.ODLACZONY)
    przygotuj_foldery(cfg)
    k = kat_firmy(cfg, nip)
    p_stan, p_hashe, p_tryby = (os.path.join(k, n) for n in ("stan.json", "hashe_zakup.json", "tryb_zakup.json"))
    stan, hashe, tryby = czytaj_json(p_stan, {}), czytaj_json(p_hashe, {}), czytaj_json(p_tryby, {})
    od = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=cfg["odbior_dni_wstecz"])).isoformat()
    # dopóki nie przyszła żadna faktura, początek nie może się przesuwać z każdym dniem: po dłuższej przerwie część by przepadła
    stan["szukane_od"] = min(od, stan.get("szukane_od") or od)
    od, pierwszy = stan.get("odbior_od") or stan["szukane_od"], przed_pierwszym(stan)
    pobrania, zalegle = stan.setdefault("pobrania", []), stan.setdefault("zalegle", {})
    stan.pop("wznow_po", None)
    pobrane, naprawione, czekaj, zostalo, pod_rzad, przerwany = [], 0, 0, 0, 0, None

    def odloz(sekundy):
        nonlocal czekaj
        czekaj = sekundy
        stan["wznow_po"] = time.time() + sekundy
    try:
        zaloguj(cfg, kl, nip)
        koniec = time.time() + limit_s
        while True:
            meta = kl.szukaj_faktur("Subject2", od)
            if not czekaj_na or set(czekaj_na) <= {m["ksefNumber"] for m in meta} or time.time() > koniec:
                break
            log.info("Faktura jeszcze niewidoczna u nabywcy – ponawiam za 10 s")
            time.sleep(10)
    except KsefBlad as e:
        if e.status != 429:
            raise
        odloz(e.czekaj or 900)
        meta = []
    for m in _uszkodzone(cfg, hashe):
        zalegle.setdefault(m["ksefNumber"], {**m, "opis": "plik na serwerze jest uszkodzony"})
    widziane = set(stan.get("pobrane_ostatnio", []))
    nowe = [m for m in {m["ksefNumber"]: m for m in meta}.values() if m["ksefNumber"] not in widziane]
    if len(nowe) > NA_MINUTE and cfg["srodowisko"] != "test":
        print(f"  Nowych faktur: {len(nowe)}. KSeF pozwala pobrać ok. {NA_GODZINE} na godzinę, więc to potrwa.", flush=True)
    numery = {m["ksefNumber"] for m in nowe}

    def zalatwiona(m):
        """Przesuwa miejsce, od którego zacznie się następny odbiór. Wywoływane dopiero, gdy faktura jest na dysku albo w zaległych."""
        if m["ksefNumber"] in numery:
            # zakres "od" jest włączny – zapamiętujemy numery z ostatniej chwili, by nie pobierać ich drugi raz
            if stan.get("odbior_od") != m["permanentStorageDate"]:
                stan.update(odbior_od=m["permanentStorageDate"], pobrane_ostatnio=[])
            stan["pobrane_ostatnio"].append(m["ksefNumber"])
        zapisz_json(p_stan, stan)

    def zalega(m, opis):
        zalegle[m["ksefNumber"]] = {**zalegle.get(m["ksefNumber"], {}), **{x: m[x] for x in (*ZALEGLA, "plik") if x in m}, "opis": opis[:300]}
        print(f"  ! {m['ksefNumber']}: {m['invoiceNumber']}: {opis} Program spróbuje ponownie przy następnym odbiorze.", flush=True)

    # najpierw nowe, żeby faktura, której KSeF stale nie wydaje, nie zabierała im limitu
    kolejka = nowe + [m for nr, m in zalegle.items() if nr not in numery]
    for i, m in enumerate(kolejka):
        nr = m["ksefNumber"]
        p_xml = _miejsce_faktury(cfg, m)
        jest = _czytaj_plik(p_xml)
        if jest is not None and plik_dobry(jest, m.get("invoiceHash")):
            xml = jest
        else:
            przerwa = 1 if czekaj else _przerwa_limitu(cfg, pobrania)
            if przerwa > 120:
                odloz(przerwa)
            elif not czekaj:
                time.sleep(przerwa)
                try:
                    pobrania.append(time.time())
                    xml = kl.pobierz_fakture(nr)
                    pod_rzad = 0
                except (KsefBlad, requests.RequestException) as e:
                    if getattr(e, "status", None) == 429:
                        odloz(e.czekaj or 900)
                    elif getattr(e, "status", None) == 401:         # wygasłe logowanie dotyczy wszystkich faktur
                        przerwany = e
                        break
                    else:
                        zalega(m, f"nie udało się pobrać. {opis_bledu(e)}")
                        zalatwiona(m)
                        pod_rzad = pod_rzad + 1 if przejsciowy(e) else 0
                        if pod_rzad == BLEDY_POD_RZAD:
                            przerwany = e
                            break
                        continue
            if czekaj:
                zostalo = len(kolejka) - i
                zapisz_json(p_stan, stan)
                break
        wer = weryfikacja.sprawdz(xml, skrot_ksef=m.get("invoiceHash"))
        dobry = plik_dobry(xml, m.get("invoiceHash"))
        bylo_zalegle = nr in zalegle
        hashe[nr] = m.get("invoiceHash")
        zapisz_json(p_hashe, hashe)
        if m.get("invoicingMode"):
            tryby[nr] = m["invoicingMode"]            # Online / Offline, do wykazu faktur w raporcie
            zapisz_json(p_tryby, tryby)
        if not dobry:
            zalega(m, "plik z KSeF przyszedł uszkodzony.")
            # czytelny plik zostaje z napisem NIEZGODNA na liście, ucięty nie; lepszego, który już jest, nie zastępujemy
            if jest or not csv_faktura.czy_xml(xml):
                zalatwiona(m)
                continue
        if xml is not jest:
            zapisz_plik(p_xml, xml)
        if dobry:
            zalegle.pop(nr, None)
        p_pdf, p_csv = _obok(p_xml, "PDF"), _obok(p_xml, "CSV")
        p_pdf = _pdf(cfg, xml, p_pdf, nr)
        p_csv = _csv(cfg, xml, p_csv, nr, csv_faktura.data_z_numeru(nr) or m.get("permanentStorageDate") or "")
        zalatwiona(m)
        if bylo_zalegle and jest is not None:
            naprawione += 1
            print(f"  ← {nr}: {m['invoiceNumber']}: plik jest już poprawny", flush=True)
            continue
        pobrane.append({"numer_ksef": nr, "numer": m["invoiceNumber"], "sprzedawca": m["seller"]["nip"],
                        "brutto": m["grossAmount"], "waluta": m["currency"], "data_ksef": m["permanentStorageDate"],
                        "xml": p_xml, "pdf": p_pdf, "csv": p_csv, "weryfikacja": wer})
        print(f"  ← {nr}: {m['invoiceNumber']} od NIP {m['seller']['nip']}, brutto {m['grossAmount']} {m['currency']}, "
              f"SHA-256 {'zgodny' if wer['zgodne'] else 'NIEZGODNY'} z KSeF", flush=True)
    if przerwany is None:
        stan["ostatni_odbior"] = dt.datetime.now().isoformat(timespec="seconds")
        stan.pop("pierwszy_trwa", None)
        if pierwszy and czekaj:             # reszta po limicie KSeF to nadal pierwszy odbiór
            stan["pierwszy_trwa"] = True
        elif pierwszy:
            _raporty_od_nowa(cfg)
    zapisz_json(p_stan, stan)
    _csv_zbiorcze(cfg, {os.path.dirname(p["csv"]) for p in pobrane if p.get("csv")} | _brakujace_pdf_csv(cfg, hashe))
    print(f"Odebrano {len(pobrane)} now(e) faktur(y) -> {os.path.join(_abs(cfg, 'katalog_odebrane'), cfg['foldery']['zakup'])}")
    if naprawione:
        print(f"Naprawione pliki faktur: {naprawione}.")
    if zalegle:
        print(f"Faktury do ponownego pobrania: {len(zalegle)}.")
    if czekaj:
        print(f"KSeF ogranicza liczbę zapytań na godzinę. {f'Do pobrania zostało jeszcze: {zostalo}. ' if zostalo else ''}"
              f"Działająca usługa dokończy sama po {data_i_godzina(cfg, stan['wznow_po'])}.")
    _dziennik(cfg, nip, "odbior", pobrane)
    if przerwany is not None:
        raise przerwany
    return pobrane


def data_i_godzina(cfg, znacznik: float) -> str:
    from zoneinfo import ZoneInfo
    return dt.datetime.fromtimestamp(znacznik + 59, ZoneInfo(cfg["strefa_czasowa"])).strftime("%H:%M")


def weryfikuj(cfg, nip=None):
    """Sprawdza wszystkie zapisane faktury zakupowe: SHA-256 pliku i skrót podany przez KSeF przy odbiorze."""
    hashe = {}
    for p in glob.glob(os.path.join(_abs(cfg, "katalog_danych"), "firmy", "*", "hashe_zakup.json")):
        hashe.update(czytaj_json(p, {}))
    wyniki = []
    for xml_p in sorted(glob.glob(os.path.join(kat(cfg, "zakup"), "*", "*", "XML", "*.xml"))):
        nr = os.path.basename(xml_p)[:-4].rsplit("_", 1)[-1]
        r = weryfikacja.sprawdz(open(xml_p, "rb").read(), skrot_ksef=hashe.get(nr))
        uw = "" if hashe.get(nr) else "brak zapisanego skrótu z KSeF"
        wyniki.append({"plik": os.path.relpath(xml_p, _abs(cfg, "katalog_odebrane")), "sha256": r["sha256_pliku"], "zgodne": r["zgodne"], "uwagi": uw})
        print(f"  [{'OK ' if r['zgodne'] else 'BŁĄD'}] {wyniki[-1]['plik']}  {r['sha256_pliku']} {uw}")
    print(f"Sprawdzono {len(wyniki)} plików, niezgodnych: {sum(not w['zgodne'] for w in wyniki)}")
    return wyniki


def csv_uzupelnij(cfg, odswiez=False):
    """Tworzy brakujące CSV faktur zakupowych (odswiez=True: wszystkie od nowa w aktualnym formacie)
    i przebudowuje zestawienie miesiąca: CSV/faktury_, stawki_vat_, pozycje_RRRR-MM.csv."""
    n, katalogi = 0, set()
    for xml_p in sorted(glob.glob(os.path.join(kat(cfg, "zakup"), "*", "*", "XML", "*.xml"))):
        baza = os.path.basename(xml_p)[:-4]
        csv_kat = os.path.join(os.path.dirname(os.path.dirname(xml_p)), "CSV")
        os.makedirs(csv_kat, exist_ok=True)
        katalogi.add(csv_kat)
        cel = os.path.join(csv_kat, baza + ".csv")
        if odswiez or not os.path.exists(cel):
            data_ksef = csv_faktura.data_ksef_z_csv(cel)
            if cfg.get("csv", True):
                try:
                    csv_faktura.zapisz_csv(open(xml_p, "rb").read(), cel, baza.rsplit("_", 1)[-1], data_ksef,
                                           **_csv_opcje(cfg))
                except csv_faktura.NIECZYTELNA as e:        # uszkodzony plik albo PEF nie zatrzymuje pozostałych
                    log.warning("Pominięty plik %s: %s", xml_p, e)
                    continue
            n += 1
            print(f"  + {os.path.relpath(cel, _abs(cfg, 'katalog_odebrane'))}")
    _csv_zbiorcze(cfg, katalogi)
    print(f"Utworzono/odświeżono {n} plików CSV")
    return n


def _dziennik(cfg, nip, rodzaj, dane):
    with open(os.path.join(kat_firmy(cfg, nip), "dziennik.jsonl"), "a", encoding="utf-8") as f:
        f.write(json.dumps({"czas": dt.datetime.now().isoformat(timespec="seconds"), "rodzaj": rodzaj,
                            "dane": dane}, ensure_ascii=False) + "\n")


# ------------------------------------------------------------------ harmonogram
def harmonogram(cfg, nip):
    """Pętla: o każdej godzinie HH:MM (czas polski) z config.json odbiera faktury. Godzina, o której serwer był wyłączony, jest nadrabiana
    zaraz po starcie. Odbiór przerwany limitem KSeF (stan["wznow_po"]) jest dokańczany, gdy tylko limit minie, a nieudany z powodu
    awarii sieci albo KSeF ponawiany po 15, 30, 60 i 120 minutach."""
    from zoneinfo import ZoneInfo
    tz = ZoneInfo(cfg["strefa_czasowa"])
    godziny = [g for g in cfg["harmonogram"].get("odbior", []) if re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", g)]      # config.json bywa zmieniany ręcznie
    start, proba, ponow_o, ponowien = time.time(), 0.0, 0.0, 0
    import threading
    import konf_ksef                    # wysyłanie e-mailem; import tutaj, bo konf_ksef sam importuje ten moduł
    from ksef import rozsylka
    rozsylka_w_tle = None
    rozsylka_od = 0.0
    print(f"Harmonogram dla NIP {nip}: odbiór {godziny} ({cfg['strefa_czasowa']}), środowisko {cfg['srodowisko']}", flush=True)
    while True:
        teraz = dt.datetime.now(tz)
        o_czasie = _zalegly_odbior(cfg, nip, teraz, godziny, start, proba) or bool(godziny) and _przed_raportem(konf_ksef, cfg, nip, tz, proba)
        if o_czasie or _do_dokonczenia(cfg, nip) or ponow_o and time.time() >= ponow_o:
            if o_czasie:
                ponowien = 0
            proba, ponow_o = time.time(), 0.0       # w pamięci: gdy stanu nie da się zapisać, ta sama godzina i tak nie rusza drugi raz
            print(f"[{teraz:%Y-%m-%d %H:%M}] odbiór – NIP {nip}", flush=True)
            try:
                odbierz(cfg, nip)
            except (Exception, SystemExit) as e:  # noqa: BLE001 – harmonogram ma działać dalej
                log.exception("Błąd odbioru (NIP %s): %s", nip, e)
                _nie_wznawiaj(cfg, nip)
                if przejsciowy(e) and ponowien < PONOWIENIA:
                    ponow_o = time.time() + 900 * 2 ** ponowien
                    ponowien += 1
        # raporty do folderu RAPORTY oraz raport i faktury do odbiorców; osobny wątek: serwer poczty, który długo nie odpowiada, nie może opóźnić odbioru
        if (rozsylka_w_tle is None or not rozsylka_w_tle.is_alive()) and time.monotonic() >= rozsylka_od:
            rozsylka_od = time.monotonic() + rozsylka.CO_S
            rozsylka_w_tle = threading.Thread(target=_rozsylka_w_tle, args=(konf_ksef, cfg), daemon=True)
            rozsylka_w_tle.start()
        time.sleep(20)


PONOWIENIA = 4


def _ostatnia_godzina(teraz: dt.datetime, godziny) -> float | None:
    """Chwila, w której ostatnio wypadał odbiór (dziś albo wczoraj)."""
    chwile = [dt.datetime.combine(teraz.date() - dt.timedelta(days=d), dt.time.fromisoformat(g), teraz.tzinfo) for d in (0, 1) for g in godziny]
    return max((c.timestamp() for c in chwile if c <= teraz), default=None)


def _zalegly_odbior(cfg, nip, teraz, godziny, start: float, proba: float) -> bool:
    """Czy od ostatniej próby odbioru minęła ustawiona godzina. Bez żadnej próby liczy się od dodania firmy, żeby nowa instalacja
    nie zaczęła pobierać, zanim ktoś ustawi, z ilu dni."""
    termin = _ostatnia_godzina(teraz, godziny)
    if termin is None or proba >= termin:
        return False
    lokalny = lambda t: dt.datetime.fromisoformat(t).timestamp() if t else 0
    try:
        k = kat_firmy(cfg, nip)
        stan = czytaj_json(os.path.join(k, "stan.json"), {})
        # liczy się początek odbioru: długi, który skończył się już po następnej godzinie, nie widział faktur z ostatnich minut.
        # Koniec (ostatni_odbior) tylko po starszej wersji, która początku nie zapisywała
        probowano = stan.get("ostatnia_proba") or lokalny(stan.get("ostatni_odbior"))
        return termin > (probowano or lokalny(czytaj_json(os.path.join(k, "firma.json"), {}).get("utworzono")) or start)
    except (OSError, ValueError, TypeError) as e:
        log.error("Nie można odczytać stanu odbioru: %s", e)
        return termin > start


def _do_dokonczenia(cfg, nip) -> bool:
    try:
        t = czytaj_json(os.path.join(kat_firmy(cfg, nip), "stan.json"), {}).get("wznow_po")
    except (OSError, ValueError):
        return False
    return bool(t) and time.time() >= t


def _nie_wznawiaj(cfg, nip):
    """Dokończenie, które się nie udało (np. brak sieci), czeka na zwykłą godzinę zamiast powtarzać się co 20 sekund."""
    p = os.path.join(kat_firmy(cfg, nip), "stan.json")
    try:
        stan = czytaj_json(p, {})
        if stan.pop("wznow_po", None):
            zapisz_json(p, stan)
    except (OSError, ValueError) as e:
        log.error("Nie można odczytać %s: %s", p, e)


def _przed_raportem(konf, cfg, nip, tz, proba: float) -> bool:
    """Tuż przed raportem z harmonogramu program odbiera faktury, żeby raport był kompletny, także gdy jego godzina jest wcześniejsza niż odbiór."""
    from ksef import raporty_auto, rozsylka
    try:
        stan = czytaj_json(os.path.join(kat_firmy(cfg, nip), "stan.json"), {})
        if przed_pierwszym(stan) or stan.get("wznow_po", 0) > time.time():
            return False
        termin = max(raporty_auto.raport_czeka(konf, cfg), rozsylka.raport_czeka(konf, cfg))
        return bool(termin) and dt.datetime.fromisoformat(termin).replace(tzinfo=tz).timestamp() > max(proba, stan.get("ostatnia_proba") or 0)
    except Exception as e:  # noqa: BLE001 – raport i tak powstanie, a spóźnione faktury dostaną dodatkowy
        log.error("Odbiór przed raportem: %s: %s", type(e).__name__, e)
        return False


def _rozsylka_w_tle(konf, cfg):
    from ksef import raporty_auto, rozsylka
    try:
        nip = konf.moja_firma(cfg)
        if not nip or przed_pierwszym(czytaj_json(os.path.join(kat_firmy(cfg, nip), "stan.json"), {})):
            return
    except (OSError, ValueError) as e:
        log.error("Nie można odczytać stanu odbioru: %s", e)
    try:
        raporty_auto.sprawdz(konf, cfg)
    except Exception as e:  # noqa: BLE001 – np. uszkodzony plik harmonogramu
        log.error("Raporty według harmonogramu: %s: %s", type(e).__name__, e)
    try:
        rozsylka.sprawdz(konf, cfg)
    except Exception as e:  # noqa: BLE001 – np. uszkodzony plik odbiorców
        log.error("Faktury e-mailem: %s: %s", type(e).__name__, e)


# ------------------------------------------------------------------ testy
def autotest():
    print("== Autotest offline ==")
    ok = True

    def wynik(nazwa, warunek, info=""):
        nonlocal ok
        ok &= bool(warunek)
        print(f"  [{'OK' if warunek else 'BŁĄD'}] {nazwa} {info}")

    n = nipmod.losowy_nip()
    wynik("Losowy NIP z poprawną sumą kontrolną", nipmod.czy_poprawny(n), n)
    key, cert = crypto.certyfikat_testowy_osoby(n, "Jan", "Testowy")
    wynik("Certyfikat testowy (RSA 2048, TINPL)", f"TINPL-{n}" in cert.subject.rfc4514_string(), cert.subject.rfc4514_string())
    req = (f'<?xml version="1.0" encoding="utf-8"?><AuthTokenRequest xmlns="http://ksef.mf.gov.pl/auth/token/2.0">'
           f'<Challenge>20250604-CR-461EA5B000-537A6BA15D-D7</Challenge><ContextIdentifier><Nip>{n}</Nip>'
           f'</ContextIdentifier><SubjectIdentifierType>certificateSubject</SubjectIdentifierType></AuthTokenRequest>').encode()
    podp = crypto.podpisz_xades(req, key, cert)
    bl = crypto.weryfikuj_xades(podp)
    wynik("Podpis XAdES AuthTokenRequest + weryfikacja", not bl, "; ".join(bl))
    # szyfrowanie: klucz "MF" symulowany własnym certyfikatem, deszyfrowanie własnym kluczem prywatnym
    from cryptography.hazmat.primitives import serialization
    import base64
    cert_b64 = base64.b64encode(cert.public_bytes(serialization.Encoding.DER)).decode()
    enc = crypto.zaszyfruj_token_ksef("TOKEN-TEST", 1734600000000, cert_b64)
    dec = key.decrypt(base64.b64decode(enc), crypto._oaep()).decode()
    wynik("Szyfrowanie tokena RSA-OAEP SHA-256", dec == "TOKEN-TEST|1734600000000")
    xml = faktura.zbuduj_fa3({"nip": n, "nazwa": "Firma Testowa"}, {"nip": nipmod.losowy_nip(), "nazwa": "Nabywca"},
                             [{"nazwa": "Usługa", "ilosc": 1, "cena_netto": "1000", "vat": 23}], "FV/1/TEST")
    bl = faktura.waliduj(xml)
    wynik("Faktura FA(3) zgodna z XSD", not bl, "; ".join(bl[:3]))
    import tempfile
    p = os.path.join(tempfile.mkdtemp(), "f.pdf")
    pdf.generuj_pdf(xml, p, None)
    wynik("Wizualizacja PDF z kodem QR", os.path.getsize(p) > 1000, f"{os.path.getsize(p)} B")
    skrot = weryfikacja.sha256_b64(xml)
    wynik("Kontrola SHA-256 faktura <-> KSeF (zgodna)", weryfikacja.sprawdz(xml, skrot_ksef=skrot)["zgodne"])
    wynik("Kontrola SHA-256 wykrywa zmianę pliku", not weryfikacja.sprawdz(xml + b" ", skrot_ksef=skrot)["zgodne"])
    import csv as _csv_mod, io
    xml2 = faktura.zbuduj_fa3({"nip": n, "nazwa": "Firma Testowa"}, {"nip": nipmod.losowy_nip(), "nazwa": "Nabywca"},
                              [{"nazwa": "Usługa", "ilosc": 1, "cena_netto": "1000", "vat": 23},
                               {"nazwa": "Książka", "ilosc": 2, "cena_netto": "10.01", "vat": 5}], "FV/2/TEST")
    tekst = csv_faktura.faktura_do_csv(xml2, "X", "2026-12-21", dodatkowe=True).decode("utf-8-sig")
    r = list(_csv_mod.DictReader(io.StringIO(tekst), delimiter=";"))
    D = lambda v: Decimal(v.replace(",", ".")) if v else Decimal(0)
    wynik("CSV faktury (';', UTF-8, wiersz na pozycję, VAT i brutto pozycji)",
          len(r) == 2 and r[1]["Kwota VAT"] == "1,00" and r[1]["Wartość brutto"] == "21,02"
          and sum(D(x["Wartość brutto"]) for x in r) == D(r[0]["Razem brutto"]),
          f"{len(r)} wiersze, brutto {r[0]['Razem brutto']}")
    wynik("CSV: układ 35 kolumn pozycji (+ opcjonalne dodatkowe na końcu)",
          list(r[0].keys())[:35] == csv_faktura.KOLUMNY_POZYCJI and len(r[0]) == len(csv_faktura.KOLUMNY))
    n, st = csv_faktura.naglowek_i_stawki(xml2, "9996731084-20261221-0123456789AB-CD")
    wynik("CSV: nagłówek – sumy wg stawek = P_13/P_14, data otrzymania z numeru KSeF",
          n["Razem netto"] + n["Razem VAT"] == n["Razem brutto"] and n["Data otrzymania (KSeF)"] == "2026-12-21"
          and sum(x["Netto"] for x in st) == n["Razem netto"]
          and sum(x["VAT w PLN"] or 0 for x in st) == n["Razem VAT w PLN"],
          f"{len(st)} stawki, brutto {n['Razem brutto']}")
    wynik("CSV: sumy faktury tylko w 1. wierszu", r[0]["Razem brutto"] and not r[1]["Razem brutto"])
    b = csv_faktura.faktura_do_csv(xml2, "X", "", separator=",", kodowanie="windows-1250", bom=True, dodatkowe=True)
    r2 = list(_csv_mod.DictReader(io.StringIO(b.decode("cp1250")), delimiter=","))
    wynik("CSV ',' + Windows-1250 (kwoty z kropką, bez BOM)", not b.startswith(b"\xef\xbb\xbf")
          and r2[0]["Razem brutto"] == "1251.02" and "Książka" in r2[1]["Nazwa"])
    print("WYNIK:", "wszystko OK" if ok else "są błędy")
    return ok


# ------------------------------------------------------------------ CLI
def main(argv=None):
    p = argparse.ArgumentParser(description="Odbiór faktur zakupowych z KSeF 2.0")
    p.add_argument("--config", default=os.path.join(BAZA, "config.json"))
    p.add_argument("--nip", help="NIP firmy (domyślnie firma_nip z config.json)")
    p.add_argument("--faktury", help="folder faktur (nadpisuje katalog_odebrane z config.json)")
    p.add_argument("-v", "--verbose", action="store_true")
    sp = p.add_subparsers(dest="cmd", required=True)
    f = sp.add_parser("firma-utworz"); f.add_argument("--nazwa", default="Firma Testowa Sp. z o.o.")
    sp.add_parser("token-utworz")
    sp.add_parser("odbierz")
    sp.add_parser("weryfikuj")
    cu = sp.add_parser("csv-uzupelnij")
    cu.add_argument("--odswiez", action="store_true", help="przelicz wszystkie CSV w aktualnym formacie")
    sp.add_parser("harmonogram")
    sp.add_parser("autotest")
    a = p.parse_args(argv)
    logging.basicConfig(level=logging.DEBUG if a.verbose else logging.INFO,
                        format="%(asctime)s %(levelname)s %(message)s")
    cfg = wczytaj_config(a.config)
    if a.faktury:
        cfg["katalog_odebrane"] = a.faktury
    nipy = lista_nip(cfg, a.nip)
    try:
        if a.cmd == "autotest":
            sys.exit(0 if autotest() else 1)
        if a.cmd == "csv-uzupelnij":
            return csv_uzupelnij(cfg, a.odswiez)
        if a.cmd == "firma-utworz":
            firma_utworz(cfg, a.nazwa, a.nip)
        else:
            if a.cmd == "weryfikuj":
                weryfikuj(cfg)
                return
            if not nipy:
                sys.exit("Podaj --nip albo ustaw firma_nip w config.json")
            {"token-utworz": token_utworz, "odbierz": odbierz, "harmonogram": harmonogram}[a.cmd](cfg, nipy[0])
    except KsefBlad as e:
        sys.exit(f"Błąd KSeF: {e}")


if __name__ == "__main__":
    main()
