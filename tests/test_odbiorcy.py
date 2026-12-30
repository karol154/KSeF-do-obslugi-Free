"""Test wspólnej listy odbiorców: raport, raport i faktury, same faktury, każdy z własnym terminem, oraz przejście z ustawień wersji 1i."""
import datetime as dt, email, email.policy, json, os, shutil, sys, tempfile
os.environ["KONF_KSEF_TEST"] = "1"; os.environ["KSEF_WYKAZ_URL"] = "http://127.0.0.1:9"
KAT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, KAT)
tmp = tempfile.mkdtemp()
import konf_ksef
from ksef import okno, poczta, rozsylka
P, D, F = (os.path.join(tmp, x) for x in ("c.json", "dane", "f"))
json.dump({"katalog_danych": D, "srodowisko": "prod", "katalog_odebrane": F}, open(P, "w"))
konf_ksef.KONFIG = P; konf_ksef.usluga = lambda a="status": "działa"
ok = True
def sprawdz(n, w, info=""):
    global ok; ok &= bool(w); print(f"[{'OK' if w else 'BŁĄD'}] {n} {'' if w else info}")
def A(akcja, **kw): return okno.obsluz(konf_ksef, {"akcja": akcja, **kw})
LISTY, AWARIA = [], []                      # AWARIA: numery kolejnych prób wysłania, które się nie udają
class Smtp:
    esmtp_features = {"auth": "PLAIN"}
    def __init__(s, *a, **k): pass
    def ehlo_or_helo_if_needed(s): pass
    def auth(s, *a): pass
    auth_plain = None
    def send_message(s, m):
        if AWARIA and AWARIA.pop(0): raise poczta.smtplib.SMTPRecipientsRefused({m["To"]: (550, b"no such user")})
        LISTY.append(email.message_from_bytes(m.as_bytes(), policy=email.policy.default)); return {}
    def quit(s): pass
poczta.smtplib.SMTP_SSL = Smtp
T = dt.datetime.fromisoformat; TERAZ = [T("2026-12-25T18:00")]; konf_ksef._teraz = lambda cfg: TERAZ[0]
cfg = konf_ksef.cfg_wczytaj(); czytaj = lambda n: json.load(open(os.path.join(D, n)))
def tik(t): TERAZ[0] = T(t); n = len(LISTY); rozsylka.sprawdz(konf_ksef, cfg); return LISTY[n:]
def pliki(m): return [a.get_filename() for a in m.iter_attachments()]
def rozsz(m): return sorted(n.rsplit(".", 1)[1] for n in pliki(m))
WZOR = os.path.join(KAT, "tests/faktury_fikcyjne"); WZORY = sorted(x for x in os.listdir(WZOR) if x.endswith(".xml")); NR = [0]
def faktura(dzien):
    NR[0] += 1; k = os.path.join(F, "ODEBRANE_ZAKUP", dzien[:4], dzien[:7], "XML"); os.makedirs(k, exist_ok=True)
    nr = f"9996731084-{dzien.replace('-', '')}-{NR[0]:012X}-AB"; shutil.copy(os.path.join(WZOR, WZORY[NR[0] % len(WZORY)]), os.path.join(k, f"{dzien}_F{NR[0]}_{nr}.xml")); return nr
def ma(m, *nry): return {n.rsplit("_", 1)[-1][:-4] for n in pliki(m) if not n.endswith(".xlsx")} == set(nry)
lista = lambda: A("stan")["stan"]["poczta"]["rozsylka"]["odbiorcy"]
def zapisz(**z): return A("rozsylka_zapisz", odbiorca={"adres": "biuro@example.com", "pdf": False, "xml": True, "csv": False, "godzina": "16:00", **z})
def nowy(**z): przed = {x["id"] for x in lista()}; r = zapisz(**z); return next(x["id"] for x in r["stan"]["poczta"]["rozsylka"]["odbiorcy"] if x["id"] not in przed) if r["ok"] else r
odb = lambda i: next(x for x in lista() if x["id"] == i)
def czysto(**auto):
    """Ustawienia zapisane tak, jak robiła to wersja 1i."""
    shutil.rmtree(D, ignore_errors=True); os.makedirs(D)
    json.dump({"adres": "ja@wp.pl", "login": "ja@wp.pl", "serwer": "smtp.wp.pl", "port": 465, "haslo": "Tajne-1", "odbiorcy": ["szef@example.com", "ksiegowa@example.com"], "od": "2026-12-01T10:00:00",
               "auto": {"kiedy": "nie", "godzina": "16:00", "dzien_tygodnia": 1, "dzien_miesiaca": 1, "co": "raport", "pdf": True, "xml": True, **auto}}, open(os.path.join(D, "poczta.json"), "w"))

lis, gru1, gru24 = faktura("2026-11-20"), faktura("2026-12-03"), faktura("2026-12-24")
# ------------------------------------------------ lista
A("poczta_zapisz", adres="ja@wp.pl", serwer="smtp.wp.pl", port=465, haslo="Tajne-1")
sprawdz("nowa skrzynka: pusta lista", lista() == [])
for n, z in {"raport od razu po odebraniu": dict(co="raport", kiedy="od_razu"), "nieznana zawartość": dict(co="x"), "zawartość innego typu": dict(co=["raport"]), "raport i faktury bez plików": dict(co="raport_faktury", kiedy="nie", xml=False)}.items():
    r = zapisz(**z); sprawdz(f"odrzucone: {n}", not r["ok"], r)
r1 = nowy(co="raport", kiedy="codziennie", xml=False); rf = nowy(co="raport_faktury", kiedy="codziennie", csv=True); f1 = nowy(co="faktury", kiedy="codziennie", godzina="17:00"); m1 = nowy(co="raport_faktury", kiedy="co_miesiac", adres="miesiac@example.com")
sprawdz("odbiorcy raportu w osobnym pliku, niewidoczni dla 1i", [x["id"] for x in czytaj("rozsylka.json")] == [f1] and {x["id"] for x in czytaj("odbiorcy_raportu.json")} == {r1, rf, m1} and oct(os.stat(os.path.join(D, "odbiorcy_raportu.json")).st_mode & 0o777) == "0o600")
sprawdz("nic nie wychodzi od razu", tik("2026-12-25T18:01") == [])
l = tik("2026-12-26T16:00"); sprawdz("sam raport oraz raport z fakturami od początku miesiąca, każdy w swoim pliku", len(l) == 2 and rozsz(l[0]) == ["xlsx"] and l[0]["Subject"] == "RAPORT KSeF 2026-12" and rozsz(l[1]) == ["csv", "csv", "xlsx", "xml", "xml"] and ma(l[1], gru1, gru24), [pliki(x) for x in l])
sprawdz("same faktury o swojej godzinie, stare nie idą", tik("2026-12-26T17:00") == [])
n1 = faktura("2026-12-26"); l = tik("2026-12-27T16:00"); sprawdz("następnego dnia tylko nowa faktura, raport znowu", len(l) == 2 and ma(l[1], n1) and l[1]["Subject"].startswith("RAPORT KSeF 2026-12 i FAKTURY z dnia 2026-12-27, godzina 16:00"), [pliki(x) for x in l])
l = tik("2026-12-27T17:00"); sprawdz("same faktury: tylko nowa", len(l) == 1 and ma(l[0], n1) and l[0]["Subject"].startswith("FAKTURY z dnia"), l)
sprawdz("okno: ostatnio i następny", (odb(rf)["wyslano"], odb(rf)["ile"], odb(rf)["nastepny"], odb(r1)["wyslano"]) == ("2026-12-27 16:00", 1, "2026-12-28 16:00", "2026-12-27 16:00"), odb(rf))
l = tik("2026-12-28T16:00"); sprawdz("bez nowych faktur wychodzi sam raport", [rozsz(x) for x in l] == [["xlsx"], ["xlsx"]], l)
AWARIA[:] = [True, False]; l = tik("2026-12-29T16:00"); s = odb(r1); sprawdz("awaria jednego nie zatrzymuje drugiego", len(l) == 1 and "550" in s["blad"] or "adresu" in s["blad"], s)
sprawdz("ponowienie po 15 min tylko do tego, który nie dostał", tik("2026-12-29T16:05") == [] and len(l := tik("2026-12-29T16:16")) == 1 and rozsz(l[0]) == ["xlsx"] and not odb(r1)["blad"])
A("rozsylka_usun", id=r1); A("rozsylka_usun", id=f1)
nowe = {faktura("2026-12-30") for _ in range(5)}; rozsylka.MAKS_FAKTUR = 2; AWARIA[:] = [False, True]; l = tik("2026-12-30T16:00"); b = len(l); l += tik("2026-12-30T16:20"); rozsylka.MAKS_FAKTUR = 200
wsz = [n for x in l for n in pliki(x)]; sprawdz("awaria w połowie: ponowienie wysyła resztę, raport raz", b == 1 and len(l) == 3 and sum(n.endswith(".xlsx") for n in wsz) == 1 and len(wsz) == len(set(wsz)) == 11, (b, wsz))
sty = faktura("2027-01-01"); l = {m["To"]: m for m in tik("2027-01-01T16:00")}
sprawdz("miesięczny: raport za grudzień i wszystkie faktury z grudnia", ma(l["miesiac@example.com"], gru1, gru24, n1, *nowe) and "RAPORT KSeF 2026-12" in l["miesiac@example.com"]["Subject"], pliki(l["miesiac@example.com"]))
sprawdz("1 stycznia faktura ze stycznia czeka na raport styczniowy", rozsz(l["biuro@example.com"]) == ["xlsx"] and ma(tik("2027-01-02T16:00")[0], sty))
# zmiana odbiorcy i wysłanie z ręki
A("rozsylka_usun", id=m1); st1 = faktura("2027-01-02"); r = zapisz(id=rf, co="faktury", kiedy="codziennie"); sprawdz("z raportu na same faktury: czekająca faktura nie ginie", odb(rf)["czeka"] == 1 and [x["id"] for x in czytaj("rozsylka.json")] == [rf] and ma(tik("2027-01-03T16:00")[0], st1), odb(rf))
zapisz(id=rf, co="raport", kiedy="nie"); sprawdz("na sam raport, ręcznie: nic nie czeka", odb(rf)["czeka"] == 0 and tik("2027-01-04T16:00") == [] and czytaj("rozsylka.json") == [])
n = len(LISTY); r = A("rozsylka_teraz", id=rf, nowe=False, okres="2026-11"); sprawdz("wyślij teraz: raport", r["ok"] and len(LISTY) == n + 1 and rozsz(LISTY[-1]) == ["xlsx"] and "2026-11" in LISTY[-1]["Subject"] and "raport" in r["info"], r)
zapisz(id=rf, co="raport_faktury", kiedy="nie"); r = A("rozsylka_teraz", id=rf, nowe=False, okres="2026-11"); sprawdz("wyślij teraz: raport i faktury z okresu", ma(LISTY[-1], lis) and "faktur: 1" in r["info"], r)
r = A("raport_email", okres="2026-11", co="raport"); sprawdz("przycisk Wyślij e-mailem: domyślnie osoby z raportem na liście", LISTY[-1]["To"] == "biuro@example.com", r)
# kopia .konf
kop, _ = konf_ksef.eksport_dane(cfg, "TajneHaslo123"); ids = [x["id"] for x in lista()]; A("poczta_usun"); sprawdz("usunięcie skrzynki zostawia listę, nic nie wychodzi", [x["id"] for x in lista()] == ids and tik("2027-01-05T16:00") == [])
shutil.rmtree(D); konf_ksef.importuj(cfg, konf_ksef.odszyfruj(kop, "TajneHaslo123"), True, True); sprawdz("kopia .konf na nowym komputerze", [(x["id"], x["co"]) for x in lista()] == [(rf, "raport_faktury")] and tik("2027-01-05T16:01") == [], lista())

# ------------------------------------------------ przejście z 1i
TERAZ[0] = T("2026-12-25T18:00")
czysto(); l = lista(); sprawdz("1i, automat wyłączony: ci sami ludzie, ręcznie", [(x["adres"], x["co"], x["kiedy"]) for x in l] == [("szef@example.com", "raport", "nie"), ("ksiegowa@example.com", "raport", "nie")], l)
sprawdz("przejście tylko raz", [x["id"] for x in lista()] == [x["id"] for x in l]); [A("rozsylka_usun", id=x["id"]) for x in l]; sprawdz("usunięci nie wracają", lista() == [])
czysto(); s = czytaj("poczta.json"); s["odbiorcy"] = ["ja@wp.pl"]; json.dump(s, open(os.path.join(D, "poczta.json"), "w")); sprawdz("1i, nic nieustawione: pusta lista", lista() == [])
czysto(kiedy="codziennie", co="raport_faktury", xml=False); json.dump({"zalatwiony": "2026-12-25T16:00:00", "wyslano": "2026-12-25 16:00", "blad": ""}, open(os.path.join(D, "poczta_stan.json"), "w"))
json.dump([{**{x: y for x, y in rozsylka.DOMYSLNE.items() if x != "co"}, "adres": "stary@example.com", "id": "0011aabb"}], open(os.path.join(D, "rozsylka.json"), "w"))
sprawdz("1i, termin już wysłany: nie idzie drugi raz", tik("2026-12-25T18:01") == [])
l = lista(); sprawdz("odbiorca faktur i odbiorcy raportu na jednej liście", [(x["adres"], x["co"], x["kiedy"], x["pdf"], x["xml"]) for x in l] == [("stary@example.com", "faktury", "od_razu", True, True)] + [(a, "raport_faktury", "codziennie", True, False) for a in ("szef@example.com", "ksiegowa@example.com")] and l[1]["wyslano"] == "2026-12-25 16:00", l)
now = faktura("2026-12-26"); l = tik("2026-12-26T16:00"); sprawdz("po przejściu: raport i tylko nowe faktury", sorted(m["To"] for m in l) == ["ksiegowa@example.com", "stary@example.com", "szef@example.com"] and all(now in str(pliki(m)) and gru24 not in str(pliki(m)) for m in l), [pliki(m) for m in l])
sprawdz("powrót do 1i: jej automat wie, że ten termin wyszedł", poczta.zalegly_termin(czytaj("poczta.json")["auto"], "2026-12-01", czytaj("poczta_stan.json"), T("2026-12-26T17:00")) is None and czytaj("poczta.json")["auto"]["kiedy"] == "codziennie" and [x["id"] for x in czytaj("rozsylka.json")] == ["0011aabb"])
czysto(kiedy="codziennie"); sprawdz("termin, który minął w czasie aktualizacji, nie ginie", len(tik("2026-12-27T16:03")) == 2)
czysto(kiedy="co_miesiac", co="faktury"); json.dump({"zalatwiony": "2026-12-01T16:00:00"}, open(os.path.join(D, "poczta_stan.json"), "w")); TERAZ[0] = T("2026-12-27T18:00")
l = lista(); sprawdz("1i, same faktury co miesiąc: grudzień jeszcze czeka, listopad nie", {x["co"] for x in l} == {"faktury"} and l[0]["czeka"] == NR[0] - 1 and tik("2026-12-27T18:01") == [], l)
sprawdz("same faktury są już tylko na jednej liście", czytaj("poczta.json")["auto"]["kiedy"] == "nie" and len(czytaj("rozsylka.json")) == 2 and czytaj("odbiorcy_raportu.json") == [])
# kopia .konf zrobiona w 1i
czysto(kiedy="co_tydzien", dzien_tygodnia=3); stara = {"format": konf_ksef.FORMAT, "ustawienia": {}, "firmy": [], "poczta": czytaj("poczta.json"), "rozsylka": []}
shutil.rmtree(D); os.makedirs(D); konf_ksef.importuj(cfg, stara, True, True); l = lista(); sprawdz("kopia .konf z wersji 1i: odbiorcy raportu na liście", [(x["adres"], x["co"], x["kiedy"], x["dzien_tygodnia"]) for x in l] == [(a, "raport", "co_tydzien", 3) for a in ("szef@example.com", "ksiegowa@example.com")], l)
print("\nWYNIK:", "wszystko OK" if ok else "są błędy"); sys.exit(not ok)
