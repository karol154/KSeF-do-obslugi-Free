"""Klient HTTP API KSeF 2.0: logowanie, token i pobieranie faktur. Wersja Free nie ma funkcji wysyłających do KSeF."""
from __future__ import annotations

import datetime as dt
import logging
import re
import time
from dataclasses import dataclass

import requests

from . import crypto

log = logging.getLogger("ksef")

AUTH_NS = "http://ksef.mf.gov.pl/auth/token/2.0"


KAWALEK, ZAPAS = dt.timedelta(days=90), dt.timedelta(days=5)


def _chwila(iso: str) -> dt.datetime:
    c = dt.datetime.fromisoformat(re.sub(r"(\.\d{6})\d+", r"\1", iso.replace("Z", "+00:00")))
    return c if c.tzinfo else c.replace(tzinfo=dt.timezone.utc)


class KsefBlad(Exception):
    def __init__(self, msg, status=None, tresc=None, czekaj=0):
        super().__init__(msg)
        self.czekaj = czekaj            # sekundy z Retry-After, gdy status to 429
        self.status = status
        self.tresc = tresc


def _opis_bledu(r) -> str:
    """Zdanie z odpowiedzi KSeF zamiast całego JSON-a, jeśli da się je wyjąć."""
    try:
        l = r.json()["exception"]["exceptionDetailList"]
        return " ".join(" ".join([x["exceptionDescription"], *(x.get("details") or [])]) for x in l)[:1500] or r.text[:1500]
    except Exception:  # noqa: BLE001 – inny format błędu
        return r.text[:1500]


@dataclass
class Tokeny:
    access_token: str
    access_valid_until: str
    refresh_token: str
    refresh_valid_until: str


class KsefClient:
    def __init__(self, base_url: str, timeout: int = 60):
        self.base = base_url.rstrip("/")
        self.timeout = timeout
        self.s = requests.Session()
        self.s.headers.update({"Accept": "application/json", "User-Agent": "ksef-app-darmowa/1"})
        self.tokeny: Tokeny | None = None
        self._klucze = None

    # ------------------------------------------------------------ HTTP
    def _req(self, metoda, sciezka, *, token=None, json=None, data=None, headers=None,
             params=None, oczekiwane=(200, 201, 202, 204), surowe=False):
        url = self.base + sciezka
        h = dict(headers or {})
        tok = token or (self.tokeny.access_token if self.tokeny else None)
        if tok:
            h["Authorization"] = f"Bearer {tok}"
        for proba in range(6):
            r = self.s.request(metoda, url, json=json, data=data, headers=h, params=params, timeout=self.timeout)
            if r.status_code != 429:
                break
            # limit zapytań: krótką przerwę odczekujemy, a przy długiej (limit na godzinę) wywołujący odkłada resztę na później.
            # Ponawianie przed czasem z Retry-After wydłuża blokadę.
            czekaj = int(r.headers.get("Retry-After", "5") or 5)
            if czekaj > 120 or proba == 5:
                raise KsefBlad(f"KSeF ogranicza liczbę zapytań, następne możliwe za {czekaj // 60 + 1} min", 429, r.text, czekaj)
            log.warning("429 Too Many Requests – czekam %ss", czekaj)
            time.sleep(czekaj)
        log.debug("%s %s -> %s", metoda, sciezka, r.status_code)
        if r.status_code not in oczekiwane:
            raise KsefBlad(f"{metoda} {sciezka}: HTTP {r.status_code}: {_opis_bledu(r)}", r.status_code, r.text)
        if surowe:
            return r
        if r.status_code == 204 or not r.content:
            return {}
        if "json" in r.headers.get("Content-Type", ""):
            return r.json()
        return r.content

    # ------------------------------------------------------------ klucze MF
    def klucze_publiczne(self):
        if self._klucze is None:
            self._klucze = self._req("GET", "/security/public-key-certificates")
        return self._klucze

    def klucz(self, zastosowanie: str) -> dict:
        for k in self.klucze_publiczne():
            if zastosowanie in k.get("usage", []):
                return k
        raise KsefBlad(f"brak klucza publicznego o zastosowaniu {zastosowanie}")

    # ------------------------------------------------------------ uwierzytelnianie
    def challenge(self) -> dict:
        return self._req("POST", "/auth/challenge", json={})

    def _czekaj_na_uwierzytelnienie(self, init: dict, limit_s=120) -> Tokeny:
        ref = init["referenceNumber"]
        auth_tok = init["authenticationToken"]["token"]
        koniec = time.time() + limit_s
        while True:
            st = self._req("GET", f"/auth/{ref}", token=auth_tok)
            kod = st["status"]["code"]
            log.info("Status uwierzytelnienia %s: %s %s", ref, kod, st["status"]["description"])
            if kod == 200:
                break
            if kod >= 300:
                raise KsefBlad(f"KSeF odmówił logowania ({kod}): {st['status']['description']}. {' '.join(st['status'].get('details') or [])}".strip()
                               + (" Właściciel certyfikatu musi mieć w KSeF uprawnienie do przeglądania faktur tej firmy." if kod == 415 else ""), tresc=st)
            if time.time() > koniec:
                raise KsefBlad("Przekroczono czas oczekiwania na uwierzytelnienie")
            time.sleep(1.5)
        t = self._req("POST", "/auth/token/redeem", token=auth_tok)
        self.tokeny = Tokeny(t["accessToken"]["token"], t["accessToken"]["validUntil"],
                             t["refreshToken"]["token"], t["refreshToken"]["validUntil"])
        return self.tokeny

    def zaloguj_certyfikatem(self, nip: str, key, cert) -> Tokeny:
        """Uwierzytelnienie podpisem XAdES (na TEST wystarczy certyfikat samopodpisany)."""
        ch = self.challenge()
        xml = (f'<?xml version="1.0" encoding="utf-8"?>'
               f'<AuthTokenRequest xmlns="{AUTH_NS}">'
               f'<Challenge>{ch["challenge"]}</Challenge>'
               f'<ContextIdentifier><Nip>{nip}</Nip></ContextIdentifier>'
               f'<SubjectIdentifierType>certificateSubject</SubjectIdentifierType>'
               f'</AuthTokenRequest>').encode()
        podpisany = crypto.podpisz_xades(xml, key, cert)
        init = self._req("POST", "/auth/xades-signature", data=podpisany,
                         headers={"Content-Type": "application/xml"},
                         # tylko środowisko testowe przyjmuje certyfikaty samopodpisane; gdzie indziej KSeF zawsze sprawdza wystawcę
                         params={"verifyCertificateChain": "false"} if "-test." in self.base else None)
        return self._czekaj_na_uwierzytelnienie(init)

    def zaloguj_tokenem(self, nip: str, token_ksef: str) -> Tokeny:
        """Uwierzytelnienie tokenem KSeF (token|timestampMs szyfrowany RSA-OAEP)."""
        ch = self.challenge()
        k = self.klucz("KsefTokenEncryption")
        body = {
            "challenge": ch["challenge"],
            "contextIdentifier": {"type": "Nip", "value": nip},
            "encryptedToken": crypto.zaszyfruj_token_ksef(token_ksef, int(ch["timestampMs"]), k["certificate"]),
            "publicKeyId": k.get("publicKeyId"),
        }
        init = self._req("POST", "/auth/ksef-token", json=body)
        return self._czekaj_na_uwierzytelnienie(init)

    def odswiez(self):
        t = self._req("POST", "/auth/token/refresh", token=self.tokeny.refresh_token)
        self.tokeny.access_token = t["accessToken"]["token"]
        self.tokeny.access_valid_until = t["accessToken"]["validUntil"]

    # ------------------------------------------------------------ tokeny KSeF
    def utworz_token_ksef(self, opis: str, uprawnienia=("InvoiceRead",), limit_s=120) -> dict:
        r = self._req("POST", "/tokens", json={"permissions": list(uprawnienia), "description": opis})
        ref = r["referenceNumber"]
        koniec = time.time() + limit_s
        while True:
            st = self._req("GET", f"/tokens/{ref}")
            log.info("Status tokena %s: %s", ref, st["status"])
            if st["status"] == "Active":
                return {"referenceNumber": ref, "token": r["token"], "status": st}
            if st["status"] in ("Failed", "Revoked", "Revoking"):
                raise KsefBlad(f"Token nie został aktywowany: {st}")
            if time.time() > koniec:
                raise KsefBlad("Przekroczono czas oczekiwania na aktywację tokena")
            time.sleep(2)

    # ------------------------------------------------------------ odbiór
    def szukaj_faktur(self, typ_podmiotu: str, od: str, do: str | None = None,
                      typ_daty="PermanentStorage", rozmiar=250) -> list[dict]:
        """typ_podmiotu: Subject1 = wystawione (sprzedawca), Subject2 = otrzymane (nabywca).
        KSeF przyjmuje zakres do 100 dni, więc dłuższy (dawno nie było faktury albo serwer długo stał) idzie w kawałkach."""
        wyniki, od_d = [], _chwila(od)
        do_d = _chwila(do) if do else dt.datetime.now(dt.timezone.utc)
        while do_d - od_d > KAWALEK + ZAPAS:      # ostatni kawałek ma co najmniej 5 dni: KSeF odrzuca początek z ostatnich minut
            wyniki += self._szukaj(typ_podmiotu, od, (od_d + KAWALEK).isoformat(), typ_daty, rozmiar)
            od_d += KAWALEK
            od = od_d.isoformat()
        return wyniki + self._szukaj(typ_podmiotu, od, do, typ_daty, rozmiar)

    def _szukaj(self, typ_podmiotu, od, do, typ_daty, rozmiar) -> list[dict]:
        wyniki, offset = [], 0
        zakres = {"dateType": typ_daty, "from": od}
        if do:
            zakres["to"] = do
        if typ_daty == "PermanentStorage":      # tylko do chwili, do której KSeF gwarantuje komplet; inaczej spóźniona faktura by przepadła
            zakres["restrictToPermanentStorageHwmDate"] = True
        while True:
            r = self._req("POST", "/invoices/query/metadata",
                          json={"subjectType": typ_podmiotu, "dateRange": zakres},
                          params={"pageOffset": offset, "pageSize": rozmiar, "sortOrder": "Asc"})
            wyniki.extend(r.get("invoices", []))
            if not r.get("hasMore"):
                return wyniki
            if r.get("isTruncated"):
                zakres["from"] = wyniki[-1]["permanentStorageDate"]
                offset = 0
            else:
                offset += 1

    def pobierz_fakture(self, numer_ksef: str) -> bytes:
        return self._req("GET", f"/invoices/ksef/{numer_ksef}", headers={"Accept": "application/xml"})
