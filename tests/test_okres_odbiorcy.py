"""Test okresu raportu ustawianego osobno u każdego odbiorcy: zakres raportu i faktur, spóźnione faktury, zmiana okresu, odbiorcy z wersji 2s."""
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

def okresy(l): return [m["Subject"].split("RAPORT KSeF ")[1].split(" i FAKTURY")[0] for m in l]
A("poczta_zapisz", adres="ja@wp.pl", serwer="smtp.wp.pl", port=465, haslo="Tajne-1")
paz, lis, g3, g20, g24 = (faktura(d) for d in ("2026-10-15", "2026-11-20", "2026-12-03", "2026-12-20", "2026-12-24"))
# ------------------------------------------------ odrzucone
for n, z in {"nieznany okres": dict(okres="x"), "okres innego typu": dict(okres=["dzis"]), "od–do bez dat": dict(okres="dni"), "od–do odwrotnie": dict(okres="dni", okres_od="2026-12-10", okres_do="2026-12-01"),
             "nieistniejący dzień": dict(okres="dni", okres_od="2026-02-01", okres_do="2026-02-30"), "data z dopiskiem": dict(okres="dni", okres_od="2026-12-01", okres_do="2026-12-02/../x")}.items():
    r = zapisz(co="raport", kiedy="codziennie", **z); sprawdz(f"odrzucone: {n}", not r["ok"] and "błąd" not in r["blad"].lower() and not lista(), r)
# ------------------------------------------------ każdy odbiorca swój okres w tym samym terminie
ZAKRES = {"biezacy": "2026-12", "poprzedni": "2026-11", "dzis": "2026-12-26 do 2026-12-26", "wczoraj": "2026-12-25 do 2026-12-25", "7": "2026-12-19 do 2026-12-25", "rok": "2026", "wszystko": "wszystkie dane", "dni": "2026-10-01 do 2026-11-30"}
for o in ZAKRES: r = zapisz(adres=f"{o}@example.com", co="raport", kiedy="codziennie", okres=o, okres_od="2026-10-01", okres_do="2026-11-30")
sprawdz("okno mówi, za jaki okres będzie pierwszy raport", "2026-12-26 16:00, okres raportu: 2026-10-01 do 2026-11-30." in r["info"], r["info"])
l = tik("2026-12-26T16:00"); sprawdz("osiem okresów naraz", {m["To"].split("@")[0]: okresy([m])[0] for m in l} == ZAKRES, [(m["To"], m["Subject"]) for m in l])
sprawdz("daty od–do zapisane tylko przy stałym okresie", all(bool(x["okres_od"]) == (x["okres"] == "dni") for x in lista()))
sprawdz("okno: okres następnego raportu i okres na dziś", all((x["nastepny_okres"], x["okres_teraz"])[i] == w for x in lista() if x["okres"] == "wczoraj" for i, w in enumerate(("2026-12-26..2026-12-26", "2026-12-25..2026-12-25"))))
n = len(LISTY); i = next(x["id"] for x in lista() if x["okres"] == "7"); A("rozsylka_teraz", id=i, okres_odbiorcy=True); A("rozsylka_teraz", id=i, okres="2026-11")
sprawdz("wyślij teraz: okres odbiorcy albo wybrany", okresy(LISTY[n:]) == ["2026-12-19 do 2026-12-25", "2026-11"], okresy(LISTY[n:]))
def reszta(): [A("rozsylka_usun", id=x["id"]) for x in lista()]
# ------------------------------------------------ spóźniona faktura
import ksef.rozsylka as RR; ODB = [""]; RR.ostatni_odbior = lambda k, c: ODB[0]
reszta(); TERAZ[0] = T("2026-12-26T17:00")
for o in ("dzis", "dni", "wszystko"): zapisz(adres=f"{o}@example.com", co="raport", kiedy="codziennie", okres=o, okres_od="2026-12-01", okres_do="2026-12-27")
tik("2026-12-27T16:00"); faktura("2026-12-27"); l = tik("2026-12-28T16:00")
sprawdz("faktura po raporcie z dnia: dodatkowy raport, stały okres i wszystko bez dodatkowego", sorted((m["To"].split("@")[0], okresy([m])[0]) for m in l) == [("dni", "2026-12-01 do 2026-12-27"), ("dzis", "2026-12-27 do 2026-12-27"), ("dzis", "2026-12-28 do 2026-12-28"), ("wszystko", "wszystkie dane")], [(m["To"], m["Subject"]) for m in l])
sprawdz("dodatkowy raport tylko raz", len(tik("2026-12-29T16:00")) == 3)
faktura("2026-12-26"); ODB[0] = "2026-12-29T16:30"; l = tik("2026-12-29T16:31"); sprawdz("między terminami stały okres nie wysyła nic", "dni@example.com" not in [m["To"] for m in l], okresy(l)); ODB[0] = ""
# ------------------------------------------------ raport co tydzień z jednego dnia: inne dni go nie dotyczą
reszta(); TERAZ[0] = T("2027-01-04T17:00"); rf = nowy(co="raport_faktury", kiedy="co_tydzien", dzien_tygodnia=1, okres="wczoraj")        # poniedziałek
sr, nd = faktura("2027-01-06"), faktura("2027-01-10"); l = tik("2027-01-11T16:00")
sprawdz("co tydzień, poprzedni dzień: jeden raport i faktury tylko z tego dnia", okresy(l) == ["2027-01-10 do 2027-01-10"] and ma(l[0], nd) and odb(rf)["czeka"] == 0, [(m["Subject"], pliki(m)) for m in l])
sb = faktura("2027-01-13"); r = zapisz(id=rf, co="raport_faktury", kiedy="codziennie", okres="biezacy"); l = tik("2027-01-14T16:00")
sprawdz("dłuższy okres: starsze faktury nie idą same", r["ok"] and okresy(l) == ["2027-01"] and rozsz(l[0]) == ["xlsx"], [(m["Subject"], pliki(m)) for m in l])
n1 = faktura("2027-01-14"); l = tik("2027-01-15T16:00"); sprawdz("a następna nowa już tak", len(l) == 1 and ma(l[0], n1), [pliki(m) for m in l])
n2 = faktura("2027-01-15"); zapisz(id=rf, co="raport_faktury", kiedy="codziennie", okres="7"); l = tik("2027-01-16T16:00"); sprawdz("zmiana okresu nie gubi faktury, która czekała", len(l) == 1 and ma(l[0], n2), [(m["Subject"], pliki(m)) for m in l])
# ------------------------------------------------ nowy odbiorca raportu i faktur: faktury od początku swojego okresu
reszta(); d = nowy(co="raport_faktury", kiedy="codziennie", okres="dni", okres_od="2026-10-01", okres_do="2026-11-30"); w = nowy(co="raport_faktury", kiedy="codziennie", okres="wszystko", adres="w@example.com")
sprawdz("czekają tylko faktury z okresu", odb(d)["czeka"] == 2 and odb(w)["czeka"] == NR[0], (odb(d)["czeka"], odb(w)["czeka"]))
l = {m["To"]: m for m in tik("2027-01-17T16:00")}; sprawdz("od–do: raport i faktury z tych dni; wszystko: całe archiwum", ma(l["biuro@example.com"], paz, lis) and any("faktury_" in x for x in pliki(l["w@example.com"])) and odb(w)["ile"] == NR[0], [pliki(m) for m in l.values()])
faktura("2027-01-17"); l = tik("2027-01-18T16:00"); sprawdz("nowa faktura spoza okresu od–do nie idzie i nie czeka", {m["To"]: rozsz(m) for m in l} == {"biuro@example.com": ["xlsx"], "w@example.com": ["xlsx", "xml"]} and odb(d)["czeka"] == 0)
# ------------------------------------------------ kopia .konf i odbiorcy z wersji 2s
kop, _ = konf_ksef.eksport_dane(cfg, "TajneHaslo123"); shutil.rmtree(D); konf_ksef.importuj(cfg, konf_ksef.odszyfruj(kop, "TajneHaslo123"), True, True)
sprawdz("kopia .konf zachowuje okresy", [(x["okres"], x["okres_od"], x["okres_do"]) for x in lista()] == [("dni", "2026-10-01", "2026-11-30"), ("wszystko", "", "")], lista())
reszta(); [nowy(co="raport", kiedy=k, dzien_tygodnia=5) for k in ("codziennie", "co_tydzien", "co_miesiac", "nie")]
p = os.path.join(D, "odbiorcy_raportu.json"); stare = [{x: y for x, y in o.items() if not x.startswith("okres")} for o in czytaj("odbiorcy_raportu.json")]; json.dump(stare, open(p, "w"))
sprawdz("odbiorcy z 2s: okres jak dotąd", [x["okres"] for x in lista()] == ["biezacy", "biezacy", "poprzedni", "biezacy"], lista())
l = tik("2027-02-01T16:00"); sprawdz("z 2s, 1. dnia miesiąca: codzienny i miesięczny za styczeń, bez dodatkowych", okresy(l) == ["2027-01"] * 2 + ["2027-01"], [(m["To"], m["Subject"]) for m in l])
print("\nWYNIK:", "wszystko OK" if ok else "są błędy"); sys.exit(not ok)
