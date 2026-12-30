"""Test konf_ksef bez sieci: firma, token, harmonogram, eksport/import (szyfrowany), raport Excel z odebranych faktur
oraz sesja menu sterowana z stdin."""
import io, json, os, subprocess, sys, tempfile
os.environ["KONF_KSEF_TEST"] = "1"; os.environ["KSEF_WYKAZ_URL"] = "http://127.0.0.1:9"
from contextlib import redirect_stdout
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import atrapa_ksef, ksef, ksef_app, konf_ksef
from openpyxl import load_workbook

atrapa_ksef.start(8766)
ksef.ENVIRONMENTS["test"] = ksef_app.ENVIRONMENTS["test"] = "http://127.0.0.1:8766/v2"
tmp = tempfile.mkdtemp()
cfgp = os.path.join(tmp, "config.json")
json.dump({"katalog_danych": os.path.join(tmp, "dane"), "srodowisko": "test", "katalog_odebrane": os.path.join(tmp, "ksef_odebrane")}, open(cfgp, "w"))
K = lambda *a: konf_ksef.main(["--config", cfgp, *a])
ok = True
def sprawdz(nazwa, w, info=""):
    global ok; ok &= bool(w); print(f"[{'OK' if w else 'BŁĄD'}] {nazwa} {info}")

from ksef import nip as nipmod
A, B = nipmod.losowy_nip(), nipmod.losowy_nip()
K("firma-dodaj", "--nip", A, "--nazwa", "Alfa Test Sp. z o.o.", "--cert-testowy")
try:
    K("firma-dodaj", "--nip", B, "--nazwa", "Beta"); sprawdz("druga firma odrzucona", False)
except SystemExit as e:
    sprawdz("druga firma odrzucona", "jedną firmę" in str(e))
try:
    K("firma-dodaj", "--nip", "1234567890", "--nazwa", "Zły NIP"); sprawdz("odrzucenie złego NIP", False)
except SystemExit as e:
    sprawdz("odrzucenie złego NIP", "Niepoprawny" in str(e))
cfg = konf_ksef.cfg_wczytaj.__globals__["app"].wczytaj_config(cfgp)
sprawdz("firma w config.json", ksef_app.lista_nip(cfg) == [A])

# token: wydany przez KSeF (atrapa), potem ten sam wpisany ręcznie
konf_ksef.KONFIG = cfgp
ksef_app.token_utworz(cfg, A); tok = json.load(open(os.path.join(tmp, "dane/firmy", A, "token.json")))["token"]
os.environ["KSEF_TOKEN"] = tok
K("token-ustaw", "--nip", A)
sprawdz("token wpisany ręcznie działa (logowanie tokenem)", konf_ksef.token_sprawdz(cfg, A)[0])
try:
    K("harmonogram", "--odbior", "25:00"); sprawdz("walidacja godzin", False)
except SystemExit as e:
    sprawdz("walidacja godzin (25:00 odrzucone)", True)
K("harmonogram", "--odbior", "08:15", "--srodowisko", "test")
c2 = json.load(open(cfgp))
sprawdz("harmonogram zapisany", c2["harmonogram"] == {"odbior": ["08:15"]})

cfg = ksef_app.wczytaj_config(cfgp)
for t in ("Online", "Offline", "Offline"): atrapa_ksef.dodaj(B, A, tryb=t)
ksef_app.odbierz(cfg, A)

# raport
plik, d = konf_ksef.zrob_raport(cfg, None, os.path.join(tmp, "raport.xlsx"))
wb = load_workbook(plik)
sprawdz("raport ma arkusze", wb.sheetnames == ["Zestawienie", "Anty-scam"], wb.sheetnames)
sprawdz("raport: 3 odebrane, SHA-256 zgodne", len(d["odebrane"]) == 3 and all(x["sha_zgodny"] == "tak" for x in d["odebrane"]))

# eksport -> import na "nowym serwerze"
os.environ["KONF_KSEF_HASLO"] = "TajneHaslo123"
usb = os.path.join(tmp, "usb"); os.makedirs(usb)
K("eksport", "--plik", os.path.join(usb, "ksef.konf"))
surowy = open(os.path.join(usb, "ksef.konf")).read()
sprawdz("plik eksportu nie zawiera tokena jawnym tekstem", tok not in surowy and "BEGIN PRIVATE KEY" not in surowy)
os.environ["KONF_KSEF_HASLO"] = "zlehaslo!!"
try:
    konf_ksef.odczytaj(os.path.join(usb, "ksef.konf"), "zlehaslo!!"); sprawdz("złe hasło odrzucone", False)
except ValueError:
    sprawdz("złe hasło odrzucone", True)
os.environ["KONF_KSEF_HASLO"] = "TajneHaslo123"
nowy = tempfile.mkdtemp(); cfg2p = os.path.join(nowy, "config.json")
json.dump({"katalog_danych": os.path.join(nowy, "dane"), "srodowisko": "test", "katalog_odebrane": os.path.join(nowy, "ksef_odebrane")}, open(cfg2p, "w"))
konf_ksef.main(["--config", cfg2p, "import", "--plik", os.path.join(usb, "ksef.konf")])
cfg2 = ksef_app.wczytaj_config(cfg2p)
sprawdz("import: firma i harmonogram", ksef_app.lista_nip(cfg2) == [A] and cfg2["harmonogram"]["odbior"] == ["08:15"])
sprawdz("import: token działa po imporcie", konf_ksef.token_sprawdz(cfg2, A)[0])
sprawdz("import: klucz prywatny ma prawa 600", oct(os.stat(os.path.join(cfg2["katalog_danych"], "firmy", A, "klucz.pem")).st_mode & 0o777) == "0o600")

import builtins
stary_input = builtins.input; konf_ksef.nosniki = lambda: []; csv_dir = tempfile.mkdtemp(); C = nipmod.losowy_nip()
nowy3 = tempfile.mkdtemp(); cfg3p = os.path.join(nowy3, "config.json")
json.dump({"srodowisko": "test", "katalog_danych": os.path.join(nowy3, "dane"), "katalog_odebrane": os.path.join(nowy3, "ksef_odebrane")}, open(cfg3p, "w"))
konf_ksef.main(["--config", cfg3p, "firma-dodaj", "--nip", C, "--nazwa", "Gamma"])
# menu 9: ustawienia programu (bez firm i tokenów) – eksport do JSON, import z podglądem i walidacją
konf_ksef.KONFIG = cfgp
up = os.path.join(csv_dir, "ustawienia.json")
K("csv", "--separator", ",", "--kodowanie", "windows-1250")
K("ustawienia-eksport", "--plik", up)
uj = json.load(open(up, encoding="utf-8"))
sprawdz("ustawienia: czytelny JSON bez firmy, tokenu i katalogu danych",
        uj["format"] == "konf_ksef-ustawienia-1" and "firma_nip" not in uj["ustawienia"] and "katalog_danych" not in uj["ustawienia"]
        and tok not in open(up, encoding="utf-8").read() and uj["ustawienia"]["harmonogram"]["odbior"] == ["08:15"])
c3_przed = json.load(open(cfg3p))
buf = io.StringIO()
with redirect_stdout(buf):
    konf_ksef.main(["--config", cfg3p, "ustawienia-import", "--plik", up])
sprawdz("ustawienia: podgląd bez --zastosuj nic nie zmienia", json.load(open(cfg3p)) == c3_przed
        and "csv_separator" in buf.getvalue() and "Podgląd" in buf.getvalue(), buf.getvalue()[-120:])
konf_ksef.main(["--config", cfg3p, "ustawienia-import", "--plik", up, "--zastosuj"])
c3 = ksef_app.wczytaj_config(cfg3p)
sprawdz("ustawienia: import zastosowany, firmy zostały", c3["csv_separator"] == "," and c3["csv_kodowanie"] == "windows-1250"
        and c3["harmonogram"]["odbior"] == ["08:15"] and ksef_app.lista_nip(c3) == [C])
uj["ustawienia"].update({"srodowisko": "produkcja", "harmonogram": {"odbior": ["25:00"]},
                         "csv_separator": "|", "odbior_dni_wstecz": 7, "pdf": False, "foldery": {"zakup": "../x"},
                         "firma_nip": "1234567890", "katalog_odebrane": "wzgledna", "erp_konwerter": "optima", "erp_ustawienia": {"optima": {"rejestr": "X"}}})
json.dump(uj, open(up, "w", encoding="utf-8"))
nowe, bl, ost, _ = konf_ksef.ustawienia_odczytaj(up)
sprawdz("ustawienia: walidacja (środowisko, godziny, separator, foldery, ścieżka; konwerter ze starszej wersji pominięty)",
        len(bl) == 5 and not any("erp" in x for x in [*nowe, *bl, *ost]) and nowe.get("pdf") is False and "srodowisko" not in nowe and any("firma_nip" in o for o in ost), "; ".join(bl))
try:
    konf_ksef.main(["--config", cfg3p, "ustawienia-import", "--plik", up, "--zastosuj"]); sprawdz("ustawienia: błędny plik odrzucony", False)
except SystemExit as e:
    sprawdz("ustawienia: błędny plik odrzucony w całości", "nic nie zmieniono" in str(e) and ksef_app.wczytaj_config(cfg3p)["pdf"] is True)
open(up, "w").write("{zly json")
try:
    konf_ksef.ustawienia_odczytaj(up); sprawdz("ustawienia: uszkodzony JSON", False)
except ValueError as e:
    sprawdz("ustawienia: uszkodzony JSON zgłoszony z numerem wiersza", "wiersz 1" in str(e))
# menu 9 interaktywnie: eksport z cfg (separator ';') i import do cfg3 z podglądem
K("csv", "--separator", ";", "--kodowanie", "utf-8")
odp = iter(["1", "", csv_dir, "menu_ust.json"]); builtins.input = lambda *_: next(odp)
buf = io.StringIO()
try:
    with redirect_stdout(buf):
        konf_ksef.menu_ustawienia(ksef_app.wczytaj_config(cfgp))
        konf_ksef.KONFIG = cfg3p
        pliki = sorted(f for f in os.listdir(csv_dir) if f.lower().endswith(".json"))
        odp = iter(["2", "", csv_dir, str(pliki.index("menu_ust.json") + 1), "", "n", "n"]); builtins.input = lambda *_: next(odp)
        konf_ksef.menu_ustawienia(ksef_app.wczytaj_config(cfg3p))
finally:
    builtins.input = stary_input
wyj = buf.getvalue()
sprawdz("menu 9: eksport i import z podglądem zmian", "Zmiany:" in wyj and "csv_separator" in wyj and "Zapisano" in wyj
        and ksef_app.wczytaj_config(cfg3p)["csv_separator"] == ";", wyj[-250:])
konf_ksef.KONFIG = cfgp

# menu interaktywne sterowane z stdin: lista firm -> powrót -> harmonogram -> raport bieżący miesiąc -> wyjście
wejscie = "1\n0\n2\n07:00\ntest\nn\n5\n1\n2\nn\n0\n"
r = subprocess.run([sys.executable, os.path.join(os.path.dirname(ksef_app.__file__), "konf_ksef.py"), "--config", cfgp],
                   input=wejscie, capture_output=True, text=True, env={**os.environ, "PYTHONPATH": ""})
sprawdz("menu: działa i kończy się poprawnie", r.returncode == 0 and "Firma i token" in r.stdout and "raport_KSeF_Excel_2_" in r.stdout,
        r.stderr[-300:])
sprawdz("menu: zmiana godzin zapisana", json.load(open(cfgp))["harmonogram"]["odbior"] == ["07:00"])
print("\nWYNIK:", "wszystko OK" if ok else "są błędy")
sys.exit(0 if ok else 1)
