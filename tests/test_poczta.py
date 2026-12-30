"""Test wysyłki raportu e-mailem: lokalny serwer SMTP (TLS i STARTTLS) z własnym certyfikatem, nic nie wychodzi na zewnątrz."""
import base64, datetime as dt, email, email.policy, io, json, os, socket, ssl, subprocess, sys, tempfile, threading, time
os.environ["KONF_KSEF_TEST"] = "1"; os.environ["KSEF_WYKAZ_URL"] = "http://127.0.0.1:9"
KAT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, KAT)
tmp = tempfile.mkdtemp(); PEM, CA = os.path.join(tmp, "s.pem"), os.path.join(tmp, "ca.pem")


def certyfikaty():
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization as se
    from cryptography.hazmat.primitives.asymmetric import ec
    n = lambda s: x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, s)]); t = dt.datetime.now(dt.timezone.utc)
    def cert(kto, klucz, kto_ca, klucz_ca, ca):
        b = (x509.CertificateBuilder().subject_name(n(kto)).issuer_name(n(kto_ca)).public_key(klucz.public_key()).serial_number(x509.random_serial_number())
             .not_valid_before(t - dt.timedelta(1)).not_valid_after(t + dt.timedelta(9)).add_extension(x509.BasicConstraints(ca, None), True)
             .add_extension(x509.SubjectKeyIdentifier.from_public_key(klucz.public_key()), False)
             .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(klucz_ca.public_key()), False))
        b = b.add_extension(x509.KeyUsage(False, False, False, False, False, True, True, False, False), True) if ca else b.add_extension(x509.SubjectAlternativeName([x509.DNSName("localhost")]), False)
        return b.sign(klucz_ca, hashes.SHA256()).public_bytes(se.Encoding.PEM)
    kc, ks = ec.generate_private_key(ec.SECP256R1()), ec.generate_private_key(ec.SECP256R1())
    open(CA, "wb").write(cert("Test CA", kc, "Test CA", kc, True))
    open(PEM, "wb").write(ks.private_bytes(se.Encoding.PEM, se.PrivateFormat.PKCS8, se.NoEncryption()) + cert("localhost", ks, "Test CA", kc, False))


HASLO, LISTY, JAWNE = "Tajne-Haslo-9", [], []


class Serwer:
    """tryb: tls | starttls | jawny; odmowa: rcpt | data | auth2 (jak Gmail: 535, a przy drugiej próbie rozłącza) | auth1 (rozłącza od razu) | list (rozłącza po zalogowaniu)"""
    def __init__(s, tryb, odmowa=None):
        s.tryb, s.odmowa, s.g = tryb, odmowa, socket.create_server(("127.0.0.1", 0)); s.port = s.g.getsockname()[1]
        s.ctx = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH); s.ctx.load_cert_chain(PEM)
        threading.Thread(target=s.petla, daemon=True).start()

    def petla(s):
        while True:
            c, _ = s.g.accept(); threading.Thread(target=s.obsluz, args=(c,), daemon=True).start()

    def obsluz(s, c):
        try:
            tls = s.tryb == "tls"; prob = 0; M = "250 AUTH LOGIN PLAIN" if s.odmowa in ("auth1", "auth2") else "250 AUTH PLAIN"
            if tls: c = s.ctx.wrap_socket(c, server_side=True)
            f = c.makefile("rwb"); pisz = lambda t: (f.write(t.encode() + b"\r\n"), f.flush()); pisz("220 test"); rcpt = []
            while l := f.readline():
                k = l.decode().strip(); K = k.upper()
                if not tls: JAWNE.append(k)
                if K.startswith("EHLO"): pisz("250-test"); pisz(M if tls else "250 STARTTLS" if s.tryb == "starttls" else "250 AUTH PLAIN")
                elif K == "STARTTLS": pisz("220 ok"); c = s.ctx.wrap_socket(c, server_side=True); f = c.makefile("rwb"); tls = True
                elif K.startswith("AUTH") and s.odmowa in ("auth1", "auth2"):
                    prob += 1
                    if prob == 2 or s.odmowa == "auth1": c.close(); f.close(); return
                    pisz(f"535 5.7.8 Username and Password not accepted {HASLO}")
                elif K.startswith("MAIL") and s.odmowa == "list": c.close(); f.close(); return
                elif K.startswith("AUTH"): pisz("235 ok" if base64.b64decode(k.split()[2]).decode().split("\0")[2] == HASLO else f"535 bad credentials {HASLO}x")
                elif K.startswith("RCPT"): rcpt.append(k); pisz("550 no such user" if s.odmowa == "rcpt" else "250 ok")
                elif K == "DATA":
                    pisz("354 go"); d = b""
                    for w in f:
                        if w == b".\r\n": break
                        d += w[1:] if w.startswith(b"..") else w
                    if s.odmowa == "data": pisz("554 spam")
                    else: LISTY.append(email.message_from_bytes(d, policy=email.policy.default)); pisz("250 ok")
                elif K == "QUIT": pisz("221 bye"); return
                else: pisz("250 ok")
        except (OSError, ssl.SSLError): pass


certyfikaty(); os.environ["SSL_CERT_FILE"] = CA
import ksef_app, konf_ksef, smtplib
from ksef import okno, poczta
from openpyxl import load_workbook
P = os.path.join(tmp, "c.json"); D = os.path.join(tmp, "dane")
json.dump({"katalog_danych": D, "srodowisko": "test", "katalog_odebrane": os.path.join(tmp, "f")}, open(P, "w"))
konf_ksef.KONFIG = P; konf_ksef.usluga = lambda a="status": "działa" if a == "status" else "OK"
ok = True
def sprawdz(n, w, info=""):
    global ok; ok &= bool(w); print(f"[{'OK' if w else 'BŁĄD'}] {n} {'' if w else info}")
def A(akcja, **kw): return okno.obsluz(konf_ksef, {"akcja": akcja, **kw})
# port 465 na sztywno oznacza TLS od początku; w teście lokalny port TLS podstawiamy pod 465
TLS, STLS, JAWNY = Serwer("tls"), Serwer("starttls"), Serwer("jawny")
_SSL = smtplib.SMTP_SSL; CEL = [TLS]
smtplib.SMTP_SSL = lambda h, p, **k: _SSL(h, CEL[0].port, **k)
U = dict(adres="ja@wp.pl", serwer="localhost", port=465, haslo=HASLO)

sprawdz("bez skrzynki: czytelny błąd", "Najpierw ustaw" in A("raport_email")["blad"])
r = A("poczta_zapisz", probna=True, **U); sprawdz("zapis i wiadomość próbna (465)", r["ok"] and "info" in r and len(LISTY) == 1, r)
sprawdz("hasło nie wraca do okna", HASLO not in json.dumps(r), r)
sprawdz("poczta.json 600", oct(os.stat(os.path.join(D, "poczta.json")).st_mode & 0o777) == "0o600")
sprawdz("hasła nie ma w config.json ani w eksporcie JSON", HASLO not in open(P).read() and HASLO not in json.dumps(konf_ksef.ustawienia_dane(konf_ksef.cfg_wczytaj())))
r = A("raport_email", okres="2026-12"); m = LISTY[-1]; z = next(m.iter_attachments())
sprawdz("raport wysłany z załącznikiem Excel", r["ok"] and m["Subject"] == "RAPORT KSeF 2026-12" and z.get_filename().endswith(".xlsx") and load_workbook(io.BytesIO(z.get_content())).sheetnames == ["Zestawienie", "Anty-scam"], r)
sprawdz("treść po polsku", "Środowisko KSeF: test" in m.get_body().get_content(), m)
sprawdz("bez listy odbiorców: na adres skrzynki", m["To"] == "ja@wp.pl"); A("raport_email", okres="2026-12", odbiorcy="a@example.com; b@example.com"); sprawdz("adresy wpisane w oknie", LISTY[-1]["To"] == "a@example.com, b@example.com", LISTY[-1]["To"])
n = len(LISTY); sprawdz("złe adresy odrzucone", not any(A("raport_email", okres="2026-12", odbiorcy=x)["ok"] for x in ("a@b", "", "a@example.com\nBcc: x", ",".join(f"a{i}@example.com" for i in range(11)))) and len(LISTY) == n)
sprawdz("raport: zły okres", not A("raport_email", okres="../x")["ok"])

U2 = {**U, "haslo": ""}
sprawdz("puste hasło = bez zmian", A("poczta_zapisz", **U2)["ok"])
r = A("poczta_zapisz", **{**U2, "port": 587}); sprawdz("zmiana samego portu nie wymaga hasła", r["ok"] and r["stan"]["poczta"]["ustawienia"]["port"] == 587, r); A("poczta_zapisz", **U2)
sprawdz("inny serwer wymaga hasła", "jeszcze raz" in A("poczta_zapisz", **{**U2, "serwer": "obcy.example.com"})["blad"])
for n, zm in {"adres": {"adres": "ja"}, "wstrzyknięcie nagłówka": {"adres": "ja@wp.pl\nBcc: x@y.pl"}, "serwer": {"serwer": "a b"}, "port": {"port": 0}, "port 25": {"port": 25}, "polskie litery w haśle": {"haslo": "żółw-haslo"}}.items():
    r = A("poczta_zapisz", **{**U, **zm}); sprawdz(f"odrzucone: {n}", not r["ok"], r)

r = A("poczta_zapisz", probna=True, **{**U, "port": STLS.port}); sprawdz("STARTTLS", "info" in r, r)
sprawdz("STARTTLS: przed szyfrowaniem nic poza EHLO", not any(x.upper().startswith(("AUTH", "MAIL")) for x in JAWNE), JAWNE)
JAWNE.clear(); r = A("poczta_zapisz", probna=True, **{**U, "port": JAWNY.port})
sprawdz("bez szyfrowania: nic nie wysłano", "ostrzezenie" in r and "szyfrowan" in r["ostrzezenie"] and not any(x.upper().startswith(("AUTH", "MAIL")) for x in JAWNE), (r, JAWNE))
r = A("poczta_zapisz", probna=True, **{**U, "haslo": "zle"}); sprawdz("złe hasło: opis", "login albo hasło" in r["ostrzezenie"], r)
r = A("poczta_zapisz", probna=True, **{**U, "haslo": HASLO + "x"}); sprawdz("hasło wycięte z odpowiedzi serwera", HASLO not in json.dumps(r) and "***" in r["ostrzezenie"], r)
r = A("poczta_zapisz", probna=True, **{**U, "serwer": "127.0.0.1"}); sprawdz("certyfikat na inną nazwę odrzucony", "Certyfikat" in r["ostrzezenie"], r)
os.environ["SSL_CERT_FILE"] = "/dev/null"; r = A("poczta_zapisz", probna=True, **U); os.environ["SSL_CERT_FILE"] = CA; sprawdz("nieznany urząd certyfikacji odrzucony", "Certyfikat" in r["ostrzezenie"], r)
r = A("poczta_zapisz", probna=True, **{**U, "serwer": "nie-ma.invalid", "port": 587}); sprawdz("brak serwera: opis", "Nie znaleziono" in r["ostrzezenie"], r)
for o, t in (("rcpt", "odbiorcy"), ("data", "554 spam")):
    CEL[0] = Serwer("tls", o); r = A("poczta_zapisz", probna=True, **U); sprawdz(f"serwer odmawia ({o})", t in r["ostrzezenie"], r)
for o, t, nie in (("auth2", "login albo hasło", "Sprawdź port"), ("auth1", "w czasie logowania", "Sprawdź port"), ("list", "po zalogowaniu", "hasł")):
    CEL[0] = Serwer("tls", o); r = A("poczta_zapisz", probna=True, **U); w = r["ostrzezenie"].split("nie wyszła. ")[1]
    sprawdz(f"serwer rozłącza ({o})", t in w and nie not in w and HASLO not in w, r)
CEL[0] = Serwer("tls", "auth2"); r = A("poczta_zapisz", probna=True, **U); sprawdz("rozłączenie: jest odpowiedź serwera z pierwszej próby", "535 5.7.8" in r["ostrzezenie"], r)
CEL[0] = TLS

# Gmail: tylko hasło do aplikacji (16 liter), Google pokazuje je z odstępami
G = {**U, "adres": "ja@gmail.com", "serwer": "smtp.gmail.com"}
r = A("poczta_zapisz", **G); sprawdz("Gmail: zwykłe hasło odrzucone, z wyjaśnieniem", not r["ok"] and "hasło do aplikacji" in r["blad"], r)
r = A("poczta_zapisz", **{**G, "haslo": "abcd efgh\u00a0ijkl mnop "}); sprawdz("Gmail: hasło do aplikacji z odstępami", r["ok"] and json.load(open(os.path.join(D, "poczta.json")))["haslo"] == "abcdefghijklmnop", r)
sprawdz("Gmail: port można zmienić na 587 bez kłopotu", A("poczta_zapisz", **{**G, "port": 587, "haslo": "abcdefghijklmnop"})["ok"])
s = json.load(open(os.path.join(D, "poczta.json"))); s["haslo"] = HASLO; json.dump(s, open(os.path.join(D, "poczta.json"), "w"))
r = A("poczta_zapisz", **{**G, "port": 587, "haslo": ""}); sprawdz("Gmail: zapisane wcześniej zwykłe hasło wykryte", not r["ok"] and "hasło do aplikacji" in r["blad"], r)
sprawdz("inne poczty: hasło bez zmian", A("poczta_zapisz", **U)["ok"] and json.load(open(os.path.join(D, "poczta.json")))["haslo"] == HASLO)

# automat
T = dt.datetime.fromisoformat; a = lambda **k: poczta.sprawdz_auto(k)
sprawdz("na początku brak odbiorców", A("stan")["stan"]["poczta"]["rozsylka"]["odbiorcy"] == [] and poczta.nastepny_termin(a(), T("2026-12-22T10:00")) is None)
N = lambda x, t: str(poczta.nastepny_termin(x, T(t)))
sprawdz("terminy", (N(a(kiedy="codziennie"), "2026-12-31T16:00"), N(a(kiedy="co_tydzien", dzien_tygodnia=5), "2026-12-22T10:00"), N(a(kiedy="co_miesiac"), "2026-12-01T16:01"))
        == ("2027-01-01 16:00:00", "2026-12-25 16:00:00", "2027-01-01 16:00:00"))
O = lambda k, t: poczta.okres_raportu(a(kiedy=k), T(t))
sprawdz("okresy", (O("codziennie", "2026-12-22T16:00"), O("codziennie", "2027-01-01T16:00"), O("co_miesiac", "2027-01-01T16:00"), O("co_miesiac", "2026-12-28T16:00")) == ("2026-12", "2026-12", "2026-12", "2026-11"))
TERAZ = [T("2026-12-28T15:00")]; konf_ksef._teraz = lambda cfg: TERAZ[0]; cfg = konf_ksef.cfg_wczytaj()

# co idzie e-mailem: 20 fikcyjnych faktur z grudnia
import glob, shutil, zipfile
from ksef import rozsylka
X = os.path.join(tmp, "f", "ODEBRANE_ZAKUP", "2026", "2026-12", "XML"); os.makedirs(X); FF = sorted(glob.glob(os.path.join(KAT, "tests/faktury_fikcyjne/*.xml")))
for p in FF[:3]: shutil.copy(p, X)
nazwy = lambda m: [z.get_filename() for z in m.iter_attachments()]
def wyslij(**kw): n = len(LISTY); r = A("raport_email", okres="2026-12", **kw); return r, LISTY[n:]
r, l = wyslij(); sprawdz("bez wyboru: sam raport", len(l) == 1 and [x[-5:] for x in nazwy(l[0])] == [".xlsx"], l)
r, l = wyslij(co="raport_faktury", pdf=True, xml=True); w = sorted(x.rsplit(".", 1)[1] for x in nazwy(l[0])); t = l[0].get_body().get_content()
sprawdz("raport i faktury PDF+XML w jednym liście", len(l) == 1 and w == ["pdf"] * 3 + ["xlsx"] + ["xml"] * 3 and l[0]["Subject"].startswith("RAPORT KSeF 2026-12 i FAKTURY z dnia 2026-12-28, godzina ") and "Faktury w załączniku (3)" in t and "Razem brutto" in t and "faktury (3)" in r["info"], (r, w, t))
r, l = wyslij(co="faktury", pdf=False, xml=True); tr = {z.get_content() for z in l[0].iter_attachments()}
sprawdz("same faktury XML: oryginały, bez raportu", nazwy(l[0]) and tr == {open(p, "rb").read() for p in FF[:3]} and l[0]["Subject"].startswith("FAKTURY z dnia 2026-12-28, godzina ") and "Kopia raportu" not in r["info"], (r, nazwy(l[0])))
r, l = wyslij(co="faktury", pdf=True, xml=False); sprawdz("same faktury PDF", [z.get_content()[:4] for z in l[0].iter_attachments()] == [b"%PDF"] * 3, nazwy(l[0]))
sprawdz("faktury bez PDF i XML oraz zły wybór: odrzucone", not any(wyslij(**x)[0]["ok"] or wyslij(**x)[1] for x in ({"co": "faktury", "pdf": False, "xml": False}, {"co": "x"}, {"co": ["raport"]})))
n = len(LISTY); r = A("raport_email", okres="2025-01", co="faktury"); r2 = A("raport_email", okres="2025-01", co="raport_faktury"); sprawdz("pusty okres: same faktury nic, z raportem sam raport", "ostrzezenie" in r and r2["ok"] and len(LISTY) == n + 1 and len(nazwy(LISTY[-1])) == 1, (r, r2))
for p in FF: shutil.copy(p, X)
r, l = wyslij(co="raport_faktury", pdf=False, xml=True); z = [x for x in l[0].iter_attachments() if x.get_filename().endswith(".zip")]
sprawdz("powyżej 10 faktur: ZIP obok raportu", len(nazwy(l[0])) == 2 and len(zipfile.ZipFile(io.BytesIO(z[0].get_content())).namelist()) == 20, nazwy(l[0]))
rozsylka.MAKS_FAKTUR, stare = 8, rozsylka.MAKS_FAKTUR; r, l = wyslij(co="raport_faktury", pdf=False, xml=True)
sprawdz("dużo faktur: trzy listy, raport tylko w pierwszym", [len(nazwy(x)) for x in l] == [9, 8, 4] and [any(y.endswith(".xlsx") for y in nazwy(x)) for x in l] == [True, False, False] and l[2]["Subject"].endswith(", część 3") and "Wiadomości: 3" in r["info"], [nazwy(x) for x in l])
rozsylka.MAKS_FAKTUR = stare; r, l = wyslij(co="raport_faktury", pdf=False, xml=False, csv=True); sprawdz("faktury jako CSV", len(l) == 1 and all(x.endswith(".csv") for x in zipfile.ZipFile(io.BytesIO([y for y in l[0].iter_attachments()][1].get_content())).namelist()), nazwy(l[0]))

# kopia .konf niesie skrzynkę (zaszyfrowaną)
kop, _ = konf_ksef.eksport_dane(cfg, "TajneHaslo123"); sprawdz("kopia: hasło zaszyfrowane", HASLO not in json.dumps(kop))
A("poczta_usun"); sprawdz("usunięcie", not any(f.startswith("poczta") for f in os.listdir(D)) and A("stan")["stan"]["poczta"]["ustawienia"] is None)
konf_ksef.importuj(cfg, konf_ksef.odszyfruj(kop, "TajneHaslo123"), True, True); r = A("raport_email"); sprawdz("skrzynka wraca z kopii", r["ok"], r)

# prawdziwy proces harmonogramu
s = json.load(open(os.path.join(D, "poczta.json"))); s.update(serwer="localhost", port=STLS.port, od="2020-01-01T00:00:00", odbiorcy=["ja@wp.pl"], auto=a(kiedy="codziennie", godzina="00:00")); json.dump(s, open(os.path.join(D, "poczta.json"), "w")); os.path.exists(x := os.path.join(D, rozsylka.PLIK_RAPORTU)) and os.remove(x)        # ustawienia z wersji 1i
konf_ksef.firma_dodaj(konf_ksef.cfg_wczytaj(), "9996731084", "Moja"); ksef_app.zapisz_json(os.path.join(D, "firmy/9996731084/stan.json"), {"ostatni_odbior": "2020-01-01T09:00:00", "ostatnia_proba": time.time() + 60})
n = len(LISTY); p = subprocess.Popen([sys.executable, os.path.join(KAT, "ksef_app.py"), "--config", P, "--nip", "9996731084", "harmonogram"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
for _ in range(60):
    if len(LISTY) > n or p.poll() is not None: break
    time.sleep(.25)
time.sleep(.5); p.terminate(); wy = p.communicate()[0]; sprawdz("usługa wysyła raport sama, bez hasła w dzienniku", len(LISTY) == n + 1 and "wysłany e-mailem" in wy and HASLO not in wy, wy)
print("\nWYNIK:", "wszystko OK" if ok else "są błędy"); sys.exit(not ok)
