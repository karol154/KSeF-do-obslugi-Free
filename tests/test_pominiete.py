"""Żadna odebrana faktura nie wypada z raportów według harmonogramu (na serwerze i e-mailem), a nowa firma zaczyna po pierwszym odbiorze."""
import datetime as dt, email, email.policy, glob, json, os, re, sys, tempfile
os.environ["KONF_KSEF_TEST"] = "1"; os.environ["KSEF_WYKAZ_URL"] = "http://127.0.0.1:9"
KAT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path[:0] = [KAT, os.path.join(KAT, "tests")]
import atrapa_ksef, konf_ksef, ksef, ksef_app
from openpyxl import load_workbook
from ksef import okno, poczta, raporty_auto as ra, rozsylka
atrapa_ksef.start(8779); ST = atrapa_ksef.ST
for s in ("test", "prod"): ksef.ENVIRONMENTS[s] = ksef_app.ENVIRONMENTS[s] = "http://127.0.0.1:8779/v2"
tmp = tempfile.mkdtemp(); P, D, F = (os.path.join(tmp, x) for x in ("c.json", "dane", "f")); RAP = os.path.join(F, "RAPORTY"); MY = "9996731084"
json.dump({"katalog_danych": D, "srodowisko": "test", "katalog_odebrane": F}, open(P, "w")); konf_ksef.KONFIG = P; konf_ksef.usluga = lambda a="status": "działa"
ok = True
def sprawdz(n, w, info=""):
    global ok; ok &= bool(w); print(f"[{'OK' if w else 'BŁĄD'}] {n} {'' if w else info}")
def A(akcja, **kw): return okno.obsluz(konf_ksef, {"akcja": akcja, **kw})
LISTY = []
class Smtp:
    esmtp_features = {"auth": "PLAIN"}; auth_plain = None
    def __init__(self, *a, **k): pass
    def ehlo_or_helo_if_needed(self): pass
    def auth(self, *a): pass
    def send_message(self, m): LISTY.append(email.message_from_bytes(m.as_bytes(), policy=email.policy.default)); return {}
    def quit(self): pass
poczta.smtplib.SMTP_SSL = Smtp
TERAZ = [dt.datetime(2026, 12, 1, 12)]; konf_ksef._teraz = lambda cfg: TERAZ[0]; cfg = konf_ksef.cfg_wczytaj()
WZOR, ile = open(sorted(glob.glob(os.path.join(KAT, "tests/faktury_fikcyjne/*.xml")))[0], encoding="utf-8").read(), [0]
def faktura(*d):
    ile[0] += 1; k = os.path.join(F, "ODEBRANE_ZAKUP", f"{d[0]}", f"{d[0]}-{d[1]:02d}", "XML"); os.makedirs(k, exist_ok=True); nr = f"9990191041-{d[0]}{d[1]:02d}{d[2]:02d}-{ile[0]:012X}-AA"
    open(os.path.join(k, f"f_{nr}.xml"), "w", encoding="utf-8").write(re.sub("<P_2>[^<]*", f"<P_2>N{ile[0]}", WZOR)); return nr
p_stan = lambda: os.path.join(D, "firmy", MY, "stan.json")
def odbior(): ksef_app.zapisz_json(p_stan(), {"ostatni_odbior": TERAZ[0].isoformat()})        # udany odbiór o tej godzinie
def czas(*a): TERAZ[0] = dt.datetime(*a); ra.sprawdz(konf_ksef, cfg); rozsylka.sprawdz(konf_ksef, cfg)
nowe_pliki = lambda: sorted(re.sub(r"raport_KSeF_Excel_1_|\.xlsx", "", x) for x in os.listdir(RAP) if x not in widziane and not widziane.add(x)) if os.path.isdir(RAP) else []
def w_raporcie(nr): return [n for n in os.listdir(RAP) if any(nr == c for r in load_workbook(os.path.join(RAP, n))["Zestawienie"].iter_rows(values_only=True) for c in r)]
widziane = set()
def od_nowa(*start, **h):
    global widziane
    for p in A("stan")["stan"]["raporty"]["pozycje"]: A("raporty_usun", id=p["id"])
    for x in glob.glob(F + "/ODEBRANE_ZAKUP/*/*/XML/*.xml") + glob.glob(RAP + "/*"): os.remove(x)
    widziane = set(); TERAZ[0] = dt.datetime(*start); odbior(); r = A("raporty_zapisz", harmonogram=h); assert r["ok"], r
A("firma_zapisz", nowa=True, nip=MY, nazwa="Moja"); cfg = konf_ksef.cfg_wczytaj()

od_nowa(2026, 12, 21, 13, kiedy="co_tydzien", dzien_tygodnia=1, godzina="12:00", okres="biezacy")
faktura(2026, 12, 22); czas(2026, 12, 28, 12); nowe_pliki(); a = faktura(2026, 12, 28); b = faktura(2026, 12, 31); c = faktura(2027, 1, 2); TERAZ[0] = dt.datetime(2027, 1, 3, 9); odbior(); czas(2027, 1, 3, 9, 1)
sprawdz("miesiąc jeszcze nie był zamknięty w ostatnim terminie: czeka na następny", nowe_pliki() == []); czas(2027, 1, 4, 12); x = nowe_pliki()
sprawdz("co tydzień, bieżący miesiąc: końcówka grudnia w dodatkowym raporcie", x == ["2026-12_20270104_1200", "2027-01_20270104_1200"] and all(map(w_raporcie, (a, b, c))), x)
czas(2027, 1, 11, 12); x = nowe_pliki(); sprawdz("dodatkowy raport tylko raz", x == ["2027-01_20270111_1200"], x)
d = faktura(2026, 12, 30); TERAZ[0] = dt.datetime(2027, 1, 12, 9); odbior(); czas(2027, 1, 12, 9, 1); x = nowe_pliki(); sprawdz("spóźniona z zamkniętego miesiąca: raport zaraz po odbiorze", x == ["2026-12_20270112_0901"] and w_raporcie(d), x)
czas(2027, 1, 12, 9, 2); czas(2027, 1, 12, 15); sprawdz("i nie powtarza się", nowe_pliki() == [])
p = A("stan")["stan"]["raporty"]["pozycje"][0]; f = faktura(2027, 1, 12); A("raporty_zapisz", harmonogram={**p, "godzina": "13:00"}); czas(2027, 2, 1, 13); czas(2027, 2, 8, 13); x = nowe_pliki(); sprawdz("zmiana godziny nie gubi faktur", w_raporcie(f), x)

od_nowa(2026, 12, 21, 13, kiedy="co_tydzien", dzien_tygodnia=1, godzina="12:00", okres="7"); czas(2026, 12, 28, 12); nowe_pliki(); a = faktura(2026, 12, 28); czas(2027, 1, 4, 12); x = nowe_pliki()
sprawdz("co tydzień, 7 dni: faktura z popołudnia dnia raportu jest w następnym", x == ["2026-12-28_2027-01-03_20270104_1200"] and w_raporcie(a), x)
od_nowa(2026, 12, 27, 13, godzina="16:00", okres="dzis"); a = faktura(2026, 12, 27); czas(2026, 12, 27, 16); nowe_pliki(); b = faktura(2026, 12, 27); czas(2026, 12, 28, 16); x = nowe_pliki()
sprawdz("dzień raportu: wieczorna faktura w dodatkowym raporcie za ten dzień", x == ["2026-12-27_2026-12-27_20261228_1600", "2026-12-28_2026-12-28_20261228_1600"] and w_raporcie(b), x)
od_nowa(2026, 12, 29, 13, godzina="06:00", okres="wczoraj"); czas(2026, 12, 30, 6); nowe_pliki(); l = [faktura(2026, 12, 30), faktura(2026, 12, 31), faktura(2027, 1, 2)]; czas(2027, 1, 3, 10); x = nowe_pliki()
sprawdz("poprzedni dzień po przerwie: brakujące dni w jednym raporcie", x == ["2026-12-30_2026-12-31_20270103_1000", "2027-01-02_2027-01-02_20270103_1000"] and all(map(w_raporcie, l)), x)
od_nowa(2026, 12, 21, 13, kiedy="co_tydzien", dzien_tygodnia=1, godzina="12:00", okres="rok"); czas(2026, 12, 28, 12); nowe_pliki(); a = faktura(2026, 12, 29); czas(2027, 1, 4, 12); x = nowe_pliki(); sprawdz("rok: końcówka roku", x == ["2026_20270104_1200", "2027_20270104_1200"] and w_raporcie(a), x)
p = os.path.join(D, ra.PLIK_STANU); s = json.load(open(p)); [(x.pop("ujete"), x.pop("ujete_od"), x.pop("po_odbiorze", None)) for x in s.values()]; json.dump(s, open(p, "w")); TERAZ[0] = dt.datetime(2027, 1, 5, 9); odbior(); czas(2027, 1, 5, 9, 1)
sprawdz("stan z Free_2f: bez powtarzania dawnych raportów", nowe_pliki() == [])
s = json.load(open(p)); st = next(iter(s.values())); rozsylka.ujmij(st, [f"9990191041-20250101-{i:012X}-AA" for i in range(9)], "2027-01"); sprawdz("stan nie rośnie bez końca", not any("-20250101-" in x for x in st["ujete"]))

# e-mail
od_nowa(2026, 12, 21, 13, okres="wszystko"); A("raporty_usun", id=A("stan")["stan"]["raporty"]["pozycje"][0]["id"]); r = A("poczta_zapisz", adres="ja@example.com", serwer="s", port=465, login="", haslo="x" * 12); assert r["ok"], r
for a, c in (("r@example.com", "raport"), ("rf@example.com", "raport_faktury")): r = A("rozsylka_zapisz", odbiorca={"adres": a, "co": c, "kiedy": "co_tydzien", "dzien_tygodnia": 1, "godzina": "12:00", "pdf": False, "xml": True}); assert r["ok"], r
def tematy(): x = sorted((m["To"], re.sub(r" i FAKTURY.*", " +F", m["Subject"]), len([1 for z in m.iter_attachments() if z.get_filename().endswith(".xml")])) for m in LISTY); LISTY.clear(); return x
faktura(2026, 12, 22); czas(2026, 12, 28, 12); x = tematy(); sprawdz("e-mail: zwykły termin", x == [("r@example.com", "RAPORT KSeF 2026-12", 0), ("rf@example.com", "RAPORT KSeF 2026-12 +F", 1)], x)
faktura(2026, 12, 30); faktura(2027, 1, 2); czas(2027, 1, 4, 12); x = tematy()
sprawdz("e-mail: końcówka miesiąca osobnym raportem, faktury raz", x == [("r@example.com", "RAPORT KSeF 2026-12", 0), ("r@example.com", "RAPORT KSeF 2027-01", 0), ("rf@example.com", "RAPORT KSeF 2026-12 +F", 1), ("rf@example.com", "RAPORT KSeF 2027-01 +F", 1)], x)
faktura(2026, 12, 31); TERAZ[0] = dt.datetime(2027, 1, 5, 9); odbior(); czas(2027, 1, 5, 9, 1); x = tematy(); czas(2027, 1, 5, 9, 2); czas(2027, 1, 11, 12)
sprawdz("e-mail: spóźniona zaraz po odbiorze, potem już nie", x == [("r@example.com", "RAPORT KSeF 2026-12", 0), ("rf@example.com", "RAPORT KSeF 2026-12 +F", 1)] and [t[1][:19] for t in tematy()] == ["RAPORT KSeF 2027-01"] * 2, x)
faktura(2026, 12, 31); wys = poczta.wyslij; poczta.wyslij = lambda u, *a: (_ for _ in ()).throw(ValueError("nie działa")) if u["odbiorcy"] == ["r@example.com"] else wys(u, *a); czas(2027, 1, 18, 12); poczta.wyslij = wys; tematy(); czas(2027, 1, 18, 12, 20); x = tematy()
sprawdz("e-mail: po błędzie ponawia oba raporty tylko temu odbiorcy", x == [("r@example.com", "RAPORT KSeF 2026-12", 0), ("r@example.com", "RAPORT KSeF 2027-01", 0)], x)

# nowa firma: zaległe terminy i odbiorcy sprzed niej
for o in rozsylka.odbiorcy(konf_ksef, cfg): A("rozsylka_usun", id=o["id"])
TERAZ[0] = dt.datetime.now().replace(microsecond=0) - dt.timedelta(days=3); od_nowa(*TERAZ[0].timetuple()[:5], godzina="00:00"); r = A("rozsylka_zapisz", odbiorca={"adres": "z@example.com", "co": "faktury", "kiedy": "od_razu", "pdf": False, "xml": True}); assert r["ok"], r
A("rozsylka_zapisz", odbiorca={"adres": "r@example.com", "co": "raport", "kiedy": "codziennie", "godzina": "00:00"})
r = A("firma_usun", nip=MY); [os.remove(x) for x in glob.glob(F + "/ODEBRANE_ZAKUP/*/*/XML/*.xml")]; A("firma_zapisz", nowa=True, nip=MY, nazwa="Prawdziwa", cert_testowy=True); cfg = konf_ksef.cfg_wczytaj(); TERAZ[0] = dt.datetime.now().replace(microsecond=0); LISTY.clear(); nowe_pliki()
ksef_app._rozsylka_w_tle(konf_ksef, cfg); sprawdz("przed pierwszym odbiorem: ani raportu, ani e-maila", nowe_pliki() == [] and LISTY == [] and A("stan")["stan"]["odbior"]["pierwszy"])
import zoneinfo; tz = zoneinfo.ZoneInfo(cfg["strefa_czasowa"]); sprawdz("i nie zaczyna odbioru sam", not ksef_app._przed_raportem(konf_ksef, cfg, MY, tz, 0))
ksef_app.token_utworz(cfg, MY); teraz = dt.datetime.now(dt.timezone.utc)
for i in range(5): atrapa_ksef.dodaj("9990191041", MY, f"F/{i}", kiedy=teraz - dt.timedelta(days=5 - i, minutes=5))
ST["limit"] = (2, 1800); ksef_app.odbierz(cfg, MY); ksef_app._rozsylka_w_tle(konf_ksef, cfg); sprawdz("limit w pierwszym odbiorze: jeszcze czeka", LISTY == [] and A("stan")["stan"]["odbior"]["pierwszy"])
ST["limit"] = None; w = ksef_app.odbierz(cfg, MY); ksef_app._rozsylka_w_tle(konf_ksef, cfg); s = A("stan")["stan"]; sprawdz("po pierwszym odbiorze: starych faktur i zaległego raportu nie ma, odbiorcy zostali", len(w) == 3 and LISTY == [] and nowe_pliki() == [] and not s["odbior"]["pierwszy"] and len(s["poczta"]["rozsylka"]["odbiorcy"]) == 2 and not any(o["czeka"] for o in s["poczta"]["rozsylka"]["odbiorcy"]), (len(w), [m["Subject"] for m in LISTY]))
atrapa_ksef.dodaj("9990191041", MY, "F/NOWA"); ksef_app.odbierz(cfg, MY); ksef_app._rozsylka_w_tle(konf_ksef, cfg); sprawdz("następna faktura idzie od razu", [m["To"] for m in LISTY] == ["z@example.com"], [m["Subject"] for m in LISTY])

# odbiór tuż przed raportem
import time; TERAZ[0] += dt.timedelta(days=1); s = json.load(open(p_stan())); sprawdz("minął termin raportu: najpierw odbiór", ksef_app._przed_raportem(konf_ksef, cfg, MY, tz, 0)); sprawdz("jeden odbiór na termin", not ksef_app._przed_raportem(konf_ksef, cfg, MY, tz, time.time() + 2 * 86400))
json.dump({**s, "wznow_po": time.time() + 999}, open(p_stan(), "w")); sprawdz("nie przerywa czekania na limit KSeF", not ksef_app._przed_raportem(konf_ksef, cfg, MY, tz, 0)); json.dump(s, open(p_stan(), "w"))

# odbiór zaczęty przed ustawioną godziną, a skończony po niej, jej nie zastępuje
s0 = open(p_stan()).read(); t = dt.datetime.now(tz).replace(hour=15, minute=2, second=0, microsecond=0); lok = lambda x: dt.datetime.fromtimestamp(x.timestamp()).isoformat()
zal = lambda pocz: (json.dump({"ostatnia_proba": (t + dt.timedelta(minutes=pocz)).timestamp(), "ostatni_odbior": lok(t - dt.timedelta(minutes=1))}, open(p_stan(), "w")), ksef_app._zalegly_odbior(cfg, MY, t, ["15:00"], 0, 0))[1]
sprawdz("długi odbiór nie zastępuje następnej godziny", zal(-5) and not zal(-1.5)); open(p_stan(), "w").write(s0)

# w KSeF nie było jeszcze żadnej faktury, a serwer długo stał
A("firma_usun", nip=MY); A("firma_zapisz", nowa=True, nip=MY, nazwa="Moja", cert_testowy=True); ST["inv"].clear(); ksef_app.token_utworz(cfg, MY); ksef_app.odbierz(cfg, MY); s = json.load(open(p_stan())); s["szukane_od"] = (teraz - dt.timedelta(days=80)).isoformat(); json.dump(s, open(p_stan(), "w"))
atrapa_ksef.dodaj("9990191041", MY, "DAWNA", kiedy=teraz - dt.timedelta(days=45)); x = ksef_app.odbierz(cfg, MY); sprawdz("faktura sprzed ponad 30 dni, z czasu przerwy, nie ginie", [f["numer"] for f in x] == ["DAWNA"], x)
print("\nWYNIK:", "wszystko OK" if ok else "są błędy"); sys.exit(not ok)
