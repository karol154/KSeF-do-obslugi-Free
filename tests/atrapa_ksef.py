"""Lokalna atrapa API KSeF – WYŁĄCZNIE do testów kodu programu bez dostępu do sieci.
Nie odwzorowuje logiki KSeF; sprawdza poprawność podpisu, szyfrowania tokenu i formatu żądań. Wysyłania faktur nie ma: każda taka próba to 404."""
import base64, json, re, sys, threading, uuid, datetime as dt
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
sys.path.insert(0, __import__("os").path.dirname(__import__("os").path.dirname(__file__)))
from ksef import crypto, faktura
from cryptography.hazmat.primitives import serialization

KEY, CERT = crypto.certyfikat_testowy_osoby("1111111111", "MF", "Atrapa")
CERT_B64 = base64.b64encode(CERT.public_bytes(serialization.Encoding.DER)).decode()
ST = {"auth": {}, "tok": {}, "inv": [], "ksef_tokens": {}, "awaria": False, "zapytania": [], "limit": None, "odmowa": False, "sposoby": []}   # limit: (ile pobrań, Retry-After)


def dodaj(sprzedawca, nabywca, numer=None, cena="100", ile=1, vat=23, kiedy=None, tryb="Online"):
    """Faktura od sprzedawcy do nabywcy (NIP albo słownik z danymi), jakby KSeF właśnie ją przyjął."""
    s, n = (x if isinstance(x, dict) else {"nip": x, "nazwa": f"Firma {x}", "adres1": "ul. Prosta 1", "adres2": "00-001 Warszawa"} for x in (sprzedawca, nabywca))
    kiedy = kiedy or dt.datetime.now(dt.timezone.utc)
    numer = numer or f"FV/{len(ST['inv']) + 1}/{kiedy:%Y}"
    xml = faktura.zbuduj_fa3(s, n, [{"nazwa": "Usługa", "ilosc": ile, "cena_netto": cena, "vat": vat}], numer, kiedy.date())
    ST["inv"].append({"invoiceHash": crypto.sha256_b64(xml), "ksefNumber": f"{s['nip']}-{kiedy:%Y%m%d}-{uuid.uuid4().hex[:12].upper()}-AB", "invoiceNumber": numer,
                      "seller": {"nip": s["nip"]}, "buyer": n["nip"], "grossAmount": float(faktura.podsumowanie(xml)["brutto"]), "currency": "PLN", "invoicingMode": tryb,
                      "permanentStorageDate": kiedy.isoformat(), "xml": xml})
    return ST["inv"][-1]

def nr(): return str(uuid.uuid4())[:36].upper().ljust(36, "0")

class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def _out(self, code, obj=None, ctype="application/json"):
        body = b"" if obj is None else (obj if isinstance(obj, bytes) else json.dumps(obj).encode())
        self.send_response(code); self.send_header("Content-Type", ctype); self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)
    def _body(self): return self.rfile.read(int(self.headers.get("Content-Length", 0)))
    def _tok(self): return (self.headers.get("Authorization") or "")[7:]
    def do_GET(self): self.route("GET")
    def do_POST(self): self.route("POST")
    def route(self, m):
        p = self.path.split("?")[0].replace("/v2", "", 1)
        b = self._body() if m == "POST" else b""
        if ST["awaria"]:
            return self._out(503, {"error": "awaria (symulacja)"})
        ST["zapytania"].append((m, p))
        now = dt.datetime.now(dt.timezone.utc)
        if p == "/security/public-key-certificates":
            return self._out(200, [{"certificate": CERT_B64, "publicKeyId": "k1", "certificateId": "c1", "validFrom": "", "validTo": "", "usage": ["KsefTokenEncryption", "SymmetricKeyEncryption"]}])
        if p in ("/auth/xades-signature", "/auth/ksef-token"): ST["sposoby"].append(p.rsplit("/", 1)[1])
        if p == "/auth/challenge":
            ms = int(now.timestamp() * 1000); ST["last_ts"] = ms
            return self._out(200, {"challenge": "CH-" + nr()[:20], "timestamp": now.isoformat(), "timestampMs": ms, "clientIp": "127.0.0.1"})
        if p == "/auth/xades-signature":
            err = crypto.weryfikuj_xades(b)
            if err: return self._out(400, {"error": err})
            nip = re.search(rb"<Nip>(\d{10})</Nip>", b).group(1).decode()
            r, t = nr(), "AUTH-" + nr(); ST["auth"][t] = nip
            return self._out(202, {"referenceNumber": r, "authenticationToken": {"token": t, "validUntil": ""}})
        if p == "/auth/ksef-token":
            j = json.loads(b); plain = KEY.decrypt(base64.b64decode(j["encryptedToken"]), crypto._oaep()).decode()
            tok, ts = plain.split("|")
            if ST["ksef_tokens"].get(tok) != j["contextIdentifier"]["value"] or int(ts) != ST["last_ts"]: return self._out(401, {"error": "zły token"})
            r, t = nr(), "AUTH-" + nr(); ST["auth"][t] = j["contextIdentifier"]["value"]
            return self._out(202, {"referenceNumber": r, "authenticationToken": {"token": t, "validUntil": ""}})
        if p.startswith("/auth/") and m == "GET":
            if ST["odmowa"]: return self._out(200, {"status": {"code": 415, "description": "Uwierzytelnianie zakończone niepowodzeniem.", "details": ["Brak przypisanych uprawnień."]}})
            return self._out(200, {"status": {"code": 200, "description": "Uwierzytelnianie zakończone sukcesem"}})
        if p == "/auth/token/redeem":
            a = "ACC-" + nr(); ST["tok"][a] = ST["auth"][self._tok()]
            return self._out(200, {"accessToken": {"token": a, "validUntil": ""}, "refreshToken": {"token": "R", "validUntil": ""}})
        nip = ST["tok"].get(self._tok())
        if not nip: return self._out(401, {"error": "brak tokena"})
        if p == "/tokens" and m == "POST":
            t = "KSEFTOK-" + nr(); r = nr(); ST["ksef_tokens"][t] = nip; ST[r] = 0
            return self._out(202, {"referenceNumber": r, "token": t})
        if p.startswith("/tokens/"):
            r = p.split("/")[2]; ST[r] += 1
            return self._out(200, {"status": "Active" if ST[r] > 1 else "Pending"})
        if p == "/invoices/query/metadata":
            j = json.loads(b); z = j["dateRange"]; od = dt.datetime.fromisoformat(z["from"].replace("Z", "+00:00"))
            q = {k: int(v) for k, v in re.findall(r"(pageSize|pageOffset)=(\d+)", self.path)}
            if not 10 <= q["pageSize"] <= 250 or z["dateType"] == "PermanentStorage" and z.get("restrictToPermanentStorageHwmDate") is not True:
                return self._out(400, {"error": "złe parametry zapytania"})
            if j["subjectType"] != "Subject2": return self._out(403, {"error": "ta wersja pyta tylko o faktury otrzymane"})
            inv = sorted(({k: v for k, v in i.items() if k != "xml"} for i in ST["inv"] if i["buyer"] == nip and dt.datetime.fromisoformat(i["permanentStorageDate"]) >= od), key=lambda i: i["permanentStorageDate"])
            a = q["pageOffset"] * q["pageSize"]
            return self._out(200, {"hasMore": len(inv) > a + q["pageSize"], "isTruncated": False, "invoices": inv[a:a + q["pageSize"]]})
        mm = re.match(r"/invoices/ksef/(.+)$", p)
        if mm and ST["limit"]:
            ile, czekaj = ST["limit"]
            if ile <= 0:
                self.send_response(429); self.send_header("Retry-After", str(czekaj)); self.send_header("Content-Length", "0"); self.end_headers(); return
            ST["limit"] = (ile - 1, czekaj)
        if mm: return self._out(200, next(i["xml"] for i in ST["inv"] if i["ksefNumber"] == mm.group(1)), "application/xml")
        self._out(404, {"error": p})

def start(port=8765):
    srv = ThreadingHTTPServer(("127.0.0.1", port), H); threading.Thread(target=srv.serve_forever, daemon=True).start(); return srv
