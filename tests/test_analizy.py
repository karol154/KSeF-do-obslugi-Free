"""Test wspólnych obliczeń i pliku Excel: mały zestaw faktur z ręcznie policzonymi wynikami, zakres dat, waluty, firma."""
import datetime as dt, os, sys, tempfile
from decimal import Decimal as D
os.environ["KONF_KSEF_TEST"] = "1"; os.environ["KSEF_WYKAZ_URL"] = "http://127.0.0.1:9"
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from openpyxl import load_workbook
from ksef import analizy, arkusze, raport, zestawy

ok = True
def sprawdz(nazwa, w, info=""):
    global ok; ok &= bool(w); print(f"[{'OK' if w else 'BŁĄD'}] {nazwa} {'' if w else info}")

MY, MY2, DZIS = "9996731084", "9990491561", dt.date(2026, 12, 23)
FOLDERY = {"zakup": "ODEBRANE_ZAKUP"}
tmp = tempfile.mkdtemp(); lp = 0


def fa(data, numer, kto, nazwa, netto, vat, plat="", wal="PLN", rodzaj="VAT", ksef=None, my=MY, ue="", wiersz="", kor="", extra=""):
    global lp; lp += 1
    ksef = ksef or data
    nr = f"{kto or '0000000000'}-{ksef.replace('-', '')}-{lp:012X}-00"
    ident = f"<KodUE>{ue[:2]}</KodUE><NrVatUE>{ue[2:]}</NrVatUE>" if ue else f"<NIP>{kto}</NIP>" if kto else "<BrakID>1</BrakID>"
    ja = f"<DaneIdentyfikacyjne><NIP>{my}</NIP><Nazwa>My</Nazwa></DaneIdentyfikacyjne>"
    on = f"<DaneIdentyfikacyjne>{ident}<Nazwa>{nazwa}</Nazwa></DaneIdentyfikacyjne>"
    p1, p2, b = on, ja, D(netto) + D(vat)
    x = (f'<?xml version="1.0" encoding="UTF-8"?><Faktura xmlns="http://crd.gov.pl/wzor/2025/06/25/13775/"><Podmiot1>{p1}</Podmiot1>'
         f"<Podmiot2>{p2}</Podmiot2><Fa><KodWaluty>{wal}</KodWaluty><P_1>{data}</P_1><P_2>{numer}</P_2><P_13_1>{netto}</P_13_1>"
         f"<P_14_1>{vat}</P_14_1><P_15>{b}</P_15>{extra}<RodzajFaktury>{rodzaj}</RodzajFaktury>{kor}{wiersz}<Platnosc>{plat}</Platnosc></Fa></Faktura>")
    k = os.path.join(tmp, "ODEBRANE_ZAKUP", ksef[:4], ksef[:7], "XML"); os.makedirs(k, exist_ok=True)
    open(os.path.join(k, f"F{lp}_{nr}.xml"), "w", encoding="utf-8").write(x)


T = lambda d, f="6": f"<TerminPlatnosci><Termin>{d}</Termin></TerminPlatnosci><FormaPlatnosci>{f}</FormaPlatnosci>"
fa("2026-10-05", "S1", "1111111111", "Alfa stara nazwa", "1000.00", "230.00", T("2026-10-19"))
fa("2026-12-01", "S2", "1111111111", "=1+1", "3000.00", "690.00", T("2026-12-30"))
fa("2026-12-10", "S3", "2222222222", "Beta", "500.00", "115.00", "<Zaplacono>1</Zaplacono><DataZaplaty>2026-12-10</DataZaplaty><FormaPlatnosci>1</FormaPlatnosci>")
fa("2026-12-10", "S4", "", "Muster GmbH", "100.00", "0.00", T("2027-02-01"), wal="EUR", ue="DE999999999", wiersz="<FaWiersz><P_11>100.00</P_11><KursWaluty>4.2000</KursWaluty></FaWiersz>")
fa("2026-12-11", "S5", "2222222222", "Beta", "-100.00", "-23.00", "<FormaPlatnosci>6</FormaPlatnosci>", rodzaj="KOR",
   kor="<PrzyczynaKorekty>Zwrot</PrzyczynaKorekty><DaneFaKorygowanej><NrFaKorygowanej>S3</NrFaKorygowanej></DaneFaKorygowanej>")
fa("2026-12-12", "S6", "3333333333", "Bez kursu", "777.00", "0.00", T("2026-12-24"), wal="USD")
fa("2026-12-15", "S7", "4444444444", "Druga firma", "9000.00", "0.00", my=MY2)
fa("2026-11-30", "Z1", "5555555555", "Dostawca", "200.00", "46.00", "<ZnacznikZaplatyCzesciowej>1</ZnacznikZaplatyCzesciowej><ZaplataCzesciowa>"
   "<KwotaZaplatyCzesciowej>100.00</KwotaZaplatyCzesciowej></ZaplataCzesciowa><TerminPlatnosci><Termin>2026-12-22</Termin></TerminPlatnosci>"
   "<TerminPlatnosci><Termin>2027-01-22</Termin></TerminPlatnosci><PlatnoscInna>1</PlatnoscInna><OpisPlatnosci>kompensata</OpisPlatnosci>", ksef="2026-12-02")
fa("2026-12-03", "Z2", "6666666666", "Paliwa", "50.00", "11.50", "<TerminPlatnosci><TerminOpis><Ilosc>14</Ilosc><Jednostka>dni</Jednostka>"
   "<ZdarzeniePoczatkowe>od dostawy</ZdarzeniePoczatkowe></TerminOpis></TerminPlatnosci><FormaPlatnosci>2</FormaPlatnosci>")

zb = lambda okres=None, nip=MY: raport.zbierz(tmp, FOLDERY, os.path.join(tmp, "dane"), okres, nip)
zb_stawki = lambda: raport.zbierz(tmp, FOLDERY, os.path.join(tmp, "dane"), None, MY, stawki=True)
nry = lambda l: sorted(f["numer"] for f in l)

# okres i firma
d = zb(); o = d["odebrane"]
sprawdz("tylko moja firma", nry(o) == ["S1", "S2", "S3", "S4", "S5", "S6", "Z1", "Z2"] and set(d) == {"odebrane", "filtr", "nieczytelne", "powtorzone"} and not d["nieczytelne"], nry(o)); sprawdz("wszystkie firmy", len(zb(nip=None)["odebrane"]) == 9)
r = zb("2026-12-02..2026-12-10"); sprawdz("od dnia do dnia, granice włącznie, wg przyjęcia w KSeF", nry(r["odebrane"]) == ["S3", "S4", "Z1", "Z2"], r)
sprawdz("faktura z listopada przyjęta w grudniu jest w grudniu", nry(zb("2026-11")["odebrane"]) == [])
sprawdz("miesiąc i rok", len(zb("2026-12")["odebrane"]) == 7 and len(zb("2026")["odebrane"]) == 8 and not zb("2025")["odebrane"])
for zly in ("../x", "2026-13", "2026-02-30..2026-03-01", "2026-12-10..2026-12-01", "2026-12-01..", "2026-12-01..2026-12-02\n", "202"):
    try: analizy.okres_poprawny(zly); sprawdz(f"zły okres {zly!r}", False)
    except ValueError: pass

s0 = analizy.suma_pln(o); sprawdz("sumy PLN", (s0["netto"], s0["vat"], s0["brutto"], s0["bez_kursu"]) == (D(5070), D("1069.50"), D("6139.50"), 1), s0)

# plik Excel
firmy = {"nip": MY, "nazwa": "My"}
d["historia"] = o
p = raport.zapisz_xlsx(d, os.path.join(tmp, "r.xlsx"), None, firmy)
wb = load_workbook(p)
sprawdz("dokładnie dwa arkusze, pierwszy zaznaczony", wb.sheetnames == ["Zestawienie", "Anty-scam"] and wb.active.title == "Zestawienie", wb.sheetnames)
pod = {str(r[0]): r[6:10] for r in wb["Zestawienie"].iter_rows(values_only=True)}
sprawdz("waluty osobno, bez dodawania EUR do PLN", pod["Razem EUR, faktur: 1"][2] == 100 and pod["Razem USD, faktur: 1"][2] == 777 and pod["Razem w przeliczeniu na PLN (bez kursu, pominięte: 1)"] == (5070, 1069.5, 6139.5, "PLN"), pod)
sprawdz("żadna komórka nie jest formułą", not [c.coordinate for ws in wb for w in ws.iter_rows() for c in w if c.data_type == "f"])
pusty = raport.zapisz_xlsx(zb("2025"), os.path.join(tmp, "p.xlsx"), "2025", firmy)
sprawdz("pusty okres daje plik", len(load_workbook(pusty).sheetnames) == 2)

zly = [dict(x) for x in o]; zly[0]["sha_zgodny"] = "NIE"; A1 = lambda l, **k: str([r[0] for r in load_workbook(raport.zapisz_xlsx({"odebrane": l}, os.path.join(tmp, "z.xlsx"), None, firmy, **k))["Zestawienie"].iter_rows(max_row=5, values_only=True)])
sprawdz("raport ostrzega o pliku niezgodnym z KSeF i o środowisku testowym", "inne niż w KSeF: 1" in A1(zly) and "UWAGA" not in A1(o) and "nie są prawdziwe" in A1(o, srodowisko="test") and "nie są prawdziwe" not in A1(o))

# dostawcy: Alfa 4000, Muster 420, Beta 500 - 100 = 400, Dostawca 200, Paliwa 50
k = arkusze.ranking(o)
sprawdz("kolejność i kwoty dostawców", [(x["ident"], x["netto"]) for x in k] == [("1111111111", D(4000)), ("DE999999999", D(420)), ("2222222222", D(400)), ("5555555555", D(200)), ("6666666666", D(50))], k)
sprawdz("nazwa najnowsza, średnia, udziały", k[0]["nazwa"] == "=1+1" and k[0]["srednia"] == 2000 and k[0]["udzial"] == D(4000) / D(5070) and k[-1]["narastajaco"] == 1, k[0])
sprawdz("średnia bez korekt", k[2]["srednia"] == 500 and (k[2]["faktur"], k[2]["korekt"]) == (1, 1), k[2])

# terminy: S1 minął 1230, Z1 minął 246-100; S2 za 7 dni 3690; S4 za 40 dni 420; bez terminu: korekta S5 -123 i Z2 61,50; S3 zapłacona
t = {x[0]: x[1:] for x in arkusze.terminy(o, DZIS)["koszyki"]}
sprawdz("terminy", t["Termin minął"] == (2, D(1376)) and t["Dziś i 7 dni"] == (1, D(3690)) and t["Ponad 30 dni"] == (1, D(420)) and t["Bez daty terminu"] == (2, D("-61.50")), t)
m = {x[0]: x[1:] for x in arkusze.metody(o)}
sprawdz("metody", m["przelew"][:2] == (4, D(1230 + 3690 + 420 - 123)) and m["gotówka"][:2] == (1, D(615)) and m["inna: kompensata"][:2] == (1, D(246)) and m["karta"][0] == 1, m)
q = arkusze.korekty(o)
sprawdz("korekty", (q["faktur"], q["korekt"], q["netto"], q["razem"], q["po"]) == (6, 1, D(5170), D(-100), D(5070)), q)

# wszystkie zakładki
d["archiwum"], WSZ = o, list(zestawy.ZAKLADKI); d2 = {**zb_stawki(), "historia": o, "archiwum": o}
p = raport.zapisz_xlsx(d2, os.path.join(tmp, "w.xlsx"), None, firmy, zakladki=WSZ); wb = load_workbook(p)
sprawdz("wszystkie zakładki w kolejności", wb.sheetnames == WSZ and wb.active.title == "Zestawienie", wb.sheetnames)
pod = {str(r[0].value).strip(): r[1].value for r in wb["Podsumowanie"].iter_rows()}
sprawdz("podsumowanie: waluty osobno, bez dodawania EUR do PLN", pod["EUR (faktur: 1)"] == 100 and pod["USD (faktur: 1)"] == 777 and "Razem w PLN (pominięte bez kursu: 1)" in pod and pod["brutto"] == 6139.5, pod)
sprawdz("faktura bez kursu wymieniona w podsumowaniu i analizach", any("S6" in x for x in pod) and all("1 (S6)" in str(wb[n]["A3"].value) for n in ("Dostawcy", "Korekty", "Stawki VAT")), pod)
WYK = [n for n in WSZ[5:] if n not in ("Alerty", "Przelewy")]; sprawdz("wykres w każdej zakładce z wykresem", all(wb[n]._charts for n in WYK), {n: len(wb[n]._charts) for n in WYK})
sprawdz("żadna komórka nie jest formułą we wszystkich zakładkach", not [c.coordinate for ws in wb for w in ws.iter_rows() for c in w if c.data_type == "f"])
import zipfile
x = zipfile.ZipFile(p).read("xl/charts/chart1.xml").decode()
sprawdz("etykiety wykresu: same wartości, bez groszy", 'sourceLinked="0"' in x.split("dLbls>")[1] and '<showSerName val="0"' in x.split("dLbls>")[1], x)
for n in WSZ:
    for co, dane in (("pusty okres", {**zb("2025"), "archiwum": []}), ("faktury", d2)):
        x = load_workbook(raport.zapisz_xlsx(dane, os.path.join(tmp, "j.xlsx"), "2025", firmy, zakladki=[n]))
        if x.sheetnames != [n]: sprawdz(f"zakładka {n} sama, {co}", False, x.sheetnames)
zlep = {**d2, "nieczytelne": [{"plik": "a/zly.xml", "powod": "plik jest pusty albo uszkodzony"}]}; x = load_workbook(raport.zapisz_xlsx(zlep, os.path.join(tmp, "j.xlsx"), None, firmy, "test", WSZ))
sprawdz("nieczytelny plik i środowisko testowe widać w każdej zakładce okresu", all("zly.xml" in (t := str([r for r in x[n].iter_rows(max_row=8, values_only=True)])) and "nie są prawdziwe" in t for n in WSZ if n not in ("Anty-scam", "Alerty")), [n for n in WSZ if "zly.xml" not in str([r for r in x[n].iter_rows(max_row=8, values_only=True)])])

# alerty (stan 2026-12-23, próg 30 dni i 50%): okres bieżący od 24 XI, poprzedni od 25 X
import copy
def h(nip, *fs):
    w = copy.deepcopy(next(x for x in o if x["numer"] == "S1")); r = []
    for data, netto, kor in fs:
        x = copy.deepcopy(w); x["data"] = x["przyjeta"] = data
        x["a"].update(klucz=nip, ident=nip, nazwa="K" + nip, kurs=D(1), netto_pln=D(netto), korekta=kor); r.append(x)
    return r
H = (h("odszedl", ("2026-09-01", 100, False), ("2026-11-22", 100, False), ("2026-12-20", -10, True)) + h("na_progu", ("2026-09-01", 100, False), ("2026-11-23", 100, False)) + h("przed_progiem", ("2026-09-01", 100, False), ("2026-11-24", 100, False))
     + h("raz", ("2026-01-01", 100, False)) + h("mniej", ("2026-10-01", 5, False), ("2026-11-01", 100, False), ("2026-12-01", 60, False), ("2026-12-02", -10, True))
     + h("troche_mniej", ("2026-10-01", 5, False), ("2026-11-01", 100, False), ("2026-12-01", 51, False)) + h("nowy", ("2026-11-10", 100, False), ("2026-12-01", 10, False))
     + h("przyszly", ("2026-10-01", 5, False), ("2026-11-01", 100, False), ("2026-12-01", 60, False), ("2026-12-24", 900, False)))
A = arkusze.aktywnosc(H, DZIS, 30, 50); al = {k: v["alert"] for k, v in A.items()}
sprawdz("alerty: brak faktur, mniejsze zakupy, bez fałszywych", {k for k, v in al.items() if v} == {"odszedl", "na_progu", "mniej"} and al["odszedl"] == al["na_progu"] == "Brak nowych faktur" and al["mniej"] != al["odszedl"], al)
sprawdz("alerty: korekta nie jest zakupem, liczby okresów", A["odszedl"]["dni"] == 31 and (A["mniej"]["teraz"], A["mniej"]["przed"], A["mniej"]["zmiana"]) == (50, 100, D("-0.5")), A["mniej"])

# 20 fikcyjnych faktur: stawki VAT, wykaz Odebrane, korekty
import re, shutil
KAT = os.path.dirname(os.path.abspath(__file__)); t2 = tempfile.mkdtemp(); shutil.copytree(os.path.join(KAT, "faktury_fikcyjne"), os.path.join(t2, "ODEBRANE_ZAKUP/2026/2026-12/XML"))
f2 = raport.zbierz(t2, FOLDERY, os.path.join(t2, "dane"), None, MY, stawki=True); l2 = f2["odebrane"]; pln = analizy.suma_pln(l2); st, razem, mies = arkusze.stawki_vat(l2)
sprawdz("stawki VAT: suma stawek = suma faktur", len(l2) == 20 and abs(sum(x[2] for x in razem) - pln["netto"]) <= D("0.05") and abs(sum(x[3] for x in razem) - pln["vat"]) <= D("0.05"), (razem, pln))
l2[0]["sha_zgodny"] = "NIE"; wb = load_workbook(raport.zapisz_xlsx({**f2, "archiwum": l2}, os.path.join(tmp, "f.xlsx"), None, firmy, zakladki=["Odebrane", "Korekty"]))
wk = [r for r in wb["Korekty"].iter_rows(values_only=True) if r[1] and r[2]]; nag, wk = wk[0], wk[1:]
sprawdz("korekty: numer KSeF korekty i faktury korygowanej", (nag[2], nag[5]) == ("Numer KSeF korekty", "Numer KSeF korygowanej") and len(wk) == 2
        and next(r for r in wk if r[1] == "KOR/STAL/2026/12/0031")[2:6:3] == ("9996746068-20261214-FF4720552590-37", "9996746068-20261205-3835612DC322-DA"), (nag, wk))
ws = wb["Odebrane"]; n = [c.value for c in ws[5]]; W = {r[0]: dict(zip(n, r)) for r in ws.iter_rows(min_row=6, max_row=25, values_only=True)}; zle = []; P15 = {}
for f in l2:
    t = open(os.path.join(t2, f["plik"]), encoding="utf-8").read(); w = W[f["numer_ksef"]]; pole = lambda x: (re.search(f"<{x}>([^<]*)</{x}>", t) or [None, None])[1]
    zle += [(f["numer"], a, w[a], pole(b)) for a, b in {"Netto 23%": "P_13_1", "VAT 23%": "P_14_1", "Netto 8%": "P_13_2", "Netto 5%": "P_13_3", "Netto zw.": "P_13_7", "Razem brutto": "P_15"}.items() if (None if w[a] is None else D(str(w[a]))) != (None if pole(b) is None else D(pole(b)))]
    if f"{w['Data wystawienia']:%Y-%m-%d}" != pole("P_1") or (pole("NrRB") or "") not in (w["Rachunek bankowy"] or "") or w["Plik"] != f["plik"]: zle.append((f["numer"], w))
    P15[pole("KodWaluty")] = P15.get(pole("KodWaluty"), 0) + D(pole("P_15"))
sprawdz("Odebrane: kwoty stawek, daty i rachunek zgodne z XML", len(W) == 20 and not zle, zle)
sumy = {r[0].split(",")[0]: dict(zip(n, r)) for r in ws.iter_rows(min_row=27, values_only=True)}
sprawdz("Odebrane: sumy osobno dla walut, na końcu PLN zgodne z podsumowaniem", all(D(str(sumy[f"Razem {w}"]["Razem brutto"])) == k for w, k in P15.items()) and D(str(sumy["RAZEM w PLN"]["Razem brutto"])) == pln["brutto"], (sumy, P15))
sprawdz("Odebrane: filtr bez sum, niezgodny plik na czerwono", ws.auto_filter.ref.endswith("25") and ws["A6"].fill.fgColor.rgb.endswith("F8D7DA") and not ws["A7"].fill.fgColor.rgb.endswith("F8D7DA") and "Czerwony" in ws["A2"].value)

# przelewy: 20 fikcyjnych faktur, stan na 2026-12-20
from openpyxl import Workbook
def przelewy(faktury, filtr=None, od=None, dzis=dt.date(2026, 12, 20)):
    wb = Workbook(); arkusze.dodaj(wb, ["Przelewy"], faktury, [], None, "opis", {}, dzis=dzis, filtr={f["numer_ksef"]: f for f in faktury} if filtr is None else filtr, filtr_od=od)
    ws = wb["Przelewy"]; rz = [r for r in ws.iter_rows()]; h = next((i for i, r in enumerate(rz) if r[0].value == "Termin płatności" and r[2].value == "Odbiorca"), None)
    n = [c.value for c in rz[h]] if h is not None else []; w = []
    for r in rz[h + 1:] if n else []:
        if not r[6].value: break
        w.append({**dict(zip(n, (c.value for c in r))), "_c": r})
    return ws, w, str([[c.value for c in r] for r in rz])
def z_pliku(f, *zamiany, numer=None):
    t = open(os.path.join(t2, f["plik"]), encoding="utf-8").read()
    for a, b in zamiany: assert a in t, a; t = t.replace(a, b)
    nr = numer or f["numer_ksef"]; return {**raport._dane_faktury(t.encode(), nr), "numer_ksef": nr}
F = {int(re.search(r"FIKCYJNA-(\d+)", f["plik"]).group(1)): f for f in l2}
import collections
ws, w, tekst = przelewy(l2); T = "Tytuł przelewu (numer KSeF)"; K = {r[T]: r for r in w}; R = lambda n: K.get(F[n]["numer_ksef"])
nie = [f for f in l2 if f["a"]["zostalo"] > 0]
sprawdz("przelewy: każda niezapłacona raz, bez opłaconych", collections.Counter(r[T] for r in w) == collections.Counter(f["numer_ksef"] for f in nie) and not any(R(n) for n in (7, 8, 10, 12)), [r[T] for r in w])
sprawdz("przelewy: według terminu", [r["Termin płatności"] for r in w] == sorted(f["a"]["termin"] for f in nie))
zle = [(f["numer"], r["Rachunek bankowy"], r["Kwota przelewu"]) for f in nie if (r := K[f["numer_ksef"]])["Rachunek bankowy"] != f["rachunki"][0][0] or D(str(r["Kwota przelewu"])) != f["a"]["zostalo"] or r["Waluta"] != f["a"]["waluta"] or r["Numer faktury"] != f["numer"]]
sprawdz("przelewy: rachunek, kwota, waluta i numer z faktury", not zle and all(len(r[T]) == 35 for r in w), zle)
sprawdz("przelewy: rachunek jest tekstem", all(r["_c"][3].data_type == "s" for r in w))
sprawdz("przelewy: po terminie na czerwono", {r[T] for r in w if r["_c"][1].fill.fgColor.rgb[-6:] == "F8D7DA"} == {f["numer_ksef"] for f in nie if f["a"]["termin"] < dt.date(2026, 12, 20)} and R(1)["Dni do terminu"] == -4)
sprawdz("przelewy: faktoring, terminy, skonto, zapłata częściowa", "faktoringowej" in R(17)["Uwagi"] and "2026-12-28, 2027-01-28" in R(14)["Uwagi"] and "Skonto: 2%" in R(6)["Uwagi"] and D(str(R(19)["Kwota przelewu"])) == F[19]["a"]["brutto"] - 2000 and "po zapłatach" in R(19)["Uwagi"], [R(n)["Uwagi"] for n in (17, 14, 6, 19)])
sprawdz("przelewy: VAT tylko przy podzielonej płatności", {r[T] for r in w if r["W tym VAT (podzielona płatność)"] is not None} == {f["numer_ksef"] for f in nie if f["przelew"]["mpp"]} and R(5)["W tym VAT (podzielona płatność)"] == F[5]["vat"], R(5))
sprawdz("przelewy: kwota na minus osobno i uwaga przy fakturze", F[9]["a"]["zostalo"] < 0 and not R(9) and "nie do przelewu" in tekst and F[9]["numer"] in R(5)["Uwagi"], R(5)["Uwagi"])
suma = {w0: sum(f["a"]["zostalo"] for f in nie if f["a"]["waluta"] == w0) for w0 in {f["a"]["waluta"] for f in nie}}; S = {r[2].value.split(",")[0]: D(str(r[4].value)) for r in ws.iter_rows() if str(r[2].value).startswith("Razem ")}
sprawdz("przelewy: sumy osobno dla walut", len(suma) > 1 and S == {f"Razem {k}": v for k, v in suma.items()}, (S, suma))
al = [{**f, "alerty": {"konto": "Inne konto: 1."}} if f is F[1] else {**f, "sprawdzona": "2026-12-19"} if f is F[2] else f for f in l2]; _, w, tekst = przelewy(al); K = {r[T]: r for r in w}
sprawdz("przelewy: ostrzeżenie Anty-scam, rachunek na czerwono", "Inne konto: 1." in R(1)["Anty-scam"] and R(1)["_c"][3].fill.fgColor.rgb[-6:] == "F8D7DA" and R(2)["Anty-scam"] == "Sprawdzona" and not R(3)["Anty-scam"] and "ostrzeżeniem Anty-scam: 1." in tekst, R(1))
al2 = [{**f, "alerty": {"konto": "x"}} if f in (F[1], F[9]) else f for f in l2]; sprawdz("przelewy: liczba ostrzeżeń z częścią do wyjaśnienia", "ostrzeżeniem Anty-scam: 2, w tym 1 do wyjaśnienia, na dole." in przelewy(al2)[2], przelewy(al2)[2])
al2 = [{**f, "alerty": {"konto": "x"}, "a": {**f["a"], "zostalo": D(0)}} if f is F[1] else f for f in l2]; sprawdz("przelewy: ostrzeżenie bez kwoty do zapłaty też policzone", "ostrzeżeniem Anty-scam: 1, w tym 1 bez kwoty do zapłaty, tylko w Zestawieniu." in przelewy(al2)[2], przelewy(al2)[2])
_, w, _ = przelewy(l2, od=dt.date(2027, 1, 1)); _, w2, _ = przelewy(l2, filtr={}); sprawdz("przelewy: brak ostrzeżenia nie udaje sprawdzenia", all("Nie sprawdzana" in r["Anty-scam"] for r in w + w2))
g = open(os.path.join(t2, F[1]["plik"]), encoding="utf-8").read(); rach = re.search(r"<RachunekBankowy>.*?</RachunekBankowy>", g, re.S).group(0); term = re.search(r"<TerminPlatnosci>.*?</TerminPlatnosci>", g, re.S).group(0); FP = "<FormaPlatnosci>6</FormaPlatnosci>"
bez = z_pliku(F[1], (rach, "")); got = z_pliku(F[1], (rach, ""), (FP, "<FormaPlatnosci>1</FormaPlatnosci>")); got2 = z_pliku(F[1], (FP, "<FormaPlatnosci>1</FormaPlatnosci>"), (term, "")); form = z_pliku(F[1], (rach, "<RachunekBankowy><NrRB>=1+1</NrRB><SWIFT>FIKCDEFF</SWIFT><NazwaBanku>Bank X</NazwaBanku></RachunekBankowy>" + rach))
x = lambda f: przelewy([f])[1]
sprawdz("przelewy: bez rachunku, gotówka, brak terminu", "Brak rachunku" in x(bez)[0]["Uwagi"] and not x(bez)[0]["Rachunek bankowy"] and not x(got) and "inna forma" in przelewy([got])[2] and "gotówka" in x(got2)[0]["Uwagi"] and "Brak terminu" in x(got2)[0]["Uwagi"], x(got2))
y = x(form)[0]; sprawdz("przelewy: kilka rachunków, SWIFT, tekst nie jest formułą", y["Rachunek bankowy"] == "=1+1" and y["_c"][3].data_type == "s" and "Inne rachunki" in y["Uwagi"] and y["Bank"] == "Bank X, SWIFT FIKCDEFF", y)
sprawdz("przelewy: pusty okres", "Nie ma faktur do zapłacenia" in przelewy([])[2])
print("\nWYNIK:", "wszystko OK" if ok else "BŁĘDY"); sys.exit(not ok)
