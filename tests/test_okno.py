"""Test zaplecza okna Cockpit (konf_ksef api) na atrapie KSeF: bez sieci, bez Cockpita."""
import base64, datetime, io, json, os, re, subprocess, sys, tempfile
os.environ["KONF_KSEF_TEST"] = "1"; os.environ["KSEF_WYKAZ_URL"] = "http://127.0.0.1:9"
KAT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, KAT)
import atrapa_ksef, ksef, ksef_app, konf_ksef
from ksef import okno, nip as nipmod, zestawy

atrapa_ksef.start(8767)
ksef.ENVIRONMENTS["test"] = ksef_app.ENVIRONMENTS["test"] = "http://127.0.0.1:8767/v2"
tmp = tempfile.mkdtemp()


def nowy(n):
    p = os.path.join(tmp, n + ".json")
    json.dump({"katalog_danych": os.path.join(tmp, n, "dane"), "katalog_odebrane": os.path.join(tmp, n, "faktury"), "srodowisko": "test"}, open(p, "w"))
    return p


konf_ksef.KONFIG = P = nowy("a")
polecenia = []
konf_ksef.usluga = lambda a="status": (polecenia.append(a), "OK")[1] if a != "status" else STAN[0]
STAN = ["zatrzymana"]
ok = True
def sprawdz(nazwa, w, info=""):
    global ok; ok &= bool(w); print(f"[{'OK' if w else 'BŁĄD'}] {nazwa} {'' if w else info}")
def A(akcja, **kw): return okno.obsluz(konf_ksef, {"akcja": akcja, **kw})


a, b, c = (nipmod.losowy_nip() for _ in range(3))
r = A("stan"); sprawdz("stan pustej instalacji, wersja w oknie, a w menu Cockpita nazwa KSeF", r["ok"] and r["stan"]["firma"] is None and r["stan"]["inne_firmy"] == [] and r["stan"]["wersja"] == konf_ksef.NAZWA and json.load(open(os.path.join(KAT, "deploy/cockpit/manifest.json")))["menu"]["index"]["label"] == "KSeF", r)
sprawdz("nieznana akcja", not A("rm")["ok"]); sprawdz("żądanie nie-obiekt", not okno.obsluz(konf_ksef, [1])["ok"])
sprawdz("zły NIP odrzucony", not A("firma_zapisz", nip="123", nazwa="X")["ok"])
sprawdz("NIP ze ścieżką odrzucony", not A("firma_usun", nip="../../etc")["ok"]); sprawdz("odbiór bez firmy: czytelny błąd", "dodaj firmę" in A("teraz")["blad"])
r = A("firma_zapisz", nowa=True, nip=f"PL {a[:3]}-{a[3:]}", nazwa="Alfa", adres1="ul. Prosta 1", adres2="00-001 Warszawa", cert_testowy=True)
sprawdz("dodanie firmy", r["ok"] and r["stan"]["firma"]["certyfikat"] == "tak" and r["stan"]["firma"]["nip"] == a, r)
sprawdz("firma uruchamia usługę", polecenia == ["restart"], polecenia)
sprawdz("duplikat NIP odrzucony", not A("firma_zapisz", nowa=True, nip=a, nazwa="Druga")["ok"])
r = A("firma_zapisz", nowa=True, nip=b, nazwa="Beta"); sprawdz("druga firma odrzucona", not r["ok"] and "jedną firmę" in r["blad"] and r["stan"]["firma"]["nip"] == a and r["stan"]["inne_firmy"] == [], r)
f = A("firma_zapisz", nip=a, nazwa="Alfa S.A.", adres1="", adres2="")["stan"]["firma"]
sprawdz("edycja: nazwa zmieniona, adres skasowany", f["nazwa"] == "Alfa S.A." and f["adres1"] == "", f)

r = A("token_generuj", nip=a); sprawdz("token z KSeF", r["ok"], r)
tok = json.load(open(os.path.join(tmp, "a/dane/firmy", a, "token.json")))["token"]
sprawdz("token nie wraca do przeglądarki (stan, log)", tok not in json.dumps(A("stan")) and tok not in json.dumps(r))
sprawdz("token sprawdzony", "info" in A("token_sprawdz", nip=a))
r = A("token_ustaw", nip=a, token="x" * 40, sprawdz=True); sprawdz("zły token: zapisany z ostrzeżeniem", r["ok"] and "ostrzezenie" in r, r)
r = A("token_ustaw", nip=a, token=f"  {tok}\n", sprawdz=True); sprawdz("wklejony token (spacje na końcach) działa", "info" in r, r)
sprawdz("token ze spacją w środku odrzucony", not A("token_ustaw", nip=a, token="a" * 20 + " " + "b" * 20)["ok"])
sprawdz("token.json 600", oct(os.stat(os.path.join(tmp, "a/dane/firmy", a, "token.json")).st_mode & 0o777) == "0o600")

STAN[0] = "działa"; polecenia.clear()
r = A("ustawienia", zmiany={"harmonogram": {"odbior": ["13:00", "07:30"]}, "odbior_dni_wstecz": 40})
sprawdz("godziny zapisane, usługa zrestartowana", r["stan"]["ustawienia"]["harmonogram"] == {"odbior": ["07:30", "13:00"]} and polecenia == ["restart"], r)
sprawdz("zła godzina odrzucona", not A("ustawienia", zmiany={"harmonogram": {"odbior": ["25:00"]}})["ok"])
sprawdz("katalog danych nie do zmiany z okna", not A("ustawienia", zmiany={"katalog_danych": "/etc"})["ok"] and not A("ustawienia", zmiany={"katalog_odebrane": "/etc"})["ok"])
r = A("ustawienia", zmiany={"srodowisko": "prod"}); sprawdz("produkcja: osobny token", r["ok"] and r["stan"]["srodowisko"] == "prod" and r["stan"]["firma"]["token"] == "brak", r)
r = A("ustawienia", zmiany={"srodowisko": "test"}); sprawdz("powrót na test: token wraca", r["stan"]["firma"]["token"] == "tak", r)
sprawdz("konwerter: okno go nie zna", not A("ustawienia", zmiany={"erp_konwerter": "sap"})["ok"] and "erp" not in r["stan"])
kf = json.load(open(konf_ksef.KONFIG)); kf.update(erp_konwerter="optima", erp_ustawienia={"optima": {"rejestr": "ZAKUP2"}}); json.dump(kf, open(konf_ksef.KONFIG, "w"))
A("ustawienia", zmiany={"csv_separator": ","}); A("ustawienia", zmiany={"csv_separator": ";"}); kf = json.load(open(konf_ksef.KONFIG))
sprawdz("konwerter z 1s: zostaje w pliku ustawień na wypadek powrotu", kf["erp_konwerter"] == "optima" and kf["erp_ustawienia"]["optima"]["rejestr"] == "ZAKUP2" and kf["csv_separator"] == ";", kf)

atrapa_ksef.dodaj({"nip": b, "nazwa": "Beta S.A.", "adres1": "ul. Krzywa 2", "adres2": "31-001 Kraków"}, a); atrapa_ksef.dodaj(c, a)
r = A("teraz"); sprawdz("odbierz teraz", r["ok"] and "info" in r and r["stan"]["ile"] == 2 and re.fullmatch(r"\d{4}-\d\d-\d\d \d\d:\d\d", r["stan"]["odbior"]["ostatni"]) and not r["stan"]["odbior"]["wznowienie"], r)
sprawdz("token nie trafia do przebiegu", tok not in r["log"])
atrapa_ksef.ST["awaria"] = True; r2 = A("teraz"); atrapa_ksef.ST["awaria"] = False; sprawdz("awaria KSeF: ostrzeżenie i opis", "ostrzezenie" in r2 and "503" in r2["log"], r2)
atrapa_ksef.dodaj(b, a); atrapa_ksef.ST["limit"] = (0, 1800); r2 = A("teraz"); atrapa_ksef.ST["limit"] = None; sprawdz("limit KSeF: okno zna godzinę dokończenia", r2["stan"]["odbior"]["wznowienie"], r2); A("teraz")
d = A("faktury", okres=r["stan"]["miesiac"])["dane"]; sprawdz("lista faktur", len(d["odebrane"]) == 3 and set(d) == {"odebrane", "nieczytelne", "kategorie"} and not d["nieczytelne"] and {x["status"] for x in d["odebrane"]} <= {"", "Do zapłaty", "Opłacona"} and all(x["sha_zgodny"] == "tak" and re.fullmatch(r"\d{4}-\d\d-\d\d", x["przyjeta"]) for x in d["odebrane"]), d)
f1 = next(x for x in d["odebrane"] if x["nip"] == b)
s = A("antyscam_stan")["dane"]; nr = f1["numer_ksef"]
sprawdz("anty-scam: domyślny filtr i powody", s["filtr"]["konto"] and s["razem"] == len(s["faktury"]) == 3 and "nowe" in s["faktury"][nr]["alerty"], s)
r = A("antyscam_oznacz", numer_ksef=nr, tak=True)["dane"]; sprawdz("anty-scam: sprawdzona, plik 600", r["faktury"][nr] == {"alerty": {}, "sprawdzona": str(datetime.date.today())} and "nowe" not in str([x["alerty"] for n, x in r["faktury"].items() if n[:10] == nr[:10]]) and oct(os.stat(os.path.join(tmp, "a/dane/antyscam_filtr.json")).st_mode & 0o777) == "0o600", r)
sprawdz("anty-scam: cofnięcie", A("antyscam_oznacz", numer_ksef=nr, tak=False)["dane"] == s)
r = A("antyscam_filtr", filtr={**s["filtr"], "nowe": False, "krotnosc": 5}); sprawdz("anty-scam: zapis filtra", r["dane"]["filtr"] == {**s["filtr"], "nowe": False, "krotnosc": 5} and r["dane"]["liczby"]["nowe"] == 0 and A("antyscam_stan")["dane"]["filtr"] == r["dane"]["filtr"], r)
r = A("antyscam_filtr", filtr={**s["filtr"], "okres": 3})["dane"]; sprawdz("anty-scam: okres filtra", r["filtr"]["okres"] == 3 and r["od"] and r["starsze"] == 0 and r["razem"] == 3 and s["od"] == "", r)
A("antyscam_filtr", filtr=s["filtr"]); r = A("antyscam_znam")["dane"]; sprawdz("anty-scam: znane firmy hurtem", r["liczby"]["nowe"] == 0 and r["nowe_firmy"] == 0, r)
sprawdz("anty-scam: błędne dane", not any(A("antyscam_oznacz", **{"numer_ksef": nr, "tak": True, **x})["ok"] for x in ({"numer_ksef": "../../x"}, {"numer_ksef": "9" * 20}, {"numer_ksef": [nr]}, {"tak": 1}))
        and not any(A("antyscam_filtr", filtr=x)["ok"] for x in ({"nowe": 1}, {"konto": "tak"}, {"okres": 5}, {"krotnosc": 1}, {"krotnosc": "3"}, {"kwota_od": -1}, {"kwota_od": 1.5}, {"slowa": "x"}, {"slowa": {"it": "x"}}, {"slowa": {"it": ["ab"]}}, {"slowa": {"it": ["x" * 61]}}, {"slowa": {"it": [f"słowo {i}" for i in range(101)]}})))
r = A("antyscam_filtr", filtr={**s["filtr"], "slowa": {"wlasne": ["  Próba  słowa ", "proba slowa", ""]}})["dane"]; sprawdz("anty-scam: własne zwroty", r["filtr"]["slowa"]["wlasne"] == ["Próba słowa"] and set(r["grupy"]) == set(r["filtr"]["slowa"]), r); A("antyscam_filtr", filtr=s["filtr"])
lista = lambda: {x["numer_ksef"]: x for x in A("faktury")["dane"]["odebrane"]}; kl = lista()[nr]["klucz"]
r = A("kategoria_ustaw", numer_ksef=nr, kategoria="Biuro", zakres="dostawca"); l = lista(); sprawdz("okno: kategoria dla całego dostawcy, plik 600", r["ok"] and all(x["kategoria"] == ("Biuro" if x["klucz"] == kl else "") for x in l.values()) and oct(os.stat(os.path.join(tmp, "a/dane/oznaczenia.json")).st_mode & 0o777) == "0o600", (r, l))
r = A("kategoria_ustaw", numer_ksef=nr, kategoria="Flota", zakres="faktura"); l = lista(); sprawdz("okno: kategoria jednej faktury", l[nr]["kategoria"] == "Flota" and l[nr]["wlasna_kategoria"] and all(x["kategoria"] != "Flota" for n, x in l.items() if n != nr), l)
sprawdz("okno: błędne kategorie odrzucone, statusu nie da się ustawić", not any(A("kategoria_ustaw", **x)["ok"] for x in ({"numer_ksef": "../../x", "kategoria": "Biuro"}, {"numer_ksef": [nr], "kategoria": "Biuro"}, {"numer_ksef": nr, "kategoria": "Nieznana"})) and not A("faktura_oznacz", numer_ksef=nr, status="Opłacona")["ok"])
sprawdz("okno: lista kategorii", A("kategorie_zapisz", kategorie=["Biuro", " Szkolenia ", "biuro", ""])["ok"] and A("faktury")["dane"]["kategorie"] == ["Biuro", "Szkolenia"] and not A("kategorie_zapisz", kategorie=[""])["ok"])
r = A("raport_excel"); sprawdz("raport Excel", base64.b64decode(r["plik"]["b64"])[:2] == b"PK")
m = r["stan"]["miesiac"] if "stan" in r else A("stan")["stan"]["miesiac"]
sprawdz("zakres dni", len(A("faktury", okres=f"{m}-01..{m}-28")["dane"]["odebrane"]) <= 3 and not A("faktury", okres="2020-01-01..2020-01-31")["dane"]["odebrane"])
r = A("raport_excel", okres=f"{m}-01..{m}-28"); sprawdz("raport za zakres dni", r["ok"] and f"{m}-01_{m}-28" in r["plik"]["nazwa"], r)
r = A("wykaz_csv", okres=m); t = base64.b64decode(r["plik"]["b64"]).decode("utf-8-sig").splitlines()
sprawdz("wykaz CSV z okna", r["ok"] and len(t) == 4 and t[0].startswith("Numer_KSeF;Numer_Faktury;Typ_Dokumentu;") and "Faktur: 3." in r["info"] and not A("wykaz_csv", okres="x")["ok"], r.get("blad") or t)
sprawdz("odwrócony zakres odrzucony", not A("raport_excel", okres="2026-12-10..2026-12-01")["ok"])
from openpyxl import load_workbook
sprawdz("raport bez zmian w ustawieniach: Excel_1 z dwoma zakładkami", load_workbook(io.BytesIO(base64.b64decode(A("raport_excel")["plik"]["b64"]))).sheetnames == ["Zestawienie", "Anty-scam"])
sprawdz("okres sprawdzany", not A("raport_excel", okres="../x")["ok"])
r = A("ustawienia", zmiany={"csv_separator": ","}, przelicz_csv=True)["info"]
sprawdz("csv przeliczone, bez plików ERP", "Przeliczone pliki CSV" in r and not [x for x, _, _ in os.walk(ksef_app.wczytaj_config(konf_ksef.KONFIG)["katalog_odebrane"]) if x.endswith("/ERP")], r)

KAT_K = lambda: os.path.join(os.path.dirname(konf_ksef.KONFIG), os.path.basename(konf_ksef.KONFIG)[:-5], "faktury", "KOPIA_IMPORT")
def wrzuc(nazwa, dane): os.makedirs(KAT_K(), exist_ok=True); open(os.path.join(KAT_K(), nazwa), "wb").write(dane)
def ostatni(rozsz): return next(x["nazwa"] for x in A("stan")["stan"]["kopie"]["pliki"] if x["nazwa"].endswith(rozsz))
def tresc(n): return open(os.path.join(KAT_K(), n), "rb").read()
def IMP(n, **kw):       # podgląd, potem wczytanie tej samej treści
    p = A("import_pliku", plik=n, **kw)
    return A("import_pliku", plik=n, zastosuj=True, sha256=p["podglad"]["sha256"], **kw) if p["ok"] else p

r = A("eksport", haslo="TajneHaslo123"); n = ostatni(".konf"); konf = tresc(n)
sprawdz("kopia zapisana w folderze, zaszyfrowana, 640", n in r["info"] and tok.encode() not in konf and oct(os.stat(os.path.join(KAT_K(), n)).st_mode & 0o777) == "0o640", r)
sprawdz("folder kopii 2770", oct(os.stat(KAT_K()).st_mode & 0o7777) == "0o2770"); sprawdz("krótkie hasło odrzucone", not A("eksport", haslo="abc")["ok"])
sprawdz("okno zapisuje tylko kopię zaszyfrowaną", not A("eksport_ustawien")["ok"] and "Zapisz ustawienia\"" not in open(os.path.join(os.path.dirname(okno.__file__), "../deploy/cockpit/ksef.js"), encoding="utf-8").read())
ust = json.dumps(konf_ksef.ustawienia_dane(ksef_app.wczytaj_config(konf_ksef.KONFIG)), ensure_ascii=False).encode()      # plik z wersji Free 1
for zla in ("../../dane/x.json", "/etc/passwd", ".ukryty.json", "a.txt", "", None):
    if A("import_pliku", plik=zla)["ok"] or A("kopia_usun", plik=zla)["ok"]: sprawdz(f"zła nazwa {zla!r}", False)
tajny = os.path.join(tmp, "a/dane/firmy", a, "token.json"); os.symlink(tajny, os.path.join(KAT_K(), "link.json")); os.mkfifo(os.path.join(KAT_K(), "rura.json"))
sprawdz("dowiązanie i kolejka: niewidoczne i odrzucone", not any(x["nazwa"] in ("link.json", "rura.json") for x in A("stan")["stan"]["kopie"]["pliki"])
        and not A("import_pliku", plik="link.json")["ok"] and not A("kopia_usun", plik="link.json")["ok"] and not A("import_pliku", plik="rura.json")["ok"] and os.path.getsize(tajny) > 0)
r = A("kopia_usun", plik=n); sprawdz("usunięcie pliku", r["ok"] and not os.path.exists(os.path.join(KAT_K(), n)), r)
konf_ksef.KONFIG = nowy("b"); wrzuc("k.konf", konf)
sprawdz("import: pyta o hasło", A("import_pliku", plik="k.konf")["podglad"]["wymaga_hasla"])
sprawdz("import: złe hasło", not A("import_pliku", plik="k.konf", haslo="zlehaslo")["ok"])
r = A("import_pliku", plik="k.konf", haslo="TajneHaslo123"); sprawdz("import: podgląd nic nie zmienia i nie pokazuje tokenów", r["podglad"]["firma"]["nip"] == a and r["podglad"]["firma"]["token"] and r["stan"]["firma"] is None and tok not in json.dumps(r), r)
sprawdz("import bez podglądu odrzucony", not A("import_pliku", plik="k.konf", haslo="TajneHaslo123", zastosuj=True)["ok"])
r = IMP("k.konf", haslo="TajneHaslo123"); sprawdz("import zastosowany", r["stan"]["firma"]["nip"] == a and r["stan"]["ustawienia"]["odbior_dni_wstecz"] == 40, r)
sprawdz("import: token działa", "info" in A("token_sprawdz", nip=a))
konf_ksef.KONFIG = nowy("c"); wrzuc("u.json", ust)
s0 = A("import_pliku", plik="u.json"); sprawdz("ustawienia: podgląd", len(s0["podglad"]["zmiany"]) > 0)
wrzuc("u.json", ust + b" "); r = A("import_pliku", plik="u.json", zastosuj=True, sha256=s0["podglad"]["sha256"])
sprawdz("plik podmieniony po podglądzie odrzucony", not r["ok"] and "zmienił się" in r["blad"], r)
r = IMP("u.json"); sprawdz("ustawienia: wczytane", r["stan"]["ustawienia"]["csv_separator"] == ",", r)
# kopia z pełnej wersji: kilka firm, wysyłka, folder ksef_faktury
kz = konf_ksef.odczytaj(os.path.join(tmp, "b/faktury/KOPIA_IMPORT/k.konf"), "TajneHaslo123"); w0 = kz["firmy"][0]
kz["firmy"] = [{**w0, "firma": {**w0["firma"], "nip": b, "nazwa": "Beta"}}, w0]; kz["ustawienia"].update(katalog_faktur="/srv/ksef_faktury", harmonogram={"wysylka": ["08:00"], "odbior": ["10:00"]})
konf_ksef.KONFIG = nowy("d"); stary = konf_ksef.odszyfruj; konf_ksef.odszyfruj = lambda *x: kz; wrzuc("pelna.konf", konf)
r = A("import_pliku", plik="pelna.konf", haslo="TajneHaslo123"); sprawdz("kopia z kilkoma firmami: najpierw trzeba wybrać jedną", not r["ok"] and "jedną" in r["blad"], r)
A("firma_zapisz", nowa=True, nip=a, nazwa="Alfa"); r = IMP("pelna.konf", haslo="TajneHaslo123"); konf_ksef.odszyfruj = stary
sprawdz("kopia z kilkoma firmami: wczytana tylko moja", r["ok"] and r["stan"]["firma"]["nip"] == a and r["stan"]["firma"]["token"] == "tak" and r["stan"]["inne_firmy"] == [] and r["stan"]["ustawienia"]["harmonogram"]["odbior"] == ["10:00"]
        and r["stan"]["katalog_odebrane"].endswith("/d/faktury"), r)
# serwer po pełnej wersji: kilka aktywnych firm w config.json, dane na dysku
import shutil; dane_d = os.path.join(tmp, "d/dane/firmy"); shutil.copytree(os.path.join(dane_d, a), os.path.join(dane_d, b)); x = json.load(open(os.path.join(dane_d, b, "firma.json"))); json.dump({**x, "nip": b, "nazwa": "Beta"}, open(os.path.join(dane_d, b, "firma.json"), "w"))
x = json.load(open(konf_ksef.KONFIG)); json.dump({**x, "firma_nip": [a, b], "katalog_faktur": "/srv/ksef_faktury", "harmonogram": {"wysylka": ["08:00"], "odbior": ["10:00"]}}, open(konf_ksef.KONFIG, "w"))
r = A("stan")["stan"]; sprawdz("po pełnej wersji działa jedna firma, druga na liście", r["firma"]["nip"] == a and [y["nip"] for y in r["inne_firmy"]] == [b] and r["nastepne"]["odbior"], r)
r = A("firma_wybierz", nip=b); x = json.load(open(konf_ksef.KONFIG)); sprawdz("wybór drugiej firmy; ustawienia pełnej wersji zostają w pliku", r["stan"]["firma"]["nip"] == b and x["firma_nip"] == [b, a] and x["katalog_faktur"] == "/srv/ksef_faktury" and x["harmonogram"]["wysylka"] == ["08:00"], (r, x))
A("firma_wybierz", nip=a)
B64 = lambda b: base64.b64encode(b).decode()
c5 = b'{"format": "x"}'
r = A("kopia_wgraj", nazwa="moje ust.json", b64=B64(c5)); r2 = A("kopia_wgraj", nazwa="moje ust.json", b64=B64(c5 + b"\n"))
sprawdz("plik z komputera trafia do folderu, drugi nie nadpisuje", r["nazwa"] == "moje_ust.json" and r2["nazwa"] == "moje_ust_2.json" and tresc(r["nazwa"]) == c5, (r, r2))
r = A("kopia_wgraj", nazwa="../../zle.json", b64=B64(c5)); sprawdz("ścieżka w nazwie nieszkodliwa", r["ok"] and os.path.exists(os.path.join(KAT_K(), r["nazwa"])) and "/" not in r["nazwa"], r)
sprawdz("wgranie csv, xlsx, pustego i złego base64 odrzucone", not any(A("kopia_wgraj", nazwa=n, b64=d)["ok"] for n, d in (("a.csv", B64(b"x")), ("a.xlsx", B64(b"PK")), ("a.json", ""), ("a.json", "@@"))))
wrzuc("lista.xlsx", b"PK"); wrzuc("~$lista.xlsx", b"x"); l = {x["nazwa"]: x["obslugiwany"] for x in A("stan")["stan"]["kopie"]["pliki"]}
sprawdz("xlsx widoczny jako nieobsługiwany", l.get("lista.xlsx") is False and "~$lista.xlsx" not in l, l)
wrzuc("x.json", b"\x00\xff{"); wrzuc("y.json", b"{zle"); wrzuc("d.json", b"x" * (okno.MAKS_PLIK + 1))
sprawdz("śmieci i za duży plik odrzucone", not any(A("import_pliku", plik=x)["ok"] for x in ("x.json", "y.json", "d.json")))
A("firma_usun", nip=b); polecenia.clear(); r = A("firma_usun", nip=a); sprawdz("usunięcie ostatniej firmy zatrzymuje usługę", r["stan"]["firma"] is None and polecenia == ["stop"], (r, polecenia))

# pomoc w oknie: w każdym dziale opisany każdy przycisk i ptaszek
js = open(os.path.join(KAT, "deploy/cockpit/ksef.js"), encoding="utf-8").read()
karty = re.findall(r'\["(\w+)", "', js[js.index("const KARTY"):js.index("let S = null")])
pomoc = {k: set(re.findall(r'^        \["([^"]+)", "', t, re.M)) for k, t in re.findall(r"^POMOC\.(\w+) = \[(.*?)^\];", js, re.M | re.S)}
widoki = js[js.index("const WIDOKI"):]
POMIN = {"Spróbuj ponownie", "Odznacz wszystkich", "Średnik, kwoty z przecinkiem (1234,56)", "Przecinek, kwoty z kropką (1234.56)"}
for k in karty:
    t = re.search(rf"^    {k}\(\) \{{(.*?)^    \}}", widoki, re.M | re.S).group(1)
    if k == "firmy": t += js[js.index("async function oknoFirmy"):js.index("/* ---------- zakładki raportu Excel")]
    if k == "kopia": t += js[js.index("async function importuj"):].split("/* ----------")[0]
    nazwy = {*re.findall(r'przycisk\("([^"]+)"', t), *re.findall(r'type: "submit"[^}]*\}, "([^"]+)"', t), *re.findall(r'wybor\("\w+", "[^"]+", "\w+", [^"]*?, "([^"]+)"', t)}
    for x, y in re.findall(r'przycisk\([^"()]+ \? "([^"]+)" : "([^"]+)"', t): nazwy |= {x, y}
    if k == "firmy": nazwy.discard("Certyfikat")
    if k == "faktury": nazwy |= set(re.findall(r'przycisk\("([^"]+)"', js[js.index("function czescRaportow"):js.index("/* ---------- pomoc")])) | set(zestawy.ZAKLADKI) | {"Zapisz zakładki", "Wersja raportu", "Wersja raportu Excel"}
    if k == "backup":
        t = js[js.index("/* ---------- Backup: synchronizacja"):js.index("/* ---------- Usługa: na którym dysku")]
        nazwy |= set(re.findall(r'(?:przycisk\(|napis: |napisWylacz: |tytul: nas \? |"Synchronizacja z NAS" : )"([^"]+)"', t)) | {"Jak często synchronizować"}
    if k == "usluga": nazwy |= set(re.findall(r'przycisk\("([^"]+)"', js[js.index("/* ---------- Usługa: na którym dysku"):js.index("const WIDOKI = {")])) | {"Przerwij"}
    if k == "kopia": nazwy.discard("Zamknij")
    if k == "antyscam": nazwy = nazwy - {"wyłączone"} | set(re.findall(r'kryt\("\w+", "([^"]+)"', t))
    nazwy.discard("Importuj"); sprawdz(f"pomoc, dział {k}: opisane wszystkie przyciski ({len(nazwy)})", nazwy and nazwy - POMIN <= pomoc.get(k, set()), nazwy - POMIN - pomoc.get(k, set()))

tekst = re.sub(r"POMOC\.\w+ = .*?^\];", "", js, flags=re.M | re.S) + "".join(re.findall(r"POMOC\.\w+ = .*?^\];", js, re.M | re.S))
sprawdz("w oknie nie ma wysyłania do KSeF", not [x for x in ("UPO", "ODRZUCONE", "Wyślij i odbierz", "Klienci", "ksef_faktury", "PRODUKCJA", "DO_WYSYLKI_BUFOR") if x in tekst])
# prawdziwy proces: stdin -> czysty JSON na stdout
for wej, ocz in ((b'{"akcja":"stan"}', True), (b"nie json", False), (b"", False)):
    p = subprocess.run([sys.executable, os.path.join(KAT, "konf_ksef.py"), "--config", P, "api"], input=wej, capture_output=True)
    sprawdz(f"proces: {wej[:20]!r}", p.returncode == 0 and json.loads(p.stdout)["ok"] is ocz, p)
print("\nWYNIK:", "wszystko OK" if ok else "są błędy"); sys.exit(not ok)
