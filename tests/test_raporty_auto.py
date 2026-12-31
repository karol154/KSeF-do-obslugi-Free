"""Test raportów zapisywanych według harmonogramu w folderze RAPORTY i listy najnowszych raportów."""
import datetime as dt, json, os, shutil, sys, tempfile
os.environ["KONF_KSEF_TEST"] = "1"; os.environ["KSEF_WYKAZ_URL"] = "http://127.0.0.1:9"
KAT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, KAT)
from openpyxl import load_workbook
import konf_ksef, ksef_app
from ksef import nosnik, okno, raporty_auto as ra, rozsylka
tmp = tempfile.mkdtemp(); P, D, F = (os.path.join(tmp, x) for x in ("c.json", "dane", "f")); RAP = os.path.join(F, "RAPORTY")
json.dump({"katalog_danych": D, "srodowisko": "prod", "katalog_odebrane": F}, open(P, "w")); konf_ksef.KONFIG = P; USLUGA = ["działa"]; konf_ksef.usluga = lambda a="status": USLUGA[0]
ok = True
def sprawdz(n, w, info=""):
    global ok; ok &= bool(w); print(f"[{'OK' if w else 'BŁĄD'}] {n} {'' if w else info}")
def A(akcja, **kw): return okno.obsluz(konf_ksef, {"akcja": akcja, **kw})
TERAZ = [dt.datetime(2026, 12, 27, 12)]; konf_ksef._teraz = lambda cfg: TERAZ[0]
cfg = konf_ksef.cfg_wczytaj()
shutil.copytree(os.path.join(KAT, "tests/faktury_fikcyjne"), os.path.join(F, cfg["foldery"]["zakup"], "2026/2026-12/XML")); A("firma_zapisz", nowa=True, nip="9996731084", nazwa="Gospodarstwo Testowe")
stan = lambda: A("stan")["stan"]["raporty"]
pliki = lambda: sorted(os.listdir(RAP)) if os.path.isdir(RAP) else []
def dodaj(**kw): return A("raporty_zapisz", harmonogram=kw)
def czas(*a): TERAZ[0] = dt.datetime(*a); ra.sprawdz(konf_ksef, cfg)
def czysto():
    for p in stan()["pozycje"]: A("raporty_usun", id=p["id"])
    shutil.rmtree(RAP, ignore_errors=True)

sprawdz("na początku pusto, bez folderu", stan()["pozycje"] == [] and stan()["pliki"] == []); czas(2026, 12, 27, 23); sprawdz("bez harmonogramu nic nie powstaje", pliki() == []); TERAZ[0] = dt.datetime(2026, 12, 27, 12)

# okresy
T = lambda s: dt.datetime.fromisoformat(s)
for o, t, w in (("biezacy", "2026-12-27T16:00", "2026-12"), ("biezacy", "2027-01-01T16:00", "2026-12"), ("biezacy", "2027-01-02T06:00", "2027-01"), ("poprzedni", "2027-01-15T06:00", "2026-12"), ("poprzedni", "2027-03-01T06:00", "2027-02"),
                ("dzis", "2026-12-27T16:00", "2026-12-27..2026-12-27"), ("wczoraj", "2027-01-01T06:00", "2026-12-31..2026-12-31"), ("7", "2027-01-03T06:00", "2026-12-27..2027-01-02"), ("rok", "2026-12-27T16:00", "2026"), ("rok", "2027-01-01T06:00", "2026"), ("wszystko", "2026-12-27T16:00", None)):
    x = ra.okres({"okres": o}, T(t)); sprawdz(f"okres {o} z {t[:10]}", x == w, x)

# codziennie
r = dodaj(excel="Excel_3", okres="biezacy", kiedy="codziennie", godzina="16:00"); p = r["stan"]["raporty"]["pozycje"][0]
sprawdz("dodany: następny termin i okres", r["ok"] and p["nastepny"] == "2026-12-27 16:00" and p["nastepny_okres"] == "2026-12" and "2026-12-27 16:00" in r["info"] and "okres: 2026-12" in r["info"], r)
sprawdz("plik 600", oct(os.stat(os.path.join(D, ra.PLIK)).st_mode & 0o777) == "0o600")
czas(2026, 12, 27, 15, 59); sprawdz("przed terminem nic", pliki() == [])
czas(2026, 12, 27, 16, 0); x = pliki(); sprawdz("o czasie powstaje raport wybranej wersji", x == ["raport_KSeF_Excel_3_2026-12_20261227_1600.xlsx"] and load_workbook(os.path.join(RAP, x[0])).sheetnames == ["Podsumowanie", "Odebrane", "Stawki VAT", "Korekty"], x)
czas(2026, 12, 27, 16, 1); czas(2026, 12, 27, 23, 59); sprawdz("jeden raport na termin", len(pliki()) == 1)
p = stan()["pozycje"][0]; sprawdz("okno: kiedy zapisano i następny", p["zapisano"] == "2026-12-27 16:00" and p["plik"] == x[0] and p["nastepny"] == "2026-12-28 16:00" and not p["blad"], p)
czas(2026, 12, 31, 9, 30); sprawdz("po przerwie tylko ostatni termin", pliki()[1:] == ["raport_KSeF_Excel_3_2026-12_20261231_0930.xlsx"], pliki())
czas(2027, 1, 1, 9, 30); czas(2027, 1, 1, 16, 0); sprawdz("pierwszego dnia miesiąca cały poprzedni miesiąc", pliki()[-1] == "raport_KSeF_Excel_3_2026-12_20270101_1600.xlsx", pliki())

# odbiór w toku, błąd i ponowienia
n = len(pliki())
TERAZ[0] = dt.datetime(2027, 1, 2, 16, 0)
with rozsylka._blokada(konf_ksef, cfg, ".blokada"): ra.sprawdz(konf_ksef, cfg)
sprawdz("w trakcie odbioru raport czeka", len(pliki()) == n)
org = konf_ksef.zrob_raport; proby = []
def zepsuty(*a, **k): proby.append(1); raise OSError("brak miejsca na dysku")
konf_ksef.zrob_raport = zepsuty; czas(2027, 1, 2, 16, 1); czas(2027, 1, 2, 16, 10); sprawdz("po błędzie przerwa 15 minut, powód w oknie", len(proby) == 1 and "brak miejsca" in stan()["pozycje"][0]["blad"], (proby, stan()["pozycje"]))
czas(2027, 1, 2, 16, 17); sprawdz("druga próba po 15 minutach", len(proby) == 2); konf_ksef.zrob_raport = org
czas(2027, 1, 2, 16, 33); sprawdz("po naprawie raport powstaje, błąd znika", len(pliki()) == n + 1 and not stan()["pozycje"][0]["blad"], pliki())
pod = nosnik.podlaczony; nosnik.podlaczony = lambda k: False; czas(2027, 1, 3, 16, 0); s = stan(); nosnik.podlaczony = pod
sprawdz("odłączony dysk: nic nie zapisuje, powód w oknie", len(pliki()) == n + 1 and s["pozycje"][0]["blad"] and s["pliki"] == [], s)

# tydzień, miesiąc, zmiana, usunięcie, kilka naraz
czysto(); TERAZ[0] = dt.datetime(2027, 1, 4, 12)
a = dodaj(kiedy="co_miesiac", dzien_miesiaca=5, godzina="06:00", okres="poprzedni")["stan"]["raporty"]["pozycje"][0]; b = dodaj(excel="Excel_3", kiedy="co_tydzien", dzien_tygodnia=2, godzina="06:00", okres="7")["stan"]["raporty"]["pozycje"][1]
sprawdz("miesiąc i tydzień: następne terminy", (a["nastepny"], a["nastepny_okres"], b["nastepny"], b["nastepny_okres"]) == ("2027-01-05 06:00", "2026-12", "2027-01-05 06:00", "2026-12-29..2027-01-04"), (a, b))
czas(2027, 1, 5, 6, 0); sprawdz("dwa harmonogramy w jednym terminie", pliki() == ["raport_KSeF_Excel_1_2026-12_20270105_0600.xlsx", "raport_KSeF_Excel_3_2026-12-29_2027-01-04_20270105_0600.xlsx"], pliki())
czas(2027, 1, 11, 6, 0); sprawdz("w inne dni nic", len(pliki()) == 2)
TERAZ[0] = dt.datetime(2027, 1, 11, 12); r = dodaj(id=a["id"], excel="Excel_2", kiedy="codziennie", godzina="08:00"); ra.sprawdz(konf_ksef, cfg)
sprawdz("zmiana: stary termin nie rusza, nowy od jutra", len(pliki()) == 2 and r["stan"]["raporty"]["pozycje"][0]["nastepny"] == "2027-01-12 08:00" and r["stan"]["raporty"]["pozycje"][0]["excel"] == "Excel_2", r)
sprawdz("taki sam drugi raz odrzucony", "już jest" in dodaj(excel="Excel_2", kiedy="codziennie", godzina="08:00").get("blad", ""))
A("raporty_usun", id=a["id"]); czas(2027, 1, 12, 9, 0); sprawdz("usunięty nie powstaje, drugi działa", [x for x in pliki() if "20270112" in x] == ["raport_KSeF_Excel_3_2027-01-05_2027-01-11_20270112_0900.xlsx"] and list(json.load(open(os.path.join(D, ra.PLIK_STANU)))) == [b["id"]], pliki())
zle = [{"excel": "Excel_9"}, {"okres": "jutro"}, {"okres": ["x"]}, {"kiedy": "nie"}, {"kiedy": "od_razu"}, {"godzina": "25:00"}, {"kiedy": "co_miesiac", "dzien_miesiaca": 31}, {"id": "ffffffff"}]
r = [dodaj(**x) for x in zle] + [A("raporty_zapisz"), A("raporty_usun", id="x")]; sprawdz("złe dane odrzucone", not any(x["ok"] for x in r) and len(stan()["pozycje"]) == 1, r)
for i in range(12): r = dodaj(godzina=f"{i:02d}:30")
sprawdz("najwyżej 10", not r["ok"] and len(stan()["pozycje"]) == 10, r)
USLUGA[0] = "zatrzymana"; A("raporty_usun", id=stan()["pozycje"][-1]["id"]); r = dodaj(godzina="23:59"); USLUGA[0] = "działa"; sprawdz("zatrzymana usługa: ostrzeżenie", "usługa" in r.get("ostrzezenie", ""), r)
q = os.path.join(D, ra.PLIK); zap = json.load(open(q)); json.dump([{**zap[0], "okres": "kwartal"}, zap[1]], open(q, "w")); sprawdz("pozycja z nowszej wersji nie blokuje reszty", len(stan()["pozycje"]) == 1); json.dump(zap, open(q, "w"))

# kopia .konf
kop, _ = konf_ksef.eksport_dane(cfg, "TajneHaslo123"); przed = [{x: p[x] for x in (*ra.DOMYSLNE, "id")} for p in stan()["pozycje"]]; TERAZ[0] = dt.datetime(2027, 2, 1, 12); shutil.rmtree(D); konf_ksef.importuj(cfg, konf_ksef.odszyfruj(kop, "TajneHaslo123"))
sprawdz("kopia .konf: harmonogram wraca", [{x: p[x] for x in (*ra.DOMYSLNE, "id")} for p in stan()["pozycje"]] == przed); n = len(pliki()); ra.sprawdz(konf_ksef, cfg); sprawdz("po wczytaniu kopii nie nadrabia starych terminów", len(pliki()) == n)
stara = konf_ksef.odszyfruj(kop, "TajneHaslo123"); stara.pop("raporty_harmonogram"); konf_ksef.importuj(cfg, stara); sprawdz("kopia z 2c nie zmienia harmonogramu", len(stan()["pozycje"]) == len(przed))

# lista najnowszych
czysto(); TERAZ[0] = dt.datetime(2027, 2, 1, 12, 5); r = A("raport_excel", okres="2026-12-27..2026-12-27", excel="Excel_1"); sprawdz("po pobraniu widać okres i plik na liście", "okres: 2026-12-27." in r["info"] and r["stan"]["raporty"]["pliki"] == [{"nazwa": "raport_KSeF_Excel_1_2026-12-27_2026-12-27_20270201_1205.xlsx", "okres": "2026-12-27..2026-12-27", "czas": "2027-02-01 12:05"}], r.get("info"))
TERAZ[0] = dt.datetime(2027, 2, 1, 12, 6); A("wykaz_csv", okres=None); TERAZ[0] = dt.datetime(2027, 2, 1, 12, 4); open(os.path.join(RAP, "raport_KSeF_Anty-scam_2026_20270201_1204.xlsx"), "w").write("x")
for n in ("raport_KSeF_2026-12_20261221_0900.xlsx", "moj.xlsx", "~$otwarty.xlsx", ".ukryty.xlsx", "x.xlsx.tmp", "notatki.txt", "raport_KSeF_Excel_1_2026-12_20269999_0000.xlsx"): open(os.path.join(RAP, n), "w").write("x")
os.utime(os.path.join(RAP, "moj.xlsx"), (1780000000,) * 2); os.utime(os.path.join(RAP, "raport_KSeF_Excel_1_2026-12_20269999_0000.xlsx"), (1770000000,) * 2); os.symlink("/etc/passwd", os.path.join(RAP, "link.xlsx")); os.mkdir(os.path.join(RAP, "folder.xlsx"))
l = stan()["pliki"]; sprawdz("od najnowszego, z okresem, bez obcych plików", [(x["nazwa"][:22], x["okres"], x["czas"][:10]) for x in l] == [("wykaz_faktur_KSeF_wszy", "wszystko", "2027-02-01"), ("raport_KSeF_Excel_1_20", "2026-12-27..2026-12-27", "2027-02-01"), ("raport_KSeF_Anty-scam_", "2026", "2027-02-01"),
        ("raport_KSeF_2026-12_20", "2026-12", "2026-12-21"), ("moj.xlsx", "", "2026-05-28"), ("raport_KSeF_Excel_1_20", "2026-12", "2026-02-02")], l)

# usługa: uszkodzony plik harmonogramu nie zatrzymuje e-maili
ksef_app.zapisz_json(os.path.join(ksef_app.kat_firmy(cfg, "9996731084"), "stan.json"), {"ostatni_odbior": "2027-01-01T09:00:00"})
wolane = []; o = rozsylka.sprawdz; rozsylka.sprawdz = lambda *a: wolane.append(1); open(os.path.join(D, ra.PLIK), "w").write("{zepsuty"); ksef_app._rozsylka_w_tle(konf_ksef, konf_ksef.cfg_wczytaj()); rozsylka.sprawdz = o; sprawdz("uszkodzony plik nie zatrzymuje e-maili", wolane == [1])
print("\nWYNIK:", "wszystko OK" if ok else "są błędy"); sys.exit(not ok)
