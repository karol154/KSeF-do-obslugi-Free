"""Odbiór faktur na lokalnej atrapie API (bez sieci): komplet, bez powtórzeń, limity KSeF, przerwania, zmiana środowiska."""
import glob, hashlib, json, os, sys, tempfile, time
import datetime as dt
os.environ["KONF_KSEF_TEST"] = "1"; os.environ["KSEF_WYKAZ_URL"] = "http://127.0.0.1:9"
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import atrapa_ksef, ksef, ksef_app, konf_ksef
from ksef import nip as nipmod
from ksef.client import KsefBlad
atrapa_ksef.start(8765)
for s in ("test", "demo", "prod"): ksef.ENVIRONMENTS[s] = ksef_app.ENVIRONMENTS[s] = "http://127.0.0.1:8765/v2"
tmp = tempfile.mkdtemp(); P = os.path.join(tmp, "config.json"); F = os.path.join(tmp, "ksef_odebrane")
json.dump({"srodowisko": "test", "katalog_danych": os.path.join(tmp, "dane"), "katalog_odebrane": F}, open(P, "w"))
konf_ksef.KONFIG = P; ST = atrapa_ksef.ST
ok = True
def sprawdz(n, w, info=""):
    global ok; ok &= bool(w); print(f"[{'OK' if w else 'BŁĄD'}] {n} {'' if w else info}")
sprawdz("domyślny folder i środowisko", (ksef_app.wczytaj_config(None)["katalog_odebrane"], ksef_app.wczytaj_config(None)["srodowisko"]) == ("/srv/ksef_odebrane", "prod"))
MY, S1, S2 = (nipmod.losowy_nip() for _ in range(3))
cfg = konf_ksef.cfg_wczytaj(); konf_ksef.firma_dodaj(cfg, MY, "Moja", cert_testowy=True); ksef_app.token_utworz(cfg, MY)
xml = lambda k="ODEBRANE_ZAKUP": sorted(glob.glob(os.path.join(F, k, "*", "*", "XML", "*.xml")))
stan = lambda: json.load(open(os.path.join(tmp, "dane/firmy", MY, "stan.json")))
odbierz = lambda: ksef_app.odbierz(cfg, MY)
pobrania = lambda: sum(p.startswith("/invoices/ksef/") for _, p in ST["zapytania"])
teraz = dt.datetime.now(dt.timezone.utc)

atrapa_ksef.dodaj(S1, MY, "F/1", kiedy=teraz - dt.timedelta(days=20)); atrapa_ksef.dodaj(S2, MY, "F/2"); atrapa_ksef.dodaj(MY, S1, "OBCA"); atrapa_ksef.dodaj(S1, MY, "STARA", kiedy=teraz - dt.timedelta(days=40))
w = odbierz(); sprawdz("pierwszy odbiór: 30 dni wstecz, tylko faktury nabywcy", sorted(x["numer"] for x in w) == ["F/1", "F/2"], w)
sprawdz("plik identyczny z KSeF, obok PDF i CSV", all(hashlib.sha256(open(p, "rb").read()).digest() in {hashlib.sha256(i["xml"]).digest() for i in ST["inv"]} for p in xml())
        and len(glob.glob(F + "/ODEBRANE_ZAKUP/*/*/PDF/*.pdf")) == 2 and all(x["weryfikacja"]["zgodne"] for x in w))
sprawdz("powstaje tylko folder odebranych", os.listdir(F) == ["ODEBRANE_ZAKUP"], os.listdir(F))
n = pobrania(); sprawdz("drugi odbiór: nic nowego, bez zbędnych pobrań", odbierz() == [] and pobrania() == n)
atrapa_ksef.dodaj(S1, MY, "F/3", kiedy=dt.datetime.fromisoformat(ST["inv"][1]["permanentStorageDate"]))      # ta sama chwila co ostatnia
atrapa_ksef.dodaj(S1, MY, "F/4"); sprawdz("faktura z tą samą chwilą przyjęcia nie ginie", [x["numer"] for x in odbierz()] == ["F/3", "F/4"])
for i in range(260): ST["inv"].append({**ST["inv"][1], "ksefNumber": f"{S2}-{teraz:%Y%m%d}-{i:012X}-AB", "permanentStorageDate": dt.datetime.now(dt.timezone.utc).isoformat()})
stary, stary2 = ksef_app._pdf, ksef_app._csv; ksef_app._pdf = lambda *a: None; ksef_app._csv = lambda *a, **k: None
w = odbierz(); ksef_app._pdf, ksef_app._csv = stary, stary2; sprawdz("ponad 250 faktur (kilka stron)", len(w) == 260 and len({x["numer_ksef"] for x in w}) == 260 and odbierz() == [], len(w))

# KSeF każe czekać godzinę: reszta później, bez powtórzeń i bez ponawiania przed czasem
for i in range(5): atrapa_ksef.dodaj(S1, MY, f"L/{i}")
ST["limit"] = (2, 1800); w = odbierz(); n = pobrania()
sprawdz("limit: pobrane 2, reszta odłożona o 30 minut", len(w) == 2 and 1700 < stan()["wznow_po"] - time.time() < 1900, stan().get("wznow_po"))
sprawdz("limit: usługa nie ponawia przed czasem", not ksef_app._do_dokonczenia(cfg, MY) and pobrania() == n)
ST["limit"] = None; w = odbierz(); sprawdz("limit: dokończenie bez powtórzeń", [x["numer"] for x in w] == ["L/2", "L/3", "L/4"] and "wznow_po" not in stan(), w)

# własny licznik poza środowiskiem testowym
c = {"srodowisko": "prod"}; t = time.time()
sprawdz("licznik: 15 na minutę, 60 na godzinę", ksef_app._przerwa_limitu(c, [t - 5] * 14) == 0 and 50 < ksef_app._przerwa_limitu(c, [t - 5] * 15) < 62
        and 3000 < ksef_app._przerwa_limitu(c, [t - 400] * 60) < 3600 and ksef_app._przerwa_limitu(c, [t - 3700] * 99) == 0 and ksef_app._przerwa_limitu({"srodowisko": "test"}, [t] * 99) == 0)

# przerwanie w połowie
for i in range(3): atrapa_ksef.dodaj(S1, MY, f"P/{i}")
zapis, ile = ksef_app.zapisz_plik, [0]
def psuj(p, *a, **k):
    if p.endswith(".xml"):
        ile[0] += 1
        if ile[0] == 2: raise OSError("brak prądu")
    return zapis(p, *a, **k)
ksef_app.zapisz_plik = psuj
try: odbierz(); sprawdz("przerwanie zgłoszone", False)
except OSError: pass
ksef_app.zapisz_plik = zapis; sprawdz("po przerwaniu zaczyna od miejsca przerwania", [x["numer"] for x in odbierz()] == ["P/1", "P/2"])
ST["awaria"] = True
try: odbierz(); sprawdz("awaria KSeF zgłoszona", False)
except KsefBlad as e: sprawdz("awaria KSeF zgłoszona", e.status == 503)
ST["awaria"] = False

# zmieniony plik wykrywa weryfikuj
n = len(xml()); open(xml()[0], "ab").write(b" "); r = ksef_app.weryfikuj(cfg); sprawdz("weryfikuj wskazuje zmieniony plik", [os.path.join(F, x["plik"]) for x in r if not x["zgodne"]] == [xml()[0]] and len(r) == n)
d = ksef_app.czytaj_json(os.path.join(tmp, "dane/firmy", MY, "hashe_zakup.json"), {}); sprawdz("skróty z KSeF zapisane dla każdej faktury", len(d) == n, (len(d), n))

# środowisko: faktury, token i postęp są osobne
konf_ksef.zmien_srodowisko(cfg, "prod"); s = {x["nip"]: x for x in konf_ksef.firmy(cfg)}[MY]
sprawdz("produkcja zaczyna od zera, testowe faktury odłożone", xml() == [] and len(xml("ODEBRANE_ZAKUP_TEST")) == n and s["token"] == "brak" and konf_ksef.cfg_wczytaj()["srodowisko"] == "prod", s)
stara = {**cfg, "srodowisko": "test"}
try: ksef_app.odbierz(stara, MY); sprawdz("usługa ze starym środowiskiem nie miesza faktur", False)
except KsefBlad as e: sprawdz("usługa ze starym środowiskiem nie miesza faktur", "zmienione" in str(e))
konf_ksef.token_ustaw(cfg, MY, next(iter(ST["ksef_tokens"]))); ksef_app.time.sleep = lambda s: None; ksef_app._pdf = lambda *a: None
w = odbierz(); m = len(w); sprawdz("produkcja: najwyżej 60 na godzinę, reszta odłożona", 15 <= m <= 60 and "wznow_po" in stan() and len(xml()) == m, m)
konf_ksef.zmien_srodowisko(cfg, "test"); sprawdz("powrót na test: faktury i postęp jak przedtem", len(xml()) == n and len(xml("ODEBRANE_ZAKUP_PROD")) == m and odbierz() == [])
sprawdz("żadnych zapytań wysyłkowych", not [p for _, p in ST["zapytania"] if "session" in p])
print("\nWYNIK:", "wszystko OK" if ok else "są błędy"); sys.exit(not ok)
