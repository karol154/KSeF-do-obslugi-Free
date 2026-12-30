#!/usr/bin/env python3
"""konf_ksef – ustawienia ksef-app, wersja Free: jedna firma, tylko odbiór faktur (terminal albo Cockpit → Terminal).

Uruchomienie z menu:      sudo konf_ksef
Polecenia bez menu (np. do skryptów):
  konf_ksef lista
  konf_ksef firma-dodaj --nip 1234567890 --nazwa "Firma" [--adres1 ..] [--adres2 ..] [--cert-testowy]
  konf_ksef firma-wybierz --nip 1234567890          (gdy po pełnej wersji zostało kilka firm)
  konf_ksef token-ustaw --nip 1234567890            (token czytany ze zmiennej KSEF_TOKEN lub z klawiatury)
  konf_ksef certyfikat-ustaw --nip 1234567890 --crt plik.crt --klucz plik.key    (hasło do klucza: zmienna KSEF_HASLO_KLUCZA lub z klawiatury)
  konf_ksef logowanie --nip 1234567890 [--sposob token|certyfikat]    (czym program loguje się do KSeF; bez --sposob tylko sprawdza)
  konf_ksef harmonogram --odbior 09:00,15:00 [--srodowisko prod]
  konf_ksef eksport --plik /media/usb/ksef.konf     (hasło: zmienna KONF_KSEF_HASLO lub z klawiatury)
  konf_ksef import  --plik /media/usb/ksef.konf
  konf_ksef ustawienia-eksport --plik /media/usb/ksef_ustawienia.json    (ustawienia programu, bez firmy i tokena)
  konf_ksef ustawienia-import  --plik /media/usb/ksef_ustawienia.json [--zastosuj]   (bez --zastosuj: tylko podgląd)
  konf_ksef raport  [--miesiac 2026-12 | --rok 2026 | --od 2026-10-01 --do 2026-12-15 | --wszystko]
                    [--excel Excel_2] [--plik raport.xlsx] [--email | --csv]
  konf_ksef poczta  [--probna]                       (skrzynka do wysyłania raportów; hasło tylko z klawiatury)
  konf_ksef csv     [--separator ";"|","] [--kodowanie utf-8|windows-1250] [--bom tak|nie] [--przelicz]
  konf_ksef api                                      (JSON na stdin/stdout – używa go okno KSeF w Cockpicie)
"""
from __future__ import annotations

import argparse
import base64
import contextlib
import datetime as dt
import getpass
import itertools
import json
import logging
import os
import re
import shutil
import subprocess
import sys

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

import ksef_app as app
from ksef import ENVIRONMENTS, NAZWA, analizy, antyscam, arkusze, biala_lista, certyfikat, wykaz, nip as nipmod, oznaczenia, poczta, raport, raporty_auto, rozsylka, zestawy

KONFIG = os.path.join(app.BAZA, "config.json")
USB_PUNKT = "/mnt/konf_ksef_usb"
FORMAT = "konf_ksef-1"
GODZINA = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")


# ------------------------------------------------------------------ pomocnicze
def cfg_wczytaj():
    return app.wczytaj_config(KONFIG)


def cfg_zapisz(cfg):
    trwale = {k: cfg[k] for k in ("srodowisko", "firma_nip", "katalog_danych", "katalog_odebrane", "foldery", "pdf",
                                  "csv", "csv_separator", "csv_kodowanie", "csv_kolumny_dodatkowe", "csv_przecinek_dziesietny", "csv_bom",
                                  "strefa_czasowa", "harmonogram",
                                  "odbior_dni_wstecz") if k in cfg}
    for k in ("erp_konwerter", "erp_ustawienia"):     # konwertery z wersji do Free 1s i pełnej: tu nieużywane, wracają z tamtą wersją
        if k in cfg:
            trwale[k] = cfg[k]
    if "katalog_faktur" in cfg:         # folder pełnej wersji: tu nieużywany, po powrocie do niej musi być ten sam
        trwale["katalog_faktur"] = cfg["katalog_faktur"]
    dane = json.dumps(trwale, ensure_ascii=False, indent=2).encode("utf-8")
    if _PRZYW.get("ksef"):
        # config.json należy do root:ksef (640) – usługa go czyta, ale nie może zmienić
        with jako("root"):
            app.zapisz_plik(KONFIG, dane, 0o640)
            os.chown(KONFIG, 0, _PRZYW["ksef"][1])
    else:
        app.zapisz_plik(KONFIG, dane)


# ------------------------------------------------------------------ uprawnienia
# `sudo konf_ksef` startuje jako root, ale od razu przełącza efektywny UID na użytkownika usługi 'ksef':
# dane, tokeny, faktury i raporty powstają jako ksef. Root jest używany tylko do: montowania USB,
# systemctl (usługa ksef-harmonogram) i zapisu config.json. Pliki na nośniku / w katalogu wskazanym
# ręcznie są czytane i zapisywane z uprawnieniami osoby, która uruchomiła sudo (SUDO_UID) – grupa
# ksef-admin nie dostaje przez konf_ksef dostępu do plików, do których sama nie ma prawa.
_PRZYW: dict = {}


def _przelacz(uid, gid, grupy):
    os.seteuid(0)
    os.setegid(0)
    os.setgroups(grupy)
    os.setegid(gid)
    if uid:
        os.seteuid(uid)


def przywileje_start():
    if os.getuid() != 0 or os.geteuid() != 0 or _PRZYW or os.environ.get("KONF_KSEF_TEST") == "1":
        return                      # KONF_KSEF_TEST=1: testy na katalogach tymczasowych (sudo i tak czyści env)
    import pwd
    try:
        u = pwd.getpwnam("ksef")
    except KeyError:
        return                      # brak użytkownika usługi (np. testy) – działamy jako bieżący użytkownik
    ksef = (u.pw_uid, u.pw_gid, os.getgrouplist("ksef", u.pw_gid))
    su = os.environ.get("SUDO_UID")
    if su and su.isdigit() and su != "0":
        try:
            pw = pwd.getpwuid(int(su))
            osoba = (pw.pw_uid, pw.pw_gid, os.getgrouplist(pw.pw_name, pw.pw_gid))
        except KeyError:
            osoba = (int(su), int(os.environ.get("SUDO_GID", su)), [int(os.environ.get("SUDO_GID", su))])
    else:
        osoba = (0, 0, [0])
    _PRZYW.update(ksef=ksef, uzytkownik=osoba, root=(0, 0, [0]))
    os.umask(0o027)
    _przelacz(*ksef)


@contextlib.contextmanager
def jako(kto):
    """kto: 'root' | 'uzytkownik' (osoba wywołująca sudo) – na czas bloku, potem z powrotem 'ksef'."""
    if not _PRZYW:
        yield
        return
    _przelacz(*_PRZYW[kto])
    try:
        yield
    finally:
        _przelacz(*_PRZYW["ksef"])


def wlasciciel(*sciezki):
    """Uruchomione jako root bez przełączenia na ksef: pliki mają należeć do użytkownika usługi 'ksef'.
    Dowiązania symboliczne są pomijane (lchown) – nie da się nimi przejąć plików systemowych."""
    if os.geteuid() != 0:
        return
    try:
        import pwd
        u = pwd.getpwnam("ksef")
    except KeyError:
        return
    for s in sciezki:
        if not os.path.exists(s) or os.path.islink(s):
            continue
        for root, dirs, files in os.walk(s) if os.path.isdir(s) else [(os.path.dirname(s), [], [os.path.basename(s)])]:
            for n in ([root] if os.path.isdir(s) else []) + [os.path.join(root, f) for f in files]:
                if not os.path.islink(n):
                    os.lchown(n, u.pw_uid, -1)


def firmy(cfg) -> list[dict]:
    kat = os.path.join(app._abs(cfg, "katalog_danych"), "firmy")
    wynik = []                      # obsługiwana jest tylko "aktywna"; inne mogły zostać po pełnej wersji programu
    for nip in sorted(os.listdir(kat)) if os.path.isdir(kat) else []:
        k = os.path.join(kat, nip)
        f = app.czytaj_json(os.path.join(k, "firma.json"), {"nip": nip, "nazwa": "?"})
        tok = app.czytaj_json(os.path.join(k, "token.json"))
        f["token"] = "tak" if tok else "brak"
        f["certyfikat"] = "tak" if os.path.exists(os.path.join(k, "klucz.pem")) else "brak"
        f["certyfikat_ksef"] = certyfikat.opis(app.certyfikat_ksef(cfg, nip))
        f["logowanie"] = app.sposob_logowania(cfg, nip)
        f["aktywna"] = nip in app.lista_nip(cfg)
        wynik.append(f)
    return wynik


def pytaj(tekst, domyslnie=None, walidacja=None):
    while True:
        try:
            v = input(f"{tekst}{f' [{domyslnie}]' if domyslnie not in (None, '') else ''}: ").strip()
        except EOFError:
            print()
            raise KeyboardInterrupt
        v = v or (domyslnie if domyslnie is not None else "")
        blad = walidacja(v) if walidacja else None
        if not blad:
            return v
        print(f"  ! {blad}")


def tak(tekst, domyslnie=False):
    v = pytaj(f"{tekst} (t/n)", "t" if domyslnie else "n").lower()
    return v.startswith("t") or v.startswith("y")


def haslo(potwierdz=False):
    h = os.environ.get("KONF_KSEF_HASLO")
    if h:
        return h
    while True:
        h = getpass.getpass("Hasło do pliku konfiguracji (min. 8 znaków): ")
        if len(h) < 8:
            print("  ! za krótkie")
            continue
        if potwierdz and getpass.getpass("Powtórz hasło: ") != h:
            print("  ! hasła się różnią")
            continue
        return h


def _godziny(v):
    lista = [g.strip() for g in v.split(",") if g.strip()]
    if not all(GODZINA.match(g) for g in lista):
        return "podaj godziny HH:MM oddzielone przecinkami, np. 08:00,14:00"


# ------------------------------------------------------------------ firmy i tokeny
JEDNA_FIRMA = "Wersja Free obsługuje jedną firmę"


def moja_firma(cfg) -> str | None:
    """NIP obsługiwanej firmy albo None."""
    return next(iter(app.lista_nip(cfg)), None)


def firma_dodaj(cfg, nip, nazwa, adres1="", adres2="", cert_testowy=False):
    if not nipmod.czy_poprawny(nip):
        raise ValueError(f"Niepoprawny NIP: {nip}")
    if moja_firma(cfg) not in (None, nip):
        raise ValueError(f"{JEDNA_FIRMA}. Najpierw usuń firmę {moja_firma(cfg)}, jej faktury zostaną.")
    if cert_testowy and cfg["srodowisko"] != "test":
        raise ValueError("Certyfikat testowy działa tylko w środowisku testowym")
    k = app.kat_firmy(cfg, nip)
    dane = app.czytaj_json(os.path.join(k, "firma.json"), {})
    dane.update({"nip": nip, "nazwa": nazwa, "adres1": adres1 or dane.get("adres1", ""),
                 "adres2": adres2 or dane.get("adres2", ""), "zmieniono": dt.datetime.now().isoformat(timespec="seconds")})
    dane.setdefault("utworzono", dane["zmieniono"])
    if cert_testowy:
        from ksef import crypto
        key, cert = crypto.certyfikat_testowy_osoby(nip, "Jan", "Testowy")
        crypto.zapisz_klucz_i_cert(key, cert, k)
        dane["certyfikat_subject"] = cert.subject.rfc4514_string()
    app.zapisz_json(os.path.join(k, "firma.json"), dane)
    if not moja_firma(cfg):
        cfg["firma_nip"] = nip
        cfg_zapisz(cfg)
    wlasciciel(app._abs(cfg, "katalog_danych"))
    return dane


def firma_wybierz(cfg, nip):
    """Która z firm pozostałych po pełnej wersji ma działać. Lista w config.json zostaje cała, zmienia się tylko kolejność,
    więc po powrocie do pełnej wersji działają te same firmy co przedtem."""
    if not os.path.exists(os.path.join(app._abs(cfg, "katalog_danych"), "firmy", nip, "firma.json")):
        raise ValueError(f"Nie ma firmy o NIP {nip}")
    n = cfg.get("firma_nip")
    reszta = [x for x in (n if isinstance(n, list) else [n] if n else []) if x != nip]
    cfg["firma_nip"] = [nip, *reszta] if reszta else nip
    cfg_zapisz(cfg)


def firma_usun(cfg, nip):
    """Po usunięciu działającej firmy żadna inna nie zaczyna działać sama: trzeba ją dodać albo wybrać."""
    k = os.path.join(app._abs(cfg, "katalog_danych"), "firmy", nip)
    if os.path.isdir(k):
        shutil.rmtree(k)
    if nip == moja_firma(cfg):
        cfg["firma_nip"] = None
    elif isinstance(cfg.get("firma_nip"), list):
        l = [x for x in cfg["firma_nip"] if x != nip]
        cfg["firma_nip"] = l[0] if len(l) == 1 else l
    cfg_zapisz(cfg)


def token_ustaw(cfg, nip, token, opis="wprowadzony ręcznie"):
    token = token.strip()
    if len(token) < 20:
        raise ValueError("To nie wygląda na token KSeF (za krótki)")
    k = app.kat_firmy(cfg, nip)
    app.zapisz_json(os.path.join(k, "token.json"), {"token": token, "zrodlo": opis,
                                                    "utworzono": dt.datetime.now().isoformat(timespec="seconds")},
                    prywatny=True)
    wlasciciel(k)


def certyfikat_zapisz(cfg, nip, zapis: dict | None):
    p = certyfikat.sciezka(app.kat_firmy(cfg, nip), cfg["srodowisko"])
    if zapis:
        app.zapisz_json(p, zapis, prywatny=True)
        wlasciciel(app.kat_firmy(cfg, nip))
    elif os.path.exists(p):
        os.remove(p)


def certyfikat_ustaw(cfg, nip, crt: bytes, klucz: bytes, haslo_klucza=""):
    """Zapisuje certyfikat dopiero po udanym logowaniu i od tej chwili program go używa. Nieudana próba niczego nie zmienia,
    więc odbiór działa dalej na tokenie albo poprzednim certyfikacie."""
    c, k = certyfikat.odczytaj(crt, klucz, haslo_klucza, cfg["srodowisko"])
    zapis = {"certyfikat": c.decode("ascii"), "klucz": k.decode("ascii"), "uzywaj": True, "zapisano": dt.datetime.now().isoformat(timespec="seconds")}
    ok, opis = _proba(cfg, lambda kl: kl.zaloguj_certyfikatem(nip, *certyfikat.para(zapis)))
    if not ok:
        raise ValueError(f"Certyfikat nie został zapisany, bo logowanie do KSeF się nie udało. {opis}")
    certyfikat_zapisz(cfg, nip, zapis)


def logowanie_wybierz(cfg, nip, sposob):
    if sposob not in certyfikat.SPOSOBY:
        raise ValueError("Sposób logowania: token albo certyfikat")
    zapis = app.certyfikat_ksef(cfg, nip)
    if sposob == certyfikat.CERTYFIKAT and not zapis:
        raise ValueError("Najpierw dodaj certyfikat")
    if sposob == certyfikat.TOKEN and not os.path.exists(os.path.join(app.kat_firmy(cfg, nip), "token.json")):
        raise ValueError("Najpierw dodaj token")
    if zapis:
        certyfikat_zapisz(cfg, nip, {**zapis, "uzywaj": sposob == certyfikat.CERTYFIKAT})


def _proba(cfg, zaloguj) -> tuple[bool, str]:
    try:
        zaloguj(app.klient(cfg))
        return True, "logowanie działa"
    except Exception as e:  # noqa: BLE001
        return False, str(e)[:300]


def logowanie_sprawdz(cfg, nip) -> tuple[bool, str]:
    """Tym sposobem, którego używa odbiór faktur."""
    return _proba(cfg, lambda kl: app.zaloguj(cfg, kl, nip))


def token_sprawdz(cfg, nip) -> tuple[bool, str]:
    """Sam token, także gdy program loguje się certyfikatem."""
    tok = app.czytaj_json(os.path.join(app.kat_firmy(cfg, nip), "token.json"))
    return _proba(cfg, lambda kl: kl.zaloguj_tokenem(nip, tok["token"])) if tok else (False, "brak tokena")


# ------------------------------------------------------------------ eksport / import
def _klucz(h: str, sol: bytes) -> bytes:
    return Scrypt(salt=sol, length=32, n=2 ** 15, r=8, p=1).derive(h.encode())


def eksport_dane(cfg, h, z_kluczami=True) -> tuple[dict, dict]:
    """(zaszyfrowana treść pliku .konf, paczka przed szyfrowaniem). Szyfrowany (AES-256-GCM, klucz ze scrypt) plik z firmą, tokenem, certyfikatem i ustawieniami."""
    paczka = {"format": FORMAT, "utworzono": dt.datetime.now().isoformat(timespec="seconds"),
              "ustawienia": {k: cfg.get(k) for k in ("srodowisko", "harmonogram", "foldery", "pdf", "csv",
                                                     "csv_separator", "csv_kodowanie", "csv_kolumny_dodatkowe", "csv_przecinek_dziesietny", "csv_bom",
                                                     "odbior_dni_wstecz")},
              "firmy": [], "poczta": poczta_wczytaj(cfg), **rozsylka.do_kopii(sys.modules[__name__], cfg),
              "oznaczenia": oznaczenia.wczytaj(app._abs(cfg, "katalog_danych")), "antyscam": antyscam.wczytaj(app._abs(cfg, "katalog_danych")),
              "raport": raport_zestawy(cfg), "raporty_harmonogram": raporty_auto.pozycje(sys.modules[__name__], cfg)}
    for nip in app.lista_nip(cfg):
        k = app.kat_firmy(cfg, nip)
        wpis = {"firma": app.czytaj_json(os.path.join(k, "firma.json"), {}),
                "token": app.czytaj_json(os.path.join(k, "token.json"))}
        if z_kluczami:
            for n in ("certyfikat.pem", "klucz.pem"):
                if os.path.exists(os.path.join(k, n)):
                    wpis[n] = open(os.path.join(k, n), encoding="ascii").read()
            if c := app.certyfikat_ksef(cfg, nip):
                wpis["certyfikat_ksef"] = {**c, "srodowisko": cfg["srodowisko"]}
        paczka["firmy"].append(wpis)
    sol, nonce = os.urandom(16), os.urandom(12)
    szyfr = AESGCM(_klucz(h, sol)).encrypt(nonce, json.dumps(paczka, ensure_ascii=False).encode(), FORMAT.encode())
    plik_dane = {"format": FORMAT, "kdf": "scrypt-n32768-r8-p1", "szyfr": "AES-256-GCM",
                 "sol": base64.b64encode(sol).decode(), "nonce": base64.b64encode(nonce).decode(),
                 "dane": base64.b64encode(szyfr).decode()}
    return plik_dane, paczka


def eksport(cfg, plik, h, z_kluczami=True) -> dict:
    plik_dane, paczka = eksport_dane(cfg, h, z_kluczami)
    with jako("uzytkownik"), open(plik, "w", encoding="utf-8") as fh:
        json.dump(plik_dane, fh, indent=1)
    os.sync() if hasattr(os, "sync") else None
    return {"plik": plik, "firmy": len(paczka["firmy"]), "tokeny": sum(1 for x in paczka["firmy"] if x["token"])}


def odczytaj(plik, h) -> dict:
    with jako("uzytkownik"), open(plik, encoding="utf-8") as fh:
        p = json.load(fh)
    return odszyfruj(p, h)


def odszyfruj(p, h) -> dict:
    if not isinstance(p, dict) or p.get("format") != FORMAT:
        raise ValueError("To nie jest plik konfiguracji konf_ksef")
    try:
        surowe = AESGCM(_klucz(h, base64.b64decode(p["sol"]))).decrypt(
            base64.b64decode(p["nonce"]), base64.b64decode(p["dane"]), FORMAT.encode())
    except Exception:
        raise ValueError("Złe hasło albo uszkodzony plik") from None
    return json.loads(surowe)


def firma_z_kopii(cfg, paczka) -> dict | None:
    """Jedna firma, którą wolno wczytać z pliku .konf, albo ValueError ze zdaniem, co zrobić. Kopia z pełnej wersji
    może mieć kilka firm: wtedy brana jest tylko ta, która już jest ustawiona w programie."""
    wpisy, moja = paczka.get("firmy") or [], moja_firma(cfg)
    if any(not nipmod.czy_poprawny(str(x["firma"].get("nip"))) for x in wpisy):
        raise ValueError("W pliku jest firma z niepoprawnym NIP")
    if moja:
        w = next((x for x in wpisy if x["firma"]["nip"] == moja), None)
        if wpisy and not w:
            raise ValueError(f"{JEDNA_FIRMA}, a w pliku nie ma firmy {moja}, która jest teraz w programie. Najpierw ją usuń.")
        return w
    if len(wpisy) > 1:
        raise ValueError(f"{JEDNA_FIRMA}, a w pliku jest ich {len(wpisy)}. Najpierw dodaj w programie tę jedną, którą chcesz wczytać.")
    return wpisy[0] if wpisy else None


def importuj(cfg, paczka, nadpisz=True, ustawienia=True) -> dict:
    wynik = {"firmy": 0, "tokeny": 0, "certyfikaty": 0, "pominiete": 0}
    wpis = firma_z_kopii(cfg, paczka)
    ust = {k: v for k, v in (paczka.get("ustawienia") or {}).items() if v is not None and k in KLUCZE_USTAWIEN and k != "katalog_odebrane"}
    # token z pliku działa w środowisku, z którego pochodzi kopia, więc najpierw środowisko, potem token
    if ustawienia and ust:
        ustawienia_zastosuj(cfg, waliduj_ustawienia(ust)[0])
    if wpis:
        nip = wpis["firma"]["nip"]
        k = app.kat_firmy(cfg, nip)
        if os.path.exists(os.path.join(k, "firma.json")) and not nadpisz:
            wynik["pominiete"] += 1
        else:
            app.zapisz_json(os.path.join(k, "firma.json"), wpis["firma"])
            if wpis.get("token"):
                app.zapisz_json(os.path.join(k, "token.json"), wpis["token"], prywatny=True)
                wynik["tokeny"] += 1
            for n in ("certyfikat.pem", "klucz.pem"):
                if wpis.get(n):
                    with open(os.path.join(k, n), "w", encoding="ascii") as fh:
                        fh.write(wpis[n])
                    if n == "klucz.pem":
                        os.chmod(os.path.join(k, n), 0o600)
            c = wpis.get("certyfikat_ksef")
            if isinstance(c, dict) and c.get("srodowisko") in ENVIRONMENTS and certyfikat.poprawny(c):
                app.zapisz_json(certyfikat.sciezka(k, c["srodowisko"]), {x: v for x, v in c.items() if x != "srodowisko"}, prywatny=True)
                wynik["certyfikaty"] += 1
            wynik["firmy"] += 1
        if not moja_firma(cfg):
            cfg["firma_nip"] = nip
            cfg_zapisz(cfg)
    if ustawienia:
        # przed skrzynką: zapis skrzynki uruchomiłby przenoszenie odbiorców ze starych ustawień
        rozsylka.wczytaj_z_kopii(sys.modules[__name__], cfg, paczka)
        if paczka.get("poczta"):
            # odbieranie faktur z e-maila (pełna wersja) po wczytaniu kopii jest wyłączone: dwa komputery nie mogą czytać jednej skrzynki
            p = paczka["poczta"]
            poczta_zapisz(cfg, {**p, **({"odbior": {**p["odbior"], "wlaczony": False}} if p.get("odbior") else {})})
        if paczka.get("oznaczenia"):
            oznaczenia_zapisz(cfg, oznaczenia.polacz(oznaczenia.wczytaj(app._abs(cfg, "katalog_danych")), paczka["oznaczenia"]))
        if paczka.get("antyscam"):
            antyscam_zapisz(cfg, antyscam.polacz(antyscam.wczytaj(app._abs(cfg, "katalog_danych")), paczka["antyscam"]))
        if paczka.get("raport"):
            raport_zestawy_zapisz(cfg, paczka["raport"])
        if "raporty_harmonogram" in paczka:
            raporty_auto.wczytaj_z_kopii(sys.modules[__name__], cfg, paczka["raporty_harmonogram"])
    wlasciciel(app._abs(cfg, "katalog_danych"))
    return wynik


# ------------------------------------------------------------------ środowisko KSeF
# Faktury i postęp odbioru są osobne dla każdego środowiska: testowe faktury nie mogą się znaleźć w raportach obok
# prawdziwych, a pierwszy odbiór po przejściu na produkcję nie może zacząć od miejsca, w którym skończył test.
NA_SRODOWISKO = ("token.json", "stan.json")


def zmien_srodowisko(cfg, nowe):
    """ODEBRANE_ZAKUP obecnego środowiska -> ODEBRANE_ZAKUP_TEST / _DEMO / _PROD, a jeśli folder nowego środowiska
    już był, wraca pod zwykłą nazwę. Tak samo token i postęp odbioru. Nic nie jest kasowane. Zapisuje config.json."""
    if nowe not in ENVIRONMENTS:
        raise ValueError(f"środowisko: {', '.join(ENVIRONMENTS)}")
    stare = cfg["srodowisko"]
    if nowe == stare:
        return
    baza = os.path.join(app._abs(cfg, "katalog_odebrane"), cfg["foldery"]["zakup"])
    danych = os.path.join(app._abs(cfg, "katalog_danych"), "firmy")
    zamiany = [(f"{baza}_{stare.upper()}", baza, f"{baza}_{nowe.upper()}")]
    for nip in os.listdir(danych) if os.path.isdir(danych) else []:
        for n in NA_SRODOWISKO:
            p = os.path.join(danych, nip, n)
            zamiany.append((f"{p[:-5]}_{stare}.json", p, f"{p[:-5]}_{nowe}.json"))

    @app._pojedynczo
    def wykonaj(cfg):
        for odlozone, _, _ in zamiany:
            if os.path.isdir(odlozone) and not os.listdir(odlozone):
                os.rmdir(odlozone)
            if os.path.exists(odlozone) and os.path.isdir(odlozone):
                raise ValueError(f"Nie można zmienić środowiska: folder {os.path.basename(odlozone)} już istnieje. Zmień jego nazwę.")
        zrobione = []
        try:
            for odlozone, zwykly, przywracane in zamiany:
                for z, do in ((zwykly, odlozone), (przywracane, zwykly)):
                    if os.path.exists(z):
                        os.replace(z, do)
                        zrobione.append((z, do))
            cfg["srodowisko"] = nowe
            cfg_zapisz(cfg)
        except BaseException:
            cfg["srodowisko"] = stare
            for z, do in reversed(zrobione):
                os.replace(do, z)
            raise
        app.przygotuj_foldery(cfg)
    wykonaj(cfg)


# ------------------------------------------------------------------ ustawienia programu (menu 9)
# Czytelny plik JSON z samymi ustawieniami: harmonogram, środowisko, strefa czasowa, folder faktur i nazwy
# podkatalogów, PDF, CSV, zakres odbioru. Bez firmy, tokena, certyfikatu i katalogu danych (to menu 3/4),
# więc plik można bezpiecznie przenosić, porównywać i wersjonować.
FORMAT_USTAWIEN = "konf_ksef-ustawienia-1"
KLUCZE_USTAWIEN = ("srodowisko", "harmonogram", "strefa_czasowa", "katalog_odebrane", "foldery", "pdf", "csv",
                   "csv_separator", "csv_kodowanie", "csv_bom", "csv_przecinek_dziesietny", "csv_kolumny_dodatkowe",
                   "odbior_dni_wstecz")
FOLDERY_PELNE = ("zakup", "sprzedaz", "bufor", "bledy", "offline")       # nazwy z pełnej wersji są przechowywane, używana jest "zakup"
_LOGICZNE = ("pdf", "csv", "csv_bom", "csv_przecinek_dziesietny", "csv_kolumny_dodatkowe")


def ustawienia_dane(cfg) -> dict:
    return {"format": FORMAT_USTAWIEN, "utworzono": dt.datetime.now().isoformat(timespec="seconds"),
            "opis": "Ustawienia ksef-app (bez firmy i tokena). Wczytaj: konf_ksef -> 9 -> Import.",
            "ustawienia": {k: cfg.get(k) for k in KLUCZE_USTAWIEN if k in cfg}}


def ustawienia_eksport(cfg, plik) -> str:
    dane = ustawienia_dane(cfg)
    with jako("uzytkownik"), open(plik, "w", encoding="utf-8") as fh:
        json.dump(dane, fh, ensure_ascii=False, indent=2)
        fh.write("\n")
    os.sync() if hasattr(os, "sync") else None
    return plik


def waliduj_ustawienia(u) -> tuple[dict, list[str], list[str]]:
    """(poprawne ustawienia, błędy, ostrzeżenia). Błędny klucz nie jest wczytywany."""
    poprawne, bledy, ostrz = {}, [], []
    if not isinstance(u, dict):
        return {}, ["sekcja 'ustawienia' musi być obiektem JSON"], []
    for k, v in u.items():
        blad = None
        if k in ("erp_konwerter", "erp_ustawienia"):      # plik z wersji, która miała konwertery ERP
            continue
        if k not in KLUCZE_USTAWIEN:
            ostrz.append(f"{k}: nieznany klucz – pominięty" if k not in ("firma_nip", "katalog_danych")
                         else f"{k}: nie jest przenoszony w ustawieniach (firmy i dane prywatne: menu 3/4) – pominięty")
            continue
        if k == "srodowisko":
            blad = None if v in ENVIRONMENTS else f"dozwolone {', '.join(ENVIRONMENTS)}"
        elif k == "harmonogram":
            # "wysylka" bywa w plikach z pełnej wersji; tu nie ma czego wysyłać
            g = v.get("odbior", []) if isinstance(v, dict) and not set(v) - {"wysylka", "odbior"} else None
            if not isinstance(g, list) or not all(isinstance(x, str) and GODZINA.match(x) for x in g):
                blad = "odbior: lista godzin HH:MM, np. [\"09:00\", \"15:00\"]"
            else:
                v = {"odbior": sorted(set(g))}
        elif k == "strefa_czasowa":
            from zoneinfo import ZoneInfo
            try:
                ZoneInfo(v)
            except Exception:  # noqa: BLE001
                blad = "nieznana strefa czasowa (np. Europe/Warsaw)"
        elif k == "katalog_odebrane":
            blad = None if isinstance(v, str) and os.path.isabs(v) and ".." not in v.split("/") else "podaj pełną ścieżkę, np. /srv/ksef_odebrane"
            if not blad and not os.path.isdir(v):
                ostrz.append(f"katalog_odebrane: {v} nie istnieje – zostanie utworzony przy pierwszym zapisie faktur")
        elif k == "foldery":
            if not isinstance(v, dict):
                blad = "oczekiwano obiektu z nazwami podkatalogów"
            else:
                zle = [n for n in v if n not in FOLDERY_PELNE]
                zle_nazwy = [n for n, x in v.items() if not isinstance(x, str) or not re.fullmatch(r"[\w .-]+", x) or x in (".", "..")]
                if zle:
                    blad = f"nieznane foldery: {', '.join(zle)} (dozwolone {', '.join(FOLDERY_PELNE)})"
                elif zle_nazwy:
                    blad = f"niedozwolona nazwa podkatalogu: {', '.join(zle_nazwy)}"
                elif len(set(v.values())) != len(v):
                    blad = "dwa foldery mają tę samą nazwę"
        elif k in _LOGICZNE:
            blad = None if isinstance(v, bool) else "wartość true albo false"
        elif k == "csv_separator":
            blad = None if v in (";", ",") else "';' albo ','"
        elif k == "csv_kodowanie":
            blad = None if v in ("utf-8", "windows-1250") else "utf-8 albo windows-1250"
        elif k == "odbior_dni_wstecz":
            blad = None if isinstance(v, int) and not isinstance(v, bool) and 1 <= v <= 90 else "liczba dni 1–90"
        if blad:
            bledy.append(f"{k}: {blad}")
        else:
            poprawne[k] = v
    return poprawne, bledy, ostrz


def ustawienia_odczytaj(plik) -> tuple[dict, list[str], list[str], dict]:
    with jako("uzytkownik"), open(plik, encoding="utf-8-sig") as fh:
        return ustawienia_z_tresci(fh.read())


def ustawienia_z_tresci(tekst: str) -> tuple[dict, list[str], list[str], dict]:
    try:
        dane = json.loads(tekst)
    except json.JSONDecodeError as e:
        raise ValueError(f"Plik nie jest poprawnym JSON (wiersz {e.lineno}, kolumna {e.colno})") from None
    if not isinstance(dane, dict) or dane.get("format") != FORMAT_USTAWIEN:
        raise ValueError("To nie jest plik ustawień konf_ksef (brak \"format\": \"" + FORMAT_USTAWIEN + "\")")
    poprawne, bledy, ostrz = waliduj_ustawienia(dane.get("ustawienia"))
    return poprawne, bledy, ostrz, dane


def _krotko(v):
    t = json.dumps(v, ensure_ascii=False)
    return t if len(t) <= 70 else t[:67] + "..."


def ustawienia_zmiany(cfg, nowe) -> list[tuple[str, object, object]]:
    if "harmonogram" in nowe:           # godziny wysyłki z pełnej wersji zostają w pliku
        nowe = {**nowe, "harmonogram": {**cfg["harmonogram"], **nowe["harmonogram"]}}
    return [(k, cfg.get(k), v) for k, v in nowe.items() if cfg.get(k) != v]


def ustawienia_zastosuj(cfg, nowe) -> list[tuple]:
    zm = ustawienia_zmiany(cfg, nowe)
    if "srodowisko" in nowe:
        zmien_srodowisko(cfg, nowe["srodowisko"])
    for k, _, v in zm:
        cfg[k] = v
    if zm:
        cfg_zapisz(cfg)
    return zm


def menu_ustawienia(cfg):
    print("\n--- Import / eksport konfiguracji (ustawienia programu, bez firmy i tokena) ---")
    print("  1. Eksport ustawień do pliku (USB albo katalog)")
    print("  2. Import ustawień z pliku – z podglądem zmian")
    rodzaj = pytaj("Wybór", "1", lambda v: None if v in ("1", "2") else "wybierz 1 albo 2")
    katalog, n = wybierz_katalog("zapisu" if rodzaj == "1" else "odczytu")
    try:
        if rodzaj == "1":
            plik = ustawienia_eksport(cfg, os.path.join(katalog, pytaj("Nazwa pliku", f"ksef_ustawienia_{dt.datetime.now():%Y%m%d}.json")))
            print(f"Zapisano {plik} (zwykły plik JSON – można go otworzyć w Notatniku).")
            return
        with jako("uzytkownik"):
            pliki = sorted(f for f in os.listdir(katalog) if f.lower().endswith(".json"))
        for i, f in enumerate(pliki, 1):
            print(f"  {i}. {f}")
        w = pytaj("Plik (numer lub nazwa)", "1" if pliki else "")
        plik = os.path.join(katalog, pliki[int(w) - 1] if w.isdigit() and 1 <= int(w) <= len(pliki) else w)
        nowe, bledy, ostrz, dane = ustawienia_odczytaj(plik)
        print(f"Plik z {dane.get('utworzono', '?')}")
        for b in bledy:
            print(f"   ! błąd – nie zostanie wczytane: {b}")
        for o in ostrz:
            print(f"   uwaga: {o}")
        zm = ustawienia_zmiany(cfg, nowe)
        if not zm:
            print("Brak zmian – ustawienia są takie same.")
            return
        print("Zmiany:")
        for k, stare, nowe_v in zm:
            print(f"   {k}: {_krotko(stare)}  ->  {_krotko(nowe_v)}")
        if bledy and not tak("Wczytać tylko poprawne ustawienia?"):
            return
        if not tak("Zastosować zmiany?", True):
            return
        zm = ustawienia_zastosuj(cfg, nowe)
        print(f"Zapisano {len(zm)} zmian.")
        klucze = {k for k, *_ in zm}
        if klucze & {"csv_separator", "csv_kodowanie", "csv_bom", "csv_przecinek_dziesietny", "csv_kolumny_dodatkowe"} \
                and tak("Przeliczyć istniejące pliki CSV według nowych ustawień?"):
            print(f"Przeliczono {app.csv_uzupelnij(cfg, odswiez=True)} plików CSV.")
        if usluga() != "brak systemd" and tak("Zrestartować usługę ksef-harmonogram, by przyjęła zmiany?", True):
            print(usluga("restart"))
    finally:
        if n:
            odmontuj(n)


# ------------------------------------------------------------------ nośniki USB
def nosniki() -> list[dict]:
    """Partycje nośników wymiennych (USB) z systemem plików, wg lsblk."""
    try:
        out = subprocess.run(["lsblk", "-J", "-o", "NAME,PATH,RM,HOTPLUG,TRAN,MOUNTPOINT,LABEL,FSTYPE,SIZE"],
                             capture_output=True, text=True, check=True).stdout
    except (OSError, subprocess.CalledProcessError):
        return []
    wynik = []

    def przejdz(urz, usb=False):
        usb = usb or urz.get("tran") == "usb" or str(urz.get("rm")) in ("1", "True", "true") \
            or str(urz.get("hotplug")) in ("1", "True", "true")
        if usb and urz.get("fstype") and urz.get("fstype") not in ("swap", "crypto_LUKS"):
            wynik.append({"urzadzenie": urz.get("path") or "/dev/" + urz["name"], "etykieta": urz.get("label") or "",
                          "fs": urz.get("fstype"), "rozmiar": urz.get("size"), "punkt": urz.get("mountpoint")})
        for d in urz.get("children", []) or []:
            przejdz(d, usb)
    for u in json.loads(out).get("blockdevices", []):
        przejdz(u)
    return wynik


def zamontuj(n: dict) -> str:
    if n["punkt"]:
        return n["punkt"]
    if os.getuid() != 0:
        raise PermissionError("Montowanie wymaga uprawnień root – uruchom: sudo konf_ksef")
    opcje = []
    if n.get("fs") in ("vfat", "exfat", "ntfs", "ntfs3") and _PRZYW:
        # system plików bez uprawnień Unix: pliki należą do osoby uruchamiającej sudo, inni nie mają dostępu
        u, g, _ = _PRZYW["uzytkownik"]
        opcje = ["-o", f"uid={u},gid={g},umask=077,nosuid,nodev,noexec"]
    elif _PRZYW:
        opcje = ["-o", "nosuid,nodev,noexec"]
    with jako("root"):
        os.makedirs(USB_PUNKT, mode=0o755, exist_ok=True)
        subprocess.run(["mount", *opcje, n["urzadzenie"], USB_PUNKT], check=True)
    n["punkt"], n["zamontowany_przez_nas"] = USB_PUNKT, True
    return USB_PUNKT


def odmontuj(n: dict):
    if n.get("zamontowany_przez_nas"):
        with jako("root"):
            subprocess.run(["sync"])
            subprocess.run(["umount", n["punkt"]])
        print("Nośnik odmontowany – można go wyjąć.")


def wybierz_katalog(cel="zapisu") -> tuple[str, dict | None]:
    lista = nosniki()
    print(f"\nGdzie? (miejsce {cel})")
    for i, n in enumerate(lista, 1):
        print(f"  {i}. USB {n['urzadzenie']} {n['etykieta']} ({n['fs']}, {n['rozmiar']})"
              f"{' – zamontowany w ' + n['punkt'] if n['punkt'] else ''}")
    print(f"  {len(lista) + 1}. Podaj ścieżkę ręcznie")
    if not lista:
        print("  (nie wykryto nośnika USB)")
    w = pytaj("Wybór", str(len(lista) + 1 if not lista else 1))
    if w.isdigit() and 1 <= int(w) <= len(lista):
        n = lista[int(w) - 1]
        return zamontuj(n), n
    def _sprawdz(v):
        with jako("uzytkownik"):
            return None if os.path.isdir(v) else "katalog nie istnieje albo brak do niego dostępu"
    return pytaj("Katalog", os.getcwd(), _sprawdz), None


# ------------------------------------------------------------------ harmonogram i usługa
def ustaw_harmonogram(cfg, odbior=None, srodowisko=None):
    if srodowisko:
        zmien_srodowisko(cfg, srodowisko)
    if odbior is not None:
        cfg["harmonogram"]["odbior"] = sorted({g.strip() for g in odbior.split(",") if g.strip()})
    cfg_zapisz(cfg)


def usluga(akcja="status") -> str:
    if not shutil.which("systemctl"):
        return "brak systemd"
    if akcja == "status":
        with jako("root"):
            r = subprocess.run(["systemctl", "is-active", "ksef-harmonogram"], capture_output=True, text=True)
        stan = (r.stdout.strip().splitlines() or ["?"])[0]
        return {"active": "działa", "inactive": "zatrzymana", "failed": "BŁĄD", "activating": "uruchamia się"}.get(
            stan, "niedostępna" if not r.stdout.strip() else stan)
    with jako("root"):
        r = subprocess.run(["systemctl", akcja, "ksef-harmonogram"], capture_output=True, text=True)
    return "OK" if r.returncode == 0 else (r.stderr.strip() or f"kod {r.returncode}")


# ------------------------------------------------------------------ CSV
def ustaw_csv(cfg, separator=None, bom=None, przelicz=False, kodowanie=None):
    """separator ';' – kwoty z przecinkiem (polski Excel); ',' – kwoty z kropką (standard CSV, bez konfliktu)."""
    if separator is not None:
        if separator not in (";", ","):
            raise ValueError("separator CSV: ';' albo ','")
        cfg["csv_separator"] = separator
    if bom is not None:
        cfg["csv_bom"] = bool(bom)
    if kodowanie is not None:
        if kodowanie.lower() not in ("utf-8", "windows-1250"):
            raise ValueError("kodowanie CSV: utf-8 albo windows-1250")
        cfg["csv_kodowanie"] = kodowanie.lower()
    cfg_zapisz(cfg)
    n = app.csv_uzupelnij(cfg, odswiez=True) if przelicz else 0
    if przelicz:
        wlasciciel(app._abs(cfg, "katalog_odebrane"))
    return n


def opis_csv(cfg):
    sep = cfg.get("csv_separator", ";")
    dz = "przecinek" if sep == ";" and cfg.get("csv_przecinek_dziesietny", True) else "kropka"
    kod = cfg.get("csv_kodowanie", "utf-8")
    bom = (", BOM" if cfg.get("csv_bom", True) else ", bez BOM") if kod == "utf-8" else ""
    return f"separator '{sep}', kwoty: {dz}, {kod.upper()}{bom}"


# ------------------------------------------------------------------ raport
def oznaczenia_zapisz(cfg, ozn: dict):
    """Kategorie kosztów, 600 w katalogu danych."""
    _dane_zapisz(cfg, oznaczenia.PLIK, ozn)


def antyscam_zapisz(cfg, stan: dict):
    """Ustawienia filtra, znani dostawcy i sprawdzone faktury, 600 w katalogu danych."""
    for plik, dane in antyscam.pliki(stan).items():
        _dane_zapisz(cfg, plik, dane)


def _dane_zapisz(cfg, plik, ozn):
    p = os.path.join(app._abs(cfg, "katalog_danych"), plik)
    os.makedirs(os.path.dirname(p), mode=0o700, exist_ok=True)
    app.zapisz_json(p, ozn, prywatny=True)
    wlasciciel(p)


def raport_zestawy(cfg) -> dict:
    """Które zakładki ma Excel_1, Excel_2 i Excel_3, oraz progi alertów."""
    czytaj = lambda plik: app.czytaj_json(os.path.join(app._abs(cfg, "katalog_danych"), plik))
    zapisane, stare = czytaj(zestawy.PLIK), czytaj(zestawy.PLIK_PROGOW)
    progi = {x: stare[x] for x in ("dni", "spadek") if x in stare} if isinstance(stare, dict) else {}
    for u in (zapisane, progi):
        try:
            if u:
                return zestawy.sprawdz(u)
        except ValueError:                  # np. plik z innej wersji programu: raport ma wyjść mimo to
            pass
    return zestawy.sprawdz({})


def raport_zestawy_zapisz(cfg, u) -> dict:
    u = zestawy.sprawdz(u)
    _dane_zapisz(cfg, zestawy.PLIK, u)
    return u


def _dane_raportu(cfg, okres, do_filtra=False, stawki=False):
    return raport.zbierz(app._abs(cfg, "katalog_odebrane"), cfg["foldery"], app._abs(cfg, "katalog_danych"), okres, moja_firma(cfg), do_filtra, stawki)


def _plik_raportu(cfg, poczatek, okres, rozsz):
    kat = os.path.join(app._abs(cfg, "katalog_odebrane"), "RAPORTY")
    os.makedirs(kat, exist_ok=True)
    return os.path.join(kat, f"{poczatek}_{(okres or 'wszystko').replace('..', '_')}_{_teraz(cfg):%Y%m%d_%H%M}.{rozsz}")


def _biala_lista(cfg, faktury) -> dict:
    """Wynik z Wykazu podatników VAT; odpowiedzi z dzisiaj są w katalogu danych, więc kolejny raport nie pyta o to samo."""
    try:
        pamiec = app.czytaj_json(os.path.join(app._abs(cfg, "katalog_danych"), biala_lista.PLIK))
    except (OSError, ValueError):
        pamiec = None
    wynik = biala_lista.sprawdz(faktury, pamiec, cfg["srodowisko"], _teraz(cfg).date())
    try:
        _dane_zapisz(cfg, biala_lista.PLIK, wynik)
    except OSError as e:                    # np. brak miejsca: raport i tak ma wyjść
        logging.getLogger("ksef").warning("Nie zapisano odpowiedzi białej listy: %s", e)
    return wynik


def zrob_raport(cfg, okres: str | None, plik: str | None = None, excel: str | None = None) -> tuple[str, dict]:
    """excel: wersja raportu, czyli zestaw zakładek (Excel_1, Excel_2, Excel_3 albo zestawy.FILTR). Czytane są tylko faktury potrzebne w tych zakładkach."""
    okres, ust = analizy.okres_poprawny(okres), raport_zestawy(cfg)
    zakladki = zestawy.zakladki(ust, excel)
    dane = _dane_raportu(cfg, okres, stawki=bool({"Odebrane", "Stawki VAT"} & set(zakladki)))
    calosc = None
    if {antyscam.TYTUL, "Przelewy"} & set(zakladki):
        calosc = _dane_raportu(cfg, None, do_filtra=True)
        dane.update(historia=calosc["odebrane"], historia_uwaga=raport.uwagi(calosc), filtr_od=calosc["filtr_od"])
    if arkusze.Z_ARCHIWUM & set(zakladki):
        pelne = dane if not okres else calosc if calosc and not calosc["starsze"] else _dane_raportu(cfg, None)
        dane["archiwum"] = pelne["odebrane"]
    if biala_lista.TYTUL in zakladki:
        dane["biala_lista"] = _biala_lista(cfg, dane["odebrane"])
    plik = plik or _plik_raportu(cfg, f"raport_KSeF_{excel or zestawy.DOMYSLNA}", okres, "xlsx")
    raport.zapisz_xlsx(dane, plik, okres, next((f for f in firmy(cfg) if f["aktywna"]), None), cfg["srodowisko"], zakladki, ust)
    wlasciciel(os.path.dirname(plik))
    return plik, dane


def zrob_wykaz_csv(cfg, okres: str | None, plik: str | None = None) -> tuple[str, str]:
    """Wykaz odebranych faktur w jednym pliku CSV (separator i kodowanie z ustawień CSV). Zwraca (plik, opis dla użytkownika)."""
    okres = analizy.okres_poprawny(okres)
    dane = _dane_raportu(cfg, okres)
    wiersze = [f["csv"] for f in dane["odebrane"]]
    plik = plik or _plik_raportu(cfg, "wykaz_faktur_KSeF", okres, "csv")
    wykaz.zapisz_csv(wiersze, plik, **app._csv_opcje(cfg))
    wlasciciel(os.path.dirname(plik))
    opis = f"Faktur: {len(wiersze)}."
    for numery, co in zip(wykaz.niezgodne(wiersze), ("Bez kwot według stawek VAT, bo wystawca ich nie podał", "Suma stawek inna niż brutto na fakturze")):
        if numery:
            opis += f" {co}: {', '.join(numery[:5])}" + (f" i inne ({len(numery) - 5})" if len(numery) > 5 else "") + "."
    return plik, " ".join(x for x in (opis, raport.uwagi(dane)) if x)


# ------------------------------------------------------------------ raport e-mailem (na żądanie i automatycznie)
def _poczta_plik(cfg):
    return os.path.join(app._abs(cfg, "katalog_danych"), poczta.PLIK)


def poczta_wczytaj(cfg) -> dict | None:
    return app.czytaj_json(_poczta_plik(cfg))


def poczta_zapisz(cfg, u) -> dict:
    """Dane sprawdzone, plik 600 w katalogu danych (obok tokenów). Puste hasło = zostaje dotychczasowe.
    Pola "odbiorcy", "auto" i "od" należą do wersji do 1i: tutaj nic nie robią, ale zostają na wypadek powrotu."""
    rozsylka.odbiorcy(sys.modules[__name__], cfg)       # najpierw przeniesienie starych odbiorców raportu na listę
    stare = poczta_wczytaj(cfg) or {}
    nowe = poczta.sprawdz_ustawienia(u, stare)
    auto = poczta.sprawdz_auto(u.get("auto") or stare.get("auto") or {})
    # "od": automat liczy terminy dopiero od włączenia albo zmiany, więc zapis nigdy nie wysyła raportu od razu
    od = stare.get("od") if stare.get("auto") and auto == poczta.sprawdz_auto(stare["auto"]) else _teraz(cfg).isoformat(timespec="seconds")
    odbior = u.get("odbior") or stare.get("odbior")
    if odbior and stare and (nowe["login"], nowe["serwer"]) != (stare.get("login"), stare.get("serwer")):
        odbior = None                  # inna skrzynka: odbieranie faktur trzeba w niej włączyć od nowa
    u = {**nowe, "auto": auto, "od": od, **({"odbior": odbior} if odbior else {})}
    os.makedirs(app._abs(cfg, "katalog_danych"), mode=0o700, exist_ok=True)
    app.zapisz_json(_poczta_plik(cfg), u, prywatny=True)
    wlasciciel(_poczta_plik(cfg))
    return u


def poczta_usun(cfg):
    rozsylka.odbiorcy(sys.modules[__name__], cfg)       # jak w poczta_zapisz: lista odbiorców nie ginie razem ze skrzynką
    for p in (_poczta_plik(cfg), _poczta_stan_plik(cfg)):
        if os.path.exists(p):
            os.remove(p)


def _teraz(cfg) -> dt.datetime:
    from zoneinfo import ZoneInfo
    return dt.datetime.now(ZoneInfo(cfg["strefa_czasowa"])).replace(tzinfo=None)


def _poczta_stan_plik(cfg):
    return os.path.join(app._abs(cfg, "katalog_danych"), poczta.PLIK_STANU)


def _poczta_gotowa(cfg) -> dict:
    u = poczta_wczytaj(cfg)
    if not u:
        raise ValueError("Najpierw ustaw skrzynkę do wysyłania (okno programu, dział E-mail, albo: konf_ksef poczta)")
    return u


def poczta_probna(cfg) -> list[str]:
    """Na adres samej skrzynki: sprawdza ustawienia poczty, a nie listę odbiorców."""
    u = _poczta_gotowa(cfg)
    u = {**u, "odbiorcy": [u["adres"]]}
    poczta.wyslij(u, f"{NAZWA}: wiadomość próbna", "To jest wiadomość próbna z programu, który odbiera faktury z KSeF. Wysyłanie e-mailem działa.\n")
    return u["odbiorcy"]


def adresy_raportu(cfg, excel=None) -> list[str]:
    """Domyślnie dla wysyłki z ręki: kto ma na liście odbiorców tę wersję raportu, a bez takich osób adres samej skrzynki."""
    a = [o["adres"] for o in rozsylka.odbiorcy(sys.modules[__name__], cfg) if o["co"] != "faktury" and o["excel"] == zestawy.wersja(excel)]
    return list(dict.fromkeys(a))[:poczta.MAKS_ODBIORCOW] or [_poczta_gotowa(cfg)["adres"]]


def wyslij_wersje(cfg, okres: str | None) -> list[dict]:
    """Raport do wszystkich, którzy mają go na liście odbiorców, każdemu w jego wersji. Bez takich osób: Excel_1 na adres skrzynki."""
    uzywane = {o["excel"] for o in rozsylka.odbiorcy(sys.modules[__name__], cfg) if o["co"] != "faktury"}
    return [wyslij_raport(cfg, okres, {"excel": n}) for n in zestawy.DOMYSLNE if n in (uzywane or {zestawy.DOMYSLNA})]


def wyslij_raport(cfg, okres: str | None, zawartosc: dict | None = None, odbiorcy=None, faktury: list | None = None,
                  bez_raportu=False, po=None, pamiec: dict | None = None) -> dict:
    """Raport, raport z fakturami albo same faktury za okres (poczta.ZAWARTOSC), w razie potrzeby w kilku wiadomościach.
    zawartosc["excel"]: wersja raportu. odbiorcy: adresy (lista albo tekst z przecinkami), domyślnie adresy_raportu. faktury: gotowy wybór zamiast wszystkich z okresu.
    bez_raportu: raport z tego terminu już poszedł, zostały faktury. po(klucze faktur, czy był raport): po każdej wiadomości.
    pamiec: raporty zrobione przed chwilą, wspólne dla kilku odbiorców. Zwraca {"plik" (None bez raportu), "odbiorcy", "faktur", "maili"}."""
    u, okres = _poczta_gotowa(cfg), analizy.okres_poprawny(okres)
    excel_n = zestawy.wersja((zawartosc or {}).get("excel"))
    u = {**u, "odbiorcy": poczta.sprawdz_odbiorcow(adresy_raportu(cfg, excel_n) if odbiorcy is None else odbiorcy)}
    zaw, pamiec = poczta.sprawdz_zawartosc(zawartosc or {}), {} if pamiec is None else pamiec
    opis = (okres or "wszystkie dane").replace("..", " do ")
    srod = "" if cfg["srodowisko"] == "prod" else f"Środowisko KSeF: {cfg['srodowisko']}\n"
    ja = sys.modules[__name__]
    if faktury is None:
        faktury = [] if zaw["co"] == "raport" else rozsylka.faktury_okresu(ja, cfg, okres, zaw)
    plik, tresc, excel = None, "", []
    if zaw["co"] != "faktury" and not bez_raportu and (okres, excel_n) in pamiec:
        plik, tresc, excel, _ = pamiec[okres, excel_n]
    elif zaw["co"] != "faktury" and not bez_raportu:
        plik, d = zrob_raport(cfg, okres, excel=excel_n)
        zl = lambda v: f"{v:,.2f}".replace(",", " ").replace(".", ",")
        s = analizy.suma_pln(d["odebrane"])
        tresc = (f"Raport z faktur odebranych z KSeF, okres: {opis}\n{srod}"
                 f"\nFaktury odebrane: {len(d['odebrane'])}\nRazem brutto: {zl(s['brutto'])} PLN\nW tym VAT: {zl(s['vat'])} PLN\n"
                 + (f"Faktury w walucie bez kursu, nie wliczone: {s['bez_kursu']}\n" if s["bez_kursu"] else "")
                 + "\nSzczegóły są w załączonym pliku Excel.\n")
        with open(plik, "rb") as fh:
            excel = [(os.path.basename(plik), fh.read())]
        pamiec[okres, excel_n] = plik, tresc, excel, [f["numer_ksef"] for f in d["odebrane"]]
    raport_t, faktury_t = f"RAPORT KSeF {opis}", rozsylka.temat(_teraz(cfg))
    temat = {"raport": raport_t, "raport_faktury": f"{raport_t} i {faktury_t}", "faktury": faktury_t}[zaw["co"]]
    w = {"plik": plik, "odbiorcy": u["odbiorcy"], "faktur": 0, "maili": 0}
    paczki = rozsylka.paczki_z_raportem(ja, cfg, faktury, zaw, sum(len(x[1]) for x in excel))
    for lista, zal, klucze in itertools.chain(paczki, [("", [], [])]):
        if not (klucze or excel):                    # sam raport idzie, gdy nie zabrał się z fakturami
            break
        t = tresc or f"Faktury odebrane z KSeF, okres: {opis}\n{srod}"
        if lista:
            t += f"\nFaktury w załączniku ({len(klucze)}):\n{lista}\n"
        try:
            poczta.wyslij(u, temat + (f", część {w['maili'] + 1}" if w["maili"] else ""), t, excel + zal)
        except ValueError as e:
            raise ValueError(f"{e} Wcześniejsze części wyszły (wiadomości: {w['maili']}, faktur: {w['faktur']}), reszta nie." if w["maili"] else str(e)) from None
        if po:
            po(klucze, bool(excel))
        w["maili"], w["faktur"], tresc, excel = w["maili"] + 1, w["faktur"] + len(klucze), "", []
    return w


def menu_poczta(cfg):
    u = poczta_wczytaj(cfg) or {}
    print("\n--- E-mail: skrzynka do wysyłania ---")
    if u:
        print(f"  skrzynka: {u['adres']}   serwer: {u['serwer']}:{u['port']}\n  Odbiorców ustawia się w oknie programu, dział Faktury i raport.")
        w = pytaj("1. zmień  2. wyślij wiadomość próbną  3. usuń ustawienia  0. wróć", "0")
        if w == "2":
            print(f"Wysłano do: {', '.join(poczta_probna(cfg))}")
        elif w == "3" and tak("Usunąć skrzynkę i jej hasło z programu?"):
            poczta_usun(cfg)
            print("Usunięto.")
        if w != "1":
            return
    zly = lambda v: None if poczta.adres_ok(v) else "niepoprawny adres"
    n = {"adres": pytaj("Adres skrzynki, z której wychodzą raporty", u.get("adres"), zly)}
    d = next((x for x in poczta.DOSTAWCY.values() if n["adres"].lower().split("@")[1] in x["domeny"]), None)
    if d:
        print(f"  {d['nazwa']}: {d['pomoc']} {d.get('link', '')}".rstrip())
    zostaje = n["adres"] == u.get("adres")
    n["serwer"] = pytaj("Serwer SMTP", u.get("serwer") if zostaje else d and d["serwer"])
    n["port"] = pytaj("Port", u.get("port") if zostaje else d["port"] if d else 465)
    n["login"] = pytaj("Login", u.get("login") if zostaje else n["adres"])
    n["odbiorcy"] = u.get("odbiorcy") or n["adres"]
    n["haslo"] = getpass.getpass("Hasło do skrzynki" + (" (Enter = bez zmian)" if u else "") + ": ")
    poczta.sprawdz_haslo_gmail(n, u)
    poczta_zapisz(cfg, n)
    print("Zapisano.")
    if tak("Wysłać wiadomość próbną?", True):
        print(f"Wysłano do: {', '.join(poczta_probna(cfg))}")


# ------------------------------------------------------------------ menu
def _naglowek(cfg):
    print("\n" + "=" * 64)
    print(f" {NAZWA} – odbiór faktur z KSeF")
    print(f" środowisko: {cfg['srodowisko'].upper()}   usługa: {usluga()}   odbiór: {', '.join(cfg['harmonogram'].get('odbior', [])) or '-'}")
    print("=" * 64)


def certyfikat_z_plikow(cfg, nip, crt, klucz) -> str:
    with jako("uzytkownik"):
        with open(crt, "rb") as a, open(klucz, "rb") as b:
            dane = a.read(certyfikat.MAKS + 1), b.read(certyfikat.MAKS + 1)
    h = os.environ.get("KSEF_HASLO_KLUCZA")
    certyfikat_ustaw(cfg, nip, *dane, h if h is not None else getpass.getpass("Hasło do klucza (Enter, gdy bez hasła): "))
    return "Certyfikat zapisany, logowanie do KSeF działa. Program loguje się teraz certyfikatem."


def menu_firmy(cfg):
    while True:
        lista = firmy(cfg)
        moja = next((f for f in lista if f["aktywna"]), None)
        inne = [f for f in lista if not f["aktywna"]]
        print("\n--- Firma i token ---")
        print(f"  {moja['nip']}  {moja.get('nazwa', '')}" if moja else "  (nie ma jeszcze firmy)")
        if moja:
            c = moja["certyfikat_ksef"]
            print(f"  token: {moja['token']}   certyfikat: {f'ważny do ' + c['wazny_do'] if c else 'brak'}   program loguje się: {certyfikat.SPOSOBY.get(moja['logowanie'], '-')}")
        if inne:
            print("  Pozostałe po pełnej wersji, nieobsługiwane: " + ", ".join(f"{f['nip']} {f.get('nazwa', '')}" for f in inne))
        print("\n  d – dodaj / popraw firmę       t – wprowadź token KSeF       s – sprawdź logowanie")
        print("  c – dodaj certyfikat KSeF        l – wybierz: token czy certyfikat")
        print("  w – używaj innej z pozostałych  u – usuń firmę               0 – powrót")
        w = pytaj("Wybór", "0").lower()
        if w == "0":
            return
        try:
            if w == "d":
                nip = moja["nip"] if moja else pytaj("NIP", walidacja=lambda v: None if nipmod.czy_poprawny(v) else "niepoprawny NIP")
                stare = app.czytaj_json(os.path.join(app.kat_firmy(cfg, nip), "firma.json"), {})
                nazwa = pytaj("Nazwa", stare.get("nazwa"), lambda v: None if v else "wymagane")
                a1 = pytaj("Adres – ulica i numer", stare.get("adres1", ""))
                a2 = pytaj("Adres – kod i miejscowość", stare.get("adres2", ""))
                cert = cfg["srodowisko"] == "test" and tak("Utworzyć testowy certyfikat (tylko środowisko TEST)?", not stare)
                firma_dodaj(cfg, nip, nazwa, a1, a2, cert)
                print(f"Zapisano firmę {nip}.")
            elif w == "w" and inne:
                i = pytaj("Która: " + ", ".join(f"{i}. {f['nip']}" for i, f in enumerate(inne, 1)), "1",
                          lambda v: None if v.isdigit() and 1 <= int(v) <= len(inne) else "zły numer")
                firma_wybierz(cfg, inne[int(i) - 1]["nip"])
                print("Zmieniono. Uruchom ponownie usługę (menu 7).")
            elif w in ("t", "s", "u", "c", "l") and moja:
                nip = moja["nip"]
                if w == "t":
                    token_ustaw(cfg, nip, getpass.getpass("Wklej token KSeF (niewidoczny): "))
                    print("Token zapisany.")
                    if tak("Sprawdzić logowanie tym tokenem w KSeF teraz?", True):
                        print(token_sprawdz(cfg, nip)[1])
                elif w == "s":
                    ok, info = logowanie_sprawdz(cfg, nip)
                    print(("OK: " if ok else "BŁĄD: ") + info)
                elif w == "c":
                    print(certyfikat_z_plikow(cfg, nip, pytaj("Plik certyfikatu (.crt)"), pytaj("Plik klucza (.key)")))
                elif w == "l":
                    logowanie_wybierz(cfg, nip, pytaj("Logowanie (token/certyfikat)", moja["logowanie"], lambda v: None if v in certyfikat.SPOSOBY else "wpisz token albo certyfikat"))
                    print("Zapisano. " + logowanie_sprawdz(cfg, nip)[1])
                elif w == "u" and tak(f"Na pewno usunąć firmę {nip} wraz z tokenem i certyfikatem? Faktury zostaną."):
                    firma_usun(cfg, nip)
                    print("Usunięto.")
        except Exception as e:  # noqa: BLE001
            print(f"  ! {e}")


def menu_harmonogram(cfg):
    print("\n--- Czas odbioru faktur z KSeF ---")
    o = pytaj("Godziny odbioru (HH:MM, po przecinku)", ",".join(cfg["harmonogram"].get("odbior", [])), _godziny)
    s = pytaj(f"Środowisko ({'/'.join(ENVIRONMENTS)})", cfg["srodowisko"],
              lambda v: None if v in ENVIRONMENTS else "nieznane środowisko")
    if s != cfg["srodowisko"] and not tak(f"Zmienić środowisko na {s.upper()}? Obecne faktury trafią do folderu "
                                         f"{cfg['foldery']['zakup']}_{cfg['srodowisko'].upper()}, token trzeba będzie podać osobno."):
        s = None
    ustaw_harmonogram(cfg, o, s)
    print("Zapisano.")
    if usluga() != "brak systemd" and tak("Zrestartować usługę ksef-harmonogram, by przyjęła zmiany?", True):
        print(usluga("restart"))


def menu_eksport(cfg):
    katalog, n = wybierz_katalog("zapisu")
    try:
        plik = os.path.join(katalog, pytaj("Nazwa pliku", f"ksef_konfiguracja_{dt.datetime.now():%Y%m%d}.konf"))
        z_kl = tak("Dołączyć certyfikat i klucz prywatny?", True)
        r = eksport(cfg, plik, haslo(True), z_kl)
        print(f"Zapisano {r['plik']} (firma: {'tak' if r['firmy'] else 'brak'}, token: {'tak' if r['tokeny'] else 'brak'}), plik zaszyfrowany hasłem.")
    finally:
        if n:
            odmontuj(n)


def menu_import(cfg):
    katalog, n = wybierz_katalog("odczytu")
    try:
        with jako("uzytkownik"):
            pliki = sorted(f for f in os.listdir(katalog) if f.lower().endswith(".konf"))
        for i, f in enumerate(pliki, 1):
            print(f"  {i}. {f}")
        w = pytaj("Plik (numer lub nazwa)", "1" if pliki else "")
        plik = os.path.join(katalog, pliki[int(w) - 1] if w.isdigit() and 1 <= int(w) <= len(pliki) else w)
        p = odczytaj(plik, haslo())
        x = firma_z_kopii(cfg, p)
        print(f"Plik z {p['utworzono']}: " + (f"{x['firma'].get('nip')}  {x['firma'].get('nazwa')}  token: {'tak' if x.get('token') else 'brak'}" if x else "bez firmy"))
        if tak("Importować?", True):
            r = importuj(cfg, p, True, tak("Wczytać też ustawienia (godziny, środowisko, poczta)?", True))
            print(f"Zaimportowano firmę: {'tak' if r['firmy'] else 'nie'}, token: {'tak' if r['tokeny'] else 'nie'}.")
    finally:
        if n:
            odmontuj(n)


def menu_csv(cfg):
    print(f"\n--- Ustawienia CSV faktur zakupowych ---\n  obecnie: {opis_csv(cfg)}")
    print("  1. separator ';'  – kwoty z przecinkiem (1234,56), wygodne w polskim Excelu")
    print("  2. separator ','  – kwoty z kropką (1234.56), standard CSV dla programów i importu")
    w = pytaj("Wybór", "1" if cfg.get("csv_separator", ";") == ";" else "2",
              lambda v: None if v in ("1", "2") else "wybierz 1 albo 2")
    print("  Kodowanie: 1. UTF-8   2. Windows-1250 (starsze programy księgowe, bez BOM)")
    k = pytaj("Kodowanie", "2" if cfg.get("csv_kodowanie", "utf-8") == "windows-1250" else "1",
              lambda v: None if v in ("1", "2") else "wybierz 1 albo 2")
    kodowanie = "utf-8" if k == "1" else "windows-1250"
    bom = tak("Dodawać BOM (Excel rozpozna UTF-8 i polskie znaki)?", cfg.get("csv_bom", True)) if k == "1" else None
    przelicz = tak("Przeliczyć istniejące pliki CSV na nowe ustawienia?", True)
    n = ustaw_csv(cfg, ";" if w == "1" else ",", bom, przelicz, kodowanie)
    print(f"Zapisano: {opis_csv(cfg)}" + (f"; przeliczono {n} plików" if przelicz else ""))


def menu_raport(cfg):
    teraz = dt.date.today()
    print("\n--- Raport zbiorczy (Excel) ---\n  1. bieżący miesiąc  2. poprzedni miesiąc  3. wybrany miesiąc  4. cały rok  5. wszystko  6. od dnia do dnia")
    w = pytaj("Wybór", "1")
    if w == "1":
        okres = f"{teraz:%Y-%m}"
    elif w == "2":
        okres = f"{(teraz.replace(day=1) - dt.timedelta(days=1)):%Y-%m}"
    elif w == "3":
        okres = pytaj("Miesiąc RRRR-MM", f"{teraz:%Y-%m}", lambda v: None if re.fullmatch(r"\d{4}-\d{2}", v) else "format RRRR-MM")
    elif w == "4":
        okres = pytaj("Rok", f"{teraz:%Y}", lambda v: None if re.fullmatch(r"\d{4}", v) else "format RRRR")
    elif w == "6":
        dzien = lambda v: None if re.fullmatch(r"\d{4}-\d{2}-\d{2}", v) and analizy._data(v) else "format RRRR-MM-DD"
        od = pytaj("Od dnia", f"{teraz.replace(day=1)}", dzien)
        okres = f"{od}..{pytaj('Do dnia', f'{teraz}', lambda v: dzien(v) or (None if v >= od else 'wcześniej niż początek'))}"
    else:
        okres = None
    ust = raport_zestawy(cfg)["zestawy"]
    print("\n".join(f"  {i}. {n}: {', '.join(l)}" for i, (n, l) in enumerate(ust.items(), 1)))
    nr = pytaj("Wersja raportu (zakładki zmienia się w oknie programu)", "1", lambda v: None if v in ("1", "2", "3") else "wpisz 1, 2 albo 3")
    excel = list(ust)[int(nr) - 1]
    plik, d = zrob_raport(cfg, okres, excel=excel)
    print(f"Raport: {plik}\n  odebrane faktury: {len(d['odebrane'])}")
    if poczta_wczytaj(cfg) and tak("Wysłać raport e-mailem?"):
        print(f"Wysłano do: {', '.join(wyslij_raport(cfg, okres, {'excel': excel})['odbiorcy'])}")
    if tak("Skopiować raport na nośnik USB?"):
        katalog, n = wybierz_katalog("zapisu")
        try:
            dane = open(plik, "rb").read()          # raport czyta ksef, na nośnik zapisuje osoba z sudo
            with jako("uzytkownik"), open(os.path.join(katalog, os.path.basename(plik)), "wb") as fh:
                fh.write(dane)
            print(f"Skopiowano do {katalog}")
        finally:
            if n:
                odmontuj(n)


def menu():
    cfg = cfg_wczytaj()
    while True:
        _naglowek(cfg)
        print("  1. Firma i token")
        print("  2. Godziny odbioru i środowisko KSeF")
        print("  3. Eksport danych na nośnik (USB)")
        print("  4. Import danych z nośnika (USB)")
        print("  5. Raport zbiorczy Excel")
        print("  6. Odbierz teraz")
        print("  7. Usługa: restart / stop / start")
        print(f"  8. Ustawienia CSV ({opis_csv(cfg)})")
        print("  9. Import / eksport konfiguracji (ustawienia programu, plik JSON)")
        print(" 10. E-mail (wysyłanie raportów)")
        print("  0. Wyjście")
        w = pytaj("Wybór", "0")
        try:
            if w == "0":
                return
            {"1": menu_firmy, "2": menu_harmonogram, "3": menu_eksport, "4": menu_import, "5": menu_raport, "8": menu_csv,
             "9": menu_ustawienia, "10": menu_poczta}.get(
                w, lambda c: None)(cfg)
            if w == "6":
                for nip in app.lista_nip(cfg):
                    app.odbierz(cfg, nip)
                wlasciciel(app._abs(cfg, "katalog_odebrane"), app._abs(cfg, "katalog_danych"))
            elif w == "7":
                a = pytaj("restart / stop / start", "restart", lambda v: None if v in ("restart", "stop", "start") else "?")
                print(usluga(a))
        except KeyboardInterrupt:
            print("\n(przerwano)")
        except Exception as e:  # noqa: BLE001 – menu ma działać dalej
            print(f"  ! Błąd: {e}")


# ------------------------------------------------------------------ CLI
def main(argv=None):
    global KONFIG
    p = argparse.ArgumentParser(prog="konf_ksef", description="Konfiguracja ksef-app")
    p.add_argument("--config", default=KONFIG)
    sp = p.add_subparsers(dest="cmd")
    sp.add_parser("lista")
    f = sp.add_parser("firma-dodaj")
    f.add_argument("--nip", required=True); f.add_argument("--nazwa", required=True)
    f.add_argument("--adres1", default=""); f.add_argument("--adres2", default="")
    f.add_argument("--cert-testowy", action="store_true")
    fw = sp.add_parser("firma-wybierz", help="która z firm pozostałych po pełnej wersji ma działać"); fw.add_argument("--nip", required=True)
    t = sp.add_parser("token-ustaw"); t.add_argument("--nip", required=True)
    ck = sp.add_parser("certyfikat-ustaw", help="certyfikat KSeF do logowania")
    ck.add_argument("--nip", required=True); ck.add_argument("--crt", required=True); ck.add_argument("--klucz", required=True)
    lo = sp.add_parser("logowanie", help="token czy certyfikat"); lo.add_argument("--nip", required=True); lo.add_argument("--sposob", choices=list(certyfikat.SPOSOBY))
    h = sp.add_parser("harmonogram")
    h.add_argument("--odbior"); h.add_argument("--srodowisko")
    e = sp.add_parser("eksport"); e.add_argument("--plik", required=True); e.add_argument("--bez-kluczy", action="store_true")
    i = sp.add_parser("import"); i.add_argument("--plik", required=True); i.add_argument("--bez-ustawien", action="store_true")
    ue = sp.add_parser("ustawienia-eksport", help="ustawienia programu do pliku JSON (bez firmy i tokena)")
    ue.add_argument("--plik", required=True)
    ui = sp.add_parser("ustawienia-import", help="ustawienia programu z pliku JSON (bez --zastosuj: podgląd)")
    ui.add_argument("--plik", required=True); ui.add_argument("--zastosuj", action="store_true")
    ui.add_argument("--tylko-poprawne", action="store_true")
    c = sp.add_parser("csv", help="ustawienia CSV")
    c.add_argument("--separator", choices=[";", ","]); c.add_argument("--bom", choices=["tak", "nie"])
    c.add_argument("--kodowanie", choices=["utf-8", "windows-1250"])
    c.add_argument("--przelicz", action="store_true", help="przelicz istniejące pliki CSV")
    sp.add_parser("api", help="jedno żądanie JSON na stdin, odpowiedź JSON na stdout (okno programu w Cockpicie)")
    r = sp.add_parser("raport")
    g = r.add_mutually_exclusive_group()
    g.add_argument("--miesiac"); g.add_argument("--rok"); g.add_argument("--wszystko", action="store_true")
    r.add_argument("--od", metavar="RRRR-MM-DD"); r.add_argument("--do", metavar="RRRR-MM-DD")
    r.add_argument("--plik")
    r.add_argument("--excel", choices=list(zestawy.DOMYSLNE), help="wersja raportu, czyli zestaw zakładek z okna programu (domyślnie Excel_1; z --email: każdemu jego wersja)")
    r.add_argument("--csv", action="store_true", help="wykaz faktur w CSV zamiast raportu Excel")
    r.add_argument("--email", action="store_true", help="wyślij raport do osób, które mają go na liście odbiorców (bez nich: na adres skrzynki)")
    po = sp.add_parser("poczta", help="skrzynka do wysyłania raportów")
    po.add_argument("--probna", action="store_true", help="wyślij wiadomość próbną")
    a = p.parse_args(argv)
    KONFIG = a.config
    przywileje_start()
    if a.cmd == "api":
        from ksef import okno
        return okno.main(sys.modules[__name__])
    if not a.cmd:
        try:
            return menu()
        except KeyboardInterrupt:
            print()
            return
    cfg = cfg_wczytaj()
    try:
        if a.cmd == "lista":
            for x in firmy(cfg):
                print(f"{x['nip']}\t{x.get('nazwa', '')}\ttoken={x['token']}\tcert={x['certyfikat']}\tlogowanie={x['logowanie'] or 'brak'}\taktywna={x['aktywna']}")
            print(f"srodowisko={cfg['srodowisko']} odbior={cfg['harmonogram']['odbior']}")
        elif a.cmd == "firma-dodaj":
            firma_dodaj(cfg, a.nip, a.nazwa, a.adres1, a.adres2, a.cert_testowy)
            print(f"Zapisano firmę {a.nip}")
        elif a.cmd == "firma-wybierz":
            firma_wybierz(cfg, a.nip)
            print(f"Działa firma {a.nip} (zrestartuj usługę: konf_ksef -> 7)")
        elif a.cmd == "token-ustaw":
            token_ustaw(cfg, a.nip, os.environ.get("KSEF_TOKEN") or getpass.getpass("Token KSeF: "))
            print("Token zapisany")
        elif a.cmd == "certyfikat-ustaw":
            print(certyfikat_z_plikow(cfg, a.nip, a.crt, a.klucz))
        elif a.cmd == "logowanie":
            if a.sposob:
                logowanie_wybierz(cfg, a.nip, a.sposob)
            ok, info = logowanie_sprawdz(cfg, a.nip)
            print(f"{certyfikat.SPOSOBY.get(app.sposob_logowania(cfg, a.nip), 'brak')}: {info}")
            sys.exit(not ok)
        elif a.cmd == "harmonogram":
            if a.odbior is not None and _godziny(a.odbior):
                sys.exit(_godziny(a.odbior))
            ustaw_harmonogram(cfg, a.odbior, a.srodowisko)
            print(f"odbior={cfg['harmonogram']['odbior']} srodowisko={cfg['srodowisko']}")
        elif a.cmd == "eksport":
            r = eksport(cfg, a.plik, haslo(True), not a.bez_kluczy)
            print(f"Zapisano {r['plik']}: firm {r['firmy']}, tokenów {r['tokeny']}")
        elif a.cmd == "import":
            r = importuj(cfg, odczytaj(a.plik, haslo()), True, not a.bez_ustawien)
            print(f"Zaimportowano firm {r['firmy']}, tokenów {r['tokeny']}")
        elif a.cmd == "ustawienia-eksport":
            print(f"Zapisano {ustawienia_eksport(cfg, a.plik)}")
        elif a.cmd == "ustawienia-import":
            nowe, bledy, ostrz, _ = ustawienia_odczytaj(a.plik)
            for b in bledy:
                print(f"  ! błąd: {b}", file=sys.stderr)
            for o in ostrz:
                print(f"  uwaga: {o}")
            zm = ustawienia_zmiany(cfg, nowe)
            for k, stare, nv in zm:
                print(f"  {k}: {_krotko(stare)} -> {_krotko(nv)}")
            if not zm:
                print("Brak zmian")
            elif not a.zastosuj:
                print("Podgląd – nic nie zmieniono (dodaj --zastosuj)")
            elif bledy and not a.tylko_poprawne:
                sys.exit(f"Błąd: {len(bledy)} błędnych ustawień – nic nie zmieniono (popraw plik albo dodaj --tylko-poprawne)")
            else:
                print(f"Zapisano {len(ustawienia_zastosuj(cfg, nowe))} zmian (zrestartuj usługę: konf_ksef -> 7)")
        elif a.cmd == "csv":
            n = ustaw_csv(cfg, a.separator, None if a.bom is None else a.bom == "tak", a.przelicz, a.kodowanie)
            print(f"CSV: {opis_csv(cfg)}" + (f"; przeliczono {n} plików" if a.przelicz else ""))
        elif a.cmd == "raport":
            okres = None if a.wszystko else (a.miesiac or a.rok or f"{dt.date.today():%Y-%m}")
            if a.od or a.do:
                if not (a.od and a.do) or a.wszystko or a.miesiac or a.rok:
                    raise ValueError("--od i --do podaj razem, bez innego okresu")
                okres = f"{a.od}..{a.do}"
            if a.csv:
                if a.email:
                    raise ValueError("--csv i --email nie działają razem")
                plik, opis = zrob_wykaz_csv(cfg, okres, a.plik)
                print(f"Wykaz: {plik}\n{opis}")
                return
            if a.email and a.plik:
                raise ValueError("--plik i --email nie działają razem")
            if a.email:
                for w in [wyslij_raport(cfg, okres, {"excel": a.excel})] if a.excel else wyslij_wersje(cfg, okres):
                    print(f"Raport: {w['plik']}\nWysłano do: {', '.join(w['odbiorcy'])}")
                return
            plik, d = zrob_raport(cfg, okres, a.plik, a.excel)
            print(f"Raport: {plik} (odebrane faktury: {len(d['odebrane'])})")
        elif a.cmd == "poczta":
            if a.probna:
                print(f"Wysłano do: {', '.join(poczta_probna(cfg))}")
            else:
                menu_poczta(cfg)
    except ValueError as e:
        sys.exit(f"Błąd: {e}")


if __name__ == "__main__":
    main()
