"""Test zasad raportu z wersji 2c: nadpłata, zaliczka, powtórzony plik, VAT przy podzielonej płatności, brak stawek, kwota 0, grosze, numer korygowanej."""
import glob, os, re, shutil, sys, tempfile
KAT = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, os.path.dirname(KAT))
from decimal import Decimal as D
from openpyxl import load_workbook
from ksef import analizy, arkusze, raport, zestawy
ok = True
def sprawdz(n, w, info=""):
    global ok; ok &= bool(w); print(f"[{'OK' if w else 'BŁĄD'}] {n} {'' if w else info}")
wzor = open(glob.glob(os.path.join(KAT, "faktury_fikcyjne/FIKCYJNA-01_*.xml"))[0], encoding="utf-8").read(); MY = "9996731084"; F = {"zakup": "ODEBRANE_ZAKUP"}
RACH = "<RachunekBankowy><NrRB>11111111111111111111111111</NrRB></RachunekBankowy>"; TERMIN = "<TerminPlatnosci><Termin>2027-01-10</Termin></TerminPlatnosci>"
def xml(numer, kwoty="<P_13_1>1000.00</P_13_1><P_14_1>230.00</P_14_1>", brutto="1230.00", rodzaj="VAT", waluta="PLN", mpp=2, dalej="", platnosc=TERMIN + "<FormaPlatnosci>6</FormaPlatnosci>" + RACH, rozl=""):
    poczatek = re.sub(r"<Podmiot2>.*", "", wzor, flags=re.S)
    return (poczatek + f"<Podmiot2><DaneIdentyfikacyjne><NIP>{MY}</NIP><Nazwa>My</Nazwa></DaneIdentyfikacyjne></Podmiot2><Fa><KodWaluty>{waluta}</KodWaluty><P_1>2026-12-10</P_1><P_2>{numer}</P_2>{kwoty}<P_15>{brutto}</P_15>"
            f"<Adnotacje><P_18A>{mpp}</P_18A></Adnotacje><RodzajFaktury>{rodzaj}</RodzajFaktury>{dalej}{f'<Rozliczenie>{rozl}</Rozliczenie>' if rozl else ''}{f'<Platnosc>{platnosc}</Platnosc>' if platnosc else ''}</Fa></Faktura>").encode()
tmp = tempfile.mkdtemp(); X = os.path.join(tmp, F["zakup"], "2026/2026-12/XML"); os.makedirs(X); ile = [0]
def zapisz(*a, **k):
    ile[0] += 1; nr = f"9990191041-20261210-{ile[0]:012X}-AA"; open(os.path.join(X, f"f_{nr}.xml"), "wb").write(xml(*a, **k)); return nr
czesc = lambda k: f"<ZnacznikZaplatyCzesciowej>1</ZnacznikZaplatyCzesciowej><ZaplataCzesciowa><KwotaZaplatyCzesciowej>{k}</KwotaZaplatyCzesciowej></ZaplataCzesciowa>"
P = TERMIN + "<FormaPlatnosci>6</FormaPlatnosci>" + RACH
zapisz("NADPLATA", rozl="<DoRozliczenia>270.00</DoRozliczenia>")
zapisz("ZALICZKA", rodzaj="ZAL", platnosc=""); zapisz("ZAL-TERMIN", rodzaj="ZAL"); zapisz("ZAL-ZAPLACONA", rodzaj="ZAL", platnosc="<Zaplacono>1</Zaplacono>"); zapisz("ZAL-DO-ZAPLATY", rodzaj="ZAL", rozl="<DoZaplaty>500.00</DoZaplaty>")
zwykla = zapisz("ZWYKLA")
zapisz("MPP", mpp=1); zapisz("MPP-CZESC", mpp=1, platnosc=czesc("1130.00") + P)
EUR = dict(waluta="EUR", dalej="<FaWiersz><P_11>1000.00</P_11><KursWaluty>4.25</KursWaluty></FaWiersz>")
zapisz("MPP-EUR", mpp=1, kwoty="<P_13_1>1000.00</P_13_1><P_14_1>230.00</P_14_1><P_14_1W>977.50</P_14_1W>", **EUR); zapisz("MPP-BEZ-KURSU", mpp=1, waluta="EUR")
zapisz("UPROSZCZONA", kwoty="", rodzaj="UPR"); zapisz("ZERO", kwoty="", brutto="0", rodzaj="KOR", dalej="<DaneFaKorygowanej><NrFaKorygowanej>STARA, nr 5</NrFaKorygowanej></DaneFaKorygowanej><DaneFaKorygowanej><NrFaKorygowanej>B/2</NrFaKorygowanej><NrKSeFFaKorygowanej>K2</NrKSeFFaKorygowanej></DaneFaKorygowanej>")
zapisz("GROSZE", kwoty="<P_13_1>0.10</P_13_1><P_14_1>0.02</P_14_1><P_13_2>0.10</P_13_2><P_14_2>0.01</P_14_2>", brutto="0.23", waluta="EUR", dalej="<FaWiersz><P_11>0.10</P_11><KursWaluty>4.25</KursWaluty></FaWiersz>")
def raport_():
    d = raport.zbierz(tmp, F, tmp + "/dane", None, MY, stawki=True); d["historia"] = d["archiwum"] = d["odebrane"]
    return d, load_workbook(raport.zapisz_xlsx(d, tmp + "/r.xlsx", None, None, zakladki=list(zestawy.ZAKLADKI)))
d, wb = raport_(); f = {x["numer"]: x for x in d["odebrane"]}; z = {n: x["a"]["zostalo"] for n, x in f.items()}
lista, inne = arkusze.do_przelewu(d["odebrane"]); L, I = {x["numer"] for x in lista}, {x["numer"]: p for x, p in inne}
sprawdz("nadpłata: nic do przelewu, kwota na minus, Opłacona", z["NADPLATA"] == -270 and "NADPLATA" not in L and "Nadpłata" in I["NADPLATA"] and f["NADPLATA"]["status"] == "Opłacona", z)
sprawdz("zaliczka: do wyjaśnienia, a nie do przelewu", z["ZALICZKA"] == 0 and not {"ZALICZKA", "ZAL-TERMIN", "ZAL-ZAPLACONA"} & L and {"ZALICZKA", "ZAL-TERMIN"} <= set(I) and "ZAL-ZAPLACONA" not in I, (L, I))
sprawdz("zaliczka: status tylko z faktury", [f[n]["status"] for n in ("ZALICZKA", "ZAL-TERMIN", "ZAL-ZAPLACONA")] == ["", "Do zapłaty", "Opłacona"] and z["ZAL-TERMIN"] == 1230)
sprawdz("zaliczka z kwotą do zapłaty od wystawcy: przelew", "ZAL-DO-ZAPLATY" in L and z["ZAL-DO-ZAPLATY"] == 500)
def wiersz(n): r = next(r for r in wb["Przelewy"].iter_rows(values_only=True) if n in r[7:8]); return r[4], r[8], r[10] or ""
sprawdz("przelewy: kwota zaliczki widoczna", wiersz("ZALICZKA")[0] == 1230)
sprawdz("podzielona płatność: cała, częściowa, w euro, bez kursu", [wiersz(n)[1] for n in ("MPP", "MPP-CZESC", "MPP-EUR", "MPP-BEZ-KURSU")] == [230, 100, 977.5, None] and "230,00 PLN" in wiersz("MPP-CZESC")[2] and "w PLN" in wiersz("MPP-EUR")[2] and "230,00 EUR" in wiersz("MPP-BEZ-KURSU")[2], [wiersz(n) for n in ("MPP", "MPP-CZESC", "MPP-EUR", "MPP-BEZ-KURSU")])
tekst = {n: str([r for r in wb[n].iter_rows(values_only=True)]) for n in wb.sheetnames}
sprawdz("brak stawek: uwaga w zakładkach z netto", all("podał tylko brutto: 1 (UPROSZCZONA)" in tekst[n] for n in ("Zestawienie", "Podsumowanie", "Odebrane", "Stawki VAT", "Dostawcy")) and "tylko brutto" not in tekst["Przelewy"])
sprawdz("korekta na 0 bez statusu", f["ZERO"]["status"] == "" and f["ZERO"]["a"]["zostalo"] == 0)
k = next(r for r in wb["Korekty"].iter_rows(values_only=True) if r[1] == "ZERO"); sprawdz("numer korygowanej z przecinkiem w całości", k[4:6] == ("STARA, nr 5\nB/2", "poza KSeF\nK2"), k); sprawdz("wykaz CSV: numer korygowanej jak dotąd", f["ZERO"]["csv"]["Numer_Faktury_Korygowanej"] == "STARA, nr 5, B/2")
sprawdz("grosze: suma stawek = netto w każdej zakładce", sum(x[2] for x in arkusze.stawki_vat(d["odebrane"])[1]) == analizy.suma_pln(d["odebrane"])["netto"] == sum(x["netto"] for x in arkusze.ranking(d["odebrane"])) and f["GROSZE"]["a"]["netto_pln"] == D("0.86"), f["GROSZE"]["a"])
# ta sama faktura w dwóch folderach
Y = X.replace("2026-12", "2026-11"); os.makedirs(Y); p = os.path.join(X, f"f_{zwykla}.xml"); przed = analizy.suma_pln(d["odebrane"]); shutil.copy(p, Y)
d2, wb = raport_(); sprawdz("powtórzony plik liczony raz, z uwagą", analizy.suma_pln(d2["odebrane"]) == przed and d2["powtorzone"] == {zwykla: 2} and "w kilku plikach, policzone raz: 1" in str([r for r in wb["Podsumowanie"].iter_rows(values_only=True)]), d2["powtorzone"])
open(os.path.join(Y, f"f_{zwykla}.xml"), "w").close(); d3 = raport.zbierz(tmp, F, tmp + "/dane", None, MY); sprawdz("z kopii pustej i dobrej zostaje dobra", analizy.suma_pln(d3["odebrane"]) == przed and not d3["nieczytelne"], d3["nieczytelne"])
print("\nWYNIK:", "wszystko OK" if ok else "są błędy"); sys.exit(not ok)
