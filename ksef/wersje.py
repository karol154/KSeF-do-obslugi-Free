#!/usr/bin/python3
"""Wersje programu na serwerze: zapisywanie poprzednich i powrót do nich.

install.sh kopiuje ten plik jako /usr/local/sbin/ksef-wersja. Działa samodzielnie (tylko biblioteka standardowa) i poza
katalogiem programu, więc jest dostępny także po powrocie do wersji, która jeszcze nie znała numerów.

    ksef-wersja                     lista wersji
    ksef-wersja free-1              powrót do wersji Free_1 (albo przejście do nowszej, już zapisanej)
    ksef-wersja free-1 --ustawienia       jak wyżej, z ustawieniami programu z chwili, gdy ta wersja przestała działać
    ksef-wersja 8                   powrót do pełnej wersji programu numer 8, jeśli była tu przed wersją Free

Przed każdą aktualizacją i każdym powrotem działająca wersja trafia do /opt/ksef-wersje/<oznaczenie>: program/ i config.json.
Firm, tokenów i faktur powrót nie kasuje. Numer to __version__ w ksef/__init__.py, opisy zmian są w ZMIANY.md.
"""
from __future__ import annotations

import argparse
import contextlib
import datetime as dt
import fcntl
import json
import os
import re
import shutil
import subprocess
import sys

APP = "/opt/ksef-app"
ODEBRANE = "/srv/ksef_odebrane"
PELNA_FAKTURY = "/srv/ksef_faktury"     # główny folder pełnej wersji
ARCHIWUM = "/opt/ksef-wersje"
BLOKADA = "/run/ksef-wersja.lock"
LOG = "/var/log/ksef-aktualizacja.log"
CZESCI = ("ksef", "deploy", "ksef_app.py", "konf_ksef.py", "requirements.txt", "README.md", "WDROZENIE.md", "ZMIANY.md")
ILE = 30                    # tyle zapisanych wersji zostaje na serwerze (jedna zajmuje ok. 1 MB)
# powrót z --ustawienia ich nie cofa: firmy i środowisko decydują, co i dokąd zostanie wysłane, a ścieżki są też w usłudze i Sambie
NIE_COFAJ = ("firma_nip", "srodowisko", "katalog_danych", "katalog_faktur", "katalog_odebrane", "foldery")


class Blad(Exception):
    """Błąd opisany zdaniem dla człowieka."""


def numer(kat: str) -> str | None:
    """Oznaczenie wersji programu w katalogu: "darmowa-1a" (dla ludzi: Free_1a, zob. nazwa) albo sama liczba, gdy to pełna wersja programu.
    Programy sprzed numeracji miały zawsze "1.0.0" i są pełną wersją 1."""
    try:
        with open(os.path.join(kat, "ksef", "__init__.py"), encoding="utf-8") as fh:
            m = re.search(r'^__version__ = "(?:(Darmowa \d+[a-z]?)|(\d+)(?:\.0\.0)?)"', fh.read(), re.M)
    except OSError:
        return None
    return (oznaczenie(m[1]) if m[1] else m[2]) if m else None


def oznaczenie(nazwa: str) -> str:
    """"Darmowa 1a", "Free 1a", "KSeFka Free_1a" i "free-1a" to ta sama wersja: darmowa-1a."""
    return re.sub("^(ksefka-)?free-", "darmowa-", re.sub("[ _]+", "-", nazwa.strip().lower()))


def pelna(n: str) -> bool:
    return n.isdigit()


def nazwa(n: str) -> str:
    return f"{n} (pełna)" if pelna(n) else n.replace("darmowa-", "Free_")


def skrot(n: str) -> str:
    """Oznaczenie do wpisania w poleceniu ksef-wersja."""
    return n.replace("darmowa-", "free-")


def _kolejnosc(n: str):
    m = re.fullmatch(r"(?:(darmowa)-)?(\d+)([a-z]?)", n)
    return bool(m[1]), int(m[2]), m[3]


def zmiany(kat: str) -> dict[str, dict]:
    """ZMIANY.md: nagłówki "## Darmowa 1a (RRRR-MM-DD)" albo, w pełnej wersji, "## Wersja N (...)"; pod nimi punkty "- ..."."""
    wynik: dict[str, dict] = {}
    try:
        with open(os.path.join(kat, "ZMIANY.md"), encoding="utf-8") as fh:
            wiersze = fh.read().splitlines()
    except OSError:
        return wynik
    w = None
    for l in wiersze:
        if m := re.fullmatch(r"## (?:(Darmowa \d+[a-z]?)|Wersja (\d+)) \((\d{4}-\d\d-\d\d)\)", l.strip()):
            w = wynik.setdefault(oznaczenie(m[1]) if m[1] else m[2], {"data": m[3], "opis": []})
        elif w and l.startswith("- "):
            w["opis"].append(l[2:].strip())
        elif w and w["opis"] and l.startswith("  "):
            w["opis"][-1] += " " + l.strip()
    return wynik


def _katalog(n: str) -> str:
    return os.path.join(ARCHIWUM, n)


def zapisane() -> list[str]:
    """Od najnowszej: najpierw Free, potem pełne."""
    if not os.path.isdir(ARCHIWUM):
        return []
    return sorted((x for x in os.listdir(ARCHIWUM) if re.fullmatch(r"(darmowa-)?\d+[a-z]?", x) and numer(os.path.join(ARCHIWUM, x, "program")) == x),
                  key=_kolejnosc, reverse=True)


def lista() -> list[dict]:
    """Znane wersje od najnowszej; dostepna = można do niej wrócić na tym serwerze. Z pełnych tylko te zapisane na serwerze."""
    jest, teraz = zapisane(), numer(APP)
    opisy: dict[str, dict] = {}
    for kat in (*(os.path.join(_katalog(n), "program") for n in reversed(jest)), APP):
        opisy.update({n: o for n, o in zmiany(kat).items() if not pelna(n) or n in jest or n == teraz})
    wynik = []
    for n in sorted({*jest, *opisy, *([teraz] if teraz else [])}, key=_kolejnosc, reverse=True):
        o = opisy.get(n, {"data": "", "opis": []})
        wynik.append({"id": n, "nazwa": nazwa(n), "pelna": pelna(n), **o, "obecna": n == teraz, "dostepna": n in jest and n != teraz})
    return wynik


def zapisz() -> str | None:
    """Zapisuje działający program i jego config.json. Kopia powstaje obok i dopiero cała zastępuje starszą."""
    n = numer(APP)
    if n is None:
        return None
    os.makedirs(ARCHIWUM, exist_ok=True)
    os.chmod(ARCHIWUM, 0o755)
    nowy = os.path.join(ARCHIWUM, f".{n}.nowy")
    shutil.rmtree(nowy, ignore_errors=True)
    os.makedirs(os.path.join(nowy, "program"))
    for c in CZESCI:
        z, do = os.path.join(APP, c), os.path.join(nowy, "program", c)
        if os.path.isdir(z):
            shutil.copytree(z, do, ignore=shutil.ignore_patterns("__pycache__"))
        elif os.path.exists(z):
            shutil.copy2(z, do)
    # install.sh kopiuje config.json tylko przy pierwszej instalacji, ale musi go mieć w katalogu źródłowym
    if os.path.exists(os.path.join(APP, "config.json")):
        do = os.path.join(nowy, "config.json")
        with open(os.path.join(APP, "config.json"), "rb") as fh, open(os.open(do, os.O_WRONLY | os.O_CREAT, 0o600), "wb") as cel:
            cel.write(fh.read())
    os.sync()
    shutil.rmtree(_katalog(n), ignore_errors=True)
    os.rename(nowy, _katalog(n))
    for stara in [x for x in zapisane() if not pelna(x)][ILE:]:         # pełna wersja zostaje, bo może być potrzebna po długim czasie
        shutil.rmtree(_katalog(stara), ignore_errors=True)
    return n


def _zapisz_config(dane: bytes):
    """Podmiana bez zmiany właściciela i praw (root:ksef 640)."""
    p = os.path.join(APP, "config.json")
    s = os.stat(p)
    with open(os.open(p + ".nowy", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "wb") as fh:
        fh.write(dane)
        os.fchown(fh.fileno(), s.st_uid, s.st_gid)
        os.fchmod(fh.fileno(), s.st_mode & 0o777)
        os.fsync(fh.fileno())
    os.replace(p + ".nowy", p)


def _config_wersji(n: str) -> bytes:
    """Ustawienia zapisane z wersją n, ale firmy, środowisko i ścieżki zostają obecne."""
    try:
        with open(os.path.join(_katalog(n), "config.json"), encoding="utf-8") as fh:
            stare = json.load(fh)
        with open(os.path.join(APP, "config.json"), encoding="utf-8") as fh:
            obecne = json.load(fh)
    except (OSError, ValueError) as e:
        raise Blad(f"Nie można odczytać ustawień wersji {nazwa(n)}: {e}") from None
    for k in NIE_COFAJ:
        stare.pop(k, None)
        if k in obecne:
            stare[k] = obecne[k]
    return json.dumps(stare, ensure_ascii=False, indent=2).encode()


def _instaluj(n: str) -> bool:
    zrodlo = os.path.join(_katalog(n), "program")
    env = {"PATH": "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin", "LANG": "C.UTF-8", "HOME": "/root",
           "KSEF_BEZ_APT": "1", "KSEF_BEZ_ZAPISU": "1"}
    # kilka zmian wersji pod rząd: systemd nie może uznać ponownych uruchomień usługi za awarię (start-limit-hit)
    subprocess.run(["systemctl", "reset-failed", "ksef-harmonogram"], capture_output=True)
    with open(LOG, "ab") as log:
        log.write(f"\n===== {dt.datetime.now():%F %T} przejście do wersji {nazwa(n)} =====\n".encode())
        log.flush()
        if subprocess.run(["bash", os.path.join(zrodlo, "deploy", "install.sh")], stdin=subprocess.DEVNULL, stdout=log,
                          stderr=subprocess.STDOUT, env=env, cwd="/").returncode:
            return False
    # pliki, których ta wersja nie miała (starszy install.sh tylko dogrywa swoje)
    for c in CZESCI:
        z, w = os.path.join(zrodlo, c), os.path.join(APP, c)
        if not os.path.exists(z) and os.path.exists(w):
            shutil.rmtree(w) if os.path.isdir(w) else os.remove(w)
        elif os.path.isdir(z):
            for kat, _, pliki in os.walk(w, topdown=False):
                wzor = os.path.join(z, os.path.relpath(kat, w))
                for p in pliki:
                    if not os.path.exists(os.path.join(wzor, p)):
                        os.remove(os.path.join(kat, p))
                if not os.path.isdir(wzor):
                    shutil.rmtree(kat, ignore_errors=True)
    return True


def _config(p: str) -> dict:
    try:
        with open(p, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError) as e:
        raise Blad(f"Nie można odczytać ustawień {p}: {e}") from None


def _przed_pelna(n: str):
    """Pełna wersja wysyła faktury. Nie może zacząć tego robić w innym środowisku niż to, w którym działała: próbne faktury
    czekające w jej folderze poszłyby wtedy jako prawdziwe."""
    bylo = _config(os.path.join(_katalog(n), "config.json")).get("srodowisko", "test")
    jest = _config(os.path.join(APP, "config.json")).get("srodowisko", "prod")
    if bylo != jest:
        raise Blad(f"Pełna wersja pracowała w środowisku {bylo}, a teraz ustawione jest {jest}. Pełna wersja wysyła faktury, więc "
                   f"najpierw zmień środowisko na {bylo} (dział Usługa i środowisko), a potem wróć do niej.")


def _oddaj_odebrane():
    """Faktury odebrane przez wersję Free dogrywane do folderu pełnej wersji: ona uzna je za pobrane, więc sama ich nie ściągnie."""
    cfg = _config(os.path.join(APP, "config.json"))
    folder = (cfg.get("foldery") or {}).get("zakup", "ODEBRANE_ZAKUP")
    z, do = os.path.join(cfg.get("katalog_odebrane") or ODEBRANE, folder), os.path.join(cfg.get("katalog_faktur") or PELNA_FAKTURY, folder)
    if not os.path.isdir(z):
        return
    os.makedirs(do, exist_ok=True)
    r = subprocess.run(["cp", "-a", "--update=none", z + "/.", do + "/"], capture_output=True, text=True)
    if r.returncode:
        raise Blad(f"Nie udało się dograć odebranych faktur do {do}: {r.stderr.strip()[:300]}")


def _dysk_podlaczony() -> bool:
    try:
        with open("/etc/fstab", encoding="utf-8", errors="replace") as fh:
            osobny = any(w.split()[1:2] == [ODEBRANE] for w in fh if not w.lstrip().startswith("#"))
    except OSError:
        return True
    return not osobny or os.path.ismount(ODEBRANE)


def wroc(n: str, ustawienia: bool = False) -> str:
    """Przechodzi do zapisanej wersji n. Zwraca oznaczenie poprzedniej. Nieudane przejście jest od razu cofane."""
    teraz = numer(APP)
    if n == teraz:
        raise Blad(f"Wersja {nazwa(n)} już działa.")
    if n not in zapisane():
        raise Blad(f"Na tym serwerze nie ma zapisanej wersji {nazwa(n)}. Zapisane: {', '.join(map(nazwa, zapisane())) or 'brak'}.")
    if not _dysk_podlaczony():          # starsza wersja zaczęłaby instalację i przerwała ją w połowie
        raise Blad("Dysk z fakturami jest odłączony od serwera. Podłącz go i spróbuj jeszcze raz.")
    do_pelnej = pelna(n) and not pelna(teraz or "0")
    if do_pelnej:
        _przed_pelna(n)
    nowy = _config_wersji(n) if ustawienia else None
    zapisz()
    if do_pelnej and not subprocess.run(["systemctl", "is-active", "--quiet", "ksef-harmonogram"], capture_output=True).returncode:
        # usługa stoi do końca zmiany, żeby żadna faktura nie doszła po skopiowaniu; zatrzymanej przez człowieka nie uruchamiamy
        subprocess.run(["systemctl", "stop", "ksef-harmonogram"], capture_output=True)
        try:
            return _przejdz(n, teraz, nowy, True)
        finally:
            subprocess.run(["systemctl", "start", "ksef-harmonogram"], capture_output=True)
    return _przejdz(n, teraz, nowy, do_pelnej)


def _przejdz(n: str, teraz: str | None, nowy: bytes | None, do_pelnej: bool) -> str:
    if do_pelnej:
        _oddaj_odebrane()
    if nowy:                            # przed instalacją, bo ona uruchamia usługę ponownie
        with open(os.path.join(APP, "config.json"), "rb") as fh:
            obecny = fh.read()
        _zapisz_config(nowy)
    if _instaluj(n):
        return teraz
    if nowy:
        _zapisz_config(obecny)
    if teraz and _instaluj(teraz):
        raise Blad(f"Przejście do wersji {nazwa(n)} się nie udało, dalej działa wersja {nazwa(teraz)}. Szczegóły: {LOG}")
    raise Blad(f"Przejście do wersji {nazwa(n)} się nie udało i nie udało się przywrócić obecnej. Uruchom aktualizuj-darmowa.sh. Szczegóły: {LOG}")


@contextlib.contextmanager
def _sam():
    with open(BLOKADA, "w") as fh:
        try:
            fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise Blad("Zmiana wersji już trwa. Poczekaj chwilę.") from None
        yield


def pokaz():
    for w in lista():
        print(f"\n Wersja {w['nazwa']}  {w['data']}  {'<- działa teraz' if w['obecna'] else 'powrót: ksef-wersja ' + skrot(w['id']) if w['dostepna'] else '(nie ma jej na tym serwerze)'}".rstrip())
        for o in w["opis"]:
            print(f"   - {o}")
    print("\n Powrót do wybranej wersji:  sudo ksef-wersja OZNACZENIE\n Razem z ustawieniami z tamtego czasu:  sudo ksef-wersja OZNACZENIE --ustawienia")


def main() -> int:
    p = argparse.ArgumentParser(prog="ksef-wersja", description="Wersje programu: lista i powrót do poprzedniej.")
    p.add_argument("numer", nargs="?", help="oznaczenie wersji, np. free-1; bez niego: lista")
    p.add_argument("--ustawienia", action="store_true", help="przywróć też ustawienia programu z tamtego czasu")
    p.add_argument("--tak", action="store_true", help="bez pytania")
    a = p.parse_args()
    os.umask(0o022)                     # zapisany program ma być tylko dla root do zmiany, niezależnie od ustawień powłoki
    try:
        if a.numer is None:
            pokaz()
            return 0
        if os.geteuid() != 0:
            raise Blad("Potrzebne są uprawnienia administratora: sudo ksef-wersja ...")
        if a.numer == "zapisz":         # dla install.sh
            with _sam():
                n = zapisz()
            print(f"  zapisana dotychczasowa wersja {nazwa(n)}" if n else "  pierwsza instalacja")
            return 0
        n = oznaczenie(a.numer)
        if not re.fullmatch(r"(darmowa-)?\d+[a-z]?", n):
            raise Blad("Podaj oznaczenie wersji, np.: sudo ksef-wersja free-1")
        dopisek = " Pełna wersja wysyła też faktury do KSeF, również te, które czekają w jej folderze DO_WYSYLKI_BUFOR." if pelna(n) else ""
        if not a.tak and input(f"Przejść z wersji {nazwa(numer(APP) or '0')} do wersji {nazwa(n)}? Firmy, tokeny i faktury zostaną.{dopisek} (t/n) ").strip().lower() not in ("t", "tak"):
            print("Bez zmian.")
            return 1
        with _sam():
            print("Chwila...", flush=True)
            poprzednia = wroc(n, a.ustawienia)
        powrot = "uruchom aktualizuj-darmowa.sh" if pelna(n) else f"sudo ksef-wersja {skrot(poprzednia)}"
        print(f"GOTOWE. Działa wersja {nazwa(n)}. Odśwież Cockpit w przeglądarce (F5).\nPowrót do wersji {nazwa(poprzednia)}:  {powrot}")
        return 0
    except (EOFError, KeyboardInterrupt):
        print("\nBez zmian.")
        return 1
    except (Blad, OSError) as e:
        print(f"BŁĄD: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
