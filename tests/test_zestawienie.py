"""Zestawienie (główny arkusz raportu) i status płatności: liczby porównane z fakturami, na 20 fikcyjnych fakturach."""
import datetime as dt, glob, json, os, shutil, sys, tempfile
from decimal import Decimal as D
KAT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, KAT)
from openpyxl import load_workbook
from ksef import analizy, oznaczenia as O, raport, zestawienie as Z
ok = True
def sprawdz(n, w, info=""):
    global ok; ok &= bool(w); print(f"[{'OK ' if w else 'BŁĄD'}] {n}" + ("" if w else f"\n      {info}"))
tmp = tempfile.mkdtemp(); F = {"zakup": "ODEBRANE_ZAKUP"}; X = os.path.join(tmp, "ODEBRANE_ZAKUP/2026/2026-12/XML"); DANE = os.path.join(tmp, "dane"); os.makedirs(DANE)
shutil.copytree(os.path.join(KAT, "tests/faktury_fikcyjne"), X); NIP = "9996731084"
zb = lambda okres=None: raport.zbierz(tmp, F, DANE, okres, NIP)["odebrane"]; w = lambda numer: next(x for x in zb() if x["numer"] == numer)
def zapisz(o):
    with open(os.path.join(DANE, O.PLIK), "w") as fh: json.dump(o, fh)
f = zb()
sprawdz("status z faktury: zapłacone u wystawcy", {x["numer"] for x in f if x["status"] == O.OPLACONA} == {"ZAL/14/2026", "U/90211", "H/3345/2026", "PAL/12/55012"}, [(x["numer"], x["status"]) for x in f])

sprawdz("bez kategorii na starcie", not any(x["kategoria"] for x in f))

# zapisane przez wersje do 1m: kategorie wracają, statusu ustawionego ręcznie program nie używa
dzis = dt.date(2026, 12, 25);
s_ = {x["numer"]: x["status"] for x in f}; r_ = w("ZAL/14/2026")
zapisz({"kategorie": ["Biuro"], "dostawcy": {r_["a"]["klucz"]: "Marketing"}, "faktury": {r_["numer_ksef"]: {"kategoria": "Biuro", "klucz": r_["a"]["klucz"]}, w("BPT/501")["numer_ksef"]: {"status": "Opłacona"},
        w("U/90211")["numer_ksef"]: {"status": "Do zapłaty"}, w("EL/12/2026/0044")["numer_ksef"]: {"status": "Wstrzymana"}}})
sprawdz("status tylko z faktury, mimo ustawionego ręcznie w starszej wersji", {x["numer"]: x["status"] for x in zb()} == s_ and w("BPT/501")["a"]["zostalo"] == D(7800))
sprawdz("kategoria dostawcy i wyjątek dla faktury z dawnej wersji", (w("ZAL/14/2026")["kategoria"], w("FR/88/2026")["kategoria"], w("BPT/501")["kategoria"]) == ("Biuro", "Marketing", ""))
stare = O.wczytaj(DANE)
zapisz({}); o = O.wczytaj(DANE); O.ustaw_kategorie(o, w("FR/88/2026"), "Flota", True); zapisz(o)
O.ustaw_kategorie(o, w("ZAL/14/2026"), "Biuro", False); zapisz(o); sprawdz("wyjątek dla jednej faktury", (w("ZAL/14/2026")["kategoria"], w("FR/88/2026")["kategoria"]) == ("Biuro", "Flota"))
O.ustaw_kategorie(o, w("ZAL/14/2026"), "", False); zapisz(o); sprawdz("jedna faktura bez kategorii mimo dostawcy", w("ZAL/14/2026")["kategoria"] == "" and w("ZAL/14/2026")["wlasna_kategoria"])
O.ustaw_kategorie(o, w("ZAL/14/2026"), "Flota", False); zapisz(o); sprawdz("powrót do kategorii dostawcy nie zostawia wyjątku", not o["faktury"] and w("ZAL/14/2026")["kategoria"] == "Flota", o)
O.ustaw_kategorie(o, w("ZAL/14/2026"), "Biuro", False); O.ustaw_kategorie(o, w("FR/88/2026"), "Marketing", True); zapisz(o); sprawdz("cały dostawca zastępuje wyjątki", w("ZAL/14/2026")["kategoria"] == "Marketing" and not o["faktury"], o)
O.ustaw_liste(o, ["Biuro"]); zapisz(o); sprawdz("kategoria usunięta z listy zostaje na fakturze", w("FR/88/2026")["kategoria"] == "Marketing")
try: O.ustaw_kategorie(o, w("BPT/501"), "Marketing", True); sprawdz("usuniętej kategorii nie da się wybrać", False)
except ValueError: pass
o = json.loads(json.dumps(stare)); O.ustaw_kategorie(o, w("BPT/501"), "Biuro", False); O.ustaw_kategorie(o, w("BPT/501"), "", False); sprawdz("status z wersji do 1m zostaje w pliku na wypadek powrotu", o == stare, (o, stare)); zapisz(stare)
def st(**a): return O.status({"zostalo": D(1), "termin": None, "termin_opis": "", "zaplacona": False, **a})
sprawdz("status: termin, opis terminu, zapłacona, brak danych", [st(termin=dzis), st(termin_opis="14 dni od odbioru"), st(zostalo=D(0), zaplacona=True), st(termin=dzis, zaplacona=True), st(), st(termin=dzis, zostalo=D(0))] == ["Do zapłaty", "Do zapłaty", "Opłacona", "Opłacona", "", ""])

# do terminu
g = lambda termin, status=O.DO_ZAPLATY: Z.do_terminu({"status": status, "a": {"termin": termin}}, dzis); d = lambda n: dzis + dt.timedelta(n)
sprawdz("do terminu: opisy", [g(d(0)), g(d(1)), g(d(8)), g(d(-1)), g(d(-3)), g(None), g(d(-3), O.OPLACONA), g(None, "")] == ["dziś", "za 1 dzień", "za 8 dni", "po terminie 1 dzień", "po terminie 3 dni", "", "", ""])

# od października znany jest jeden dostawca, w grudniu nie jest już nowy
L = X.replace("2026-12", "2026-10"); os.makedirs(L); p = glob.glob(X + "/*9990491561-20261202*")[0]; shutil.copy(p, os.path.join(L, os.path.basename(p).replace("-20261202-", "-20261002-")))
f = zb("2026-12"); n = {x["a"]["ident"] for x in f if x["nowy_dostawca"]}
sprawdz("nowi dostawcy: wszyscy poza znanym od października", "9990491561" not in n and len(n) == len({x["a"]["ident"] for x in f}) - 1, n)

# arkusz
wb = load_workbook(raport.zapisz_xlsx({"odebrane": f, "historia": f}, os.path.join(tmp, "r.xlsx"), "2026-12", {"nip": NIP, "nazwa": "G"})); ws = wb["Zestawienie"]; w_ = list(ws.iter_rows(values_only=True))
h = next(i for i, x in enumerate(w_) if x[0] == "Numer KSeF"); wiersze = w_[h + 1:h + 21]
sprawdz("pierwszy arkusz, nagłówki", wb.sheetnames[0] == "Zestawienie" and wb.active.title == "Zestawienie" and list(w_[h]) == [k[0] for k in Z.KOLUMNY] and "Według kategorii kosztu (PLN)" in str(w_), w_[h])
po = {x["numer_ksef"]: x for x in f}
sprawdz("każda faktura ma swoje dane", {x[0] for x in wiersze} == set(po) and all((x[1], f"{x[2]:%Y-%m-%d}", x[3], x[4], x[5] or "", x[6], x[7], x[8], x[9], x[11] or "") == (y["numer"], y["przyjeta"], y["sprzedawca"], y["sprzedawca_nip"], y["kategoria"], y["netto"], y["vat"], y["brutto"], y["waluta"], y["status"]) for x in wiersze for y in [po[x[0]]]))
sprawdz("od najnowszej, filtr obejmuje same faktury", [x[2] for x in wiersze] == sorted((x[2] for x in wiersze), reverse=True) and ws.auto_filter.ref == f"A{h + 1}:M{h + 21}", ws.auto_filter.ref)
sumy = {str(x[0]): x[6:9] for x in w_[h + 21:] if x[0]}; s = analizy.suma_pln(f)
sprawdz("sumy PLN zgodne z fakturami", [round(D(str(v)), 2) for v in next(v for k, v in sumy.items() if "przeliczeniu" in k)] == [s["netto"], s["vat"], s["brutto"]], sumy)
bl = [x[3:9] for x in w_[h + 21:] if x[3]]; razem_ = [x for x in bl if x[0] == "Razem"]
sprawdz("kategorie i statusy sumują się do całości", len(razem_) == 2 and all(round(D(str(x[5])), 2) == s["brutto"] for x in razem_)
        and all(round(sum(D(str(x[5])) for x in bl if x[0] in n), 2) == s["brutto"] for n in ((O.DO_ZAPLATY, O.OPLACONA), ("Marketing", "Biuro", O.BEZ_KATEGORII))), bl)
sprawdz("nic nie jest formułą", not [c for a in wb for q in a.iter_rows() for c in q if c.data_type == "f"])

# kopia .konf: to, co jest w programie, zostaje; brakujące dochodzi; śmieci pominięte
c = O.polacz({"kategorie": ["Biuro"], "dostawcy": {"1": "Biuro"}, "faktury": {"A": {"status": O.OPLACONA}}},
             {"kategorie": ["Flota", "Biuro"], "dostawcy": {"1": "Flota", "2": "Flota", "3": 5}, "faktury": {"A": {"status": "Wstrzymana"}, "B": {"status": "Wstrzymana"}, "C": {"status": "x"}, "D": 1}})
sprawdz("łączenie z kopią", c == {"kategorie": ["Biuro", "Flota"], "dostawcy": {"1": "Biuro", "2": "Flota"}, "faktury": {"A": {"status": O.OPLACONA}, "B": {"status": "Wstrzymana"}}} and O.polacz(c, "x") == c, c)
print("\nWYNIK:", "wszystko OK" if ok else "są błędy"); sys.exit(not ok)
