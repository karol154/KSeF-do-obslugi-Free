"""Sytuacje awaryjne: awaria KSeF, zła faktura, uszkodzony plik, wyłączony serwer, przełom miesiąca, kopia. Bez sieci, na atrapie."""
import contextlib, datetime as dt, glob, io, json, logging, os, sys, tempfile, time
os.environ["KONF_KSEF_TEST"] = "1"; os.environ["KSEF_WYKAZ_URL"] = "http://127.0.0.1:9"
KAT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path[:0] = [KAT, os.path.dirname(os.path.abspath(__file__))]
import atrapa_ksef as A, konf_ksef, ksef, ksef_app
from ksef import antyscam, backup, csv_faktura, faktura, nip as nipmod, okno, pdf, raport, rozsylka, synchronizacja
from ksef.client import KsefBlad
logging.disable(logging.CRITICAL)
A.start(8791)
for s in ("test", "demo", "prod"): ksef.ENVIRONMENTS[s] = ksef_app.ENVIRONMENTS[s] = "http://127.0.0.1:8791/v2"
ok = True
def sprawdz(n, w, info=""):
    global ok; ok &= bool(w); print(f"[{'OK' if w else 'BŁĄD'}] {n}" + ("" if w else f"\n      {info}"))
def cicho(f, *a, **k):
    with contextlib.redirect_stdout(io.StringIO()): return f(*a, **k)
ST, teraz, trasa = A.ST, dt.datetime.now(dt.timezone.utc), A.H.route
S1, S2, S3 = (nipmod.losowy_nip() for _ in range(3))
def nowa():
    """Czysty program z jedną firmą; faktury atrapy od zera."""
    global tmp, F, cfg, MY
    A.H.route = trasa; ST["inv"].clear(); ST["awaria"] = ST["odmowa"] = False
    tmp = tempfile.mkdtemp(); F, MY = os.path.join(tmp, "o"), nipmod.losowy_nip()
    konf_ksef.KONFIG = os.path.join(tmp, "c.json"); json.dump({"srodowisko": "test", "katalog_danych": tmp + "/dane", "katalog_odebrane": F}, open(konf_ksef.KONFIG, "w"))
    cfg = konf_ksef.cfg_wczytaj(); cicho(konf_ksef.firma_dodaj, cfg, MY, "Moja", cert_testowy=True); cicho(ksef_app.token_utworz, cfg, MY)
p_stan = lambda: f"{tmp}/dane/firmy/{MY}/stan.json"
stan = lambda: json.load(open(p_stan()))
def ustaw_stan(**z): s = stan(); s.update(z); json.dump(s, open(p_stan(), "w"))
pliki = lambda r="XML": sorted(glob.glob(f"{F}/ODEBRANE_ZAKUP/*/*/{r}/*.{r.lower()}"))
api = lambda a, **k: cicho(okno.obsluz, konf_ksef, {"akcja": a, **k})
start = lambda: api("stan")["stan"]["odbior"]
def odb():
    try: return [x["numer"] for x in cicho(ksef_app.odbierz, cfg, MY)]
    except (KsefBlad, OSError, RuntimeError) as e: return e
def odmow(inv, kod=400):
    def r(self, m): return self._out(kod, {"error": "nie"}) if any(i["ksefNumber"] in self.path for i in inv) else trasa(self, m)
    A.H.route = r

# ------------------------------------------------ 1. nieudany odbiór widać w Start
nowa(); A.dodaj(S1, MY, "F1"); odb(); A.dodaj(S1, MY, "F2"); ST["odmowa"] = True; e, s = odb(), start()
sprawdz("nieudane logowanie widać w Start", isinstance(e, KsefBlad) and "415" in s["blad"] and s["blad_czas"] and s["ostatni"], s)
ST["odmowa"] = False; sprawdz("po udanym odbiorze błąd znika", odb() == ["F2"] and not start()["blad"], start())
ST["awaria"] = True; e = odb(); sprawdz("awaria KSeF: opis zrozumiały i do ponowienia", ksef_app.przejsciowy(e) and "awarię" in start()["blad"], start()); ST["awaria"] = False
ustaw_stan(ostatni_odbior="2099-01-01T00:00:00"); sprawdz("błąd sprzed odbioru wykonanego starszą wersją nie straszy", not start()["blad"])

# ------------------------------------------------ 2. jedna zła faktura nie zatrzymuje reszty
nowa(); inv = [A.dodaj(S1, MY, n) for n in ("D1", "ZLA", "D2", "D3")]; odmow([inv[1]]); w = odb(); s = start()
sprawdz("pozostałe faktury pobrane, zła w zaległych", w == ["D1", "D2", "D3"] and [x["numer"] for x in s["zalegle"]] == ["ZLA"] and not s["blad"], (w, s))
A.dodaj(S1, MY, "D4"); sprawdz("następny odbiór: nowa jest, zła dalej czeka", odb() == ["D4"] and len(start()["zalegle"]) == 1)
A.H.route = trasa; sprawdz("gdy KSeF ją wyda, jest pobrana raz", odb() == ["ZLA"] and not start()["zalegle"] and odb() == [] and len(pliki()) == 5 and len(pliki("PDF")) == 5)
nowa(); inv = [A.dodaj(S1, MY, f"X{i}") for i in range(6)]; odmow(inv[1:], 503); e = odb()
sprawdz("awaria w połowie: przerwa po 3 błędach, zestawienie miesiąca jednak jest", isinstance(e, KsefBlad) and len(stan()["zalegle"]) == 3 and start()["blad"] and glob.glob(F + "/ODEBRANE_ZAKUP/*/*/CSV/faktury_*.csv"), (e, stan()))
A.H.route = trasa; sprawdz("po awarii komplet, bez powtórzeń", sorted(odb()) == [f"X{i}" for i in range(1, 6)] and len(pliki()) == 6)
nowa(); i1, i2 = A.dodaj(S1, MY, "L1"), A.dodaj(S1, MY, "L2"); odmow([i1]); odb(); A.H.route = trasa; A.dodaj(S1, MY, "L3"); ST["limit"] = (1, 1800); w = odb(); ST["limit"] = None
sprawdz("limit KSeF: najpierw nowa, zaległa później", w == ["L3"] and "wznow_po" in stan() and len(stan()["zalegle"]) == 1, w); sprawdz("dokończenie po limicie", odb() == ["L1"])

# ------------------------------------------------ 3. pusty plik i PEF
nowa(); A.dodaj(S1, MY, "F1"); p = A.dodaj(S2, MY, "PEF1"); p["xml"] = b'<?xml version="1.0"?><Invoice xmlns="urn:oasis:names:specification:ubl:schema:xsd:Invoice-2"><ID>1</ID></Invoice>'
from ksef import crypto
p["invoiceHash"] = crypto.sha256_b64(p["xml"]); A.dodaj(S1, MY, "F2"); odb(); k = os.path.dirname(pliki()[0]); open(f"{k}/PUSTY_{S3}-{teraz:%Y%m%d}-000000000001-AB.xml", "w").close()
r = {a: api(a, okres=None) for a in ("faktury", "antyscam_stan", "raport_excel", "wykaz_csv")}
sprawdz("lista, Anty-scam, raport i wykaz działają", all(x["ok"] for x in r.values()), {a: x.get("blad") for a, x in r.items()})
n = r["faktury"]["dane"]["nieczytelne"]; sprawdz("nieczytelne pliki są nazwane, dobre na liście", len(n) == 2 and {"PEF" in x["powod"] for x in n} == {True, False} and len(r["faktury"]["dane"]["odebrane"]) == 2 and r["antyscam_stan"]["dane"]["nieczytelne"] == 2, n)
from openpyxl import load_workbook
import base64
x = load_workbook(io.BytesIO(base64.b64decode(r["raport_excel"]["plik"]["b64"])))
sprawdz("raport i wykaz mówią, czego brakuje", all(any("nie umie odczytać" in str(c.value) for w in x[a].iter_rows(max_row=9) for c in w) for a in x.sheetnames) and "nie umie odczytać" in r["wykaz_csv"]["info"], r["wykaz_csv"]["info"])
z = open(glob.glob(F + "/ODEBRANE_ZAKUP/*/*/CSV/faktury_*.csv")[0], encoding="utf-8-sig").read().splitlines(); sprawdz("zestawienie miesiąca ma dobre faktury", len(z) == 3, z)
sprawdz("przeliczenie CSV nie staje na złym pliku, PEF bez pustego PDF", cicho(ksef_app.csv_uzupelnij, cfg, True) == 2 and len(pliki("PDF")) == 2)

# ------------------------------------------------ 4. uszkodzone pobranie i uszkodzony plik
nowa(); i = A.dodaj(S1, MY, "U1"); d = i["xml"]; i["xml"] = d[:len(d) // 2]; w = odb()
sprawdz("ucięta faktura nie jest uznana za odebraną", w == [] and not pliki() and len(start()["zalegle"]) == 1, w)
i["xml"] = d; sprawdz("następnym razem przychodzi cała", odb() == ["U1"] and open(pliki()[0], "rb").read() == d and not start()["zalegle"])
i = A.dodaj(S1, MY, "U2"); d = i["xml"]; i["xml"] = d + b"\n"; w = odb(); l = api("faktury")["dane"]["odebrane"]
sprawdz("czytelna, ale niezgodna: zapisana, oznaczona i do ponowienia", w == ["U2"] and [f["sha_zgodny"] for f in l if f["numer"] == "U2"] == ["NIE"] and len(start()["zalegle"]) == 1, l)
sprawdz("stale niezgodna nie wraca jako nowa", odb() == [] and len(start()["zalegle"]) == 1); i["xml"] = d; odb()
sprawdz("poprawna zastępuje niezgodną", not start()["zalegle"] and all(f["sha_zgodny"] == "tak" for f in api("faktury")["dane"]["odebrane"]))
p = next(x for x in pliki() if "U2" in x); open(p, "w").close(); ile = len(ST["zapytania"]); odb()
sprawdz("pusty plik na serwerze program naprawia sam, jednym pobraniem", open(p, "rb").read() == d and sum("/invoices/ksef/" in z for _, z in ST["zapytania"][ile:]) == 1)
os.remove(p); odb(); sprawdz("faktura usunięta przez użytkownika nie wraca", not os.path.exists(p))
os.remove(pliki("PDF")[0]); os.remove(next(x for x in pliki("CSV") if "U1" in x)); odb(); sprawdz("brakujący PDF i CSV tworzą się od nowa", any("U1" in x for x in pliki("PDF")) and any("U1" in x for x in pliki("CSV")))

# ------------------------------------------------ 6. ponad 100 dni bez faktur
nowa(); A.dodaj(S1, MY, "ST", kiedy=teraz - dt.timedelta(days=200)); A.dodaj(S1, MY, "SR", kiedy=teraz - dt.timedelta(days=95)); A.dodaj(S1, MY, "NO", kiedy=teraz - dt.timedelta(hours=1)); zakresy = []
def r(self, m):
    if "query/metadata" in self.path:
        b = self._body(); z = json.loads(b)["dateRange"]; od, do = (dt.datetime.fromisoformat(x) for x in (z["from"], z.get("to") or dt.datetime.now(dt.timezone.utc).isoformat())); zakresy.append((do - od).days)
        if (do - od).days >= 100: return self._out(400, {"error": "'dateRange' must not exceed 100 days"})
        if (dt.datetime.now(dt.timezone.utc) - od).total_seconds() < 300: return self._out(400, {"error": "from późniejszy niż PermanentStorageHwmDate"})      # tak odpowiada KSeF
        self._body = lambda: b
    return trasa(self, m)
A.H.route = r; json.dump({"odbior_od": (teraz - dt.timedelta(days=250)).isoformat().replace("+00:00", "0+00:00")}, open(p_stan(), "w")); w = odb()
sprawdz("250 dni przerwy: komplet, po kolei, w kawałkach", w == ["ST", "SR", "NO"] and len(zakresy) == 3 and odb() == [], (w, zakresy))

nowa(); A.dodaj(S1, MY, "D90", kiedy=teraz - dt.timedelta(days=50)); A.H.route = r; w = []
for dni in (90, 94, 96, 180, 185): json.dump({"odbior_od": (dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=dni)).isoformat()}, open(p_stan(), "w")); w.append(odb())
sprawdz("okres równy wielokrotności kawałka: KSeF nie odrzuca zapytania", w == [["D90"]] * 5, w)

# ------------------------------------------------ 8. serwer wyłączony o godzinie odbioru
class Koniec(BaseException): pass
def dzien(od, do, odbior=lambda: None, godziny=("09:00", "15:00")):
    """Usługa działa od–do (28.12.2026, czas polski) na przesuwanym zegarze; wynik: godziny odbiorów."""
    from zoneinfo import ZoneInfo
    tz = ZoneInfo("Europe/Warsaw"); chwila = lambda g: dt.datetime(2026, 12, 28, *map(int, g.split(":")), 5, tzinfo=tz).timestamp()
    zegar, kon, wyw = [chwila(od)], chwila(do), []
    class D(dt.datetime):
        @classmethod
        def now(cls, tz=None): return cls.fromtimestamp(zegar[0], tz)
    class M: pass
    m = M(); m.__dict__.update(dt.__dict__); m.datetime = D
    def spij(s):
        zegar[0] += s
        if zegar[0] >= kon: raise Koniec
    def udawany(c, n):
        wyw.append(D.now(tz).strftime("%H:%M")); e = odbior(); ksef_app._zapisz_wynik(c, n, zegar[0], e)
        if e: raise e
    stare = ksef_app.dt, ksef_app.time, ksef_app.odbierz, rozsylka.sprawdz
    ksef_app.dt, ksef_app.time, ksef_app.odbierz, rozsylka.sprawdz = m, type("T", (), {"sleep": staticmethod(spij), "time": staticmethod(lambda: zegar[0]), "monotonic": time.monotonic}), udawany, lambda *a: None
    try: cicho(ksef_app.harmonogram, {**cfg, "harmonogram": {"odbior": list(godziny)}}, MY)
    except Koniec: pass
    finally: ksef_app.dt, ksef_app.time, ksef_app.odbierz, rozsylka.sprawdz = stare
    return wyw
def dodana(kiedy): p = f"{tmp}/dane/firmy/{MY}/firma.json"; f = json.load(open(p)); f["utworzono"] = kiedy; json.dump(f, open(p, "w"))
nowa(); dodana("2026-12-28T10:00:00"); sprawdz("nowa firma czeka na pierwszą godzinę", dzien("10:00", "14:59") == [])
epoka = lambda g: dt.datetime.fromisoformat(g).timestamp(); json.dump({"ostatnia_proba": epoka("2026-12-27T15:00:05+01:00")}, open(p_stan(), "w"))
sprawdz("włączony 09:01–14:59: odbiór nadrobiony raz", dzien("09:01", "14:59") == ["09:01"]); sprawdz("restart usługi nie powtarza odbioru", dzien("14:59", "15:05") == ["15:00"] and dzien("15:10", "16:00") == [])
json.dump({"ostatnia_proba": epoka("2026-12-27T15:00:05+01:00")}, open(p_stan(), "w")); sprawdz("cały dzień: tylko ustawione godziny", (w := dzien("08:59", "23:00")) == ["09:00", "15:00"], w)
json.dump({"ostatnia_proba": epoka("2026-12-27T15:00:05+01:00")}, open(p_stan(), "w")); w = dzien("08:30", "14:00", lambda: KsefBlad("awaria", 503)); sprawdz("awaria KSeF: ponowienia coraz rzadziej, najwyżej 4", len(w) == 5 and w[0] == "09:00" and w[1] == "09:15" and w[2] == "09:45", w)
json.dump({"ostatnia_proba": epoka("2026-12-27T15:00:05+01:00")}, open(p_stan(), "w")); w = dzien("08:30", "14:00", lambda: KsefBlad("zły token", 401)); sprawdz("zły token: bez ponawiania", w == ["09:00"], w)

# ------------------------------------------------ 5. kopia
def zapisz(nip, dzien, kwota, konto="", numer=None, folder=None, nazwa="Alfa", i=[0]):
    i[0] += 1; numer = numer or f"F/{i[0]}"
    x = faktura.zbuduj_fa3({"nip": nip, "nazwa": nazwa}, {"nip": MY, "nazwa": "My"}, [{"nazwa": "Olej", "ilosc": 1, "cena_netto": kwota}], numer, dt.date.fromisoformat(dzien)).decode()
    if konto: x = x.replace("</FormaPlatnosci>", f"</FormaPlatnosci><RachunekBankowy><NrRB>{konto}</NrRB></RachunekBankowy>")
    m = (folder or dzien)[:7]; k = f"{F}/ODEBRANE_ZAKUP/{m[:4]}/{m}/XML"; os.makedirs(k, exist_ok=True); p = f"{k}/f{i[0]}_{nip}-{dzien.replace('-', '')}-{i[0]:012X}-AB.xml"
    open(p, "w").write(x); return p
nowa(); backup.KATALOG, backup.ULOTNE = tmp + "/lib", tmp + "/run"; [os.makedirs(x) for x in (backup.KATALOG, backup.ULOTNE)]
@contextlib.contextmanager
def cel(u, f): k = f"{tmp}/nas/{f}"; os.makedirs(k, exist_ok=True); yield k
backup.otworz_cel, synchronizacja._nie_ten_serwer = cel, lambda u: None
u = {"cel": "nas", "nas": {"host": "x", "udzial": "y", "pod": ""}}; json.dump({**u, "kiedy": "nie", "godzina": "20:00", "od": ""}, open(synchronizacja._p_ust("nas"), "w"))
A.dodaj(S1, MY, "K1"); odb(); q = zapisz(S1, "2026-12-05", 100); p = next(x for x in pliki() if "K1" in x); sync = lambda: synchronizacja.wykonaj(cfg, u); sync()
kopia = lambda x: x.replace(F, tmp + "/nas/ksef_odebrane"); dobre = {x: open(x, "rb").read() for x in (p, q)}
for uszk in (b"", None):
    for x in dobre: open(x, "wb").write(dobre[x][:300] if uszk is None else uszk)
    try: sync(); e = None
    except backup.Blad as x: e = str(x)
    sprawdz(f"synchronizacja nie psuje dobrej kopii ({'pusty' if uszk == b'' else 'ucięty'} plik) i mówi o tym", e and "Uszkodzone pliki na serwerze: 2" in e and all(open(kopia(x), "rb").read() == dobre[x] for x in dobre), e)
    w = synchronizacja.przywroc(cfg, "nas"); sprawdz("„Przywróć faktury” naprawia oba", w["naprawione"] == 2 and w["nowe"] == 0 and all(open(x, "rb").read() == dobre[x] for x in dobre), w)
sprawdz("potem synchronizacja bez błędu", sync()["pliki"] > 0); open(kopia(p), "wb").write(b"zle"); w = synchronizacja.przywroc(cfg, "nas"); sprawdz("zła kopia nie zastępuje dobrej faktury", w["naprawione"] == 0 and open(p, "rb").read() == dobre[p])
sync(); sprawdz("a synchronizacja naprawia złą kopię", open(kopia(p), "rb").read() == dobre[p])
t = os.path.dirname(p) + "/zz.csv.tmp"; open(t, "w").close(); sync(); sprawdz("pliki w trakcie zapisu są pomijane", not os.path.exists(kopia(t))); os.remove(t)

# ------------------------------------------------ 7. okres filtra a najstarsza faktura bez konta
nowa(); d = lambda n: (dt.date.today() - dt.timedelta(days=n)).isoformat(); K1, K2 = "11" * 13, "22" * 13
zapisz(S1, d(400), 99); zapisz(S1, d(395), 98); [zapisz(S1, d(390 - 30 * i), 100 + i, K1) for i in range(8)]; zapisz(S1, d(5), 5000, K2, "OSZUST"); [zapisz(S2, d(400 - 50 * i), 10 + i, nazwa="Beta") for i in range(8)]
w = {o: sorted(tuple(v["alerty"]) for v in api("antyscam_filtr", filtr={"nowe": True, "nip": True, "konto": True, "duplikat": True, "kwoty": False, "okres": o})["dane"]["faktury"].values()) for o in (0, 12, 6, 3)}
sprawdz("zmiana konta widoczna przy każdym okresie filtra", all(x == [("konto",)] for x in w.values()), w)
f = raport.zbierz(F, cfg["foldery"], tmp + "/dane", None, MY, do_filtra=True); sprawdz("bez czytania całego archiwum", len(f["odebrane"]) < len(pliki()), len(f["odebrane"]))

# ------------------------------------------------ 9. przełom miesiąca
nowa(); zapisz(S1, "2026-11-30", 100, numer="GR", folder="2026-12-01"); zapisz(S1, "2026-12-05", 100, numer="ZW")
for o, ma in (("2026-11", ["GR"]), ("2026-12", ["ZW"]), ("2026-11-01..2026-11-30", ["GR"]), ("2026-12-01..2026-12-31", ["ZW"]), ("2026-10-01..2026-12-31", ["GR", "ZW"]), ("2026", ["GR", "ZW"])):
    a = sorted(x["numer"] for x in api("faktury", okres=o)["dane"]["odebrane"]); b = sorted(x["f"]["numer"] for x in rozsylka.faktury_okresu(konf_ksef, cfg, o, {"pdf": True, "xml": True, "csv": False}))
    sprawdz(f"okres {o}: lista i e-mail takie same", a == b == ma, (a, b))
mies = lambda d: f"{d:%Y-%m}"; i = A.dodaj(S1, MY, "PM", kiedy=teraz.replace(day=1, hour=12)); wcz = teraz.replace(day=1) - dt.timedelta(days=1); i["ksefNumber"] = f"{S1}-{wcz:%Y%m%d}-ABCDEF123456-AB"; cfg["odbior_dni_wstecz"] = 60; odb()
p = next(x for x in pliki() if "PM" in x); sprawdz("nowa faktura trafia do miesiąca z numeru KSeF", f"/{mies(wcz)}/" in p, p)
dawny = p.replace(f"/{wcz:%Y}/{mies(wcz)}/", f"/{teraz:%Y}/{mies(teraz)}/"); os.makedirs(os.path.dirname(dawny), exist_ok=True); os.rename(p, dawny); os.remove(p_stan()); odb()
sprawdz("faktura w dawnym folderze nie jest pobierana drugi raz", [x for x in pliki() if "PM" in x] == [dawny])

# ------------------------------------------------ drobne
from pypdf import PdfReader
zle = []
for t in ("Śruby A & B", "Profil <50 mm", "Kabel <b niebieski", "a < b > c", "Rura 1/2\" <PN16>", "</para>", '<img src="/etc/hostname" width="5" height="5"/>'):
    x = faktura.zbuduj_fa3({"nip": S1, "nazwa": t}, {"nip": MY, "nazwa": "My"}, [{"nazwa": t, "ilosc": 1, "cena_netto": 1}], "T/1"); q = tmp + "/t.pdf"; pdf.generuj_pdf(x, q, "nr")
    tekst = "".join("".join(s.extract_text() for s in PdfReader(q).pages).split())
    if tekst.count("".join(t.split())) != 2: zle.append(t)
sprawdz("PDF: znaki < > & w nazwie sprzedawcy i towaru widać dosłownie", not zle, zle)
x = faktura.zbuduj_fa3({"nip": S1, "nazwa": "=HYPERLINK(1)"}, {"nip": MY, "nazwa": "My"}, [{"nazwa": "@x", "ilosc": -1, "cena_netto": 100}], "-1+1"); t = csv_faktura.faktura_do_csv(x, "").decode("utf-8-sig"); n = csv_faktura._formatuj(csv_faktura.naglowek_i_stawki(x)[0], True)
sprawdz("CSV: formuły z apostrofem, kwoty ujemne bez", "'=HYPERLINK(1)" in t and "'@x" in t and "'-1+1" in t and "'-1;" not in t and ";-100,00" in t and n["Sprzedawca"] == "'=HYPERLINK(1)" and n["Razem brutto"] == "-123,00", t)
nowa(); A.dodaj(S1, MY, "PD"); st = pdf.SimpleDocTemplate
class Pelny:
    def __init__(s, p, **k): open(p, "wb").write(b"x")
    def build(s, e): raise OSError(28, "No space left on device")
pdf.SimpleDocTemplate = Pelny; odb(); sprawdz("pełny dysk: faktura jest, PDF brak, bez resztek", len(pliki()) == 1 and not glob.glob(F + "/ODEBRANE_ZAKUP/*/*/PDF/*")); pdf.SimpleDocTemplate = st; odb(); sprawdz("po zwolnieniu miejsca PDF powstaje", len(pliki("PDF")) == 1)
print("\nWYNIK:", "wszystko OK" if ok else "są błędy"); sys.exit(not ok)
