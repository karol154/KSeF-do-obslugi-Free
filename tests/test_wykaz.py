"""Test wykazu faktur dla księgowości: 20 fikcyjnych faktur kosztowych (różne stawki, waluty, korekty, zaliczki).
Wyniki porównywane z niezależnym eksportem csv_faktura.naglowek_i_stawki i z polami odczytanymi wprost z XML."""
import csv, glob, html, io, os, re, shutil, sys, tempfile
from decimal import Decimal as D
KAT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, KAT)
from ksef import csv_faktura, raport, wykaz

ok = True
def sprawdz(nazwa, w, info=""):
    global ok; ok &= bool(w); print(f"[{'OK' if w else 'BŁĄD'}] {nazwa} {'' if w else info}")

tmp = tempfile.mkdtemp(); F = {"zakup": "Z"}
k = os.path.join(tmp, "Z", "2026", "2026-12", "XML"); os.makedirs(k)
pliki = sorted(glob.glob(os.path.join(KAT, "tests/faktury_fikcyjne/*.xml")))
for p in pliki: shutil.copy(p, k)
nr = lambda p: os.path.basename(p)[:-4].rsplit("_", 1)[-1]
os.makedirs(os.path.join(tmp, "dane"))
d = raport.zbierz(tmp, F, os.path.join(tmp, "dane"), "2026-12")
W = {f["csv"]["Numer_KSeF"]: f["csv"] for f in d["odebrane"]}; E = {f["numer_ksef"]: f["w"] for f in d["odebrane"]}
sprawdz("20 faktur, 35-znakowe numery KSeF", len(W) == 20 and all(len(x) == 35 for x in W), [len(x) for x in W])

WZOR = ["Numer_KSeF", "Numer_Faktury", "Typ_Dokumentu", "Data_Wystawienia", "Data_Sprzedazy", "Data_Wplywu_KSeF", "NIP_Kontrahenta", "Nazwa_Kontrahenta", "Kod_Kraju", "Netto_23", "VAT_23", "Netto_8", "VAT_8",
         "Netto_5", "VAT_5", "Netto_0", "Netto_ZW", "Netto_NP", "Brutto", "Waluta", "Kurs_Waluty", "Kody_GTU", "Procedury_JPK", "Opis", "Forma_i_Status_Platnosci"]
sprawdz("kolumny i kolejność z listy wzorcowej, do tego tylko faktura korygowana", [n for n in wykaz.kolumny() if "Korygowanej" not in n] == WZOR and len(wykaz.kolumny()) == len(WZOR) + 2, wykaz.kolumny())
sprawdz("dodatkowe stawki tylko, gdy występują", [n for n in wykaz.kolumny(W.values()) if n not in wykaz.kolumny()] == ["Netto_OO", "Netto_MARZA"], wykaz.kolumny(W.values()))

zle = []; pary = {"Netto_23": "Netto 23%", "VAT_23": "VAT 23%", "Netto_8": "Netto 8%", "VAT_8": "VAT 8%", "Netto_5": "Netto 5%", "Netto_ZW": "Netto zw", "Netto_0": "Netto 0% kraj",
                  "Netto_NP": "Netto np poza krajem", "Netto_OO": "Netto odwrotne obciążenie", "Netto_MARZA": "Netto marża", "Brutto": "Razem brutto"}
for p in pliki:
    xml = open(p, "rb").read(); t = xml.decode(); w = W[nr(p)]; e = E[nr(p)]
    n, _ = csv_faktura.naglowek_i_stawki(xml, nr(p))
    pole = lambda x: html.unescape((re.search(f"<{x}>([^<]*)</{x}>", t) or [None, ""])[1])
    zle += [(p, a, w.get(a), n.get(b)) for a, b in pary.items() if w.get(a) != n.get(b)]
    zle += [(p, a, w[a], b) for a, b in (("Numer_Faktury", pole("P_2")), ("Data_Wystawienia", pole("P_1")), ("Data_Wplywu_KSeF", csv_faktura.data_z_numeru(nr(p))), ("NIP_Kontrahenta", pole("NIP")),
        ("Nazwa_Kontrahenta", pole("Nazwa")), ("Kod_Kraju", pole("KodKraju")), ("Waluta", pole("KodWaluty")), ("Kurs_Waluty", pole("KursWaluty")), ("Kody_GTU", pole("GTU")),
        ("Procedury_JPK", "MPP" if pole("P_18A") == "1" else "")) if w[a] != b]
    if pole("P_6") and w["Data_Sprzedazy"] != pole("P_6"): zle.append((p, "P_6"))
    if any(x not in w["Opis"] for x in map(html.unescape, re.findall("<P_7>([^<]*)", t))): zle.append((p, "opis", w["Opis"]))
    if (pole("Zaplacono") == "1") != w["Forma_i_Status_Platnosci"].endswith("/ Opłacona"): zle.append((p, "status", w["Forma_i_Status_Platnosci"]))
    if [e[x] for x in ("Razem netto", "Razem VAT", "Razem brutto")] != [n[x] for x in ("Razem netto", "Razem VAT", "Razem brutto")] or (e["VAT w PLN"] is not None and e["VAT w PLN"] != n["Razem VAT w PLN"]): zle.append((p, "Excel", e))
    if pole("NrRB") and pole("NrRB") not in e["Rachunek bankowy"]: zle.append((p, "rachunek"))
sprawdz("pola zgodne z XML i eksportem CSV co do grosza", not zle, zle)
x = {w["Numer_Faktury"]: w for w in W.values()}
kor = x["KOR/STAL/2026/12/0031"]
sprawdz("korekta: typ i faktura korygowana", (kor["Typ_Dokumentu"], kor["Numer_KSeF_Korygowanej"], kor["Numer_Faktury_Korygowanej"]) == ("KOR", "9996746068-20261205-3835612DC322-DA", "FS-STAL/2026/12/000457/HURT")
        and x["FK/2026/12/0009"]["Numer_KSeF_Korygowanej"].endswith("poza KSeF"), kor)
sprawdz("typy: FV, ZAL, ROZ, UPR", [x[n]["Typ_Dokumentu"] for n in ("SL/EUR/0091", "ZAL/14/2026", "FR/88/2026", "U/90211")] == ["FV", "ZAL", "ROZ", "UPR"])
sprawdz("forma i status płatności", [x[n]["Forma_i_Status_Platnosci"] for n in ("ZAL/14/2026", "U/90211", "FR/88/2026", "E/11/2026/778812")] == ["Przelew / Opłacona", "Karta / Opłacona", "Przelew / Do zapłaty", "Przelew / Opłacona częściowo"])
sprawdz("kurs tylko z faktury", (x["SL/EUR/0091"]["Kurs_Waluty"], x["SH/USA/2026/7"]["Kurs_Waluty"]) == ("4.2350", ""))
sprawdz("suma stawek = brutto, poza uproszczoną bez rozbicia", wykaz.niezgodne(list(W.values())) == (["U/90211"], []), wykaz.niezgodne(list(W.values())))
eur, usd = E[x["SL/EUR/0091"]["Numer_KSeF"]], E[x["SH/USA/2026/7"]["Numer_KSeF"]]
sprawdz("Excel, PLN: EUR po kursie, USD bez kursu puste", eur["Brutto w PLN"] == (eur["Razem brutto"] * D("4.2350")).quantize(D("0.01")) and usd["Brutto w PLN"] is None)

# to, czego nie ma w 20 fakturach
def zm(*zamiany):
    t = open(pliki[0], encoding="utf-8").read()
    for a, b in zamiany: assert a in t, a; t = t.replace(a, b, 1)
    return raport._dane_faktury(t.encode(), nr(pliki[0]))["csv"]
w = zm(("<P_7>Papier", "<GTU>GTU_05</GTU><Procedura>WSTO_EE</Procedura><P_7>Papier"), ("<P_7>Toner", "<GTU>GTU_01</GTU><Procedura>WSTO_EE</Procedura><P_7>Toner"), ("<P_18A>2", "<P_18A>1"), ("<FaWiersz>", "<TP>1</TP><FaWiersz>"),
       ("<Podmiot1>", "<Podmiot1><PrefiksPodatnika>PL</PrefiksPodatnika>"), ("<P_13_1>", "<P_13_6_2>10.00</P_13_6_2><P_13_1>"))
sprawdz("kilka GTU, procedury, prefiks UE", (w["Kody_GTU"], w["Procedury_JPK"], w["NIP_Kontrahenta"], w["Netto_0_WDT"]) == ("GTU_05, GTU_01", "MPP, TP, WSTO_EE", "PL9990491561", D("10.00")), w)
sprawdz("suma stawek inna niż brutto jest zgłaszana", wykaz.niezgodne([w]) == ([], ["FV/2026/12/0101"]))
w = zm(("<KodWaluty>PLN</KodWaluty>", "<KodWaluty>EUR</KodWaluty>"), ("<P_14_1>662.86</P_14_1>", "<P_14_1>662.86</P_14_1><P_14_1W>2800.00</P_14_1W>"), ("<FormaPlatnosci>6</FormaPlatnosci>", ""), ("<TerminPlatnosci><Termin>2026-12-16</Termin></TerminPlatnosci>", ""), ("<P_6>2026-12-01</P_6>", ""))
sprawdz("czego nie ma na fakturze, tego nie ma w wykazie", (w["Kurs_Waluty"], w["Forma_i_Status_Platnosci"], w["Data_Sprzedazy"], w["Kody_GTU"], w["Procedury_JPK"]) == ("",) * 5, w)
w = zm(("Toner czarny XL", "x" * 280)); sprawdz("długi opis skrócony", w["Opis"] == "Papier ksero A4 80 g | i inne: 2", w["Opis"])
zlo = zm(("Papier ksero", "=HYPERLINK(1)"), ("Papirus Test", "@Papirus"), ("<P_7>Toner czarny XL", "<P_7>a;\n&quot;b&quot;"))

# CSV w obu wariantach
for op, kod, dz in ((dict(separator=";", kodowanie="utf-8", bom=True), "utf-8-sig", ","), (dict(separator=",", kodowanie="windows-1250", bom=False), "cp1250", ".")):
    c = os.path.join(tmp, "w.csv"); wykaz.zapisz_csv([*W.values(), zlo], c, **op)
    *r, z = csv.DictReader(io.StringIO(open(c, "rb").read().decode(kod), newline=""), delimiter=op["separator"]); licz = lambda v: D(v.replace(dz, ".") or "0")
    sprawdz(f"CSV {kod}: suma stawek = brutto w każdym wierszu", len(r) == 20 and list(r[0]) == wykaz.kolumny(W.values()) and all(sum(licz(v) for k, v in y.items() if k.startswith(("Netto_", "VAT_"))) == licz(y["Brutto"]) or y["Numer_Faktury"] == "U/90211" for y in r)
            and next(y for y in r if y["Waluta"] == "EUR")["Kurs_Waluty"] == f"4{dz}2350", r[0])
    sprawdz(f"CSV {kod}: tekst z faktury nie jest formułą i nie psuje kolumn", z["Opis"].startswith("'=HYPERLINK") and 'a; "b"' in z["Opis"] and z["Nazwa_Kontrahenta"].startswith("'@") and z["Brutto"] == f"3544{dz}86", z)
print("\nWYNIK:", "wszystko OK" if ok else "BŁĘDY"); sys.exit(not ok)
