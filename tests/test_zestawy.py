"""Test trzech wersji raportu Excel: ptaszki przy zakładkach, wersja u każdego odbiorcy, pobieranie, kopia .konf i powrót do starszej wersji."""
import base64, datetime as dt, email, email.policy, io, json, os, shutil, subprocess, sys, tempfile
os.environ["KONF_KSEF_TEST"] = "1"; os.environ["KSEF_WYKAZ_URL"] = "http://127.0.0.1:9"
KAT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, KAT)
from openpyxl import load_workbook
import konf_ksef
from ksef import okno, poczta, raport, rozsylka, zestawy
tmp = tempfile.mkdtemp(); P, D, F = (os.path.join(tmp, x) for x in ("c.json", "dane", "f"))
json.dump({"katalog_danych": D, "srodowisko": "prod", "katalog_odebrane": F}, open(P, "w")); konf_ksef.KONFIG = P; konf_ksef.usluga = lambda a="status": "działa"
ok = True
def sprawdz(n, w, info=""):
    global ok; ok &= bool(w); print(f"[{'OK' if w else 'BŁĄD'}] {n} {'' if w else info}")
def A(akcja, **kw): return okno.obsluz(konf_ksef, {"akcja": akcja, **kw})
LISTY = []
class Smtp:
    esmtp_features = {"auth": "PLAIN"}; auth_plain = None
    def __init__(s, *a, **k): pass
    def ehlo_or_helo_if_needed(s): pass
    def auth(s, *a): pass
    def send_message(s, m): LISTY.append(email.message_from_bytes(m.as_bytes(), policy=email.policy.default)); return {}
    def quit(s): pass
poczta.smtplib.SMTP_SSL = Smtp
TERAZ = [dt.datetime(2026, 12, 27, 12)]; konf_ksef._teraz = lambda cfg: TERAZ[0]
cfg = konf_ksef.cfg_wczytaj()
shutil.copytree(os.path.join(KAT, "tests/faktury_fikcyjne"), os.path.join(F, cfg["foldery"]["zakup"], "2026/2026-12/XML"))
A("firma_zapisz", nowa=True, nip="9996731084", nazwa="Gospodarstwo Testowe")
ark = lambda b: load_workbook(io.BytesIO(b)).sheetnames
def pobierz(**kw): r = A("raport_excel", okres="2026-12", **kw); return (r["plik"]["nazwa"], ark(base64.b64decode(r["plik"]["b64"]))) if r["ok"] else r["blad"]
stan = lambda: A("stan")["stan"]["raport"]
W = list(zestawy.ZAKLADKI)

# domyślnie i wybór ptaszkami
s = stan(); sprawdz("domyślnie: Excel_1 jak dotąd, Excel_2 wszystkie zakładki", s["zestawy"]["Excel_1"] == ["Zestawienie", "Anty-scam"] and s["zestawy"]["Excel_2"] == W and list(s["zestawy"]) == ["Excel_1", "Excel_2", "Excel_3"] and list(s["zakladki"]) == W and (s["dni"], s["spadek"]) == (90, 30), s)
for n in s["zestawy"]: x = pobierz(excel=n); sprawdz(f"{n}: plik ma swoje zakładki i nazwę", x[1] == s["zestawy"][n] and f"raport_KSeF_{n}_2026-12_" in x[0], x)
sprawdz("bez wyboru wersji: Excel_1", pobierz()[1] == ["Zestawienie", "Anty-scam"])
os.makedirs(D, exist_ok=True); json.dump({"dni": 45, "spadek": 20, "arkusze": ["x"]}, open(os.path.join(D, "raport_darmowa.json"), "w")); sprawdz("progi alertów z wersji 1q wracają", (stan()["dni"], stan()["spadek"]) == (45, 20))
nowe = {"Excel_1": ["Korekty", "Zestawienie"], "Excel_2": ["Dostawcy", "Alerty"], "Excel_3": ["Stawki VAT"]}
r = A("raport_zestawy", raport={"zestawy": nowe, "dni": 60, "spadek": 25}); s = r["stan"]["raport"]
sprawdz("zapis: kolejność jak w pliku, progi, uprawnienia 600", s["zestawy"]["Excel_1"] == ["Zestawienie", "Korekty"] and s["dni"] == 60 and oct(os.stat(os.path.join(D, zestawy.PLIK)).st_mode & 0o777) == "0o600", r)
sprawdz("po zmianie ptaszków plik ma nowe zakładki", [pobierz(excel=n)[1] for n in nowe] == [["Zestawienie", "Korekty"], ["Dostawcy", "Alerty"], ["Stawki VAT"]])
sprawdz("przycisk w dziale Anty-scam: zawsze Zestawienie i Anty-scam", pobierz(excel="Anty-scam")[1] == ["Zestawienie", "Anty-scam"])
zle = [{"zestawy": {**nowe, "Excel_2": []}}, {"zestawy": {**nowe, "Excel_2": ["Inna"]}}, {"zestawy": {"Excel_1": "Korekty"}}, {"zestawy": [1]}, {"dni": 3}, {"dni": "90"}, {"spadek": True}, None, []]
r = [A("raport_zestawy", raport=x) for x in zle]; sprawdz("złe ustawienia odrzucone, zapisane zostają", not any(x["ok"] for x in r) and "co najmniej jedną" in r[0]["blad"] and stan() == s, r)
sprawdz("nieznana wersja raportu odrzucona", all("Nieznana wersja" in str(pobierz(excel=x)) for x in ("Excel_4", "../x", 1, ["Excel_1"])))
z = os.path.join(D, zestawy.PLIK); zap = open(z).read(); open(z, "w").write('{"zestawy": {"Excel_1": ["Z przyszłości"]}}'); sprawdz("plik z innej wersji: raport i tak wychodzi", pobierz()[1] == ["Zestawienie", "Anty-scam"]); open(z, "w").write(zap)

# czytane jest tylko to, co potrzebne
CZYT = []; org = raport.zbierz; raport.zbierz = lambda *a, **k: (CZYT.append(a[3:]), org(*a, **k))[1]
def ile(**kw): CZYT.clear(); pobierz(**kw); return len(CZYT)
sprawdz("archiwum czytane tylko dla Anty-scam, Przelewy, Dostawcy i Alerty", (ile(excel="Excel_1"), ile(excel="Excel_2"), ile(excel="Excel_3"), ile(excel="Anty-scam")) == (1, 2, 1, 2))
A("raport_zestawy", raport={**s, "zestawy": {**nowe, "Excel_1": ["Przelewy"]}}); sprawdz("Przelewy czytają też faktury dla filtra", ile(excel="Excel_1") == 2); raport.zbierz = org
x = load_workbook(io.BytesIO(base64.b64decode(A("raport_excel", okres="2026-12", excel="Excel_1")["plik"]["b64"])))["Przelewy"]; t = str([r for r in x.iter_rows(values_only=True)])
sprawdz("Przelewy: ostrzeżenia Anty-scam z okna", "Pierwsza faktura od tej firmy" in t and "Nie sprawdzana" not in t, t[:900])
a = A("raport_zestawy", raport={**s, "zestawy": {**nowe, "Excel_3": ["Anty-scam", "Dostawcy"]}}); x = load_workbook(io.BytesIO(base64.b64decode(A("raport_excel", okres="2026-11", excel="Excel_3")["plik"]["b64"]))); sprawdz("Dostawcy: okres bez faktur", "Brak faktur" in str([r for r in x["Dostawcy"].iter_rows(values_only=True)]))

# odbiorcy: każdy dostaje swoją wersję
A("poczta_zapisz", adres="ja@wp.pl", serwer="smtp.wp.pl", port=465, login="", haslo="x" * 12); A("raport_zestawy", raport={"zestawy": nowe})
def odb(adres, **kw): r = A("rozsylka_zapisz", odbiorca={"adres": adres, "co": "raport", "kiedy": "codziennie", "godzina": "16:00", **kw}); return r["stan"]["poczta"]["rozsylka"]["odbiorcy"][-1]["id"] if r["ok"] else r["blad"]
i1, i2, i3, i4 = odb("szef@example.com"), odb("ksiegowa@example.com", excel="Excel_3"), odb("wspolnik@example.com", excel="Excel_2", co="raport_faktury"), odb("biuro@example.com", excel="Excel_3")
sprawdz("nieznana wersja u odbiorcy odrzucona", "Nieznana wersja" in odb("x@example.com", excel="Excel_9"))
def wyniki(): return {m["To"]: ([a.get_filename() for a in m.iter_attachments()][0], ark(next(m.iter_attachments()).get_content())) for m in LISTY}
TERAZ[0] = dt.datetime(2026, 12, 27, 16, 1); robione = []; o2 = konf_ksef.zrob_raport; konf_ksef.zrob_raport = lambda *a, **k: (robione.append(k["excel"]), o2(*a, **k))[1]
rozsylka.sprawdz(konf_ksef, cfg); w = wyniki(); konf_ksef.zrob_raport = o2
sprawdz("wysyłka automatyczna: każdy swoje zakładki", {a: x[1] for a, x in w.items()} == {"szef@example.com": ["Zestawienie", "Korekty"], "ksiegowa@example.com": ["Stawki VAT"], "wspolnik@example.com": ["Dostawcy", "Alerty"], "biuro@example.com": ["Stawki VAT"]} and "Excel_3" in w["ksiegowa@example.com"][0], w)
sprawdz("ta sama wersja dla dwóch osób liczona raz", sorted(robione) == ["Excel_1", "Excel_2", "Excel_3"], robione)
LISTY.clear(); r = A("rozsylka_teraz", id=i2, okres="2026-12"); sprawdz("wyślij teraz: wersja odbiorcy", wyniki()["ksiegowa@example.com"][1] == ["Stawki VAT"] and "Excel_3" in r["info"], r)
LISTY.clear(); r = A("raport_email", okres="2026-12", co="raport", excel="Excel_2", odbiorcy="gosc@example.com"); sprawdz("wyślij e-mailem: wybrana wersja, inny adres", wyniki()["gosc@example.com"][1] == ["Dostawcy", "Alerty"] and "Excel_2" in r["info"], r)
LISTY.clear(); A("raport_email", okres="2026-12", co="raport", excel="Excel_3"); sprawdz("bez adresów: tylko osoby z tą wersją", LISTY[0]["To"] == "ksiegowa@example.com, biuro@example.com", LISTY[0]["To"])
LISTY.clear(); konf_ksef.main(["--config", P, "raport", "--miesiac", "2026-12", "--email"]); sprawdz("polecenie raport --email: każdemu jego wersja", {m["To"]: ark(next(m.iter_attachments()).get_content()) for m in LISTY} == {"szef@example.com": ["Zestawienie", "Korekty"], "wspolnik@example.com": ["Dostawcy", "Alerty"], "ksiegowa@example.com, biuro@example.com": ["Stawki VAT"]})
p = os.path.join(tmp, "c.xlsx"); konf_ksef.main(["--config", P, "raport", "--miesiac", "2026-12", "--excel", "Excel_3", "--plik", p]); sprawdz("polecenie raport --excel", ark(open(p, "rb").read()) == ["Stawki VAT"])

# kopia .konf i odbiorcy zapisani w wersji do 1z
kop, _ = konf_ksef.eksport_dane(cfg, "TajneHaslo123"); przed = stan(); shutil.rmtree(D); konf_ksef.importuj(cfg, konf_ksef.odszyfruj(kop, "TajneHaslo123")); l = rozsylka.odbiorcy(konf_ksef, cfg)
sprawdz("kopia .konf: zakładki i wersje odbiorców", stan() == przed and {o["adres"]: o["excel"] for o in l} == {"szef@example.com": "Excel_1", "ksiegowa@example.com": "Excel_3", "wspolnik@example.com": "Excel_2", "biuro@example.com": "Excel_3"}, l)
q = os.path.join(D, "odbiorcy_raportu.json"); json.dump([{k: v for k, v in o.items() if k != "excel"} for o in json.load(open(q))], open(q, "w"))
sprawdz("odbiorca z wersji 1z dostaje Excel_1", {o["excel"] for o in A("stan")["stan"]["poczta"]["rozsylka"]["odbiorcy"]} == {"Excel_1"})
stara = konf_ksef.odszyfruj(kop, "TajneHaslo123"); stara.pop("raport"); konf_ksef.importuj(cfg, stara); sprawdz("kopia z 1z nie zmienia zakładek", stan() == przed)
print("\nWYNIK:", "wszystko OK" if ok else "są błędy"); sys.exit(not ok)
