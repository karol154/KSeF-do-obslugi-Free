"""Zakładka Biała lista VAT na lokalnej atrapie Wykazu podatników VAT: oceny, limit, pamięć na dzień, awarie serwisu, raport."""
import datetime as dt, json, os, re, shutil, sys, tempfile, threading
from http.server import BaseHTTPRequestHandler, HTTPServer
os.environ["KONF_KSEF_TEST"] = "1"
KAT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, KAT)
from openpyxl import Workbook, load_workbook
import konf_ksef
from ksef import biala_lista as B, nip as nipmod, okno
ok = True
def sprawdz(n, w, info=""):
    global ok; ok &= bool(w); print(f"[{'OK' if w else 'BŁĄD'}] {n}" + ("" if w else f"\n      {info}"))
B.PRZERWA = 0; PYT = []; TRYB = [""]; FIRMY = {}
class Atrapa(BaseHTTPRequestHandler):
    def log_message(s, *a): pass
    def odp(s, kod, tresc, typ="application/json"):
        b = tresc.encode() if isinstance(tresc, str) else json.dumps(tresc).encode()
        s.send_response(kod); s.send_header("Content-Type", typ); s.send_header("Content-Length", str(len(b))); s.end_headers(); s.wfile.write(b)
    def do_GET(s):
        PYT.append(s.path); t = TRYB[0]
        if t == "html": return s.odp(200, "<html>Request unsuccessful</html>", "text/html")
        if t == "limit": return s.odp(429, {"code": "WL-191", "message": "Limit żądań dla tego adresu IP został na dziś wyczerpany."})
        if t == "500": return s.odp(500, {"code": "WL-100", "message": "Wystąpił nieoczekiwany błąd serwera."})
        if t == "dziwny": return s.odp(200, {"result": {"entries": [1]}})
        if t == "195": TRYB[0] = ""; return s.odp(400, {"code": "WL-195", "message": "Zaktualizowaliśmy bazę danych."})
        if t == "drugi" and len(PYT) > 1: return s.odp(500, {"code": "WL-100", "message": "x"})
        id_ = {"requestId": f"id-{len(PYT)}", "requestDateTime": "30-12-2026 10:00:00"}
        if m := re.match(r"/check/nip/(\d+)/bank-account/(\d+)\?date=", s.path):
            return s.odp(200, {"result": {"accountAssigned": "TAK" if m[2] in FIRMY[m[1]].get("wirt", []) else "NIE", **id_}})
        nipy = re.match(r"/search/nips/([\d,]+)\?date=\d{4}-\d\d-\d\d$", s.path)[1].split(",")
        s.odp(200, {"result": {"entries": [{"identifier": n, "subjects": [{"name": FIRMY[n]["n"], "statusVat": FIRMY[n]["s"], "accountNumbers": FIRMY[n].get("r", []), "hasVirtualAccounts": "wirt" in FIRMY[n],
            "registrationLegalDate": "2017-01-02", "removalDate": FIRMY[n].get("w"), "residenceAddress": "TAJNY ADRES", "pesel": "80010112345"}] if n in FIRMY else []} for n in nipy], **id_}})
srv = HTTPServer(("127.0.0.1", 0), Atrapa); threading.Thread(target=srv.serve_forever, daemon=True).start(); os.environ["KSEF_WYKAZ_URL"] = f"http://127.0.0.1:{srv.server_port}"
import random; R = random.Random(7); N = [nipmod.losowy_nip(R) for _ in range(70)]; K = [f"{i:02d}" * 13 for i in range(10, 30)]; DZIS = dt.date(2026, 12, 30); LICZ = [0]
def f(nip, *rach, vat=23.0, nazwa="Firma", klucz=None):
    LICZ[0] += 1
    return {"sprzedawca_nip": nip, "sprzedawca": nazwa, "a": {"klucz": klucz or nip, "ident": klucz or nip}, "rachunki": [r if isinstance(r, tuple) else (r, False) for r in rach], "vat": vat, "numer": f"F/{LICZ[0]}", "przyjeta": "2026-12-01", "numer_ksef": f"{LICZ[0]:05d}"}
def wynik(fs, pam=None, dzis=DZIS): PYT.clear(); p = B.sprawdz(fs, pam, "prod", dzis); return p, B.ocen(fs, p)
FIRMY.update({N[0]: {"n": "DOBRA SA", "s": "Czynny", "r": [K[0], K[1]]}, N[1]: {"n": "WYKREŚLONA", "s": "Niezarejestrowany", "w": "2026-05-01"}, N[2]: {"n": "ZWOLNIONA", "s": "Zwolniony", "r": [K[2]]},
              N[3]: {"n": "OPERATOR", "s": "Czynny", "r": [K[3]], "wirt": [K[4]]}})

# oceny
def jeden(*a, **k): p, w = wynik([f(*a, **k)]); return w[0]["wynik"], w[0]["na_liscie"], " ".join(w[0]["opis"])
sprawdz("czynny i rachunek w wykazie", jeden(N[0], K[1]) == (B.OK, "TAK", "") and len(PYT) == 1, PYT)
sprawdz("rachunek zapisany z PL i odstępami", jeden(N[0], "PL " + " ".join(K[1][i:i + 4] for i in range(0, 26, 4)))[:2] == (B.OK, "TAK"))
sprawdz("rachunku nie ma w wykazie", jeden(N[0], K[9])[:2] == (B.UWAGA, "NIE") and "Potwierdź" in jeden(N[0], K[9])[2])
sprawdz("niezarejestrowany z VAT na fakturze", (x := jeden(N[1]))[0] == B.UWAGA and "na fakturach jest VAT (1)" in x[2], x)
sprawdz("nie figuruje w wykazie", (x := wynik([f(N[9], K[0])])[1][0])["wynik"] == B.UWAGA and x["status"] == "Nie figuruje w rejestrze VAT" and x["na_liscie"] == "NIE", x)
sprawdz("zwolniony bez VAT to nie uwaga, z VAT tak", jeden(N[2], K[2], vat=0)[0] == B.INFO and jeden(N[2], K[2])[0] == B.UWAGA)
sprawdz("rachunek wirtualny: TAK z osobnego zapytania", jeden(N[3], K[4])[:2] == (B.OK, "TAK (rachunek wirtualny)") and [x.split("/")[1] for x in PYT] == ["search", "check"], PYT)
sprawdz("rachunek inny niż wirtualne tej firmy", jeden(N[3], K[5])[:2] == (B.UWAGA, "NIE"))
sprawdz("rachunek faktora i zagraniczny bez oceny i bez pytania", "faktora" in jeden(N[3], (K[5], True))[1] and len(PYT) == 1 and jeden(N[3], "DE89370400440532013000")[0] == B.INFO and len(PYT) == 1)
sprawdz("faktura bez rachunku", jeden(N[0])[:2] == (B.OK, "Brak rachunku na fakturze"))
sprawdz("błędny NIP i firma zagraniczna: bez zapytania", jeden("1234567890")[0] == B.UWAGA and jeden("", klucz="DE123456789")[0] == B.INFO and not PYT, PYT)
p, w = wynik([f(N[0], K[0], nazwa="A"), f(N[0], K[0], nazwa="A"), f(N[0], K[9], nazwa="A"), f(N[9], nazwa="B")]); sprawdz("wiersz na sprzedawcę i rachunek, uwagi na górze", [(x["nip"], x["rachunek"], len(x["faktury"])) for x in w] == [(N[0], K[9], 1), (N[9], "", 1), (N[0], K[0], 2)] and len(PYT) == 1, w)

# limity i pamięć na dzień
fs = [f(n) for n in N]; p, w = wynik(fs); sprawdz("70 firm to 3 zapytania po najwyżej 30", [x.count(",") + 1 for x in PYT] == [30, 30, 10] and not any(x["wynik"] == B.BRAK for x in w), PYT)
p2, _ = wynik(fs, json.loads(json.dumps(p))); sprawdz("drugi raport tego dnia nie pyta", not PYT and p2["firmy"] == p["firmy"], PYT)
wynik(fs + [f(N[3], K[4])], p); sprawdz("dopytuje tylko o nowy rachunek", len(PYT) == 1 and "/check/" in PYT[0], PYT)
wynik(fs[:1], p, dt.date(2026, 12, 31)); sprawdz("następnego dnia pyta od nowa z nową datą", len(PYT) == 1 and "date=2026-12-31" in PYT[0], PYT)
sprawdz("uszkodzona pamięć nie przeszkadza", all(len(wynik(fs[:1], x)[1]) == 1 for x in (None, [], {"dzien": f"{DZIS}"}, "x")))
sprawdz("pamięć bez adresów i PESEL", "TAJNY" not in json.dumps(p) and "80010112345" not in json.dumps(p))

# awarie: nigdy OK i nigdy wyjątek
def awaria(t, fs=fs[:1]): TRYB[0] = t; r = wynik(fs); n = len(PYT); TRYB[0] = ""; return (*r, n)
for t, tekst in (("html", "nie przyjął zapytania"), ("500", "WL-100"), ("dziwny", "nieznana odpowiedź"), ("limit", "limit")):
    p, w, n = awaria(t); sprawdz(f"awaria {t}: niesprawdzone z powodem, jedno zapytanie", w[0]["wynik"] == B.BRAK and tekst in w[0]["opis"][0] and n == 1, (w, n))
sprawdz("po wyczerpaniu limitu dziś już nie pyta, jutro tak", wynik(fs[:1], p)[1][0]["wynik"] == B.BRAK and not PYT and wynik(fs[:1], p, dt.date(2026, 12, 31))[1][0]["wynik"] != B.BRAK)
p, w, n = awaria("drugi", fs); sprawdz("błąd w połowie: pierwsze 30 firm zostaje, reszta niesprawdzona", n == 2 and sum(x["wynik"] == B.BRAK for x in w) == 40, n)
wynik(fs, p); sprawdz("następny raport pyta tylko o resztę", [x.count(",") + 1 for x in PYT] == [30, 10], PYT)
p, w, n = awaria("195"); sprawdz("aktualizacja bazy: powtarza raz", n == 2 and w[0]["wynik"] != B.BRAK)
a = os.environ["KSEF_WYKAZ_URL"]; os.environ["KSEF_WYKAZ_URL"] = "http://127.0.0.1:9"; p, w = wynik(fs[:1]); sprawdz("brak sieci", "brak połączenia" in w[0]["opis"][0], w); os.environ["KSEF_WYKAZ_URL"] = a
# od 2l: dziwne znaki i uszkodzona pamięć nie zatrzymują raportu
FIRMY[N[0]]["n"], nazwa = "Al\x01fa\x0b", FIRMY[N[0]]["n"]; p, w = wynik(fs[:1]); FIRMY[N[0]]["n"] = nazwa
B.arkusz(Workbook(), fs[:1], p, "o"); sprawdz("znaki sterujące w nazwie z wykazu znikają", p["firmy"][N[0]]["nazwa"] == "Alfa" and w[0]["wynik"] != B.BRAK, p)
dobra = p["firmy"][N[0]]; sprawdz("znaki sterujące w opisie błędu znikają", str(B.Blad("a\x01b")) == "ab")
for zly in ([1], "x", {N[0]: None}, {N[0]: {}}, {N[0]: 5}, {N[0]: {**dobra, "rachunki": None}}, {N[0]: {**dobra, "nazwa": "A\x01"}}, {N[0]: {**dobra, "id": 7}}):
    p2, w = wynik(fs[:1], {**p, "firmy": zly}); B.arkusz(Workbook(), fs[:1], p2, "o"); sprawdz(f"uszkodzony wpis w pamięci: pyta jeszcze raz ({str(zly)[:30]})", len(PYT) == 1 and w[0]["wynik"] != B.BRAK, (PYT, w))
sprawdz("uszkodzone rachunki w pamięci są pomijane", B._z_pamieci({**p, "rachunki": {"a": None, "b": {"jest": "?"}, "c": {"jest": "TAK", "id": "1", "kiedy": "2"}}}, p["dzien"], p["adres"])["rachunki"].keys() == {"c"})
x = os.environ.pop("KSEF_WYKAZ_URL"); sprawdz("adresy: produkcja i testowy wykaz", B._adres("prod") == "https://wykazpodatnikowvat.mf.gov.pl/api" and "-test." in B._adres("test") and B._adres("demo") == B._adres("test")); os.environ["KSEF_WYKAZ_URL"] = x

# cały raport z okna
tmp = tempfile.mkdtemp(); P, D, F = (os.path.join(tmp, x) for x in ("c.json", "dane", "f")); json.dump({"katalog_danych": D, "srodowisko": "prod", "katalog_odebrane": F}, open(P, "w")); konf_ksef.KONFIG = P; konf_ksef.usluga = lambda a="status": "działa"
cfg = konf_ksef.cfg_wczytaj(); shutil.copytree(os.path.join(KAT, "tests/faktury_fikcyjne"), os.path.join(F, cfg["foldery"]["zakup"], "2026/2026-12/XML"))
A = lambda akcja, **kw: okno.obsluz(konf_ksef, {"akcja": akcja, **kw}); A("firma_zapisz", nowa=True, nip="9996731084", nazwa="Gospodarstwo Testowe")
r = A("raport_zestawy", raport={"zestawy": {"Excel_1": ["Zestawienie", B.TYTUL]}}); PYT.clear(); FIRMY["9990491561"] = {"n": "=1+1", "s": "Czynny"}
plik, _ = konf_ksef.zrob_raport(cfg, "2026-12", os.path.join(tmp, "r.xlsx"), "Excel_1"); wb = load_workbook(plik); ws = wb[B.TYTUL]; t = [x for x in ws.iter_rows(values_only=True)]
h = next(i for i, x in enumerate(t) if x[0] == "Wynik"); nipy = {x[2] for x in t[h + 1:]}
sprawdz("raport: zakładka ma wszystkich sprzedawców z okresu", wb.sheetnames == ["Zestawienie", B.TYTUL] and nipy == {x.split("_")[1].split("-")[0] for x in os.listdir(os.path.join(KAT, "tests/faktury_fikcyjne"))} and sum(x[10] for x in t[h + 1:]) == 20, (len(nipy), wb.sheetnames))
sprawdz("raport: tekst z wykazu nie jest formułą", any(x[7] == "=1+1" for x in t[h + 1:]) and not [c for x in ws.iter_rows() for c in x if c.data_type == "f"])
sprawdz("raport: pamięć 600", oct(os.stat(os.path.join(D, B.PLIK)).st_mode & 0o777) == "0o600"); n = len(PYT)
konf_ksef.zrob_raport(cfg, "2026-12", os.path.join(tmp, "r2.xlsx"), "Excel_1"); sprawdz("raport: drugi raz bez zapytań", len(PYT) == n)
os.remove(os.path.join(D, B.PLIK)); TRYB[0] = "html"; konf_ksef.zrob_raport(cfg, "2026-12", os.path.join(tmp, "r3.xlsx"), "Excel_1"); TRYB[0] = ""; t = str([x for x in load_workbook(os.path.join(tmp, "r3.xlsx"))[B.TYTUL].iter_rows(values_only=True)])
sprawdz("raport przy awarii: powstaje i mówi, że nie sprawdzono", "nie wszystko sprawdzono" in t and "NIE SPRAWDZONO" in t and "'OK'" not in t, t[:600])
A("raport_zestawy", raport={"zestawy": {"Excel_1": ["Zestawienie"]}}); PYT.clear(); konf_ksef.zrob_raport(cfg, "2026-12", os.path.join(tmp, "r4.xlsx"), "Excel_1"); sprawdz("bez ptaszka program nie pyta wykazu", not PYT)
shutil.rmtree(tmp); print("\nWYNIK:", "wszystko OK" if ok else "są błędy"); sys.exit(not ok)
