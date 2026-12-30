"""Certyfikat KSeF do logowania (pliki .crt i .key z Aplikacji Podatnika) i wybór: token czy certyfikat.

dane/firmy/<NIP>/certyfikat_ksef_<środowisko>.json, prawa 600:
  certyfikat, klucz   PEM; klucz bez hasła, bo usługa loguje się sama o ustalonych godzinach
  uzywaj              True: program loguje się certyfikatem, False: tokenem, a certyfikat czeka jako zapas
Środowisko jest w nazwie, bo certyfikat z jednego środowiska nie działa w innym. Pliki certyfikat.pem i klucz.pem to co innego:
samopodpisany certyfikat testowy, którym na środowisku testowym program bierze token."""
from __future__ import annotations

import base64
import binascii
import datetime as dt
import os

from cryptography import x509
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec, rsa
from cryptography.x509.oid import NameOID

TOKEN, CERTYFIKAT = "token", "certyfikat"
SPOSOBY = {TOKEN: "token", CERTYFIKAT: "certyfikat"}
DNI_OSTRZEZENIA = 30
MAKS = 100 * 1024                                        # prawdziwe pliki mają po kilka KB


def nazwa_pliku(srodowisko: str) -> str:
    return f"certyfikat_ksef_{srodowisko}.json"


# ------------------------------------------------------------------ czytanie plików
def _der(dane: bytes) -> bytes:
    """Plik bez nagłówków PEM: zwykły DER albo sam Base64."""
    try:
        return base64.b64decode(b"".join(dane.split()), validate=True)
    except (binascii.Error, ValueError):
        return dane


def _certyfikaty(dane: bytes) -> list[x509.Certificate]:
    if b"PRIVATE KEY" in dane and b"BEGIN CERTIFICATE" not in dane:
        raise ValueError("W polu na certyfikat jest plik klucza. Certyfikat to plik .crt.")
    try:
        return x509.load_pem_x509_certificates(dane) if b"BEGIN CERTIFICATE" in dane else [x509.load_der_x509_certificate(_der(dane))]
    except ValueError:
        raise ValueError("Nie można odczytać certyfikatu. Wybierz plik .crt pobrany z Aplikacji Podatnika KSeF.") from None


def _klucz(dane: bytes, haslo: str):
    if b"BEGIN CERTIFICATE" in dane and b"PRIVATE KEY" not in dane:
        raise ValueError("W polu na klucz jest plik certyfikatu. Klucz to plik .key.")
    wczytaj = serialization.load_pem_private_key if b"-----BEGIN" in dane else serialization.load_der_private_key
    tresc = dane if b"-----BEGIN" in dane else _der(dane)
    for h in ([haslo.encode()] if haslo else []) + [None]:
        try:
            return wczytaj(tresc, h)
        except TypeError:                                # hasło podane do klucza bez hasła: druga próba. Brak hasła do zaszyfrowanego: niżej
            if h is None:
                raise ValueError("Ten klucz jest zabezpieczony hasłem. Wpisz hasło ustawione przy składaniu wniosku o certyfikat." if not haslo
                                 else "Hasło do klucza jest niepoprawne.") from None
        except ValueError:
            if h is not None:
                continue
            raise ValueError("Nie można odczytać klucza. Wybierz plik .key zapisany przy składaniu wniosku o certyfikat.") from None
        except Exception:  # noqa: BLE001 – nieznany sposób szyfrowania
            raise ValueError("Nie można odczytać klucza: nieobsługiwany rodzaj pliku.") from None


def odczytaj(crt: bytes, key: bytes, haslo: str, srodowisko: str) -> tuple[bytes, bytes]:
    """Sprawdza parę plików i zwraca (certyfikat, klucz bez hasła) w PEM albo ValueError ze zdaniem, co jest nie tak."""
    if not crt or not key:
        raise ValueError("Wybierz oba pliki: certyfikat (.crt) i klucz (.key).")
    if max(len(crt), len(key)) > MAKS:
        raise ValueError("Plik jest za duży jak na certyfikat albo klucz.")
    certy, klucz = _certyfikaty(crt), _klucz(key, haslo)
    if not (isinstance(klucz, rsa.RSAPrivateKey) and klucz.key_size >= 2048 or isinstance(klucz, ec.EllipticCurvePrivateKey) and klucz.key_size >= 256):
        raise ValueError("KSeF nie przyjmuje tego rodzaju klucza. Potrzebny jest RSA (od 2048 bitów) albo EC (od 256 bitów).")
    cert = next((c for c in certy if c.public_key() == klucz.public_key()), None)
    if not cert:
        raise ValueError("Klucz nie pasuje do certyfikatu. Wybierz plik .key zapisany przy tym samym wniosku.")
    try:
        ku = cert.extensions.get_extension_for_class(x509.KeyUsage).value
    except x509.ExtensionNotFound:
        ku = None
    if ku and not ku.digital_signature:
        raise ValueError("Tym certyfikatem nie można się zalogować: służy do faktur w trybie offline. "
                         "W Aplikacji Podatnika wybierz przeznaczenie „Uwierzytelnienie w systemie KSeF”.")
    if cert.not_valid_after_utc <= dt.datetime.now(dt.timezone.utc):
        raise ValueError(f"Certyfikat stracił ważność {_dzien(cert.not_valid_after_utc)}. Pobierz nowy w Aplikacji Podatnika KSeF.")
    if srodowisko != "test" and (cert.issuer == cert.subject or _cn(cert.issuer).startswith("TEST ")):
        raise ValueError("To certyfikat ze środowiska testowego. Tutaj nie zadziała.")
    return (cert.public_bytes(serialization.Encoding.PEM),
            klucz.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))


# ------------------------------------------------------------------ zapisany certyfikat
def para(zapis: dict):
    """(klucz, certyfikat) do podpisania logowania."""
    return serialization.load_pem_private_key(zapis["klucz"].encode(), None), x509.load_pem_x509_certificate(zapis["certyfikat"].encode())


def _cn(nazwa: x509.Name) -> str:
    return next((str(a.value) for a in nazwa.get_attributes_for_oid(NameOID.COMMON_NAME)), "")


def _dzien(d: dt.datetime) -> str:
    return f"{d.astimezone():%Y-%m-%d}"


def opis(zapis: dict | None) -> dict | None:
    """Dla okna i menu, bez klucza."""
    if not zapis:
        return None
    c, teraz = x509.load_pem_x509_certificate(zapis["certyfikat"].encode()), dt.datetime.now(dt.timezone.utc)
    dni = (c.not_valid_after_utc - teraz).days
    return {"nazwa": _cn(c.subject) or "bez nazwy", "wazny_do": _dzien(c.not_valid_after_utc),
            "wazny_od": _dzien(c.not_valid_before_utc) if c.not_valid_before_utc > teraz else "",
            "wygasl": c.not_valid_after_utc <= teraz, "konczy_sie": dni < DNI_OSTRZEZENIA, "dni": max(dni, 0)}


def poprawny(zapis) -> bool:
    """Wpis z kopii .konf: czy da się nim podpisać."""
    try:
        k, c = para(zapis)
        return k.public_key() == c.public_key()
    except Exception:  # noqa: BLE001
        return False


def sciezka(katalog_firmy: str, srodowisko: str) -> str:
    return os.path.join(katalog_firmy, nazwa_pliku(srodowisko))
