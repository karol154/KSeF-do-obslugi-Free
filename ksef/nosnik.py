"""Przeniesienie roboczego folderu ksef_odebrane na inny dysk podłączony do serwera i z powrotem na dysk systemowy.

Ścieżka /srv/ksef_odebrane się nie zmienia: dysk jest montowany w tym miejscu wpisem w /etc/fstab (sam podfolder dysku, dzięki
X-mount.subdir), więc usługa, udział SMB i kopie działają bez zmian. Dysk nie jest formatowany, inne pliki na nim zostają.

Kolejność: kopia do folderu tymczasowego, odczyt każdego pliku z nowego miejsca, dopiero potem przełączenie. Stary folder zostaje
pod nazwą ksef_odebrane_stary_DATA. Pod punktem montowania leży pusty folder z zakazem zapisu (chattr +i), więc przy odłączonym
dysku nic nie zapisze faktur na dysku systemowym, także starsze wersje programu.
"""
from __future__ import annotations

import datetime as dt
import errno
import glob
import hashlib
import os
import re
import shutil
import signal
import stat as st
import subprocess
import time

from . import backup
from .backup import BLOK, Blad

CO = "migracja folderu"
SYSTEMOWY = "system"
FOLDER, ROBOCZY, STARY = "ksef_odebrane", ".ksef_przenoszenie", "_stary_"
FSTAB, SYSTEMD = "/etc/fstab", "/etc/systemd/system"
OZNACZENIE = "x-ksef"                   # nasza opcja we wpisie fstab, systemd i mount ją pomijają
NOTATKA = "DYSK_Z_FAKTURAMI_JEST_ODLACZONY.txt"
TRESC = "Faktury są na osobnym dysku, a ten dysk nie jest teraz podłączony do serwera.\r\nPodłącz go. Do tego czasu program nie odbiera faktur.\r\n"
ZAPAS = 200 * 2 ** 20
MIN_DYSK = 500 * 10 ** 6
ODLACZONY = "Dysk z fakturami jest odłączony od serwera. Podłącz go i spróbuj jeszcze raz."


def _p_ust(): return os.path.join(backup.KATALOG, "przeniesienie.json")
def _p_stan(): return os.path.join(backup.KATALOG, "przeniesienie_stan.json")


def _polecenie(*a, blad: str | None = None) -> str:
    r = subprocess.run(a, capture_output=True, text=True)
    if r.returncode and blad:
        raise Blad(f"{blad} ({(r.stderr or r.stdout).strip()[:300]})")
    return r.stdout.strip()


# ------------------------------------------------------------------ gdzie są faktury
def wpis(kf: str) -> list[str] | None:
    return next((w for w in backup._fstab() if w[1] == kf), None)


def podlaczony(kf: str) -> bool:
    """False: faktury mają być na osobnym dysku, a go nie ma."""
    return not wpis(kf) or os.path.ismount(kf)


def _uzywane_do_kopii() -> set[str]:
    from . import synchronizacja
    u = synchronizacja.wczytaj("usb")
    return {u["usb"]["uuid"]} if u else set()


def dyski(kf: str) -> list[dict]:
    """Partycje dysków, na które można przenieść folder. powod: dlaczego tej nie można. Dysku systemowego i obecnego nie ma na liście."""
    stale = {x.split("=", 1)[1].strip('"').lower() for w in backup._fstab() for x in w[:1] if "=" in x} | {w[0] for w in backup._fstab()}
    kopie, wynik = _uzywane_do_kopii(), []
    for d in backup._lsblk():
        cz = list(backup._plasko(d))
        if d.get("type") != "disk" or int(d.get("size") or 0) < MIN_DYSK or re.search(r"zram|/fd\d|/ram|mmcblk\d+boot", d["path"]):
            continue
        punkty = {p for c in cz for p in (c.get("mountpoint"), *(c.get("mountpoints") or [])) if p}
        if punkty & {"/", "/boot", "/boot/efi", "/usr", "/var", "/home", "/srv", "[SWAP]", kf} or \
                any((c.get("uuid") or "-").lower() in stale or (c.get("partuuid") or "-").lower() in stale or c["path"] in stale for c in cz):
            continue
        for c in cz:
            if c.get("children") or c.get("type") not in ("disk", "part") or int(c.get("size") or 0) < MIN_DYSK:
                continue
            fs = {"vfat": "FAT32", "exfat": "exFAT", "ntfs": "NTFS", None: "nieprzygotowany", "": "nieprzygotowany"}.get(c.get("fstype"), c.get("fstype"))
            powod = "" if c.get("fstype") == "ext4" and c.get("uuid") else "format"
            if any(x.get("uuid") in kopie for x in cz):
                powod = "kopia"
            wynik.append({"uuid": c.get("uuid") or "", "urzadzenie": c["path"], "powod": powod,
                          "opis": f"{c.get('label') or (d.get('model') or '').strip() or 'Dysk'}, {backup._rozmiar(int(c['size']))}, {fs}"})
    return wynik


def _opis_miejsca(kf: str) -> str:
    w = wpis(kf)
    if not w:
        return "dysk systemowy"
    for d in backup._lsblk():
        for c in backup._plasko(d):
            if w[0] in (f"UUID={c.get('uuid')}", c["path"]):
                return f"{c.get('label') or (d.get('model') or '').strip() or 'Dysk'}, {backup._rozmiar(int(c.get('size') or 0))}, {c['path']}"
    return "osobny dysk"


def _stare(kf: str) -> list[str]:
    return sorted(p for p in glob.glob(glob.escape(kf + STARY) + "*") if os.path.isdir(p) and not os.path.islink(p))


def info(cfg, trwa: dict | None) -> dict:
    kf, s = cfg["katalog_odebrane"], backup._json(_p_stan(), {})
    return {"podlaczony": podlaczony(kf), "osobny": bool(wpis(kf)), "gdzie": _opis_miejsca(kf), "dyski": dyski(kf), "ostatnia": s.get("ostatnia"),
            "blad": backup.blad_stanu(s, trwa, CO), "stare": [os.path.basename(p) for p in _stare(kf)]}


# ------------------------------------------------------------------ kopia
def _drzewo(kat: str) -> dict[str, os.stat_result]:
    """Ścieżka względna -> dane folderu albo pliku. Dowiązań program nie tworzy, a udział SMB ich nie pokazuje, więc zostają."""
    w = {}
    for k, podkat, pliki in os.walk(kat, onerror=_przekaz):
        w[os.path.relpath(k, kat)] = os.lstat(k)
        podkat[:] = sorted(x for x in podkat if not os.path.islink(os.path.join(k, x)))
        for n in pliki:
            p = os.path.join(k, n)
            try:
                s = os.lstat(p)
            except FileNotFoundError:
                continue
            if st.S_ISREG(s.st_mode):
                w[os.path.relpath(p, kat)] = s
    return w


def _przekaz(e):
    raise e


def _prawa(p, s: os.stat_result):
    os.chown(p, s.st_uid, s.st_gid, follow_symlinks=False)
    os.chmod(p, st.S_IMODE(s.st_mode))
    os.utime(p, ns=(s.st_mtime_ns, s.st_mtime_ns))


def _odcisk(s): return (s.st_size, s.st_mtime_ns) if st.S_ISREG(s.st_mode) else None


class _Kopia:
    """Kopia folderu z dogrywaniem zmian. Każdy plik jest po zapisie odczytany z nowego miejsca i porównany z sumą oryginału."""
    def __init__(self, z: str, do: str):
        self.z, self.do, self.znane, self.sumy, self.bajty = z, do, {}, {}, 0

    def przebieg(self, postep=backup._postep) -> int:
        teraz, zmiany = _drzewo(self.z), []
        for w in [w for w in self.znane if w not in teraz and st.S_ISREG(self.znane[w].st_mode)]:     # usunięty w trakcie
            os.remove(os.path.join(self.do, w))
            del self.znane[w]
            zmiany.append(w)
        for w, s in teraz.items():
            p = os.path.join(self.do, w)
            if not st.S_ISREG(s.st_mode):
                os.makedirs(p, mode=0o700, exist_ok=True)
                continue
            if w in self.znane and _odcisk(self.znane[w]) == _odcisk(s):
                continue
            try:
                with open(os.path.join(self.z, w), "rb") as we, open(p, "wb") as wy:
                    h = hashlib.sha256()
                    while b := we.read(BLOK):
                        wy.write(b)
                        h.update(b)
                        self.bajty += len(b)
                        postep("Kopiowanie plików", self.bajty)
            except FileNotFoundError:
                continue
            _prawa(p, s)
            self.znane[w], self.sumy[w] = s, h.digest()
            zmiany.append(w)
        _polecenie("sync", "-f", self.do, blad="Nie udało się zapisać plików na nowym dysku")
        n = 0
        for w in (w for w in zmiany if w in self.znane):
            h = hashlib.sha256()
            with open(os.path.join(self.do, w), "rb") as f:
                os.posix_fadvise(f.fileno(), 0, 0, os.POSIX_FADV_DONTNEED)      # z dysku, nie z pamięci
                while b := f.read(BLOK):
                    h.update(b)
                    n += len(b)
                    postep("Sprawdzanie plików", n)
            if h.digest() != self.sumy[w]:
                raise Blad(f"Plik {w} ma na nowym dysku inną zawartość niż oryginał. Dysk może być uszkodzony, więc nic nie zostało przełączone.")
        for w, s in sorted(teraz.items(), reverse=True):        # prawa folderów na końcu, od najgłębszych: zapis w środku zmienia ich datę
            if st.S_ISDIR(s.st_mode):
                _prawa(os.path.join(self.do, w), s)
        return len(zmiany)

    def pliki(self) -> int:
        return len(self.znane)


# ------------------------------------------------------------------ montowanie na stałe
def _zapisz_fstab(tresc: str):
    s = os.stat(FSTAB)
    with open(FSTAB + ".ksef", "w", encoding="utf-8", errors="surrogateescape") as f:
        f.write(tresc)
        f.flush()
        os.fsync(f.fileno())
    os.chmod(FSTAB + ".ksef", st.S_IMODE(s.st_mode))
    os.replace(FSTAB + ".ksef", FSTAB)
    _utrwal(os.path.dirname(FSTAB))


def _utrwal(kat):
    fd = os.open(kat, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _czytaj_fstab() -> str:
    with open(FSTAB, encoding="utf-8", errors="surrogateescape") as f:
        return f.read()


def _fstab_z(tresc: str, kf: str, linia: str | None) -> str:
    zostaje = [w for w in tresc.splitlines() if w.lstrip().startswith("#") or w.split()[1:2] != [kf]]
    return "\n".join(zostaje + ([linia] if linia else [])) + "\n"


def _jednostki(kf: str, uuid: str | None):
    """Usługa czeka na dysk i staje razem z nim. Po ponownym podłączeniu dysk montuje się sam, a usługa rusza."""
    mnt = _polecenie("systemd-escape", "-p", "--suffix=mount", kf, blad="Błąd systemd")
    dod, lazy = os.path.join(SYSTEMD, "ksef-harmonogram.service.d", "dysk-faktur.conf"), os.path.join(SYSTEMD, mnt + ".d", "ksef.conf")
    for k in glob.glob(os.path.join(SYSTEMD, "dev-disk-by*uuid-*.device.wants")):
        if os.path.lexists(os.path.join(k, mnt)):
            shutil.rmtree(k)
    if not uuid:
        for p in (dod, lazy):
            if os.path.exists(p):
                os.remove(p)
        return
    for p, t in ((dod, f"[Unit]\nRequiresMountsFor={kf}\n[Service]\n# otwarte okna Eksploratora mają zobaczyć podłączony dysk, a nie pusty folder pod nim\n"
                       "ExecStartPre=-+/usr/bin/smbcontrol smbd close-share ksef_odebrane\n"),
                 (lazy, "# wyrwany dysk ma zniknąć od razu, nawet gdy ktoś ma otwarty folder sieciowy\n[Mount]\nLazyUnmount=yes\n")):
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", encoding="utf-8") as f:
            f.write(t)
        os.chmod(p, 0o644)
    kat = os.path.join(SYSTEMD, _polecenie("systemd-escape", "-p", "--suffix=device", f"/dev/disk/by-uuid/{uuid}", blad="Błąd systemd") + ".wants")
    os.makedirs(kat, exist_ok=True)
    os.symlink(f"/run/systemd/generator/{mnt}", os.path.join(kat, mnt))
    os.symlink(f"{SYSTEMD}/ksef-harmonogram.service", os.path.join(kat, "ksef-harmonogram.service"))


def _przeladuj():
    _polecenie("systemctl", "daemon-reload")


def _zamknij_udzial():
    if shutil.which("smbcontrol"):
        _polecenie("smbcontrol", "smbd", "close-share", FOLDER)


def _odmontuj(kf: str):
    for i in range(6):
        _zamknij_udzial()
        r = subprocess.run(["umount", kf], capture_output=True, text=True)
        if r.returncode == 0:
            return
        if i == 3:
            _polecenie("systemctl", "try-restart", "smbd")
        time.sleep(1)
    raise Blad("Folder z fakturami jest używany przez inny program i nie da się go teraz przełączyć. Zamknij otwarte pliki i spróbuj jeszcze raz.")


def _pusty(kf: str):
    """Pusty folder pod punktem montowania. Zakaz zapisu dotyczy także administratora, więc bez dysku nikt nic tu nie zapisze."""
    import grp
    try:
        g = grp.getgrnam("ksef-faktury").gr_gid
    except KeyError:
        g = 0
    os.makedirs(kf, exist_ok=True)
    p = os.path.join(kf, NOTATKA)
    with open(p, "w", encoding="utf-8") as f:
        f.write(TRESC)
    for x, prawa in ((p, 0o640), (kf, 0o750)):
        os.chown(x, 0, g)
        os.chmod(x, prawa)
    _polecenie("chattr", "+i", kf, blad="Nie udało się zabezpieczyć folderu na wypadek odłączenia dysku")


def _usun_pusty(kf: str):
    if not os.path.isdir(kf):
        return
    _polecenie("chattr", "-i", kf)
    p = os.path.join(kf, NOTATKA)
    if os.path.exists(p):
        os.remove(p)
    if os.listdir(kf):                  # dysk dodany instalatorem: pod nim mógł zostać dawny folder z eMMC. Zostaje, pod nazwą „stary”.
        os.rename(kf, _nazwa_starego(kf))
    else:
        os.rmdir(kf)


def _nazwa_starego(kf: str) -> str:
    return _wolna(kf + STARY + dt.datetime.now().strftime("%Y-%m-%d_%H-%M-%S"))


def _wolna(p: str) -> str:
    n, w = 1, p
    while os.path.lexists(w):
        n += 1
        w = f"{p}_{n}"
    return w


# ------------------------------------------------------------------ całość
def zapisz(cfg, dokad) -> dict:
    kf = cfg["katalog_odebrane"]
    if not podlaczony(kf):
        raise Blad(ODLACZONY)
    if os.path.ismount(kf) and not wpis(kf):
        raise Blad(f"Folder {kf} jest zamontowany ręcznie, poza ustawieniami systemu. Program nie może go bezpiecznie przenieść.")
    if dokad == SYSTEMOWY:
        if not wpis(kf):
            raise Blad("Folder jest już na dysku systemowym")
        u = {"dokad": SYSTEMOWY, "opis": "dysk systemowy"}
    else:
        d = next((x for x in dyski(kf) if x["uuid"] and x["uuid"] == dokad), None)
        if not d:
            raise Blad("Nie ma tego dysku. Podłącz go i naciśnij Odśwież dyski.")
        if d["powod"]:
            raise Blad("Ten dysk służy do synchronizacji. Faktury i ich kopia na jednym dysku zginęłyby razem, więc wybierz inny." if d["powod"] == "kopia"
                       else "Ten dysk nie jest przygotowany. Folder faktur wymaga formatu ext4.")
        u = {"dokad": d["uuid"], "opis": d["opis"]}
    backup._zapisz(_p_ust(), u)
    return u


def uruchom(cfg) -> bool:
    u = backup._json(_p_ust())
    if not u:
        raise Blad("Najpierw wybierz dysk")
    s = backup._json(_p_stan(), {})

    def zrob():
        w = _przenies(cfg, u)
        return w, f"pliki {w['pliki']}, {w['rozmiar']}, {w['sekundy']} s"
    try:
        return backup.przebieg(cfg, CO, _p_stan(), s, None, f"-> {u['opis']}", zrob)
    finally:
        if os.path.exists(_p_ust()):
            os.remove(_p_ust())


def _przenies(cfg, u: dict) -> dict:
    kf, t0 = cfg["katalog_odebrane"], time.monotonic()
    zapisz(cfg, u["dokad"])             # jeszcze raz: od kliknięcia dysk mógł zniknąć
    backup._postep("Przygotowanie", od_razu=True)
    punkt = None
    dzialala = subprocess.run(["systemctl", "is-active", "--quiet", "ksef-harmonogram"]).returncode == 0
    try:
        if u["dokad"] == SYSTEMOWY:
            baza = os.path.dirname(kf)
        else:
            punkt = baza = os.path.join(backup.ULOTNE, "nowy")
            os.makedirs(punkt, mode=0o700, exist_ok=True)
            if os.path.ismount(punkt):              # po przerwanej próbie
                _polecenie("umount", punkt)
            _polecenie("mount", "-t", "ext4", "-o", "noatime,nosuid,nodev,noexec", f"UUID={u['dokad']}", punkt, blad="Nie udało się otworzyć dysku")
        robocze = os.path.join(baza, ROBOCZY)
        if os.path.lexists(robocze):                # nasza niedokończona kopia
            shutil.rmtree(robocze)
        try:
            os.mkdir(robocze, 0o700)
            trzeba = sum(x.st_size // 4096 * 4096 + 4096 for x in _drzewo(kf).values())
            wolne = shutil.disk_usage(baza).free
            if wolne < trzeba + ZAPAS:
                raise Blad(f"Za mało miejsca: folder zajmuje {backup._rozmiar(trzeba)}, a wolne jest {backup._rozmiar(wolne)}. Nic się nie zmieniło.")
            if dzialala:
                _polecenie("systemctl", "stop", "ksef-harmonogram", blad="Nie udało się zatrzymać usługi")
            k = _Kopia(kf, robocze)
            for _ in range(5):                      # do skutku: ktoś mógł w tym czasie zapisać plik w KOPIA_IMPORT albo raport
                if not k.przebieg():
                    break
            backup._postep("Przełączanie", od_razu=True)
            # od tego miejsca bez przerywania: zatrzymanie w połowie zostawiłoby program bez folderu
            bylo = signal.signal(signal.SIGTERM, signal.SIG_IGN)
            try:
                (_na_system if u["dokad"] == SYSTEMOWY else _na_dysk)(kf, u["dokad"], baza, robocze, k)
            finally:
                signal.signal(signal.SIGTERM, bylo)
        finally:
            if os.path.lexists(robocze):
                shutil.rmtree(robocze, ignore_errors=True)
        return {"pliki": k.pliki(), "rozmiar": backup._rozmiar(sum(x.st_size for x in k.znane.values() if st.S_ISREG(x.st_mode))), "gdzie": u["opis"],
                "wolne": backup._rozmiar(shutil.disk_usage(kf).free), "sekundy": round(time.monotonic() - t0)}
    finally:
        if punkt and os.path.ismount(punkt):
            _polecenie("umount", punkt)
        if dzialala:
            _polecenie("systemctl", "reset-failed", "ksef-harmonogram")
            _polecenie("systemctl", "start", "ksef-harmonogram")


def _bez_postepu(*_):
    pass


def _sprawdz_nowy(kf: str, k: _Kopia):
    """Pod właściwą ścieżką mają być dokładnie te pliki, które przed chwilą zostały sprawdzone."""
    if {w: x.st_size for w, x in _drzewo(kf).items() if st.S_ISREG(x.st_mode)} != {w: x.st_size for w, x in k.znane.items()}:
        raise Blad("Po przełączeniu folder nie zawiera tych samych plików. Program wrócił do poprzedniego miejsca.")


def _na_dysk(kf: str, uuid: str, baza: str, robocze: str, k: _Kopia):
    """Najpierw wpis w fstab, potem zmiana nazwy starego folderu: gdy w dowolnej chwili zgaśnie prąd, po starcie działa nowy dysk."""
    fstab, bylo, stary, gotowe = _czytaj_fstab(), wpis(kf), None, None
    try:
        folder = os.path.basename(_wolna(os.path.join(baza, FOLDER)))
        _zamknij_udzial()
        k.przebieg(_bez_postepu)
        gotowe = os.path.join(baza, folder)
        os.rename(robocze, gotowe)
        k.do = gotowe
        _utrwal(baza)
        _jednostki(kf, uuid)
        # nofail: serwer wstanie bez dysku; usługa bez niego nie ruszy
        _zapisz_fstab(_fstab_z(fstab, kf, f"UUID={uuid} {kf} ext4 defaults,noatime,nosuid,nodev,nofail,x-systemd.device-timeout=30s,{OZNACZENIE},X-mount.subdir={folder} 0 2"))
        _przeladuj()
        if bylo:
            _odmontuj(kf)
            _usun_pusty(kf)
            _pusty(kf)
        else:
            stary = _nazwa_starego(kf)
            os.rename(kf, stary)
            k.z = stary
            _pusty(kf)
            k.przebieg(_bez_postepu)                # pliki dopisane w ostatniej chwili
        _polecenie("mount", kf, blad="Nie udało się podłączyć nowego dysku")
        _sprawdz_nowy(kf, k)
    except BaseException:
        if os.path.ismount(kf) and not (bylo and _uuid_w(kf) != uuid):
            _polecenie("umount", "-l", kf)
        _zapisz_fstab(fstab)
        _jednostki(kf, bylo[0][5:] if bylo and bylo[0].startswith("UUID=") else None)
        _przeladuj()
        if stary and os.path.isdir(stary):
            _usun_pusty(kf)
            os.rename(stary, kf)
        elif bylo and not os.path.ismount(kf):
            _polecenie("mount", kf)
        if gotowe and os.path.isdir(gotowe):
            shutil.rmtree(gotowe, ignore_errors=True)
        raise


def _uuid_w(kf: str) -> str:
    return _polecenie("findmnt", "-rno", "UUID", "--mountpoint", kf)


def _na_system(kf: str, _uuid, baza: str, robocze: str, k: _Kopia):
    """Wpis w fstab znika na końcu: gdy wcześniej zgaśnie prąd, po starcie działa dotychczasowy dysk, na którym jest wszystko."""
    fstab, bylo, odlaczony = _czytaj_fstab(), wpis(kf), False
    try:
        _zamknij_udzial()
        k.przebieg(_bez_postepu)
        _odmontuj(kf)
        odlaczony = True
        _usun_pusty(kf)
        os.rename(robocze, kf)
        _utrwal(baza)
        _sprawdz_nowy(kf, k)
        _zapisz_fstab(_fstab_z(fstab, kf, None))
        _jednostki(kf, None)
        _przeladuj()
    except BaseException:
        if odlaczony:
            _zapisz_fstab(fstab)
            if bylo[0].startswith("UUID="):
                _jednostki(kf, bylo[0][5:])
            _przeladuj()
            if not os.path.ismount(kf) and os.path.isdir(kf) and not os.path.exists(os.path.join(kf, NOTATKA)):
                shutil.rmtree(kf, ignore_errors=True)
            _pusty(kf)
            _polecenie("mount", kf)
        raise


def sprzataj(cfg) -> bool:
    """Niedokończona kopia na dysku systemowym po zaniku prądu zajmowałaby miejsce, a nikt by jej nie widział."""
    p = os.path.join(os.path.dirname(cfg["katalog_odebrane"]), ROBOCZY)
    if os.path.isdir(p) and not os.path.islink(p):
        with backup.blokada():
            shutil.rmtree(p)
    return True


# ------------------------------------------------------------------ stary folder
def usun_stary(cfg, nazwa) -> str:
    kf = cfg["katalog_odebrane"]
    p = next((x for x in _stare(kf) if os.path.basename(x) == nazwa), None)
    if not p:
        raise Blad("Nie ma już tego folderu")
    if not podlaczony(kf):
        raise Blad(ODLACZONY)
    with backup.blokada():
        brak = [w for w, s in _drzewo(p).items() if st.S_ISREG(s.st_mode) and w.startswith("ODEBRANE_ZAKUP") and "/XML/" in w and not _ten_sam(os.path.join(kf, w), s)]
        if brak:
            raise Blad(f"W obecnym folderze brakuje faktur, które są w starym: {len(brak)}, np. {brak[0]}. Stary folder zostaje.")
        try:
            shutil.rmtree(p)
        except OSError as e:
            raise Blad(f"Nie udało się usunąć folderu {nazwa}: {e.strerror}") from None
    return backup._rozmiar(shutil.disk_usage(os.path.dirname(kf)).free)


def _ten_sam(p: str, s: os.stat_result) -> bool:
    try:
        return os.lstat(p).st_size == s.st_size
    except OSError as e:
        if e.errno in (errno.ENOENT, errno.ENOTDIR):
            return False
        raise
