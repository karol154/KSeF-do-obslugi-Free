"""Filtr Anty-scam: nowe firmy, zmiana NIP, podmiana konta. Zmyślone faktury i 20 fikcyjnych z grudnia 2026."""
import datetime as dt, json, os, shutil, sys, tempfile
KAT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, KAT)
from openpyxl import load_workbook
from ksef import antyscam as S, faktura, oznaczenia as O, raport
ok = True
def sprawdz(n, w, info=""):
    global ok; ok &= bool(w); print(f"[{'OK' if w else 'BŁĄD'}] {n}" + ("" if w else f"\n      {info}"))
tmp = tempfile.mkdtemp(); F = {"zakup": "ODEBRANE_ZAKUP"}; DANE = os.path.join(tmp, "dane"); os.makedirs(DANE); NIP = "9996731084"; LICZ = [0]
def f(nip, nazwa, dzien, kwota, konto="", opis="Olej silnikowy 5 l", numer=None, faktor=False, extra=""):
    """Prawdziwy plik XML w archiwum; zwraca numer faktury."""
    LICZ[0] += 1; numer = numer or f"F/{LICZ[0]}"
    x = faktura.zbuduj_fa3({"nip": nip, "nazwa": nazwa}, {"nip": NIP, "nazwa": "My"}, [{"nazwa": o, "ilosc": 1, "cena_netto": kwota if i == 0 else 0} for i, o in enumerate(opis if isinstance(opis, list) else [opis])], numer, dt.date.fromisoformat(dzien)).decode()
    if konto: t = "RachunekBankowyFaktora" if faktor else "RachunekBankowy"; x = x.replace("</FormaPlatnosci>", f"</FormaPlatnosci><{t}><NrRB>{konto}</NrRB></{t}>")
    if extra: x = x.replace(*extra)
    k = os.path.join(tmp, "ODEBRANE_ZAKUP", dzien[:4], dzien[:7], "XML"); os.makedirs(k, exist_ok=True)
    with open(os.path.join(k, f"{dzien}_x{LICZ[0]}_{nip}-{dzien.replace('-', '')}-{LICZ[0]:012X}-AB.xml"), "w") as fh: fh.write(x)
    return numer
zb = lambda okres=None: raport.zbierz(tmp, F, DANE, okres, NIP, do_filtra=not okres)
def al(): return {x["numer"]: x["alerty"] for x in zb()["odebrane"] if x["alerty"]}
def nr(numer): return next(x["numer_ksef"] for x in zb()["odebrane"] if x["numer"] == numer)
def zapisz(plik, o):
    with open(os.path.join(DANE, plik), "w") as fh: json.dump(o, fh)
def czysto(kwoty=False): shutil.rmtree(os.path.join(tmp, "ODEBRANE_ZAKUP"), ignore_errors=True); [os.remove(os.path.join(DANE, x)) for x in os.listdir(DANE)]; kwoty or zapisz(S.PLIK_FILTRA, {"filtr": {"kwoty": False}})
def stan(**z): s = S.wczytaj(DANE); [s[k].update(v) if k != "filtr" else s.update(filtr=S.sprawdz_filtr({**s["filtr"], **v})) for k, v in z.items()]; [zapisz(p, d) for p, d in S.pliki(s).items()]
K1, K2, K3 = "11" * 13, "22" * 13, "33" * 13; A, B, C, D = "1111111111", "2222222222", "3333333333", "4444444444"

# granica 30 dni między pierwszą i ostatnią fakturą
def g(*dni):
    n = [f"1-{x}-A-B" for x in dni]; x = {"numer_ksef": n[0], "status": O.DO_ZAPLATY}; S.naloz(x, S.poprawne({}), S.pierwsze(n)); return x["nowy_dostawca"]
sprawdz("nowa firma, dopóki faktury nie obejmują 30 dni", (g("20250101"), g("20261101", "20261130"), g("20261101", "20261201"), g("20261201", "20261101")) == (True, True, False, False))

# ------------------------------------------------ zmiana konta
[f(A, "Alfa Sp. z o.o.", d, 100 + i, K1) for i, d in enumerate(("2026-01-10", "2026-02-10", "2026-03-10"))]
sprawdz("stała firma: brak ostrzeżeń", al() == {}, al())
z1 = f(A, "Alfa Sp. z o.o.", "2026-04-10", 101, "PL" + K1); sprawdz("to samo konto zapisane z PL", al() == {}, al())
z2, z3 = f(A, "Alfa Sp. z o.o.", "2026-05-10", 103, K2), f(A, "Alfa Sp. z o.o.", "2026-06-10", 104, K2); w = al()
sprawdz("podmiana konta, także na drugiej takiej fakturze, z poprzednim kontem w powodzie", set(w) == {z2, z3} and set(w[z2]) == {"konto"} and K1 in w[z2]["konto"] and K2 in w[z2]["konto"] and "F/1 z 2026-01-10" in w[z2]["konto"], w)
stan(sprawdzone={nr(z2): "2026-06-11"}); z4 = f(A, "Alfa Sp. z o.o.", "2026-07-10", 105, K3); w = al(); sprawdz("po sprawdzeniu konto jest znane, a trzecie nie", set(w) == {z4} and set(w[z4]) == {"konto"}, w)
zapisz(O.PLIK, {"faktury": {nr(z4): {"status": "Opłacona"}}}); sprawdz("status ustawiony ręcznie w starszej wersji niczego nie ukrywa", set(al()) == {z4}, al())
p4 = next(os.path.join(k, x) for k, _, l in os.walk(tmp) for x in l if nr(z4) in x); x4 = open(p4).read(); open(p4, "w").write(x4.replace("<Platnosc>", "<Platnosc><Zaplacono>1</Zaplacono><DataZaplaty>2026-07-10</DataZaplaty>"))
sprawdz("opłacona według wystawcy nie jest sprawdzana", "<Platnosc>" in x4 and al() == {}, al())
bez = f(A, "Alfa Sp. z o.o.", "2026-07-20", 106); sprawdz("faktura bez rachunku: bez ostrzeżenia o koncie", al() == {}, al())
fk = f(A, "Alfa Sp. z o.o.", "2026-07-21", 107, K3, faktor=True); sprawdz("konto faktora: ostrzeżenie z dopiskiem", "(faktor)" in al()[fk]["konto"], al())

# ------------------------------------------------ zmiana NIP
czysto(); [f(A, "Alfa Sp. z o.o.", d, 100, K1) for d in ("2026-01-10", "2026-03-11")]; [f(C, "Gamma S.A.", d, 100 + i, K3, faktor=True) for i, d in enumerate(("2026-01-05", "2026-03-05"))]
n1 = f(B, "ALFA Spółka z ograniczoną odpowiedzialnością", "2026-04-01", 100, K2); n2 = f(D, "Zupełnie Inna", "2026-04-02", 100, K1); w = al()
sprawdz("ta sama nazwa, inny NIP", "nip" in w[n1] and A in w[n1]["nip"] and "konto" not in w[n1] and "nowe" in w[n1], w)
sprawdz("to samo konto, inny NIP i nazwa", "To samo konto" in w[n2]["nip"] and "Alfa" in w[n2]["nip"], w)
sprawdz("stara firma nie dostaje ostrzeżenia przez nową", set(w) == {n1, n2}, w)
n3 = f("5555555555", "Delta", "2026-04-03", 100, K3, faktor=True); sprawdz("wspólne konto faktora to nie zmiana NIP", set(al()[n3]) == {"nowe"}, al()[n3])
stan(dostawcy={B: "2026-04-05"}); sprawdz("znany dostawca: bez ostrzeżenia o NIP", n1 not in al(), al())
sprawdz("nazwy firm", {S.nazwa_firmy(x) for x in ("Żuk Sp. z o.o.", "ŻUK sp.z o.o.", "Zuk spółka z ograniczoną odpowiedzialnością", "„ŻUK” Sp. z o.o. Spółka komandytowa")} == {"zuk"} and S.nazwa_firmy("Salon Sasa") == "salon sasa" and S.nazwa_firmy("S.A.") != "" and S.nazwa_firmy("Alfa Zakłady") != "alfa")

# ------------------------------------------------ kwoty i opisy
czysto(True); stan(filtr={"nowe": False}); s1 = [f(A, "Alfa", f"2026-0{i}-10", 100 + i) for i in (1, 2, 3)][0]
k1, k2 = f(A, "Alfa", "2026-04-10", 250), f(A, "Alfa", "2026-05-10", 400); w = al(); sprawdz("kwota 3 razy większa niż zwykle", set(w) == {k2} and "zwykle" in w[k2]["kwoty"], w)
k3 = f(B, "Beta", "2026-05-11", 13000); sprawdz("wysoka kwota brutto (15 990 PLN)", "15\u00a0990,00\u00a0PLN" in al()[k3]["kwoty"], al())
k4 = f(B, "Beta", "2026-05-12", 14000); sprawdz("druga wysoka kwota u tej samej firmy bez ostrzeżenia", k4 not in al() and k3 in al(), al())
stan(filtr={"kwota_od": 0, "krotnosc": 10}); sprawdz("progi można zmienić", al() == {}, al())
d1 = f(A, "Alfa", "2026-05-20", 111, numer=s1.lower().replace("/", " / ")); d2 = f(A, "Alfa", "2026-05-20", 111); w = al()
sprawdz("ten sam numer drugi raz oraz ta sama kwota i data", "Ten sam numer" in w[d1]["kwoty"] and "Ta sama kwota" in w[d2]["kwoty"] and set(w) == {d1, d2}, w)
# opisy z listy wzorcowej: każdy ma trafić do swojej grupy
WZOR = {"rejestry": ["Wpis do rejestru przedsiębiorców", "Aktualizacja danych w rejestrze", "Opłata rejestracyjna", "Opłata administracyjna", "Opłata ewidencyjna", "Publikacja danych firmy w bazie krajowej", "Publikacja danych firmy w bazie europejskiej", "Ochrona znaku towarowego", "Badanie zdolności patentowej"],
    "it": ["Przedłużenie ważności domeny", "Przedłużenie certyfikatu SSL", "Obsługa i pozycjonowanie wizytówki w mapach", "Utrzymanie serwera", "Hosting", "Archiwizacja danych", "Aktualizacja oprogramowania", "Licencja antywirusowa"],
    "puste": ["Usługi doradcze", "Usługi konsultingowe", "Badanie rynku", "Analiza marketingowa", "Szkolenie online", "Dostęp do platformy edukacyjnej", "E-book", "Audyt RODO", "Audyt BHP", "Audyt cyberbezpieczeństwa", "Doradztwo IT", "Usługi marketingowe"],
    "presja": ["Opłata windykacyjna", "Nota odsetkowa", "Wezwanie do zapłaty", "Wznowienie usługi", "Opłata aktywacyjna", "Zaległa rata abonamentowa"],
    "jezyk": ["Usługa wsparcia biznesowego premium", "Roczna subskrypcja katalogu"]}
W = {k: S._wzor(z) for k, z in S.FILTR["slowa"].items()}; traf = lambda o: set(S._trafienia({"opisy": [o]}, W))
zle = [(k, o, traf(o)) for k, l in WZOR.items() for o in l if k not in traf(o)]; sprawdz("wszystkie opisy z listy wzorcowej w swojej grupie", not zle, zle)
DOBRE = ["Usługa transportu Kraków–Łódź", "Rejestrator temperatury", "Karta graficzna", "Druk wizytówek 500 szt.", "Usługi budowlane", "Papier ksero A4 80 g", "Energia elektryczna czynna", "Opłata handlowa", "Serwer Dell R250", "Badania okresowe pracowników", "Dostawa posiłków (catering) – szkolenie BHP",
    "Projekt katalogu produktów", "Olej napędowy", "Nocleg ze śniadaniem", "Rata leasingowa 5/36", "Licencja roczna CAD", "Domofon", "Baza pod makijaż", "Krążek ścierny"]
sprawdz("zwykłe opisy bez trafienia", not (x := [(o, traf(o)) for o in DOBRE if traf(o)]), x)
def E(o, d="2026-05-01", **k): n = f(A, "Alfa", d, 10 + LICZ[0] % 7, opis=o, **k); return al().get(n, {}).get("kwoty", "")
def czysto_i(): czysto(True); stan(filtr={"nowe": False, "krotnosc": 100})
czysto_i(); w = E("Wpis do rejestru przedsiębiorców"); sprawdz("powód podaje grupę, opis i brak konkretów", w == "Podszywanie się pod rejestry i urzędy: „Wpis do rejestru przedsiębiorców”. Brak konkretów: nie ma numeru umowy ani zamówienia, ani okresu.", w)
czysto_i(); w = [E("Hosting za 10/2026"), E("Hosting, październik 2026", "2026-05-02"), E("Hosting, umowa nr 12/A", "2026-05-03")]; sprawdz("okres albo numer umowy: bez „brak konkretów”, ale grupa zostaje", all("usługi IT" in x and "Brak konkretów" not in x for x in w), w)
czysto_i(); w = [E("Usługi doradcze"), E("Usługi doradcze, umowa nr 12/2026", "2026-05-02"), E("Usługi doradcze wg zamówienia PO 4500123", "2026-05-03"), E("Usługi doradcze 10/2026", "2026-05-04"),
    E("Usługi doradcze", "2026-05-05", extra=("</Platnosc>", "</Platnosc><WarunkiTransakcji><Umowy><NrUmowy>7/26</NrUmowy></Umowy></WarunkiTransakcji>"))]; sprawdz("ogólnikowe usługi tylko bez numeru umowy albo zamówienia", [bool(x) for x in w] == [True, False, False, True, False], w)
czysto_i(); w = [E("Usługa"), E("Zgodnie z umową", "2026-05-02"), E("Szczegóły na www.alfa.example/x", "2026-05-03"), E("Bitcoin", "2026-05-04")]; sprawdz("opis ogólny, adres strony, inne", "nie mówi, za co" in w[0] and "nie mówi" in w[1] and "adres strony: www.alfa.example/x" in w[2] and "Inne: „Bitcoin”" in w[3], w)
sprawdz("wystarczy jedna konkretna pozycja", E(["Usługa", "Montaż bramy"], "2026-05-05") == ""); sprawdz("brak opisu", "nie ma opisu" in E("x", "2026-05-06", extra=("<P_7>x</P_7>", "")))
sprawdz("podejrzany opis dodatkowy", "rzekome zaległości: „Zaległa opłata" in (w := E("Montaż", "2026-05-07", extra=("</RodzajFaktury>", "</RodzajFaktury><DodatkowyOpis><Klucz>Uwagi</Klucz><Wartosc>Zaległa opłata za maj</Wartosc></DodatkowyOpis>"))), w)
czysto_i(); [E("Transport drogowy", f"2026-0{i}-03") for i in (1, 2, 3)]; w = E("Usługi marketingowe", "2026-04-03"); sprawdz("opis inny niż dotychczas u tej firmy", "Na wcześniejszych fakturach tej firmy (3) nie było takich pozycji" in w, w)
czysto_i(); h1 = f(A, "Alfa", "2026-01-03", 50, opis="Hosting"); stan(sprawdzone={nr(h1): "2026-01-04"}); w = [E("Hosting", "2026-02-03"), E("Wezwanie do zapłaty", "2026-03-03")]; sprawdz("sprawdzona grupa u tej firmy już nie ostrzega, inna tak", w[0] == "" and "Presja" in w[1], w)
stan(filtr={"slowa": {"wlasne": ["olej"], "presja": []}}); w = [E("Wezwanie do zapłaty", "2026-04-03"), E("Oleje silnikowe", "2026-05-03")]; sprawdz("własne zwroty i wyłączona grupa", w[0] == "" and "Inne: „Oleje" in w[1], w)
stan(filtr={"kwoty": False}); sprawdz("wyłączone kryterium milczy", al() == {}, al())
czysto(True); stan(filtr={"nowe": False}); u1 = f(A, "Alfa", "2026-05-01", 100, numer="Z/1"); f(A, "Alfa", "2026-05-01", 100, numer="Z-1"); f(A, "Alfa", "2026-05-02", 200, numer="z 1"); w = [set(x["alerty"]) for x in zb()["odebrane"]]
sprawdz("ten sam numer i kwota to tylko duplikat, inna kwota to kwoty", sorted(map(sorted, w)) == [[], ["duplikat"], ["kwoty"]], w)
czysto(True); stan(filtr={"nowe": False, "okres": 3}); T_ = dt.date.today(); q = lambda n: (T_ - dt.timedelta(days=n)).isoformat()
f(A, "Alfa", q(900), 1); f(A, "Alfa", q(500), 20000); v = f(A, "Alfa", q(5), 20001); w = al(); sprawdz("krótszy okres: powód mówi, od kiedy porównano", f"(sprawdzone od {S.poczatek(3, T_)})" in w[v]["kwoty"], w); stan(filtr={"okres": 0}); sprawdz("całe archiwum: to nie pierwsza taka kwota", v not in al(), al())

# ------------------------------------------------ każde kryterium ma swój ptaszek
czysto(); stan(filtr={"nowe": False}); f(A, "Alfa", "2026-01-10", 100, K1); f(A, "Alfa", "2026-02-11", 100, K1)
z9 = f(B, "Alfa", "2026-03-10", 100, K2); y9 = f(A, "Alfa", "2026-03-11", 100, K3); T = lambda **k: (stan(filtr=k), {x: set(y) for x, y in al().items()})[1]
sprawdz("każde kryterium włącza się i wyłącza osobno", [T(nowe=n, nip=i, konto=k) for n, i, k in ((True, False, False), (False, True, False), (False, False, True), (False, False, False), (True, True, True))]
    == [{z9: {"nowe"}}, {z9: {"nip"}}, {y9: {"konto"}}, {}, {z9: {"nowe", "nip"}, y9: {"konto"}}], T())

# ------------------------------------------------ możliwy duplikat
czysto(); stan(filtr={"nowe": False}); ka = lambda: {x["numer_ksef"][11:19]: x["alerty"] for x in zb()["odebrane"] if x["alerty"]}
f(A, "Alfa", "2026-01-10", 100, K1, numer="FV/7/2026"); f(A, "Alfa", "2026-01-12", 100, K1, numer="fv 7-2026"); w = ka()
sprawdz("duplikat: ostrzega przy późniejszej, z numerem KSeF pierwszej", set(w) == {"20260112"} and set(w["20260112"]) == {"duplikat"} and f"{A}-20260110" in w["20260112"]["duplikat"], w)
f(A, "Alfa", "2026-01-13", 101, K1, numer="FV/7/2026"); f(B, "Beta", "2026-01-14", 100, K2, numer="FV/7/2026"); f(A, "Alfa", "2026-01-15", 100, K1, numer="FV/72/026"); f(A, "Alfa", "2026-01-16", 100, K1, numer="FV/7/2026", extra=("<KodWaluty>PLN", "<KodWaluty>EUR"))
sprawdz("inna kwota, sprzedawca, numer albo waluta to nie duplikat", set(ka()) == {"20260112"}, ka())
f(A, "Alfa", "2026-01-17", 100, K1, numer="FV/7/2026"); sprawdz("trzecia taka sama też", set(ka()) == {"20260112", "20260117"}, ka())
stan(sprawdzone={x["numer_ksef"]: "2026-01-20" for x in zb()["odebrane"] if "20260117" in x["numer_ksef"]}); sprawdz("sprawdzony duplikat znika, drugi zostaje", set(ka()) == {"20260112"}, ka())
stan(filtr={"duplikat": False}); sprawdz("wyłączony ptaszek", ka() == {}, ka()); stan(filtr={"duplikat": True})
zap = ("<Platnosc>", "<Platnosc><Zaplacono>1</Zaplacono><DataZaplaty>2026-02-10</DataZaplaty>")
f(A, "Alfa", "2026-02-10", 50, K1, numer="G1", extra=zap); f(A, "Alfa", "2026-02-11", 50, K1, numer="G1"); f(A, "Alfa", "2026-02-12", 60, K1, numer="G2"); f(A, "Alfa", "2026-02-13", 60, K1, numer="G2", extra=zap); w = ka()
sprawdz("opłacona kopia, wcześniejsza albo późniejsza: ostrzega przy niezapłaconej", set(w) == {"20260112", "20260211", "20260212"} and all("opłacona" in w[x]["duplikat"] for x in ("20260211", "20260212")), w)
p7 = next(os.path.join(k, x) for k, _, l in os.walk(tmp) for x in l if "20260114" in x); shutil.copy(p7, p7.replace("_x", "_kopia")); sprawdz("skopiowany plik tej samej faktury to nie duplikat", "20260114" not in ka(), ka())

# ------------------------------------------------ okres filtra (od 1x)
DZIS = dt.date.today(); dni = lambda n: (DZIS - dt.timedelta(days=n)).isoformat(); czysto(); CZYT = []; org = raport._dane_faktury
raport._dane_faktury = lambda x, n, *a: (CZYT.append(n), org(x, n, *a))[1]
sprawdz("początek okresu", [S.poczatek(m, dt.date(2027, 1, 31)) for m in S.OKRESY] == [dt.date(2026, 10, 28), dt.date(2026, 7, 28), dt.date(2026, 1, 28), None] and S.poczatek(3, dt.date(2026, 3, 5)) == dt.date(2025, 12, 5))
f(A, "Alfa", dni(900), 100, K1); [f(A, "Alfa", dni(800 - i), 100 + i, K1) for i in range(5)]; st1 = f(A, "Alfa", dni(500), 120, K2); f(A, "Alfa", dni(400), 77, K1, numer="DU/1")
b1 = f(B, "Beta", dni(700), 100, K3); m1 = f(A, "Alfa", dni(10), 130, K2); m2 = f(C, "Beta", dni(9), 131, "44" * 13); m3 = f(A, "Alfa", dni(8), 77, K1, numer="DU-1"); m4 = f(D, "Delta", dni(7), 5)
T = lambda o: (stan(filtr={"okres": o}), CZYT.clear(), {x: set(y) for x, y in al().items()})[2]
w = T(0); sprawdz("całe archiwum: wszystkie ostrzeżenia", w == {b1: {"nowe"}, st1: {"konto"}, m1: {"konto"}, m2: {"nowe", "nip"}, m3: {"duplikat"}, m4: {"nowe"}} and len(CZYT) == 13, (w, len(CZYT)))
w = T(3); sprawdz("3 miesiące: zmiana konta i NIP u rzadkiego dostawcy nadal widać, starszych i ich duplikatów nie", w == {m1: {"konto"}, m2: {"nowe", "nip"}, m4: {"nowe"}}, w)
sprawdz("3 miesiące: czyta tylko okres i najstarszą fakturę firmy", len(CZYT) == 6 and zb()["starsze"] == 9 and zb()["filtr_od"] == S.poczatek(3, DZIS), (len(CZYT), zb()["starsze"]))
stan(filtr={"okres": 0}); stan(sprawdzone={nr(st1): dni(499)}); w = T(3); sprawdz("konto sprawdzone przed okresem jest znane", m1 not in w and len(CZYT) == 7, w)
sprawdz("zestawienie i wykaz bez zmian", len(raport.zbierz(tmp, F, DANE, None, NIP)["odebrane"]) == 13)
d = zb(); wb = load_workbook(raport.zapisz_xlsx({**d, "historia": d["odebrane"]}, os.path.join(tmp, "o.xlsx"), None, None)); wszystkie = raport.zbierz(tmp, F, DANE, None, NIP)["odebrane"]; tekst = lambda o, h: str([x[0] for x in load_workbook(raport.zapisz_xlsx({**d, "odebrane": o, "historia": h}, os.path.join(tmp, "o.xlsx"), None, None))[S.TYTUL].iter_rows(values_only=True)])
sprawdz("okres raportu dłuższy niż filtra: arkusz podaje, ilu faktur nie sprawdzono", f"przyjęte w KSeF od {S.poczatek(3, DZIS)}. Starszych, niezapłaconych i niesprawdzonych w tym raporcie: 9." in tekst(wszystkie, d["odebrane"]), tekst(wszystkie, d["odebrane"]))
sprawdz("okres raportu w okresie filtra: bez tej uwagi", "Starszych" not in tekst([x for x in wszystkie if not S.starsza(x["numer_ksef"], S.poczatek(3, DZIS))], d["odebrane"]))
def zle(x):
    try: S.sprawdz_filtr({"okres": x})
    except ValueError: return True
sprawdz("niepoprawny okres", all(zle(x) for x in (1, "3", True, None, -3, 3.0, [3]))); raport._dane_faktury = org

# ------------------------------------------------ 20 fikcyjnych faktur, arkusz
czysto(True); stan(filtr={"kwoty": False}); X = os.path.join(tmp, "ODEBRANE_ZAKUP/2026/2026-12/XML"); shutil.copytree(os.path.join(KAT, "tests/faktury_fikcyjne"), X); wsz = zb()["odebrane"]; l = S.do_sprawdzenia(wsz)
sprawdz("na starcie nowe są wszystkie firmy, a program to mówi", len(l) == 16 and all("nowe" in x["alerty"] for x in l) and "2026-12-01" in S.uwaga_poczatek(wsz, dt.date(2026, 12, 25)) and S.uwaga_poczatek(wsz, dt.date(2026, 12, 31)) == "" and S.uwaga_poczatek([], dt.date(2026, 12, 25)) == "")
sprawdz("nikt nie ma zmienionego NIP ani konta", not any({"nip", "konto"} & set(x["alerty"]) for x in l))
stan(dostawcy={x["klucz_dostawcy"]: "2026-12-20" for x in wsz}); zla = f("9996746068", "Stal-Test Hurtownia Sp. z o.o.", "2026-12-20", 5000, K1, opis="=1+1", numer="STAL/9"); d = zb()
wb = load_workbook(raport.zapisz_xlsx({"odebrane": zb("2026-12")["odebrane"], "historia": d["odebrane"], "filtr": d["filtr"]}, os.path.join(tmp, "r.xlsx"), "2026-12", {"nip": NIP, "nazwa": "=G"})); ws = wb[S.TYTUL]; r = list(ws.iter_rows(values_only=True))
h = next(i for i, x in enumerate(r) if x[0] == "Nowa firma"); w = r[h + 1:]; po = {x["numer_ksef"]: x for x in d["odebrane"]}
sprawdz("arkusz drugi w pliku, wszystkie znalezione z miesiąca", wb.sheetnames == ["Zestawienie", "Anty-scam"] and {x[6] for x in w} == {x["numer"] for x in S.do_sprawdzenia(d["odebrane"])}, wb.sheetnames)
sprawdz("zmienione konto na górze, z powodem", w[0][:5] == (None, None, "TAK", None, None) and w[0][6] == "STAL/9" and "Inne konto" in w[0][5], w[0])
sprawdz("wiersze zgodne z fakturami", all(([bool(c) for c in x[:5]], x[5], x[7], x[8], x[11], x[12], x[14], x[15]) == ([k in y["alerty"] for k in S.KRYTERIA], "\n".join(y["alerty"].values()), y["sprzedawca"], y["sprzedawca_nip"], y["brutto"], y["waluta"], y["status"], y["w"]["Rachunek bankowy"] or None) for x in w for y in [po[x[16]]]), w[0])
sprawdz("nic nie jest formułą", not [c for q in ws.iter_rows() for c in q if c.data_type == "f"])
stan(filtr={"konto": False}); d = zb(); wb = load_workbook(raport.zapisz_xlsx({**d, "historia": d["odebrane"]}, os.path.join(tmp, "s.xlsx"), None, None)); sprawdz("arkusz mówi, co wyłączono", any("zmiana konta: wyłączone" in str(x[0]) for x in wb[S.TYTUL].iter_rows(values_only=True)))
wb = load_workbook(raport.zapisz_xlsx({"odebrane": []}, os.path.join(tmp, "p.xlsx"), "2026-11", None)); sprawdz("pusty raport", any("Nie ma faktur do sprawdzenia" in str(x[0]) for x in wb[S.TYTUL].iter_rows(values_only=True)))

# ------------------------------------------------ tylko faktury z okresu raportu (od 2n), porównanie z całym archiwum
czysto(True); stan(filtr={"kwoty": False}); f(A, "Alfa", "2026-10-05", 100, K1); s1 = f(A, "Alfa", "2026-11-30", 110, K2); s2 = f(A, "Alfa", "2026-12-01", 120, K2); f(B, "Beta", "2026-10-07", 70, K3, numer="B/1")
s3 = f(B, "Beta", "2026-12-31", 70, K3, numer="B-1"); s4 = f(C, "Beta", "2027-01-01", 90, "44" * 13)
def wiersze(okres):
    d = zb(); w = list(load_workbook(raport.zapisz_xlsx({"odebrane": raport.zbierz(tmp, F, DANE, okres, NIP)["odebrane"], "historia": d["odebrane"], "filtr": d["filtr"]}, os.path.join(tmp, "q.xlsx"), okres, None))[S.TYTUL].iter_rows(values_only=True))
    h = next((i for i, x in enumerate(w) if x[0] == "Nowa firma"), len(w)); return {x[6]: [k for k, c in zip(S.KRYTERIA, x) if c] for x in w[h + 1:]}, str([x[0] for x in w[:h]])
w, t = wiersze("2026-12"); sprawdz("miesiąc: tylko jego faktury, zmiana konta i duplikat wobec starszych nadal wykryte", w == {s2: ["konto"], s3: ["duplikat"]} and "Do sprawdzenia: 2." in t and "zmiana konta: 1" in t and "Okres: 2026-12 " in t, (w, t))
sprawdz("dni od–do: granice włącznie", [set(wiersze(o)[0]) for o in ("2026-11-30..2026-12-01", "2026-12-31..2026-12-31", "2026-12-02..2026-12-30", "2027-01", "2026", None)] == [{s1, s2}, {s3}, set(), {s4}, {s1, s2, s3}, {s1, s2, s3, s4}])
sprawdz("zmiana NIP wobec faktury sprzed okresu", wiersze("2027-01")[0] == {s4: ["nowe", "nip"]}); sprawdz("okres bez ostrzeżeń: pusta lista", "Nie ma faktur do sprawdzenia" in wiersze("2026-12-02..2026-12-30")[1])

# ------------------------------------------------ pozycje z ostrzeżeniem na pomarańczowo w Zestawieniu i Przelewach (od 2p, od 2q jaśniej)
def kolory(okres, zakladki=("Zestawienie", "Anty-scam", "Przelewy")):
    """{zakładka: {numer faktury: kolumny bez pomarańczowego}} dla wierszy, w których jest pomarańczowy; opis nad Zestawieniem."""
    d = zb(); wb = load_workbook(raport.zapisz_xlsx({"odebrane": raport.zbierz(tmp, F, DANE, okres, NIP)["odebrane"], "historia": d["odebrane"], "filtr": d["filtr"], "filtr_od": d["filtr_od"]}, os.path.join(tmp, "k.xlsx"), okres, None, zakladki=zakladki)); w = {}
    for ws, k in ((wb[n], {"Zestawienie": 1, "Anty-scam": 6, "Przelewy": 7}[n]) for n in zakladki):
        w[ws.title] = {r[k].value: {c.column for c in r if c.fill.fgColor.rgb[-6:] != "FFF0DA"} for r in ws.iter_rows() if any(c.fill.fill_type and c.fill.fgColor.rgb[-6:] == "FFF0DA" for c in r)}
    return w, str([r[0] for r in wb["Zestawienie"].iter_rows(max_row=5, values_only=True)]), wb
w, t, wb = kolory("2026-12"); sprawdz("cała pozycja pomarańczowa w Zestawieniu i Przelewach, w Anty-scam nie", set(w["Zestawienie"]) == set(w["Przelewy"]) == {s2, s3} and w["Anty-scam"] == {} and w["Zestawienie"][s3] <= {11, 13} and "pomarańczowa" in t, (w, t))
c = {(r[6].value, x.column) for r in wb["Anty-scam"].iter_rows() for x in r if x.fill.fill_type and r[6].value in (s2, s3)}; sprawdz("Anty-scam: kolor tylko przy kryterium, które zadziałało, żółty", c == {(s2, 3), (s3, 4)} and {x.fill.fgColor.rgb[-6:] for r in wb["Anty-scam"].iter_rows() for x in r[:5] if x.value == "TAK"} == {"FFF2CC"}, c)
w, t, _ = kolory("2027-01"); sprawdz("nowa firma i zmiana NIP: ten sam jeden kolor w całym wierszu, bez żółtego", w["Zestawienie"] == w["Przelewy"] == {s4: set()} or w["Zestawienie"] == {s4: {11, 13}} and w["Przelewy"] == {s4: {1, 2}}, w); sprawdz("opis bez żółtego", "żółty" not in t, t)
w = kolory("2026-12")[0]["Przelewy"]; sprawdz("Przelewy: zmieniony rachunek czerwony, przy duplikacie w kolorze wiersza", 4 in w[s2] and 4 not in w[s3], w)
sprawdz("także bez zakładki Anty-scam", set(kolory("2026-12", ("Zestawienie",))[0]["Zestawienie"]) == {s2, s3}); sprawdz("okres bez ostrzeżeń: bez koloru", not any(kolory("2026-10")[0].values()))
wyl = {k: False for k in S.KRYTERIA}; stan(filtr=wyl); w, t, _ = kolory("2026-12"); sprawdz("filtr wyłączony: bez koloru i bez opisu", not any(w.values()) and "pomarańczowa" not in t, t); stan(filtr={**wyl, "duplikat": True}); sprawdz("tylko włączone kryterium", set(kolory("2026-12")[0]["Zestawienie"]) == {s3})
stan(sprawdzone={x["numer_ksef"]: "2026-12-31" for x in zb()["odebrane"] if x["numer"] == s3}); sprawdz("po Sprawdzone kolor znika", not any(kolory("2026-12")[0].values()))

# ------------------------------------------------ dane z 1j, kopia .konf i śmieci w pliku
D1, D2 = "2026-12-01", "2026-12-02"; czysto(True); zapisz(S.PLIK, {"odbior": {"A" * 12: D1}, "dostawcy": {A: D1}}); s = S.wczytaj(DANE)
sprawdz("dane z 1j: znani dostawcy i odbiory zostają, filtr domyślny", s == {"odbior": {"A" * 12: D1}, "dostawcy": {A: D1}, "sprawdzone": {}, "filtr": S.FILTR, "dawne": {}} and S.pliki(s)[S.PLIK] == {"odbior": {"A" * 12: D1}, "dostawcy": {A: D1}}, s)
stary = {"filtr": {"nowe": False, "nip": True, "konto": True, "kwoty": True, "krotnosc": 7, "kwota_od": 5, "slowa": {"it": ["domena"]}}, "sprawdzone": {}}; zapisz(S.PLIK_FILTRA, stary); stan(filtr={"nip": False})
z1q = {**S.FILTR, **stary["filtr"], "nip": False, "slowa": {**S.FILTR["slowa"], "it": ["domena"]}}
sprawdz("progi i zwroty z 1q wracają i zostają po zapisie", S.wczytaj(DANE)["filtr"] == z1q and json.load(open(os.path.join(DANE, S.PLIK_FILTRA)))["filtr"] == z1q)
k1y = {"filtr": {"nowe": True, "nip": True, "konto": True, "duplikat": False, "okres": 6}, "dawne": {"kwoty": False, "krotnosc": 9}}; w = S.polacz(S.wczytaj(DANE), k1y)["filtr"]
sprawdz("kopia z 1y: progi z „dawne”, reszta jak w programie", w == {**z1q, **k1y["filtr"], **k1y["dawne"]}, w)
p = {**S.poprawne({}), "filtr": S.sprawdz_filtr({}), "dawne": {}}; kop = {"odbior": {"A" * 12: D2, "B" * 12: D2, "C" * 12: 5, "../x": D1}, "dostawcy": {"1": D2, "2": "x"}, "sprawdzone": {"B" * 12: D1}, "filtr": {"nowe": False}}
w = S.polacz(s, kop); sprawdz("łączenie z kopią", w["odbior"] == {"A" * 12: D1, "B" * 12: D2} and w["dostawcy"] == {A: D1, "1": D2} and w["sprawdzone"] == {"B" * 12: D1} and w["filtr"] == {**S.FILTR, "nowe": False}, w)
sprawdz("kopia bez filtra albo ze śmieciami", all(S.polacz(p, x) == p for x in ("x", {}, {"filtr": {"nowe": "x"}}, {"filtr": {"krotnosc": "x"}}, {"filtr": {"slowa": ["x"]}}, {"filtr": {}, "dawne": 7}, {"filtr": 5, "sprawdzone": []})) or S.polacz(p, {"filtr": 5})["filtr"] == S.FILTR)
print("\nWYNIK:", "wszystko OK" if ok else "są błędy"); sys.exit(not ok)
