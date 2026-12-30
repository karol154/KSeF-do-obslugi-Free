"""Test synchronizacji bez montowania: NAS i dysk to zwykłe katalogi. Prawdziwy udział i dysk: próba na maszynie wirtualnej."""
import datetime as dt, json, os, sys, tempfile
from contextlib import contextmanager
os.environ["KONF_KSEF_TEST"] = "1"; os.environ["KSEF_WYKAZ_URL"] = "http://127.0.0.1:9"
KAT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, KAT)
import konf_ksef
from ksef import backup, okno, synchronizacja

tmp = tempfile.mkdtemp()
backup.KATALOG, backup.ULOTNE = os.path.join(tmp, "lib"), os.path.join(tmp, "run")
KF = os.path.join(tmp, "faktury")
DYSK = [{"uuid": "AAAA-1111", "fs": "exfat", "urzadzenie": "/dev/x1", "punkt": None, "opis": "KOPIE, 32,0 GB, exFAT"}]
podlaczony = [True]
backup.dyski = lambda: DYSK if podlaczony[0] else []


@contextmanager
def cel(u, folder):
    if not podlaczony[0]: raise backup.Blad("Nie ma dysku USB")
    k = os.path.join(tmp, u["cel"], folder); os.makedirs(k, exist_ok=True)
    try: yield k
    except OSError as e: raise backup.Blad(backup._opis_os(e)) from None
backup.otworz_cel = cel
ZEGAR = [dt.datetime(2026, 12, 23, 10, 0)]
backup._teraz = lambda cfg: ZEGAR[0]
konf_ksef.KONFIG = os.path.join(tmp, "c.json")
json.dump({"katalog_danych": os.path.join(tmp, "dane"), "srodowisko": "test", "katalog_odebrane": KF}, open(konf_ksef.KONFIG, "w"))
cfg = konf_ksef.cfg_wczytaj()
ok = True
def sprawdz(n, w, info=""):
    global ok; ok &= bool(w); print(f"[{'OK' if w else 'BŁĄD'}] {n} {'' if w else info}")
def A(akcja, **kw): return okno.obsluz(konf_ksef, {"akcja": akcja, **kw})
def plik(wzgl, tresc=b"x"):
    p = os.path.join(KF, wzgl); os.makedirs(os.path.dirname(p), exist_ok=True); open(p, "wb").write(tresc); return p
def blad(fn, *a):
    try: fn(*a)
    except backup.Blad as e: return str(e)
    return ""

S1 = r"\\192.168.1.20\kopie\ksef dom"
sprawdz("adres NAS", backup.sciezka_nas(S1) == ("192.168.1.20", "kopie", "ksef dom") == backup.sciezka_nas("smb://192.168.1.20/kopie/ksef dom"))
sprawdz("złe adresy NAS", all(blad(backup.sciezka_nas, x) for x in ("", r"\\nas", r"\\nas\..\x", r"\\nas\a,uid=0", r"\\na s\a", r"\\-o\a", "\\\\nas\\a\nb")))

F = "ODEBRANE_ZAKUP/2026/2026-12/XML/ą_1.xml"
plik(F, "<ż/>".encode()); plik("WYSLANE_SPRZEDAZ/2026/2026-12/XML/a.xml", b"A" * 3000); plik("DO_WYSYLKI_BUFOR/czeka.xml", b"B")
plik("RAPORTY/r.xlsx"); plik("KOPIA_IMPORT/firmy.csv", b"TOKEN"); plik("RAPORTY/.x.tmp"); os.symlink("/etc/passwd", os.path.join(KF, "RAPORTY/link.xml"))

# ------------------------------------------------ kopie z wersji do 1p: nic nie działa, ustawienia zostają, NAS jest podpowiedzią
nas = {"folder": S1, "login": "ksef", "haslo": "Taj,ne=1"}; os.makedirs(backup.KATALOG)
stara = {"zakres": "system", "cel": "nas", "ile": 7, "od": "2026-01-01T00:00:00", "auto": {**backup.poczta.AUTO_DOMYSLNE, "kiedy": "codziennie", "godzina": "09:00"}, "haslo_kopii": "DlugieHaslo1", "nas": {"host": "192.168.1.20", "udzial": "kopie", "pod": "ksef dom", "login": "ksef", "haslo": "Taj,ne=1"}}
PU = os.path.join(backup.KATALOG, "ustawienia.json"); json.dump(stara, open(PU, "w")); json.dump({**stara, "cel": "usb", "zakres": "faktury", "nas": None, "usb": {"uuid": "AAAA-1111", "opis": "x"}}, open(os.path.join(backup.KATALOG, "usb_ustawienia.json"), "w"))
b = A("stan")["stan"]["backup"]; sprawdz("dawne: okno mówi, że kopie stoją, i podpowiada NAS bez hasła", b["bez_nastepcy"] and b["dawny_nas"] == {"folder": S1, "login": "ksef"} and "Taj,ne" not in json.dumps(b) and "DlugieHaslo1" not in json.dumps(b), b)
otwarte = []; _cel = backup.otworz_cel; backup.otworz_cel = lambda *a: otwarte.append(a) or _cel(*a); _k, backup.BAZA = backup.BAZA, tmp; json.dump({**cfg}, open(os.path.join(tmp, "config.json"), "w"))
def usluga(tryb):
    a, sys.argv = sys.argv, ["backup.py", tryb]
    try: backup.main()
    except SystemExit as e: return e.code
    finally: sys.argv = a
sprawdz("dawne: harmonogram niczego nie robi", usluga("auto") == 0 and not otwarte); sprawdz("dawne: tryby teraz i teraz-usb nie istnieją", all(isinstance(usluga(x), str) for x in ("teraz", "teraz-usb")) and not otwarte)
backup.BAZA, backup.otworz_cel = _k, _cel
sprawdz("dawne: akcje okna usunięte", all("Nieznana akcja" in A(x).get("blad", "") for x in ("backup_zapisz", "backup_teraz", "backup_lista", "backup_przywroc", "backup_konfiguracja", "backup_usun")))
r = A("sync_zapisz", cel="nas", nas={**nas, "haslo": ""}, kiedy="nie", godzina="20:00"); sprawdz("dawne: hasło NAS przechodzi do synchronizacji", r["ok"] and synchronizacja.wczytaj("nas")["nas"]["haslo"] == "Taj,ne=1" and r["stan"]["backup"]["bez_nastepcy"], r)
A("sync_usun", cel="nas"); sprawdz("dawne: ustawienia nietknięte (powrót do 1p)", json.load(open(PU)) == stara)

# ------------------------------------------------ synchronizacja z NAS i USB
S, SU = os.path.join(tmp, "nas", "ksef_odebrane"), os.path.join(tmp, "usb", "ksef_odebrane"); synchronizacja._nie_ten_serwer = lambda u: None
def drzewo(k): return {os.path.relpath(os.path.join(a, n), k): open(os.path.join(a, n), "rb").read() for a, _, l in os.walk(k) for n in l if not os.path.islink(os.path.join(a, n))}
r = A("sync_zapisz", cel="nas", nas=nas, kiedy="co_godzine", godzina="20:00"); y = r["stan"]["backup"]["sync"]
sprawdz("sync: zapis, hasło nie wraca, USB osobno", r["ok"] and "Taj,ne" not in json.dumps(r) and y["nas"]["ustawienia"]["nas"]["login"] == "ksef" and y["usb"]["ustawienia"] is None and oct(os.stat(synchronizacja._p_ust("nas")).st_mode & 0o777) == "0o600", r)
sprawdz("sync: puste hasło = zapisane", A("sync_zapisz", cel="nas", nas={**nas, "haslo": ""}, kiedy="co_godzine", godzina="20:00")["ok"] and synchronizacja.wczytaj("nas")["nas"]["haslo"] == "Taj,ne=1")
sprawdz("sync: złe dane odrzucone", not any(A("sync_zapisz", **{"cel": "usb", "usb": "AAAA-1111", "kiedy": "nie", "godzina": "20:00", **x})["ok"] for x in ({"cel": "ftp"}, {"usb": "/dev/sda"}, {"kiedy": "x"}, {"godzina": "25:00"})))
sprawdz("sync: hasło nie idzie do innego NAS", not A("sync_zapisz", cel="nas", nas={"folder": r"\\zly\x", "login": "ksef", "haslo": ""}, kiedy="nie", godzina="20:00")["ok"])
sprawdz("sync: przed pełną godziną nic", synchronizacja.uruchom(cfg, "auto", "nas") and drzewo(S) == {})
ZEGAR[0] = ZEGAR[0].replace(minute=0) + dt.timedelta(hours=1, minutes=3); w = synchronizacja.uruchom(cfg, "auto", "nas"); o = backup.info(cfg)["sync"]["nas"]["ostatnia"]; zr = {k: v for k, v in drzewo(KF).items() if not k.endswith(".tmp")}
sprawdz("sync: cały folder co do bajta, z KOPIA_IMPORT, bez .tmp i dowiązań", w and drzewo(S) == zr and "KOPIA_IMPORT/firmy.csv" in zr and o["nowe"] == len(zr), (o, set(zr) ^ set(drzewo(S))))
org = synchronizacja._kopiuj; kop = []; synchronizacja._kopiuj = lambda p, *a: (kop.append(p), org(p, *a))[1]
sprawdz("sync: drugi raz nic nie kopiuje", synchronizacja.uruchom(cfg, "teraz", "nas") and not kop and backup.info(cfg)["sync"]["nas"]["ostatnia"]["bez_zmian"] == len(zr))
os.utime(os.path.join(S, F), (1, 1)); synchronizacja.uruchom(cfg, "teraz", "nas"); sprawdz("sync: inna data, ta sama treść: bez kopiowania, data poprawiona", not kop and os.stat(os.path.join(S, F)).st_mtime > 1)
os.remove(os.path.join(KF, "RAPORTY/r.xlsx")); plik("WYSLANE_SPRZEDAZ/2026/2026-12/XML/a.xml", b"C" * 3001); plik("ODEBRANE_ZAKUP/nowy.xml"); open(os.path.join(S, "moj.txt"), "w").write("x"); synchronizacja.uruchom(cfg, "teraz", "nas"); o = backup.info(cfg)["sync"]["nas"]["ostatnia"]; q = drzewo(S)
sprawdz("sync: nowy i zmieniony skopiowane, usunięty i obcy zostają", (o["nowe"], o["zmienione"]) == (1, 1) and "RAPORTY/r.xlsx" in q and "moj.txt" in q and q["WYSLANE_SPRZEDAZ/2026/2026-12/XML/a.xml"] == b"C" * 3001 and not [x for x in q if "part" in x], o)
sprawdz("sync: kierunek tylko z serwera", "moj.txt" not in drzewo(KF) and not os.path.exists(os.path.join(KF, "RAPORTY/r.xlsx")))
os.makedirs(os.path.join(S, "RAPORTY/z.xlsx")); plik("RAPORTY/z.xlsx"); plik("RAPORTY/zz.xlsx"); w = synchronizacja.uruchom(cfg, "teraz", "nas"); b = backup.info(cfg)["sync"]["nas"]["blad"]
sprawdz("sync: jeden zły plik nie zatrzymuje reszty, ale jest zgłoszony", not w and "RAPORTY/z.xlsx" in b and os.path.exists(os.path.join(S, "RAPORTY/zz.xlsx")), b)
org_s = synchronizacja._suma; synchronizacja._suma = lambda p, e, z_dysku=False: b"zle" if z_dysku else org_s(p, e); plik("RAPORTY/y.xlsx"); w = synchronizacja.uruchom(cfg, "teraz", "nas"); synchronizacja._suma = org_s
sprawdz("sync: błędny odczyt po zapisie: plik nie trafia do kopii", not w and "błędy przy odczycie" in backup.info(cfg)["sync"]["nas"]["blad"] and not os.path.exists(os.path.join(S, "RAPORTY/y.xlsx")) and not os.path.exists(os.path.join(S, synchronizacja.CZESC)))
r = A("sync_zapisz", cel="usb", usb="AAAA-1111", kiedy="codziennie", godzina="21:00"); sprawdz("sync USB: osobne ustawienia", r["ok"] and r["stan"]["backup"]["sync"]["nas"]["ustawienia"]["kiedy"] == "co_godzine", r)
os.makedirs(SU, exist_ok=True); os.makedirs(os.path.join(tmp, "obcy")); os.symlink(os.path.join(tmp, "obcy"), os.path.join(SU, "RAPORTY")); w = synchronizacja.uruchom(cfg, "teraz", "usb")
sprawdz("sync USB: dowiązanie na dysku nie wyprowadza zapisu poza dysk", not w and "dowiązanie" in backup.info(cfg)["sync"]["usb"]["blad"] and not os.listdir(os.path.join(tmp, "obcy")))
os.remove(os.path.join(SU, "RAPORTY")); w = synchronizacja.uruchom(cfg, "teraz", "usb"); sprawdz("sync USB: cały folder", w and drzewo(SU) == {k: v for k, v in drzewo(KF).items() if not k.endswith(".tmp")})
podlaczony[0] = False; ZEGAR[0] = ZEGAR[0].replace(hour=21, minute=2); w = synchronizacja.uruchom(cfg, "auto", "usb"); s = A("stan")["stan"]["backup"]; podlaczony[0] = True
sprawdz("sync USB: brak dysku zgłoszony, NAS bez zmian", not w and "Nie ma dysku" in s["sync"]["usb"]["blad"] and "Nie ma dysku" not in s["sync"]["nas"]["blad"], s["sync"])
r = A("sync_usun", cel="nas"); sprawdz("sync: wyłączenie usuwa hasło, pliki i USB zostają", r["ok"] and not os.path.exists(synchronizacja._p_ust("nas")) and drzewo(S) and synchronizacja.wczytaj("usb"))
sprawdz("dawne: po ustawieniu synchronizacji ostrzeżenie znika", not A("stan")["stan"]["backup"]["bez_nastepcy"])

# ------------------------------------------------ przywracanie faktur
przed = drzewo(KF); os.remove(os.path.join(KF, F)); os.remove(os.path.join(KF, "KOPIA_IMPORT/firmy.csv")); os.remove(os.path.join(KF, "DO_WYSYLKI_BUFOR/czeka.xml")); plik("ODEBRANE_ZAKUP/nowy.xml", b"SERWER")
os.makedirs(os.path.join(SU, "ODEBRANE_ZAKUP/2025")); open(os.path.join(SU, "ODEBRANE_ZAKUP/2025/ze_starego_zip.xml"), "w").write("Z"); open(os.path.join(SU, "obcy.txt"), "w").write("Z"); os.symlink("/etc/passwd", os.path.join(SU, "RAPORTY/haslo.xml"))
s0 = os.stat(os.path.join(SU, F)).st_mtime; r = A("sync_przywroc", cel="usb")
sprawdz("przywracanie: brakujące faktury wracają, także ze starego ZIP", r["ok"] and open(os.path.join(KF, F), "rb").read() == przed[F] and os.stat(os.path.join(KF, F)).st_mtime == s0 and os.path.exists(os.path.join(KF, "ODEBRANE_ZAKUP/2025/ze_starego_zip.xml")), r)
sprawdz("przywracanie: istniejące bez zmian, bufor, import, obce i dowiązania nie", open(os.path.join(KF, "ODEBRANE_ZAKUP/nowy.xml"), "rb").read() == b"SERWER" and not any(os.path.lexists(os.path.join(KF, x)) for x in ("DO_WYSYLKI_BUFOR/czeka.xml", "KOPIA_IMPORT/firmy.csv", "obcy.txt", "RAPORTY/haslo.xml")))
r = A("sync_przywroc", cel="usb"); sprawdz("przywracanie: drugi raz nic", r["ok"] and "Przywrócone pliki: 0" in r["info"], r); sprawdz("przywracanie: wymaga ustawień", not A("sync_przywroc", cel="nas")["ok"])
podlaczony[0] = False; sprawdz("przywracanie: brak dysku", "Nie ma dysku" in A("sync_przywroc", cel="usb").get("blad", "")); podlaczony[0] = True

print("\nWYNIK:", "wszystko OK" if ok else "są błędy"); sys.exit(not ok)
