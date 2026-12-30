"""Przeniesienie folderu faktur na inny dysk: kopia, wybór dysku, blokady przy odłączonym dysku. Montowanie: próba na maszynie wirtualnej."""
import json, os, shutil, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ["KONF_KSEF_TEST"] = "1"; os.environ["KSEF_WYKAZ_URL"] = "http://127.0.0.1:9"
import konf_ksef
from ksef import backup, nosnik, okno, synchronizacja
tmp = tempfile.mkdtemp(); KF = os.path.join(tmp, "ksef_odebrane"); ZLE = []
backup.KATALOG, backup.ULOTNE = os.path.join(tmp, "var"), os.path.join(tmp, "run"); nosnik.FSTAB = os.path.join(tmp, "fstab"); konf_ksef.KONFIG = os.path.join(tmp, "config.json")
cfg = {"katalog_danych": os.path.join(tmp, "dane"), "srodowisko": "test", "katalog_odebrane": KF}; json.dump(cfg, open(konf_ksef.KONFIG, "w"))
def sprawdz(n, w, i=""):
    print(f"[{'OK' if w else 'BŁĄD'}] {n} {'' if w else i}"); w or ZLE.append(n)
def blad(fn, *a):
    try: fn(*a)
    except backup.Blad as e: return str(e)
    return ""
def plik(w, t=b"x", k=KF): p = os.path.join(k, w); os.makedirs(os.path.dirname(p), exist_ok=True); open(p, "wb").write(t); return p
def A(akcja, **kw): return okno.obsluz(konf_ksef, {"akcja": akcja, **kw})
F = "ODEBRANE_ZAKUP/2026/2026-12/XML/Zażółć.xml"; plik(F, b"A" * 3000000); plik("ODEBRANE_ZAKUP/2026/2026-12/PDF/a.pdf"); plik("KOPIA_IMPORT/k.konf"); os.makedirs(os.path.join(KF, "RAPORTY")); os.chmod(os.path.join(KF, "KOPIA_IMPORT"), 0o2770); os.chmod(plik("p"), 0o640); os.symlink("/etc", os.path.join(KF, "dow"))

# kopia
D = os.path.join(tmp, "nowy"); os.mkdir(D); os.makedirs(backup.ULOTNE); k = nosnik._Kopia(KF, D); n = k.przebieg()
sprawdz("kopia: wszystkie pliki, puste foldery, prawa i daty", n == 4 and {w: nosnik._odcisk(s) for w, s in nosnik._drzewo(D).items()} == {w: nosnik._odcisk(s) for w, s in nosnik._drzewo(KF).items()}
        and os.stat(os.path.join(D, "KOPIA_IMPORT")).st_mode & 0o7777 == 0o2770 and os.stat(os.path.join(D, "p")).st_mode & 0o777 == 0o640 and os.path.isdir(os.path.join(D, "RAPORTY")) and not os.path.lexists(os.path.join(D, "dow")))
sprawdz("kopia: drugi przebieg nic nie robi", k.przebieg() == 0)
plik("KOPIA_IMPORT/k.konf", b"nowe!"); plik("RAPORTY/r.xlsx"); os.remove(os.path.join(KF, "p")); k.przebieg()
sprawdz("kopia: zmiany w trakcie dogrywane, usunięty znika", open(os.path.join(D, "KOPIA_IMPORT/k.konf"), "rb").read() == b"nowe!" and os.path.exists(os.path.join(D, "RAPORTY/r.xlsx")) and not os.path.exists(os.path.join(D, "p")) and k.przebieg() == 0)
org = nosnik._polecenie; nosnik._polecenie = lambda *a, **kw: open(os.path.join(D, "RAPORTY/z"), "wb").write(b"ZZ") if a[0] == "sync" else org(*a, **kw)
plik("RAPORTY/z", b"zz"); b = blad(k.przebieg); nosnik._polecenie = org; sprawdz("kopia: przekłamany plik wykryty", "inną zawartość" in b, b); os.remove(os.path.join(KF, "RAPORTY/z"))

# fstab
FS = f"# komentarz {KF}\nUUID=R / ext4 defaults 0 1\nUUID=stary {KF} ext4 nofail 0 2\nUUID=x {KF}_inne ext4 defaults 0 2\n"
sprawdz("fstab: tylko nasz wpis", nosnik._fstab_z(FS, KF, "NOWY") == FS.replace(f"UUID=stary {KF} ext4 nofail 0 2\n", "") + "NOWY\n" and nosnik._fstab_z(nosnik._fstab_z(FS, KF, None), KF, None).count("\n") == 3)

# dyski
def cz(p, fs=None, uuid=None, mp=None, size=9 * 10 ** 9, **k): return {"path": p, "type": "part", "fstype": fs, "uuid": uuid, "mountpoint": mp, "mountpoints": [mp], "size": size, **k}
def dysk(p, *dz, **k): return {"path": p, "type": "disk", "size": 9 * 10 ** 9, "mountpoint": None, "mountpoints": [None], "children": list(dz), **k}
LS = [dysk("/dev/mmcblk0", cz("/dev/mmcblk0p2", "ext4", "R", "/"), cz("/dev/mmcblk0p9", "ext4", "S")), dysk("/dev/mmcblk0boot0"), dysk("/dev/sda", cz("/dev/sda1", "ext4", "D1", label="SSD")), dysk("/dev/sdb", cz("/dev/sdb1", "exfat", "E1")),
      dysk("/dev/sdc", cz("/dev/sdc1", "ext4", "K1"), cz("/dev/sdc2", "ext4", "K2")), dysk("/dev/sdd", model="Pusty"), dysk("/dev/sde", cz("/dev/sde1", "ext4", "FST")), dysk("/dev/sdf", cz("/dev/sdf1", "ext4", "M", size=10 ** 6))]
FST = [["UUID=R", "/", "ext4"], ["UUID=fst", "/dane", "ext4"]]; backup._lsblk = lambda: LS; backup._fstab = lambda: FST
backup._zapisz(synchronizacja._p_ust("usb"), {"cel": "usb", "usb": {"uuid": "K1", "opis": "k"}, "kiedy": "nie", "godzina": "20:00", "od": None})
d = {x["urzadzenie"]: x["powod"] for x in nosnik.dyski(KF)}
sprawdz("dyski: bez systemowego, z fstab i za małych; powody", d == {"/dev/sda1": "", "/dev/sdb1": "format", "/dev/sdc1": "kopia", "/dev/sdc2": "kopia", "/dev/sdd": "format"}, d)
sprawdz("odmowa: exFAT, dysk kopii, systemowy, obcy", "ext4" in blad(nosnik.zapisz, cfg, "E1") and "synchronizacji" in blad(nosnik.zapisz, cfg, "K2") and blad(nosnik.zapisz, cfg, "R") and blad(nosnik.zapisz, cfg, "") and "już na dysku systemowym" in blad(nosnik.zapisz, cfg, "system"))
sprawdz("wybór dysku zapisany", nosnik.zapisz(cfg, "D1")["dokad"] == "D1" and os.stat(nosnik._p_ust()).st_mode & 0o777 == 0o600)

# odłączony dysk
s = A("stan")["stan"]; sprawdz("stan: na dysku systemowym", s["nosnik"]["podlaczony"] and not s["nosnik"]["osobny"] and s["dysk"], s["nosnik"])
FST.append(["UUID=D1", KF, "ext4"]); s = A("stan"); sprawdz("odłączony: okno działa i to pokazuje", s["ok"] and not s["stan"]["nosnik"]["podlaczony"] and s["stan"]["dysk"] is None and s["stan"]["kopie"]["pliki"] == [], s)
sprawdz("odłączony: nic nie pisze do folderu", all("odłączony" in A(a).get("blad", "") for a in ("teraz", "raport_excel", "eksport", "import_pliku", "sync_teraz", "sync_przywroc", "nosnik_przenies", "usluga")))
try: konf_ksef.app.odbierz(konf_ksef.cfg_wczytaj(), "9996731084"); b = ""
except Exception as e: b = str(e)
sprawdz("odłączony: odbiór odmawia", "odłączony" in b, b); FST.pop()

# w trakcie przenoszenia
with backup.blokada():
    json.dump({"co": nosnik.CO, "etap": "x", "ile": ""}, open(backup._p_postep(), "w")); r = [A("usluga", polecenie="restart"), A("raport_excel"), A("firma_zapisz")]; q = A("stan")
sprawdz("w trakcie: zmiany zablokowane, stan działa", all("Trwa przenoszenie" in x.get("blad", "") for x in r) and q["ok"] and q["stan"]["backup"]["trwa"]["co"] == nosnik.CO, r); os.remove(backup._p_postep())

P = os.path.join(tmp, nosnik.ROBOCZY); os.makedirs(os.path.join(P, "a")); nosnik.sprzataj(cfg); sprawdz("resztki po zaniku prądu sprzątane", not os.path.exists(P) and os.path.isdir(KF))

# stary folder
ST = KF + "_stary_2026-12-25_10-00-00"; shutil.copytree(KF, ST, symlinks=True); plik("RAPORTY/tylko_stary.xlsx", k=ST); plik("ODEBRANE_ZAKUP/2026/2026-12/XML/brak.xml", k=ST)
sprawdz("stary: brak faktury w obecnym wstrzymuje usunięcie", "brakuje faktur" in A("nosnik_usun_stary", nazwa=os.path.basename(ST)).get("blad", "") and os.path.isdir(ST))
os.remove(os.path.join(ST, "ODEBRANE_ZAKUP/2026/2026-12/XML/brak.xml")); sprawdz("stary: zła nazwa odrzucona", not A("nosnik_usun_stary", nazwa="../ksef_odebrane")["ok"] and not A("nosnik_usun_stary", nazwa="ksef_odebrane")["ok"])
r = A("nosnik_usun_stary", nazwa=os.path.basename(ST)); sprawdz("stary: usunięty, obecny zostaje", r["ok"] and not os.path.exists(ST) and os.path.exists(os.path.join(KF, F)) and r["stan"]["nosnik"]["stare"] == [], r)
shutil.rmtree(tmp); print("\nWYNIK:", "są błędy" if ZLE else "wszystko OK"); sys.exit(bool(ZLE))
