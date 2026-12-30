#!/usr/bin/python3
"""Wspólna część synchronizacji (synchronizacja.py) i przenoszenia folderu faktur (nosnik.py): dyski, montowanie, blokada, postęp.

Działa jako root i tylko na bibliotece standardowej. Dwa wejścia:
  * okno KSeF (ksef/okno.py) woła funkcje stąd wewnątrz k.jako("root"),
  * usługa ksef-backup@.service: `python3 ksef/backup.py auto` (z timera co 5 minut: sprawdza, czy minął termin)
    oraz `synchronizuj-nas`, `synchronizuj-usb` i `przenies` (przyciski w oknie).

Ustawienia z hasłami: /var/lib/ksef-backup (700, root), nie w dane/ (tam ma dostęp usługa ksef).
Cel jest montowany tylko w prywatnej przestrzeni montowań procesu, więc nie widzą go inni użytkownicy, a po zakończeniu
programu znika.

Do wersji 1p były tu także kopie w plikach ZIP i kopia całego systemu. Ich ustawienia (ustawienia.json, usb_ustawienia.json)
zostają na dysku, żeby zadziałały po powrocie do tamtej wersji. Ta wersja bierze z nich tylko adres i hasło NAS.
"""
from __future__ import annotations

import ctypes
import datetime as dt
import errno
import fcntl
import json
import os
import pwd
import re
import shutil
import signal
import socket
import stat as st
import subprocess
import sys
import time
from contextlib import contextmanager

if __package__ in (None, ""):
    sys.path[0] = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    from ksef import poczta
else:
    from . import poczta

BAZA = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
KATALOG = "/var/lib/ksef-backup"
ULOTNE = "/run/ksef-backup"
BLOK = 1024 * 1024
MS = {"nosuid": 2, "nodev": 4, "noexec": 8, "rec": 0x4000, "slave": 0x80000}


class Blad(ValueError):
    """Błąd opisany zdaniem dla człowieka."""


class Przerwano(BaseException):
    pass


# ------------------------------------------------------------------ pliki pomocnicze
def _json(p, domyslnie=None):
    try:
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return domyslnie


def _zapisz(p, dane):
    os.makedirs(os.path.dirname(p), mode=0o700, exist_ok=True)
    fd = os.open(p + ".tmp", os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(dane, f, ensure_ascii=False, indent=1)
        f.flush()
        os.fsync(f.fileno())
    os.replace(p + ".tmp", p)


def _p_postep(): return os.path.join(ULOTNE, "postep.json")
def _p_stop(): return os.path.join(ULOTNE, "przerwij")


def _teraz(cfg) -> dt.datetime:
    from zoneinfo import ZoneInfo
    return dt.datetime.now(ZoneInfo(cfg.get("strefa_czasowa", "Europe/Warsaw"))).replace(tzinfo=None)


def _rozmiar(b) -> str:
    j = ["B", "KB", "MB", "GB", "TB"]
    i = 0
    while b >= 1024 and i < 4:
        b, i = b / 1024, i + 1
    return f"{b:.0f} {j[i]}" if i < 3 else f"{b:.1f} {j[i]}".replace(".", ",")


# ------------------------------------------------------------------ ustawienia
def sciezka_nas(tekst: str) -> tuple[str, str, str]:
    r"""\\nas\udzial\pod\folder albo //nas/udzial albo smb://nas/udzial -> (host, udział, podfolder)."""
    t = re.sub(r"^smb:", "", str(tekst or "").strip(), flags=re.I).replace("\\", "/")
    cz = [x.strip() for x in t.split("/") if x.strip()]
    if len(cz) < 2:
        raise Blad(r"Podaj adres folderu na NAS w postaci \\adres\folder, np. \\192.168.1.20\kopie")
    host, udzial, pod = cz[0], cz[1], cz[2:]
    if not re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9._-]{0,252})", host):
        raise Blad("Adres NAS może mieć tylko litery bez polskich znaków, cyfry, kropki i kreski, np. 192.168.1.20")
    for x in (udzial, *pod):
        if x in (".", "..") or re.search(r'[\x00-\x1f,:*?"<>|]', x) or len(x) > 80:
            raise Blad(f"Niedozwolona nazwa folderu na NAS: {x[:80]}")
    return host, udzial, "/".join(pod)


def _tekst(v, nazwa, maks=256):
    s = str(v or "")
    if len(s) > maks or any(ord(c) < 32 or ord(c) == 127 for c in s):
        raise Blad(f"{nazwa}: niedozwolone znaki")
    return s


def sprawdz_usb(uuid, zapisany: dict | None) -> dict:
    uuid = str(uuid or "")
    d = next((x for x in dyski() if x["uuid"] == uuid), None)
    if d:
        return {"uuid": uuid, "opis": d["opis"]}
    if not uuid or uuid != (zapisany or {}).get("uuid"):
        raise Blad("Podłącz dysk USB i wybierz go z listy")
    return zapisany


def sprawdz_nas(n: dict, *zapisane: dict | None) -> dict:
    """zapisane: ustawienia NAS synchronizacji i dawnych kopii; puste hasło bierze się z tych, które mają ten sam adres i login."""
    host, udzial, pod = sciezka_nas(n.get("folder"))
    login, haslo = _tekst(n.get("login"), "Login do NAS").strip(), _tekst(n.get("haslo"), "Hasło do NAS")
    if not login:
        raise Blad("Podaj login do NAS")
    znane = [s for s in zapisane if s and s.get("haslo")]
    if not haslo:
        if not znane:
            raise Blad("Podaj hasło do NAS")
        haslo = next((s["haslo"] for s in znane if (host.lower(), login) == (s["host"].lower(), s["login"])), "")
        if not haslo:                   # hasło nie może pójść do obcego serwera
            raise Blad("Po zmianie adresu NAS albo loginu wpisz hasło jeszcze raz")
    return {"host": host, "udzial": udzial, "pod": pod, "login": login, "haslo": haslo}


# ------------------------------------------------------------------ dyski
def _lsblk() -> list[dict]:
    r = subprocess.run(["lsblk", "-J", "-b", "-o", "NAME,PATH,RM,HOTPLUG,TRAN,TYPE,MOUNTPOINT,MOUNTPOINTS,LABEL,FSTYPE,SIZE,UUID,PARTUUID,MODEL"],
                       capture_output=True, text=True)
    try:
        return json.loads(r.stdout).get("blockdevices", [])
    except ValueError:
        return []


def _plasko(u):
    yield u
    for d in u.get("children") or []:
        yield from _plasko(d)


def _fstab() -> list[list[str]]:
    try:
        with open("/etc/fstab", encoding="utf-8", errors="replace") as f:
            return [w.split() for w in f if w.strip() and not w.lstrip().startswith("#") and len(w.split()) >= 3]
    except OSError:
        return []


def dyski() -> list[dict]:
    """Partycje dysków USB, na których można zapisać kopię. Dysk systemowy i dysk z fakturami odpadają: kopia na tym samym
    dysku nie chroni przed jego awarią."""
    stale = {x.split("=", 1)[1].strip('"').lower() for w in _fstab() for x in w[:1] if "=" in x}
    wynik = []
    for d in _lsblk():
        cz = list(_plasko(d))
        usb = d.get("tran") == "usb" or str(d.get("rm")) in ("1", "True") or str(d.get("hotplug")) in ("1", "True")
        if not usb or any((c.get("uuid") or "").lower() in stale or (c.get("partuuid") or "").lower() in stale or
                          {"/", "/boot", "/boot/efi", "/usr", "/var", "/home", "/srv/ksef_odebrane"} & {c.get("mountpoint"), *(c.get("mountpoints") or [])} for c in cz):
            continue
        for c in cz:
            if c.get("uuid") and c.get("fstype") in ("vfat", "exfat", "ntfs", "ext4", "ext3", "ext2", "xfs", "btrfs"):
                nazwa = c.get("label") or (d.get("model") or "").strip() or "Dysk USB"
                fs = {"vfat": "FAT32", "exfat": "exFAT", "ntfs": "NTFS"}.get(c["fstype"], c["fstype"])
                wynik.append({"uuid": c["uuid"], "fs": c["fstype"], "urzadzenie": c["path"], "punkt": c.get("mountpoint"),
                              "opis": f"{nazwa}, {_rozmiar(int(c.get('size') or 0))}, {fs}"})
    return wynik


# ------------------------------------------------------------------ montowanie celu
_libc = ctypes.CDLL(None, use_errno=True)


def _mount(zrodlo, cel, typ, flagi, dane=""):
    b = lambda s: None if s is None else s.encode()
    if _libc.mount(b(zrodlo), b(cel), b(typ), ctypes.c_ulong(flagi), b(dane)):
        n = ctypes.get_errno()
        raise OSError(n, os.strerror(n))


def _adres_ip(host: str) -> str:
    try:
        return socket.getaddrinfo(host, 445, type=socket.SOCK_STREAM)[0][4][0]
    except OSError:
        pass
    if shutil.which("nmblookup") and "." not in host:       # nazwa Windows/NAS bez DNS
        r = subprocess.run(["nmblookup", host], capture_output=True, text=True, timeout=30)
        m = re.search(r"^(\d+\.\d+\.\d+\.\d+)\s", r.stdout, re.M)
        if m:
            return m[1]
    raise Blad(f"Nie znaleziono w sieci urządzenia {host}. Wpisz zamiast nazwy adres IP NAS, np. 192.168.1.20.")


def _montuj_nas(n: dict, cel: str):
    ip = _adres_ip(n["host"])
    gdzie = rf"\\{n['host']}\{n['udzial']}"
    try:                            # zanim jądro zacznie czekać: czy port SMB w ogóle odpowiada
        socket.create_connection((ip, 445), timeout=10).close()
    except OSError:
        raise Blad(f"NAS {n['host']} nie odpowiada. Sprawdź, czy jest włączony, czy adres jest dobry i czy ma włączone udostępnianie SMB.") from None
    login, domena = n["login"], ""
    if "\\" in login:
        domena, login = login.split("\\", 1)
    po = lambda s: s.replace(",", ",,")
    # wywołanie systemowe, nie polecenie mount: hasła nie widać na liście procesów i nie trzeba pakietu cifs-utils
    opcje = f"ip={ip},username={po(login)},password={po(n['haslo'])}," + (f"domain={po(domena)}," if domena else "") + \
        "uid=0,gid=0,file_mode=0600,dir_mode=0700,iocharset=utf8,soft"
    try:
        _mount(f"//{ip}/{n['udzial']}", cel, "cifs", MS["nosuid"] | MS["nodev"] | MS["noexec"], opcje)
    except OSError as e:
        opis = {errno.EACCES: f"NAS odrzucił login albo hasło, albo to konto nie ma dostępu do {gdzie}.",
                errno.EPERM: f"NAS odrzucił login albo hasło, albo to konto nie ma dostępu do {gdzie}.",
                errno.ENOENT: f"Na NAS nie ma folderu udostępnionego {gdzie}.", errno.ENXIO: f"Na NAS nie ma folderu udostępnionego {gdzie}.",
                errno.ENODEV: "System nie obsługuje folderów sieciowych SMB (brak modułu cifs w jądrze).",
                errno.EOPNOTSUPP: "NAS ma tylko starą wersję SMB1. Włącz w jego ustawieniach SMB2 albo SMB3."}.get(
            e.errno, f"Nie udało się połączyć z {gdzie}: {e.strerror}.")
        raise Blad(opis) from None


def _montuj_usb(d: dict, cel: str):
    opcje = "nosuid,nodev,noexec" + ("" if d["fs"] in ("ext4", "ext3", "ext2", "xfs", "btrfs") else ",uid=0,gid=0,umask=077")
    r = None
    for typ in ([["-t", "ntfs3"], []] if d["fs"] == "ntfs" else [[]]):
        r = subprocess.run(["mount", *typ, "-o", opcje, d["urzadzenie"], cel], capture_output=True, text=True)
        if r.returncode == 0:
            return
    raise Blad(f"Nie udało się otworzyć dysku USB. Odłącz go bezpiecznie w Windows i podłącz ponownie. ({r.stderr.strip()[:200]})")


_osobno = False


def _wlasne_montowania():
    """Montowania tego procesu niewidoczne dla reszty systemu."""
    global _osobno
    if not _osobno:
        if _libc.unshare(0x00020000):
            n = ctypes.get_errno()
            raise OSError(n, os.strerror(n))
        _mount("none", "/", None, MS["rec"] | MS["slave"])
        _osobno = True


@contextmanager
def otworz_cel(u: dict, folder: str):
    """Folder na kopie na wybranym dysku albo NAS, gotowy do zapisu."""
    if u["cel"] == "usb":
        d = next((x for x in dyski() if x["uuid"] == u["usb"]["uuid"]), None)
        if not d:
            raise Blad(f"Nie ma dysku USB „{u['usb']['opis']}”. Podłącz go do serwera.")
    _wlasne_montowania()
    punkt, nasze = os.path.join(ULOTNE, "cel"), True
    os.makedirs(punkt, mode=0o700, exist_ok=True)
    if u["cel"] == "nas":
        _montuj_nas(u["nas"], punkt)
        pod = u["nas"]["pod"]
    elif d["punkt"]:
        punkt, nasze, pod = d["punkt"], False, ""
    else:
        _montuj_usb(d, punkt)
        pod = ""
    try:
        kat = punkt
        for cz in [*filter(None, pod.split("/")), folder]:
            kat = os.path.join(kat, cz)
            try:
                os.mkdir(kat, 0o700)
            except FileExistsError:
                pass
            if not st.S_ISDIR(os.lstat(kat).st_mode):       # np. podłożone dowiązanie na dysku ext4
                raise Blad(f"{cz} na miejscu kopii nie jest zwykłym folderem")
        yield kat
    except OSError as e:
        raise Blad(_opis_os(e)) from None
    finally:
        if nasze:
            for _ in range(5):
                if subprocess.run(["umount", punkt], capture_output=True).returncode == 0:
                    break
                time.sleep(1)


def _opis_os(e: OSError) -> str:
    return {errno.ENOSPC: "Na miejscu kopii skończyło się miejsce. Zwolnij je albo użyj większego dysku.",
            errno.EDQUOT: "Konto na NAS wykorzystało swój limit miejsca.",
            errno.EFBIG: "Plik ma ponad 4 GB, a dysk ma format FAT32. Sformatuj go w Windows jako exFAT.",
            errno.EROFS: "Dysk jest tylko do odczytu. Sprawdź blokadę zapisu albo napraw dysk w Windows.",
            errno.EACCES: "Brak prawa zapisu w tym miejscu. Daj kontu na NAS prawo zapisu do folderu.",
            errno.EPERM: "Brak prawa zapisu w tym miejscu. Daj kontu na NAS prawo zapisu do folderu.",
            errno.EIO: "Błąd odczytu albo zapisu. Dysk mógł zostać odłączony albo jest uszkodzony.",
            errno.EHOSTDOWN: "Połączenie z NAS zostało przerwane."}.get(e.errno, f"Błąd zapisu: {e.strerror or e}")


def probuj(u: dict, folder: str) -> str:
    """Próba zapisu w wybranym miejscu. Zwraca wolne miejsce."""
    with otworz_cel(u, folder) as kat:
        p = os.path.join(kat, f".proba-{os.getpid()}")
        with open(p, "xb") as f:
            f.write(b"KSeF")
            f.flush()
            os.fsync(f.fileno())
        os.remove(p)
        return _rozmiar(shutil.disk_usage(kat).free)


# ------------------------------------------------------------------ postęp
_ost = [0.0]
_co = [""]                   # co teraz trwa


def _postep(etap, bajty=0, od_razu=False):
    if os.path.exists(_p_stop()):
        raise Przerwano
    if od_razu or time.monotonic() - _ost[0] > 2:
        _ost[0] = time.monotonic()
        with open(_p_postep() + ".tmp", "w", encoding="utf-8") as f:
            json.dump({"co": _co[0], "etap": etap, "ile": _rozmiar(bajty) if bajty else ""}, f, ensure_ascii=False)
        os.replace(_p_postep() + ".tmp", _p_postep())


@contextmanager
def blokada():
    os.makedirs(ULOTNE, mode=0o700, exist_ok=True)
    fd = os.open(os.path.join(ULOTNE, ".blokada"), os.O_RDWR | os.O_CREAT, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        os.close(fd)
        raise Blad("Synchronizacja albo przenoszenie folderu już trwa. Poczekaj, aż się skończy.") from None
    try:
        yield
    finally:
        os.close(fd)


def trwa() -> dict | None:
    try:
        with blokada():
            return None
    except OSError:                 # nie root (testy)
        return None
    except Blad:
        return _json(_p_postep(), {"co": "", "etap": "Przygotowanie", "ile": ""})


# ------------------------------------------------------------------ pliki
TYMCZASOWE = (".pdf.tmp", ".csv.tmp", ".xlsx.tmp")


def _pliki_faktur(kf):
    for kat, podkat, pliki in os.walk(kf):
        podkat.sort()
        for n in sorted(pliki):
            p = os.path.join(kat, n)
            try:
                if n.endswith(TYMCZASOWE) or n.startswith(".") and n.endswith(".tmp") or not st.S_ISREG(os.lstat(p).st_mode):
                    continue
            except FileNotFoundError:   # odbiór trwa: plik zmienił nazwę albo zniknął
                continue
            yield p, os.path.relpath(p, kf)


def _bez_pamieci(f):
    """Weryfikacja ma czytać z dysku, a nie z pamięci podręcznej."""
    f.flush()
    os.fsync(f.fileno())
    os.posix_fadvise(f.fileno(), 0, 0, os.POSIX_FADV_DONTNEED)


def folder_faktur(cfg) -> str:
    kf = cfg["katalog_odebrane"]
    if not os.path.isdir(kf):
        raise Blad(f"Nie ma folderu faktur {kf}. Czy dysk z fakturami jest podłączony?")
    for w in _fstab():
        if w[1] == kf and not os.path.ismount(kf):
            raise Blad("Dysk z fakturami nie jest podłączony, więc nie ma czego kopiować.")
    return kf


# ------------------------------------------------------------------ przebieg pracy


# ------------------------------------------------------------------ cała operacja


def opis_celu(u) -> str:
    if u["cel"] == "usb":
        return f"dysk USB ({u['usb']['opis']})"
    n = u["nas"]
    return "NAS \\\\" + "\\".join([n["host"], n["udzial"], *filter(None, n["pod"].split("/"))])


def przebieg(cfg, co: str, p_stan: str, s: dict, klucz: str | None, opis: str, zrob) -> bool:
    """Wspólne dla synchronizacji i przenoszenia folderu: blokada, próby, przerwanie i wynik zapisany dla okna. klucz: termin z harmonogramu."""
    teraz = _teraz(cfg)
    with blokada():
        _co[0] = co
        if os.path.exists(_p_stop()):
            os.remove(_p_stop())
        if klucz:
            if s.get("termin") != klucz:
                s.update(termin=klucz, prob=0)
            s.update(prob=s["prob"] + 1, proba=teraz.isoformat(timespec="seconds"))
        s["w_toku"] = f"{teraz:%Y-%m-%d %H:%M}"         # zostaje, gdy zgaśnie prąd: okno pokaże, że praca się nie skończyła
        _zapisz(p_stan, s)
        print(f"{co}: {opis}", flush=True)
        try:
            w, skrot = zrob()
            s.update(ostatnia={**w, "czas": f"{_teraz(cfg):%Y-%m-%d %H:%M}"}, blad="")
            if klucz:
                s["zalatwiony"] = klucz
            print(f"{co} gotowa i sprawdzona: {skrot}", flush=True)
            return True
        except Przerwano:
            uzytkownik = os.path.exists(_p_stop())
            s["blad"] = f"{teraz:%Y-%m-%d %H:%M}: {co} została przerwana" + ("." if uzytkownik else " (wyłączenie serwera). Program spróbuje ponownie."
                                                                              if klucz else " (wyłączenie serwera).")
            if klucz and uzytkownik:
                s["zalatwiony"] = klucz
            print(f"{co} przerwana", flush=True)
            if not uzytkownik:
                raise
            return True                        # świadome przerwanie to nie awaria usługi
        except Exception as e:  # noqa: BLE001 – każdy błąd ma być widoczny w oknie
            blad = str(e) if isinstance(e, Blad) else _opis_os(e) if isinstance(e, OSError) else f"{type(e).__name__}: {e}"
            s["blad"] = f"{teraz:%Y-%m-%d %H:%M}: {blad[:500]}"
            if klucz and s["prob"] >= poczta.PROBY:
                s["zalatwiony"] = klucz
            print(f"{co} się nie udała: {blad}", flush=True)
            return False
        finally:
            s.pop("w_toku", None)
            _zapisz(p_stan, s)
            for p in (_p_postep(), _p_stop()):
                if os.path.exists(p):
                    os.remove(p)


def blad_stanu(s: dict, trwa_: dict | None, co: str) -> str:
    if not trwa_ and s.get("w_toku"):
        return f"{s['w_toku']}: {co} nie skończyła się, bo serwer został wyłączony."
    return s.get("blad", "")


def przerwij():
    os.makedirs(ULOTNE, mode=0o700, exist_ok=True)
    if trwa():
        open(_p_stop(), "w").close()


# ------------------------------------------------------------------ przywracanie faktur i konfiguracji


@contextmanager
def _jako_konto(nazwa):
    """Zapis do folderu faktur jako ksef, jak robi to usługa."""
    if not nazwa or os.geteuid() != 0:
        yield
        return
    p, g0, grupy = pwd.getpwnam(nazwa), os.getegid(), os.getgroups()
    maska = os.umask(0o027)
    os.setgroups(os.getgrouplist(nazwa, p.pw_gid))
    os.setegid(p.pw_gid)
    os.seteuid(p.pw_uid)
    try:
        yield
    finally:
        os.seteuid(0)
        os.setegid(g0)
        os.setgroups(grupy)
        os.umask(maska)


# ------------------------------------------------------------------ dla okna
def dawne() -> list[dict]:
    """Ustawienia kopii z wersji do 1p. Nic według nich nie działa."""
    return [u for u in (_json(os.path.join(KATALOG, p)) for p in ("ustawienia.json", "usb_ustawienia.json")) if u]


def dawny_nas() -> dict | None:
    return next((u["nas"] for u in dawne() if u.get("nas")), None)


def nas_bez_hasla(n: dict | None) -> dict | None:
    return {"folder": "\\\\" + "\\".join([n["host"], n["udzial"], *filter(None, n["pod"].split("/"))]), "login": n["login"]} if n else None


def info(cfg) -> dict:
    """Bez haseł."""
    from . import synchronizacja
    t = trwa()
    sync = {c: synchronizacja.info(cfg, c, t) for c in synchronizacja.CO}
    # po aktualizacji z 1p: kto miał ustawioną kopię według harmonogramu, ma się dowiedzieć, że nic go już nie zastępuje
    bez_nastepcy = any((u.get("auto") or {}).get("kiedy", "nie") != "nie" for u in dawne()) and not any(x["nastepna"] for x in sync.values())
    return {"sync": sync, "sync_kiedy": synchronizacja.KIEDY, "dawny_nas": nas_bez_hasla(dawny_nas()), "bez_nastepcy": bez_nastepcy, "dyski": dyski(), "trwa": t}


def main():
    from . import nosnik, synchronizacja
    tryb = sys.argv[1] if len(sys.argv) > 1 else ""
    prace = {"auto": [(nosnik.sprzataj,), (synchronizacja.uruchom, "auto", "nas"), (synchronizacja.uruchom, "auto", "usb")],
             "synchronizuj-nas": [(synchronizacja.uruchom, "teraz", "nas")], "synchronizuj-usb": [(synchronizacja.uruchom, "teraz", "usb")], "przenies": [(nosnik.uruchom,)]}
    if tryb not in prace:
        sys.exit("użycie: backup.py auto|synchronizuj-nas|synchronizuj-usb|przenies")

    def koniec(*_):
        raise Przerwano
    signal.signal(signal.SIGTERM, koniec)
    with open(os.path.join(BAZA, "config.json"), encoding="utf-8") as f:
        cfg = json.load(f)
    cfg.setdefault("katalog_odebrane", "/srv/ksef_odebrane")
    ok = True
    try:
        for fn, *jak in prace[tryb]:
            try:
                ok = fn(cfg, *jak) and ok
            except Blad as e:
                print(e, flush=True)
                ok = ok and tryb == "auto"      # np. trwa praca uruchomiona przyciskiem
    except Przerwano:
        ok = False
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    from ksef import backup         # jako moduł pakietu: synchronizacja.py ma korzystać z tego samego egzemplarza
    backup.main()
