"""Synchronizacja całego folderu ksef_odebrane z NAS i z dyskiem USB: na miejscu kopii jest taki sam folder jak na serwerze.

Tylko w jedną stronę, z serwera na NAS albo dysk. Nowe i zmienione pliki są kopiowane, usunięte na serwerze zostają w kopii.
Plik trafia najpierw pod nazwę tymczasową, jest odczytywany z powrotem i dopiero wtedy zastępuje poprzedni.
Montowanie, blokada, postęp i próby są w backup.py. Ustawienia: /var/lib/ksef-backup/synchronizacja.json i synchronizacja_usb.json.
"""
from __future__ import annotations

import errno
import hashlib
import os
import shutil
import socket
import stat as st
import time

from . import backup, csv_faktura, poczta, weryfikacja
from .backup import BLOK, Blad

FOLDER = "ksef_odebrane"
KIEDY = {"nie": "Tylko ręcznie", "co_godzine": "Co godzinę", "codziennie": "Codziennie"}
CZESC = ".ksef_synchronizacja.part"
# kłopot z jednym plikiem (np. otwarty na NAS w Excelu albo zabroniona nazwa) nie zatrzymuje reszty
JEDEN_PLIK = (errno.EACCES, errno.EPERM, errno.EBUSY, errno.ETXTBSY, errno.EINVAL, errno.EILSEQ, errno.ENAMETOOLONG, errno.EISDIR, errno.ENOTDIR, errno.EEXIST)


CO = {"nas": "synchronizacja z NAS", "usb": "synchronizacja z USB"}       # dwie niezależne, każda z własnymi ustawieniami
_PLIKI = {"nas": "synchronizacja", "usb": "synchronizacja_usb"}


def _p_ust(cel): return os.path.join(backup.KATALOG, _PLIKI[cel] + ".json")
def _p_stan(cel): return os.path.join(backup.KATALOG, _PLIKI[cel] + "_stan.json")


def wczytaj(cel: str) -> dict | None:
    return backup._json(_p_ust(cel))


def zapisz(cfg, z: dict, cel: str) -> dict:
    stare = wczytaj(cel) or {}
    if cel == "nas":
        miejsce = backup.sprawdz_nas(z.get("nas") or {}, stare.get("nas"), backup.dawny_nas())
    else:
        miejsce = backup.sprawdz_usb(z.get("usb"), stare.get("usb"))
    kiedy = z.get("kiedy")
    if kiedy not in KIEDY:
        raise Blad("Wybierz, jak często synchronizować")
    try:
        godzina = poczta.sprawdz_auto({"godzina": z.get("godzina")})["godzina"]
    except ValueError as e:
        raise Blad(str(e).replace("raportu", "synchronizacji")) from None
    u = {"cel": cel, cel: miejsce, "kiedy": kiedy, "godzina": godzina, "od": stare.get("od")}
    if not u["od"] or (kiedy, godzina) != (stare.get("kiedy"), stare.get("godzina")):
        u["od"] = backup._teraz(cfg).isoformat(timespec="seconds")      # samo zapisanie niczego nie uruchamia
    backup._zapisz(_p_ust(cel), u)
    return u


def usun(cel: str):
    for p in (_p_ust(cel), _p_stan(cel)):
        if os.path.exists(p):
            os.remove(p)


def opis_celu(u: dict) -> str:
    return backup.opis_celu(u) + ("\\" if u["cel"] == "nas" else ", folder ") + FOLDER


def _nie_ten_serwer(u: dict):
    """Adres własnego udziału kopiowałby folder sam w siebie."""
    if u["cel"] != "nas":
        return                          # dysku systemowego i dysku z fakturami nie ma na liście dysków USB
    ip = backup._adres_ip(u["nas"]["host"])
    try:
        with socket.socket(socket.AF_INET6 if ":" in ip else socket.AF_INET) as s:
            s.bind((ip, 0))
    except OSError:
        return
    raise Blad("To jest adres tego serwera, a nie NAS. Podaj adres NAS.")


def probuj(u: dict) -> str:
    _nie_ten_serwer(u)
    return backup.probuj(u, FOLDER)


# ------------------------------------------------------------------ jeden plik
def _suma(p, etap, z_dysku=False) -> bytes:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        if z_dysku:
            os.posix_fadvise(f.fileno(), 0, 0, os.POSIX_FADV_DONTNEED)
        while b := f.read(BLOK):
            h.update(b)
            backup._postep(etap)
    return h.digest()


def _aktualny(p, s: os.stat_result, cel) -> bool | None:
    """None: nie ma go w kopii. Część NAS i dyski FAT nie zachowują dokładnej daty pliku, wtedy porównywana jest treść."""
    try:
        c = os.lstat(cel)
    except FileNotFoundError:
        return None
    if not st.S_ISREG(c.st_mode):
        raise OSError(errno.EISDIR, "to nie jest plik")
    if c.st_size != s.st_size:
        return False
    if abs(c.st_mtime - s.st_mtime) <= 2:
        return True
    if _suma(p, "Porównywanie plików") != _suma(cel, "Porównywanie plików"):
        return False
    _data(cel, s)                   # żeby następnym razem nie czytać go znowu
    return True


def _data(p, s: os.stat_result):
    try:
        os.utime(p, ns=(s.st_mtime_ns, s.st_mtime_ns))
    except OSError:
        pass


def _bez_dowiazan(kat, podkat):
    """Dysk z ext4 mógłby mieć na miejscu folderu dowiązanie, a program pisze jako root."""
    if os.path.realpath(os.path.join(kat, podkat)) != os.path.normpath(os.path.join(os.path.realpath(kat), podkat)):
        raise Blad(f"W kopii na miejscu folderu {podkat} jest dowiązanie, przerwano dla bezpieczeństwa")


def _kopiuj(p, czesc, razem: list[int]) -> bool:
    """Kopia pod nazwą tymczasową, sprawdzona. False: plik zniknął w międzyczasie."""
    try:
        fd = os.open(p, os.O_RDONLY | os.O_NOFOLLOW)
    except FileNotFoundError:
        return False
    if os.path.lexists(czesc):          # po zaniku prądu
        os.remove(czesc)
    h = hashlib.sha256()
    with os.fdopen(fd, "rb") as we, open(czesc, "xb") as wy:
        s = os.fstat(we.fileno())
        while b := we.read(BLOK):
            wy.write(b)
            h.update(b)
            razem[0] += len(b)
            backup._postep("Kopiowanie plików", razem[0])
        backup._bez_pamieci(wy)
    if _suma(czesc, "Sprawdzanie", z_dysku=True) != h.digest():
        raise Blad("Zapisany plik ma błędy przy odczycie. Sprawdź dysk, na którym jest kopia, i spróbuj jeszcze raz.")
    _data(czesc, s)
    return True


# ------------------------------------------------------------------ uszkodzone faktury
def _tresc(p) -> bytes:
    fd = os.open(p, os.O_RDONLY | os.O_NOFOLLOW)
    with os.fdopen(fd, "rb") as f:
        return f.read()


def _dobry(p, wzgl: str, hashe: dict) -> bool:
    """Faktura XML: zgodna ze skrótem z KSeF, a bez skrótu przynajmniej czytelna. Inne pliki: niepuste."""
    try:
        if not wzgl.endswith(".xml"):
            return os.lstat(p).st_size > 0
        xml, skrot = _tresc(p), hashe.get(wzgl[:-4].rsplit("_", 1)[-1])
        return weryfikacja.sprawdz(xml, skrot)["zgodne"] if skrot else csv_faktura.czy_xml(xml)
    except OSError:
        return False


def _skroty(cfg) -> dict:
    k = cfg.get("katalog_danych") or "dane"
    try:
        return weryfikacja.skroty(k if os.path.isabs(k) else os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), k))
    except (OSError, ValueError):       # bez skrótów zostaje sprawdzenie, czy plik jest czytelny
        return {}


# ------------------------------------------------------------------ cały folder
def wykonaj(cfg, u: dict) -> dict:
    t0, zrodlo = time.monotonic(), backup.folder_faktur(cfg)
    backup._postep("Łączenie z miejscem kopii", od_razu=True)
    _nie_ten_serwer(u)
    nowe = zmienione = bez_zmian = 0
    razem, klopoty, znane, zle, hashe = [0], [], set(), [], _skroty(cfg)
    with backup.otworz_cel(u, FOLDER) as kat:
        czesc = os.path.join(kat, CZESC)
        try:
            for p, wzgl in backup._pliki_faktur(zrodlo):
                backup._postep("Porównywanie plików", razem[0])
                cel = os.path.join(kat, wzgl)
                try:
                    s = os.lstat(p)
                except FileNotFoundError:
                    continue
                podkat = os.path.dirname(wzgl)
                try:
                    if podkat not in znane:
                        _bez_dowiazan(kat, podkat)
                        os.makedirs(os.path.dirname(cel), mode=0o700, exist_ok=True)
                        znane.add(podkat)
                    jest = _aktualny(p, s, cel)
                except OSError as e:
                    if e.errno not in JEDEN_PLIK:
                        raise
                    klopoty.append((wzgl, e))
                    continue
                if jest:
                    bez_zmian += 1
                    continue
                if jest is False and not _dobry(p, wzgl, hashe) and _dobry(cel, wzgl, hashe):
                    zle.append(wzgl)            # w kopii jest dobra faktura, uszkodzony plik z serwera jej nie zastąpi
                    continue
                if not _kopiuj(p, czesc, razem):
                    continue
                try:
                    os.replace(czesc, cel)
                except OSError as e:
                    if e.errno not in JEDEN_PLIK:
                        raise
                    klopoty.append((wzgl, e))
                    continue
                nowe, zmienione = nowe + (jest is None), zmienione + (jest is False)
        finally:
            try:
                os.remove(czesc)
            except OSError:
                pass
        wolne = backup._rozmiar(shutil.disk_usage(kat).free)
    if klopoty:
        wzgl, e = klopoty[0]
        raise Blad(f"Skopiowane pliki: {nowe + zmienione}, ale nie udało się zapisać: {len(klopoty)}, np. {wzgl} ({e.strerror}). "
                   "Zamknij ten plik, jeśli jest otwarty w kopii, i sprawdź prawo zapisu.")
    if zle:
        raise Blad(f"Skopiowane pliki: {nowe + zmienione}. Uszkodzone pliki na serwerze: {len(zle)}, np. {zle[0]}. W kopii są dobre i zostały bez zmian. "
                   "Naciśnij „Przywróć faktury”, żeby naprawić serwer.")
    return {"nowe": nowe, "zmienione": zmienione, "bez_zmian": bez_zmian, "pliki": nowe + zmienione + bez_zmian, "rozmiar": backup._rozmiar(razem[0]),
            "sekundy": round(time.monotonic() - t0), "gdzie": opis_celu(u), "wolne": wolne}


def przywroc(cfg, cel: str, konto=None) -> dict:
    """Dogrywa na serwer faktury i raporty, których na nim brakuje, i naprawia uszkodzone. Innych plików nie zmienia. Z folderów pełnej wersji bierze
    tylko wysłane faktury: faktura z bufora mogła już pójść do KSeF i pełna wersja wysłałaby ją drugi raz."""
    u = wczytaj(cel)
    if not u:
        raise Blad("Najpierw zapisz ustawienia synchronizacji")
    kf, f = os.path.realpath(backup.folder_faktur(cfg)), cfg["foldery"]
    wolno = (f.get("sprzedaz", "WYSLANE_SPRZEDAZ"), f["zakup"], *(f"{f['zakup']}_{s}" for s in ("TEST", "DEMO", "PROD")), "RAPORTY")
    nowe = byly = naprawione = 0
    hashe = _skroty(cfg)
    with backup.blokada(), backup.otworz_cel(u, FOLDER) as kat:
        for p, wzgl in backup._pliki_faktur(kat):
            if wzgl.split("/")[0] not in wolno or "/" not in wzgl or "\\" in wzgl:
                continue
            do = os.path.join(kf, wzgl)
            if jest := os.path.lexists(do):
                if os.path.islink(do) or not os.path.isfile(do) or _dobry(do, wzgl, hashe) or not _dobry(p, wzgl, hashe):
                    byly += 1
                    continue
            fd = os.open(p, os.O_RDONLY | os.O_NOFOLLOW)        # czyta root, zapisuje konto usługi
            with os.fdopen(fd, "rb") as we, backup._jako_konto(konto):
                try:
                    _zapisz_na_serwer(we, do)
                except OSError as e:
                    raise Blad(f"Nie udało się zapisać pliku {wzgl} na serwerze: {e.strerror}. Przywrócone wcześniej pliki: {nowe}.") from None
            nowe, naprawione = nowe + (not jest), naprawione + jest
    if not nowe + byly + naprawione:
        raise Blad(f"Nie ma tam żadnych faktur ani raportów: {opis_celu(u)}")
    return {"nowe": nowe, "byly": byly, "naprawione": naprawione}


def _zapisz_na_serwer(we, do: str):
    kat, s = os.path.dirname(do), os.fstat(we.fileno())
    os.makedirs(kat, mode=0o750, exist_ok=True)
    if os.path.realpath(kat) != kat:
        raise Blad("W folderze faktur jest dowiązanie, przerwano dla bezpieczeństwa")
    tmp = os.path.join(kat, f".przywracanie-{os.getpid()}.tmp")
    try:
        with open(tmp, "xb") as wy:
            shutil.copyfileobj(we, wy, BLOK)
            wy.flush()
            os.fsync(wy.fileno())
        os.chmod(tmp, 0o640)
        os.utime(tmp, ns=(s.st_mtime_ns, s.st_mtime_ns))
        os.rename(tmp, do)
    finally:
        if os.path.lexists(tmp):
            os.remove(tmp)


def uruchom(cfg, tryb: str, cel: str) -> bool:
    """tryb: auto (tylko gdy minął termin) albo teraz."""
    u = wczytaj(cel)
    if not u:
        if tryb == "teraz":
            raise Blad("Najpierw zapisz ustawienia synchronizacji")
        return True
    s, klucz = backup._json(_p_stan(cel), {}), None
    if tryb == "auto":
        t = poczta.zalegly_termin(_auto(u), u["od"], s, backup._teraz(cfg))
        if not t:
            return True
        klucz = t.isoformat()

    def zrob():
        w = wykonaj(cfg, u)
        return w, f"nowe {w['nowe']}, zmienione {w['zmienione']}, bez zmian {w['bez_zmian']}, {w['sekundy']} s"
    return backup.przebieg(cfg, CO[cel], _p_stan(cel), s, klucz, f"{tryb} -> {opis_celu(u)}", zrob)


def _auto(u: dict) -> dict:
    return {**poczta.AUTO_DOMYSLNE, "kiedy": u["kiedy"], "godzina": u["godzina"]}


def info(cfg, cel: str, trwa: dict | None) -> dict:
    """Dla okna, bez haseł."""
    u, s = wczytaj(cel), backup._json(_p_stan(cel), {})
    nast = poczta.nastepny_termin(_auto(u), backup._teraz(cfg)) if u else None
    return {"ustawienia": {**u, "nas": backup.nas_bez_hasla(u.get("nas")), "gdzie": opis_celu(u)} if u else None,
            "nastepna": f"{nast:%Y-%m-%d %H:%M}" if nast else "", "ostatnia": s.get("ostatnia"), "blad": backup.blad_stanu(s, trwa, CO[cel])}
