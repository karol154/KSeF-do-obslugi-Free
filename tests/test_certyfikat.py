"""Logowanie certyfikatem KSeF: czytanie plików .crt i .key, wybór token/certyfikat, środowiska, kopia .konf. Lokalna atrapa KSeF, zmyślone certyfikaty."""
import base64, datetime as dt, json, os, sys, tempfile
os.environ["KONF_KSEF_TEST"] = "1"; os.environ["KSEF_WYKAZ_URL"] = "http://127.0.0.1:9"
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import atrapa_ksef, ksef, ksef_app, konf_ksef
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization as S
from cryptography.hazmat.primitives.asymmetric import ec, rsa
from cryptography.x509.oid import NameOID
from ksef import certyfikat as C, crypto, nip as nipmod, okno
atrapa_ksef.start(8771); ST = atrapa_ksef.ST; H = "Zażółć-Hasło-12"
for s in ("test", "demo", "prod"): ksef.ENVIRONMENTS[s] = ksef_app.ENVIRONMENTS[s] = "http://127.0.0.1:8771/v2"
ok = True
def sprawdz(n, w, info=""):
    global ok; ok &= bool(w); print(f"[{'OK' if w else 'BŁĄD'}] {n} {'' if w else info}")
CA, TERAZ = ec.generate_private_key(ec.SECP256R1()), dt.datetime.now(dt.timezone.utc)
def cert(key, podpis=True, od=-1, do=700, ca="CCK KSeF"):
    n = lambda cn: x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, cn)])
    c = x509.CertificateBuilder().subject_name(n("Jan Próbny")).issuer_name(n(ca)).public_key(key.public_key()).serial_number(x509.random_serial_number()).not_valid_before(TERAZ + dt.timedelta(days=od)).not_valid_after(TERAZ + dt.timedelta(days=do))
    return c.add_extension(x509.KeyUsage(podpis, not podpis, *[False] * 7), True).sign(CA, hashes.SHA256()).public_bytes(S.Encoding.PEM)
def klucz(key, h=H, enc=S.Encoding.PEM, f=S.PrivateFormat.PKCS8): return key.private_bytes(enc, f, S.BestAvailableEncryption(h.encode()) if h else S.NoEncryption())
def blad(*a):
    try: C.odczytaj(*a); return ""
    except ValueError as e: return str(e)
E, R = ec.generate_private_key(ec.SECP256R1()), rsa.generate_private_key(65537, 2048); ce, cr = cert(E), cert(R)
der = lambda pem: x509.load_pem_x509_certificate(pem).public_bytes(S.Encoding.DER)

# ------------------------------------------------ podpis i pliki
xml = b'<a xmlns="http://x.pl/a"><b>1</b></a>'
for nazwa, k, c in (("EC P-256", E, ce), ("EC P-384", (k3 := ec.generate_private_key(ec.SECP384R1())), cert(k3)), ("RSA", R, cr)):
    w = [crypto.podpisz_xades(xml, k, x509.load_pem_x509_certificate(c)) for _ in range(40)]      # R albo S bywa krótsze niż klucz
    sprawdz(f"podpis {nazwa}", all(crypto.weryfikuj_xades(x) == [] for x in w) and crypto.weryfikuj_xades(w[0].replace(b">1<", b">2<")) != [])
sprawdz("podpis EC to R i S po 32 bajty, nie DER", len(base64.b64decode(crypto.podpisz_xades(xml, E, x509.load_pem_x509_certificate(ce)).split(b"SignatureValue>")[1].split(b"<")[0])) == 64)
for nazwa, a in {"PEM z hasłem": (ce, klucz(E), H), "RSA z hasłem": (cr, klucz(R), H), "bez hasła": (ce, klucz(E, ""), ""), "zbędne hasło": (ce, klucz(E, ""), "cos"), "DER": (der(ce), klucz(E, enc=S.Encoding.DER), H),
                 "Base64 bez nagłówków": (base64.b64encode(der(ce)), base64.b64encode(klucz(E, enc=S.Encoding.DER)), H), "tradycyjny zapis EC": (ce, klucz(E, "", f=S.PrivateFormat.TraditionalOpenSSL), ""), "łańcuch": (cr + ce, klucz(E), H)}.items():
    c, k = C.odczytaj(*a, "prod"); sprawdz("pliki: " + nazwa, b"ENCRYPTED" not in k and C.poprawny({"certyfikat": c.decode(), "klucz": k.decode()}) and C.opis({"certyfikat": c.decode()})["nazwa"] == "Jan Próbny")
sam = crypto.certyfikat_testowy_osoby("1111111111", "J", "T"); sam = sam[1].public_bytes(S.Encoding.PEM), klucz(sam[0], "")
for nazwa, a, tekst in (("złe hasło", (ce, klucz(E), "x", "prod"), "Hasło do klucza jest niepoprawne"), ("brak hasła", (ce, klucz(E), "", "prod"), "zabezpieczony hasłem"), ("pliki zamienione", (klucz(E), ce, H, "prod"), "jest plik klucza"),
                        ("dwa certyfikaty", (ce, ce, H, "prod"), "jest plik certyfikatu"), ("klucz od innego certyfikatu", (ce, klucz(R), H, "prod"), "nie pasuje"), ("offline", (cert(E, False), klucz(E), H, "prod"), "trybie offline"),
                        ("po terminie", (cert(E, od=-9, do=-1), klucz(E), H, "prod"), "stracił ważność"), ("śmieci", (b"\x00abc", klucz(E), H, "prod"), "odczytać certyfikatu"), ("klucz-śmieci", (ce, b"abc", H, "prod"), "odczytać klucza"),
                        ("brak pliku", (ce, b"", H, "prod"), "oba pliki"), ("certyfikat z testu na produkcji", (cert(E, ca="TEST CCK KSeF"), klucz(E), H, "prod"), "środowiska testowego"), ("samopodpisany na produkcji", (*sam, "", "prod"), "środowiska testowego"),
                        ("za słaby klucz", (cert(k1 := rsa.generate_private_key(65537, 1024)), klucz(k1), H, "prod"), "nie przyjmuje"), ("za duży", (b"x" * 200000, b"y", "", "prod"), "za duży")):
    sprawdz("odrzucone: " + nazwa, tekst in blad(*a), blad(*a))
o = C.opis({"certyfikat": cert(E, do=10).decode()}); sprawdz("koniec ważności: ostrzeżenie 30 dni wcześniej", o["konczy_sie"] and not o["wygasl"] and C.opis({"certyfikat": cert(E, od=-9, do=-1).decode()})["wygasl"] and not C.opis({"certyfikat": cert(E, do=40).decode()})["konczy_sie"], o)

# ------------------------------------------------ okno: wybór sposobu logowania
tmp = tempfile.mkdtemp(); KF = lambda n: os.path.join(tmp, n + ".json")
def nowy(n, srod="prod"): json.dump({"katalog_danych": os.path.join(tmp, n, "dane"), "katalog_odebrane": os.path.join(tmp, n, "f"), "srodowisko": srod}, open(KF(n), "w")); konf_ksef.KONFIG = KF(n)
konf_ksef.usluga = lambda a="status": "OK" if a != "status" else "zatrzymana"
A = lambda akcja, **kw: okno.obsluz(konf_ksef, {"akcja": akcja, **kw}); B = lambda x: base64.b64encode(x).decode()
def FI(r): return r["stan"]["firma"]
nowy("a"); N = nipmod.losowy_nip(); r = A("firma_zapisz", nowa=True, nip=N, nazwa="Moja"); sprawdz("bez tokenu i certyfikatu", FI(r)["logowanie"] == "" and FI(r)["certyfikat_ksef"] is None)
r = A("teraz"); sprawdz("odbiór bez logowania: jasny komunikat", "Brak tokenu i certyfikatu" in str(r), r)
sprawdz("nie da się wybrać tego, czego nie ma", not A("logowanie_wybierz", nip=N, sposob="certyfikat")["ok"] and not A("logowanie_wybierz", nip=N, sposob="token")["ok"] and not A("logowanie_wybierz", nip=N, sposob="x")["ok"])
UST = lambda c=ce, k=E, h=H: A("certyfikat_ustaw", nip=N, crt_b64=B(c), key_b64=B(klucz(k)), haslo=h)
r = UST(); P = os.path.join(tmp, "a/dane/firmy", N, "certyfikat_ksef_prod.json")
sprawdz("certyfikat dodany: używany, plik 600, klucz i hasło nie wracają", r["ok"] and FI(r)["logowanie"] == "certyfikat" and oct(os.stat(P).st_mode & 0o777) == "0o600" and "PRIVATE" not in json.dumps(r) and H not in json.dumps(r) + open(P).read(), r)
ST["ksef_tokens"]["T" * 40] = N; r = A("token_ustaw", nip=N, token="T" * 40, sprawdz=True); sprawdz("dodanie tokenu nie zmienia wyboru", r["ok"] and "info" in r and FI(r)["logowanie"] == "certyfikat" and FI(r)["token"] == "tak", r)
def czym(): ST["sposoby"].clear(); r = A("teraz"); return r["ok"] and ST["sposoby"]
S1 = nipmod.losowy_nip(); atrapa_ksef.dodaj(S1, N); sprawdz("odbiór loguje się certyfikatem", czym() == ["xades-signature"], ST["sposoby"]); sprawdz("faktura odebrana", A("stan")["stan"]["ile"] == 1)
r = A("logowanie_wybierz", nip=N, sposob="token"); sprawdz("wybór tokenu, certyfikat zostaje", "tokenem" in r["info"] and FI(r)["logowanie"] == "token" and FI(r)["certyfikat_ksef"] and czym() == ["ksef-token"], r)
r = A("logowanie_wybierz", nip=N, sposob="certyfikat"); sprawdz("powrót na certyfikat", "certyfikatem" in r["info"] and czym() == ["xades-signature"], r)
przed = open(P).read(); ST["odmowa"] = True; r = UST(cr, R); sprawdz("odmowa KSeF: nic nie zapisane, powód po polsku", not r["ok"] and "Brak przypisanych uprawnień" in r["blad"] and "uprawnienie do przeglądania" in r["blad"] and open(P).read() == przed, r)
r = A("token_sprawdz", nip=N); sprawdz("sprawdzenie mówi, czym się nie udało", "certyfikatem" in r["ostrzezenie"], r); ST["sposoby"].clear(); A("teraz"); sprawdz("bez cichego przełączania na drugi sposób", ST["sposoby"] == ["xades-signature"], ST["sposoby"]); ST["odmowa"] = False
r = UST(cr, R); sprawdz("wymiana na nowy (RSA)", r["ok"] and open(P).read() != przed and czym() == ["xades-signature"], r); sprawdz("złe pliki w żądaniu", not A("certyfikat_ustaw", nip=N, crt_b64="@@", key_b64="")["ok"] and not A("certyfikat_ustaw", nip=N)["ok"])
r = A("ustawienia", zmiany={"srodowisko": "demo"}); sprawdz("inne środowisko: certyfikat i token osobne", FI(r)["logowanie"] == "" and FI(r)["certyfikat_ksef"] is None, r)
r = A("ustawienia", zmiany={"srodowisko": "prod"}); sprawdz("powrót: wybór i certyfikat zostały", FI(r)["logowanie"] == "certyfikat" and FI(r)["token"] == "tak", r)

# ------------------------------------------------ kopia .konf
cfg = konf_ksef.cfg_wczytaj(); plik, _ = konf_ksef.eksport_dane(cfg, "TajneHaslo1"); sprawdz("kopia zaszyfrowana", "PRIVATE" not in json.dumps(plik)); p = konf_ksef.odszyfruj(plik, "TajneHaslo1")
nowy("b", "test"); c2 = konf_ksef.cfg_wczytaj(); w = konf_ksef.importuj(c2, p); sprawdz("wczytanie kopii na nowym serwerze", w["certyfikaty"] == 1 and w["tokeny"] == 1 and ksef_app.sposob_logowania(konf_ksef.cfg_wczytaj(), N) == "certyfikat" and konf_ksef.logowanie_sprawdz(konf_ksef.cfg_wczytaj(), N)[0], w)
nowy("c", "test"); c3 = konf_ksef.cfg_wczytaj(); konf_ksef.importuj(c3, p, ustawienia=False); sprawdz("kopia bez ustawień: certyfikat produkcyjny nie trafia na test", ksef_app.certyfikat_ksef(konf_ksef.cfg_wczytaj(), N) is None)
nowy("d"); p["firmy"][0]["certyfikat_ksef"]["klucz"] = "x"; w = konf_ksef.importuj(konf_ksef.cfg_wczytaj(), p); sprawdz("uszkodzony certyfikat w kopii pominięty", w["certyfikaty"] == 0 and w["tokeny"] == 1, w)
_, p = konf_ksef.eksport_dane(cfg, "TajneHaslo1", False); sprawdz("kopia bez kluczy", "certyfikat_ksef" not in p["firmy"][0])
konf_ksef.KONFIG = KF("a"); r = A("certyfikat_usun", nip=N); sprawdz("usunięcie certyfikatu: wraca token", FI(r)["logowanie"] == "token" and not os.path.exists(P) and czym() == ["ksef-token"], r)

# ------------------------------------------------ terminal
crt, key = os.path.join(tmp, "a.crt"), os.path.join(tmp, "a.key"); open(crt, "wb").write(ce); open(key, "wb").write(klucz(E)); os.environ["KSEF_HASLO_KLUCZA"] = H
konf_ksef.main(["--config", KF("a"), "certyfikat-ustaw", "--nip", N, "--crt", crt, "--klucz", key])
def kod(*a):
    try: konf_ksef.main(["--config", KF("a"), *a])
    except SystemExit as e: return e.code
sprawdz("polecenia certyfikat-ustaw i logowanie", ksef_app.sposob_logowania(konf_ksef.cfg_wczytaj(), N) == "certyfikat" and not kod("logowanie", "--nip", N, "--sposob", "token") and ksef_app.sposob_logowania(konf_ksef.cfg_wczytaj(), N) == "token")
print("\nWYNIK:", "wszystko OK" if ok else "są błędy"); sys.exit(not ok)
