"""Test wysyłania faktur e-mailem do odbiorców: atrapa KSeF i lokalny serwer SMTP (TLS), nic nie wychodzi na zewnątrz."""
import datetime as dt, glob, io, json, os, sys, tempfile, threading, zipfile, email, email.policy
os.environ["KONF_KSEF_TEST"] = "1"; os.environ["KSEF_WYKAZ_URL"] = "http://127.0.0.1:9"
KAT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, KAT)
tmp = tempfile.mkdtemp()
import atrapa_ksef, ksef, ksef_app, konf_ksef
from ksef import csv_faktura, okno, poczta, rozsylka, nip as nipmod
atrapa_ksef.start(8773); ksef.ENVIRONMENTS["test"] = ksef_app.ENVIRONMENTS["test"] = "http://127.0.0.1:8773/v2"
P, D, F = (os.path.join(tmp, x) for x in ("c.json", "dane", "f"))
json.dump({"katalog_danych": D, "srodowisko": "test", "katalog_odebrane": F}, open(P, "w"))
konf_ksef.KONFIG = P; STAN = ["działa"]; konf_ksef.usluga = lambda a="status": STAN[0] if a == "status" else "OK"
ok = True
def sprawdz(n, w, info=""):
    global ok; ok &= bool(w); print(f"[{'OK' if w else 'BŁĄD'}] {n} {'' if w else info}")
def A(akcja, **kw): return okno.obsluz(konf_ksef, {"akcja": akcja, **kw})

# SMTP: prawdziwe składanie wiadomości w poczta.wyslij, podmienione tylko gniazdo (samą wysyłkę TLS sprawdza test_poczta.py)
LISTY, ODMOWA = [], set()
class Smtp:
    esmtp_features = {"auth": "PLAIN"}
    def __init__(s, *a, **k): pass
    def ehlo_or_helo_if_needed(s): pass
    def auth(s, *a): pass
    auth_plain = None
    def send_message(s, m):
        if m["To"] in ODMOWA: raise poczta.smtplib.SMTPRecipientsRefused({m["To"]: (550, b"no such user")})
        LISTY.append(email.message_from_bytes(m.as_bytes(), policy=email.policy.default)); return {}
    def quit(s): pass
poczta.smtplib.SMTP_SSL = Smtp
Z = lambda m: {a.get_filename(): a.get_content() for a in m.iter_attachments()}
rozsz = lambda m: sorted(n.rsplit(".", 1)[1] for n in Z(m))

TERAZ = [dt.datetime.now().replace(hour=12, minute=0, second=0, microsecond=0)]; konf_ksef._teraz = lambda cfg: TERAZ[0]
def tik(**d): TERAZ[0] += dt.timedelta(**d); n = len(LISTY); rozsylka.sprawdz(konf_ksef, konf_ksef.cfg_wczytaj()); return LISTY[n:]
a, b, c = (nipmod.losowy_nip() for _ in range(3))       # a, c: dostawcy; b: nasza firma
A("firma_zapisz", nowa=True, nip=b, nazwa="Beta", adres1="ul. Prosta 1", adres2="00-001 Warszawa", cert_testowy=True); A("token_generuj", nip=b)
ALFA = {"nip": a, "nazwa": "Alfa", "adres1": "ul. Prosta 1", "adres2": "00-001 Warszawa"}
cfg = konf_ksef.cfg_wczytaj()
def faktura(od=ALFA, odbierz=True):
    atrapa_ksef.dodaj(od, b, cena="1059.97")
    if odbierz: ksef_app.odbierz(cfg, b)
O = dict(adres="ksiegowa@example.com", pdf=True, xml=True, csv=True, odebrane=True, kiedy="od_razu")
def zapisz(**z): return A("rozsylka_zapisz", odbiorca={**O, **z})
def odb(ident): return next(x for x in A("stan")["stan"]["poczta"]["rozsylka"]["odbiorcy"] if x["id"] == ident)
def nowy(**z): r = zapisz(**z); return r["stan"]["poczta"]["rozsylka"]["odbiorcy"][-1]["id"] if r["ok"] else r

sprawdz("bez skrzynki: czytelny błąd", "Najpierw ustaw" in zapisz()["blad"])
A("poczta_zapisz", adres="ja@wp.pl", serwer="smtp.wp.pl", port=465, odbiorcy="ja@wp.pl", haslo="Tajne-1")
for n, z in {"adres": {"adres": "x"}, "dwa adresy": {"adres": "a@b.pl, c@d.pl"}, "nagłówek": {"adres": "a@b.pl\nBcc: x@y.pl"}, "bez plików": dict(pdf=False, xml=False, csv=False),
             "kiedy": {"kiedy": "x"}, "godzina": {"godzina": "25:00"}, "nieznane id": {"id": "deadbeef"}}.items():
    r = zapisz(**z); sprawdz(f"odrzucone: {n}", not r["ok"], r)

faktura()                                                      # sprzed dodania odbiorcy
k1 = nowy(); sprawdz("stare faktury nie idą same", tik(minutes=1) == [] and odb(k1)["czeka"] == 0)
sprawdz("plik odbiorców i stanu 600", all(oct(os.stat(os.path.join(D, x)).st_mode & 0o777) == "0o600" for x in (rozsylka.PLIK, rozsylka.PLIK_STANU)))
faktura(); l = tik(minutes=1)
sprawdz("po odebraniu: jeden e-mail, PDF+XML+CSV, tylko zakup", len(l) == 1 and rozsz(l[0]) == ["csv", "pdf", "xml"] and l[0]["To"] == "ksiegowa@example.com", l)
z = Z(l[0]); px = next(n for n in z if n.endswith(".xml")); plik = lambda n, r: open(glob.glob(os.path.join(F, "ODEBRANE_ZAKUP/*/*", r, n))[0], "rb").read()
sprawdz("załączniki identyczne z archiwum", all(v == plik(n, n.rsplit(".", 1)[1].upper()) for n, v in z.items()))
sprawdz("temat i treść", l[0]["Subject"] == f"FAKTURY z dnia {TERAZ[0]:%Y-%m-%d}, godzina {TERAZ[0]:%H:%M}" and l[0].get_body().get_content() == f"{dt.date.today()}, od: Alfa, 1 303,76 PLN\n\nŚrodowisko KSeF: test\n", (l[0]["Subject"], l[0].get_body().get_content()))
sprawdz("drugi raz nie idzie", tik(minutes=1) == [] and tik(days=3) == [] and odb(k1)["ile"] == 1)

# zmiana plików nie wysyła hurtem starych
zapisz(id=k1, pdf=False, xml=False); sprawdz("zmiana plików: stare faktury nie idą drugi raz", tik(minutes=1) == [])
faktura(); l = tik(minutes=1); sprawdz("tylko CSV", len(l) == 1 and rozsz(l[0]) == ["csv"], l)
zapisz(id=k1, csv=False)

# awaria poczty
ODMOWA.add(O["adres"]); faktura(); n0 = tik(minutes=1); s = odb(k1)
sprawdz("błąd widoczny, faktura czeka", n0 == [] and "nie przyjął adresu" in s["blad"] and s["czeka"] == 1, s)
k2 = nowy(adres="drugi@example.com", kiedy="nie"); ODMOWA.clear()
sprawdz("ponowienie po 15 min, nie wcześniej", tik(minutes=5) == [] and len(tik(minutes=11)) == 1 and not odb(k1)["blad"])
ODMOWA.add(O["adres"]); faktura(); [tik(minutes=16) for _ in range(6)]; ODMOWA.clear()
sprawdz("po 5 próbach rzadziej, nic nie ginie", tik(minutes=20) == [] and len(tik(hours=6)) == 1)
A("poczta_zapisz", adres="ja@wp.pl", serwer="smtp.wp.pl", port=465, odbiorcy="ja@wp.pl", haslo="Tajne-1")

# ręcznie
sprawdz("tylko ręcznie: czeka", odb(k2)["czeka"] == 1, odb(k2))
m = konf_ksef._teraz(cfg); n = len(LISTY); r = A("rozsylka_teraz", id=k2, nowe=True); sprawdz("wyślij teraz: tylko nowe", r["ok"] and len(LISTY) == n + 1 and "faktur: 1" in r["info"], r)
r = A("rozsylka_teraz", id=k2, nowe=True); sprawdz("wyślij teraz: nic nowego", "ostrzezenie" in r and len(LISTY) == n + 1, r)
mies = f"{dt.datetime.now(dt.timezone.utc):%Y-%m}"; r = A("rozsylka_teraz", id=k2, nowe=False, okres=mies); ile = len(glob.glob(os.path.join(F, "ODEBRANE_ZAKUP/*/*/XML/*.xml")))
sprawdz("wyślij teraz: cały okres, także wysłane", f"faktur: {ile}." in r.get("info", ""), (r.get("info"), ile))
sprawdz("wyślij teraz: pusty okres", "ostrzezenie" in A("rozsylka_teraz", id=k2, nowe=False, okres="2020-01") and not A("rozsylka_teraz", id="x", nowe=True)["ok"])
ODMOWA.add("drugi@example.com"); r = A("rozsylka_teraz", id=k2, nowe=False, okres=mies); ODMOWA.clear(); sprawdz("wyślij teraz: błąd poczty w oknie", not r["ok"] and "adresu" in r["blad"], r)
faktura(); tik(minutes=1); r = zapisz(id=k2, adres="drugi@example.com", kiedy="od_razu"); sprawdz("z ręcznego na automat: zaległe nie idą hurtem", tik(minutes=1) == [] and r["ok"], r)

# harmonogram: środa 14:00, następny tydzień
A("rozsylka_usun", id=k1); A("rozsylka_usun", id=k2); sprawdz("usunięci", A("stan")["stan"]["poczta"]["rozsylka"]["odbiorcy"] == [] and json.load(open(os.path.join(D, rozsylka.PLIK_STANU))) == {})
k3 = nowy(kiedy="codziennie", godzina="14:00", xml=False, csv=False); TERAZ[0] = TERAZ[0].replace(hour=13, minute=0) + dt.timedelta(days=1); tik()
faktura(); faktura(); sprawdz("harmonogram: przed godziną nic", tik(minutes=59) == [] and odb(k3)["czeka"] == 2)
l = tik(minutes=1); sprawdz("harmonogram: o godzinie wszystko w jednym", len(l) == 1 and rozsz(l[0]) == ["pdf", "pdf"], l)
faktura(); sprawdz("harmonogram: następna dopiero jutro", tik(hours=2) == [] and len(tik(hours=22)) == 1)
sprawdz("harmonogram: nic nowego, więc bez e-maila", tik(days=1) == [] and tik(days=1) == [])

# ZIP, podział, PDF z błędem
A("rozsylka_usun", id=k3); k5 = nowy(csv=False)
for _ in range(11): faktura(odbierz=False)
ksef_app.odbierz(cfg, b)
l = tik(minutes=1); zp = zipfile.ZipFile(io.BytesIO(list(Z(l[0]).values())[0])).namelist() if len(l) == 1 else []
sprawdz("11 faktur: jeden ZIP z folderami PDF i XML", list(Z(l[0])) == ["faktury_11.zip"] and len(zp) == 22 and {x.rsplit("/", 1)[0] for x in zp} == {"odebrane/PDF", "odebrane/XML"}, (l, zp))
rozsylka.MAKS_FAKTUR = 4; n = len(LISTY); r = A("rozsylka_teraz", id=k5, nowe=False, okres=mies); sprawdz("duża wysyłka podzielona na kilka e-maili", len(LISTY) - n > 3 and r["ok"] and LISTY[-1]["Subject"].endswith(f"część {len(LISTY) - n}"), r); rozsylka.MAKS_FAKTUR = 200
zapisz(id=k5, xml=False, csv=False); faktura(); ost = max(glob.glob(os.path.join(F, "ODEBRANE_ZAKUP/*/*/PDF/*.pdf")), key=os.path.getmtime); os.remove(ost)
stary, rozsylka.pdf.generuj_pdf = rozsylka.pdf.generuj_pdf, lambda *a: 1 / 0; l = tik(minutes=1); rozsylka.pdf.generuj_pdf = stary
sprawdz("PDF się nie tworzy: idzie XML z wyjaśnieniem", rozsz(l[0]) == ["xml"] and "nie udało się utworzyć PDF" in l[0].get_body().get_content(), l)

# trwa odbiór: czekamy; kopia .konf; stare dane
faktura(); cfg2 = konf_ksef.cfg_wczytaj()
with rozsylka._blokada(konf_ksef, cfg2, ".blokada"): w = tik(minutes=1)
sprawdz("w trakcie odbioru nic nie wychodzi, potem tak", w == [] and len(tik(minutes=1)) == 1)
kop, _ = konf_ksef.eksport_dane(cfg2, "TajneHaslo123"); przed = {x["id"] for x in rozsylka.odbiorcy(konf_ksef, cfg2)}; A("rozsylka_usun", id=k5)
konf_ksef.importuj(cfg2, konf_ksef.odszyfruj(kop, "TajneHaslo123"), True, True)
sprawdz("kopia .konf niesie odbiorców, bez hurtowej wysyłki", {x["id"] for x in rozsylka.odbiorcy(konf_ksef, cfg2)} == przed and tik(minutes=1) == [])
STAN[0] = "zatrzymana"; sprawdz("ostrzeżenie, gdy usługa nie działa", "ostrzezenie" in zapisz(id=k5)); STAN[0] = "działa"
A("poczta_usun"); faktura(); sprawdz("bez skrzynki: cisza, bez błędu", tik(minutes=1) == [] and A("stan")["ok"])
# pętla usługi naprawdę woła wysyłanie
wolane = threading.Event(); rozsylka.sprawdz = lambda k, c: wolane.set(); cfg3 = {**cfg, "harmonogram": {"odbior": []}}
threading.Thread(target=ksef_app.harmonogram, args=(cfg3, b), daemon=True).start(); sprawdz("usługa sprawdza odbiorców", wolane.wait(10))
sprawdz("z KSeF tylko odbiór", not [x for x in atrapa_ksef.ST["zapytania"] if "sessions" in x[1]])
print("\nWYNIK:", "wszystko OK" if ok else "są błędy"); sys.exit(not ok)
