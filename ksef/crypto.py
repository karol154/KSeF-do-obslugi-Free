"""Kryptografia KSeF: certyfikaty testowe, podpis XAdES, szyfrowanie tokena."""
from __future__ import annotations

import base64
import datetime as dt
import hashlib
import os
from copy import deepcopy

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, padding, rsa, utils
from cryptography.x509.oid import NameOID
from lxml import etree

DS = "http://www.w3.org/2000/09/xmldsig#"
XADES = "http://uri.etsi.org/01903/v1.3.2#"
EXC_C14N = "http://www.w3.org/2001/10/xml-exc-c14n#"
ENVELOPED = "http://www.w3.org/2000/09/xmldsig#enveloped-signature"
RSA_SHA256 = "http://www.w3.org/2001/04/xmldsig-more#rsa-sha256"
ECDSA_SHA256 = "http://www.w3.org/2001/04/xmldsig-more#ecdsa-sha256"
SHA256 = "http://www.w3.org/2001/04/xmlenc#sha256"
SIGNED_PROPS_TYPE = "http://uri.etsi.org/01903#SignedProperties"


# ---------------------------------------------------------------- certyfikaty
def certyfikat_testowy_osoby(nip: str, imie: str, nazwisko: str):
    """Samopodpisany certyfikat osoby fizycznej (odpowiednik kwalifikowanego).

    Atrybut serialNumber = TINPL-<NIP> – KSeF (tylko środowisko TEST) rozpozna
    z niego NIP i potraktuje podpisującego jako właściciela kontekstu NIP.
    """
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    subject = x509.Name([
        x509.NameAttribute(NameOID.GIVEN_NAME, imie),
        x509.NameAttribute(NameOID.SURNAME, nazwisko),
        x509.NameAttribute(NameOID.SERIAL_NUMBER, f"TINPL-{nip}"),
        x509.NameAttribute(NameOID.COMMON_NAME, f"{imie} {nazwisko}"),
        x509.NameAttribute(NameOID.COUNTRY_NAME, "PL"),
    ])
    teraz = dt.datetime.now(dt.timezone.utc)
    cert = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(subject)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(teraz - dt.timedelta(minutes=61))
        .not_valid_after(teraz + dt.timedelta(days=730))
        .add_extension(x509.KeyUsage(True, True, False, False, False, False, False, False, False), critical=True)
        .sign(key, hashes.SHA256())
    )
    return key, cert


def zapisz_klucz_i_cert(key, cert, katalog: str):
    os.makedirs(katalog, exist_ok=True)
    kp = os.path.join(katalog, "klucz.pem")
    with open(kp, "wb") as f:
        f.write(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                  serialization.NoEncryption()))
    os.chmod(kp, 0o600)
    with open(os.path.join(katalog, "certyfikat.pem"), "wb") as f:
        f.write(cert.public_bytes(serialization.Encoding.PEM))


def wczytaj_klucz_i_cert(katalog: str):
    with open(os.path.join(katalog, "klucz.pem"), "rb") as f:
        key = serialization.load_pem_private_key(f.read(), password=None)
    with open(os.path.join(katalog, "certyfikat.pem"), "rb") as f:
        cert = x509.load_pem_x509_certificate(f.read())
    return key, cert


# ---------------------------------------------------------------- XAdES
def _c14n(el) -> bytes:
    return etree.tostring(el, method="c14n", exclusive=True, with_comments=False)


def _b64sha256(data: bytes) -> str:
    return base64.b64encode(hashlib.sha256(data).digest()).decode()


def _ds(tag):
    return f"{{{DS}}}{tag}"


def _xa(tag):
    return f"{{{XADES}}}{tag}"


def _podpisz(key, dane: bytes) -> bytes:
    if not isinstance(key, ec.EllipticCurvePrivateKey):
        return key.sign(dane, padding.PKCS1v15(), hashes.SHA256())
    # XML Signature nie używa zapisu DER: ma być samo R i S, każde uzupełnione zerami do długości klucza
    r, s = utils.decode_dss_signature(key.sign(dane, ec.ECDSA(hashes.SHA256())))
    n = (key.key_size + 7) // 8
    return r.to_bytes(n, "big") + s.to_bytes(n, "big")


def _sprawdz_podpis(pub, podpis: bytes, dane: bytes):
    if not isinstance(pub, ec.EllipticCurvePublicKey):
        return pub.verify(podpis, dane, padding.PKCS1v15(), hashes.SHA256())
    n = len(podpis) // 2
    pub.verify(utils.encode_dss_signature(int.from_bytes(podpis[:n], "big"), int.from_bytes(podpis[n:], "big")), dane, ec.ECDSA(hashes.SHA256()))


def podpisz_xades(xml: bytes, key, cert) -> bytes:
    """Podpis XAdES-BES otaczany (enveloped), RSA-SHA256 albo ECDSA-SHA256, exc-c14n – zgodny z wymaganiami KSeF."""
    parser = etree.XMLParser(remove_blank_text=False, resolve_entities=False, no_network=True)
    root = etree.fromstring(xml, parser)

    sig = etree.SubElement(root, _ds("Signature"), nsmap={"ds": DS})
    sig.set("Id", "Signature")
    si = etree.SubElement(sig, _ds("SignedInfo"))
    etree.SubElement(si, _ds("CanonicalizationMethod"), Algorithm=EXC_C14N)
    etree.SubElement(si, _ds("SignatureMethod"), Algorithm=ECDSA_SHA256 if isinstance(key, ec.EllipticCurvePrivateKey) else RSA_SHA256)

    ref_doc = etree.SubElement(si, _ds("Reference"), URI="")
    tr = etree.SubElement(ref_doc, _ds("Transforms"))
    etree.SubElement(tr, _ds("Transform"), Algorithm=ENVELOPED)
    etree.SubElement(tr, _ds("Transform"), Algorithm=EXC_C14N)
    etree.SubElement(ref_doc, _ds("DigestMethod"), Algorithm=SHA256)
    dv_doc = etree.SubElement(ref_doc, _ds("DigestValue"))

    ref_sp = etree.SubElement(si, _ds("Reference"), URI="#SignedProperties", Type=SIGNED_PROPS_TYPE)
    tr2 = etree.SubElement(ref_sp, _ds("Transforms"))
    etree.SubElement(tr2, _ds("Transform"), Algorithm=EXC_C14N)
    etree.SubElement(ref_sp, _ds("DigestMethod"), Algorithm=SHA256)
    dv_sp = etree.SubElement(ref_sp, _ds("DigestValue"))

    sv = etree.SubElement(sig, _ds("SignatureValue"))
    ki = etree.SubElement(sig, _ds("KeyInfo"))
    xd = etree.SubElement(ki, _ds("X509Data"))
    etree.SubElement(xd, _ds("X509Certificate")).text = base64.b64encode(
        cert.public_bytes(serialization.Encoding.DER)).decode()

    obj = etree.SubElement(sig, _ds("Object"))
    qp = etree.SubElement(obj, _xa("QualifyingProperties"), nsmap={"xades": XADES}, Target="#Signature")
    sp = etree.SubElement(qp, _xa("SignedProperties"), Id="SignedProperties")
    ssp = etree.SubElement(sp, _xa("SignedSignatureProperties"))
    czas = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(minutes=1)).replace(microsecond=0)
    etree.SubElement(ssp, _xa("SigningTime")).text = czas.isoformat().replace("+00:00", "Z")
    sc = etree.SubElement(ssp, _xa("SigningCertificate"))
    c = etree.SubElement(sc, _xa("Cert"))
    cd = etree.SubElement(c, _xa("CertDigest"))
    etree.SubElement(cd, _ds("DigestMethod"), Algorithm=SHA256)
    etree.SubElement(cd, _ds("DigestValue")).text = _b64sha256(cert.public_bytes(serialization.Encoding.DER))
    iss = etree.SubElement(c, _xa("IssuerSerial"))
    etree.SubElement(iss, _ds("X509IssuerName")).text = cert.issuer.rfc4514_string()
    etree.SubElement(iss, _ds("X509SerialNumber")).text = str(cert.serial_number)

    # 1) skrót dokumentu bez podpisu (transformata enveloped-signature)
    kopia = deepcopy(root)
    for s in kopia.findall(_ds("Signature")):
        kopia.remove(s)
    dv_doc.text = _b64sha256(_c14n(kopia))
    # 2) skrót SignedProperties
    dv_sp.text = _b64sha256(_c14n(sp))
    # 3) podpis SignedInfo
    sv.text = base64.b64encode(_podpisz(key, _c14n(si))).decode()

    return etree.tostring(root, xml_declaration=True, encoding="utf-8")


def weryfikuj_xades(signed_xml: bytes) -> list[str]:
    """Lokalna weryfikacja podpisu (do autotestu). Zwraca listę błędów (pusta = OK)."""
    bledy = []
    root = etree.fromstring(signed_xml, etree.XMLParser(no_network=True, resolve_entities=False))
    sig = root.find(_ds("Signature"))
    if sig is None:
        return ["brak ds:Signature"]
    si = sig.find(_ds("SignedInfo"))
    cert_b64 = sig.find(f"{_ds('KeyInfo')}/{_ds('X509Data')}/{_ds('X509Certificate')}").text
    cert = x509.load_der_x509_certificate(base64.b64decode(cert_b64))
    for ref in si.findall(_ds("Reference")):
        uri = ref.get("URI")
        if uri == "":
            kopia = deepcopy(root)
            kopia.remove(kopia.find(_ds("Signature")))
            dane = _c14n(kopia)
        else:
            el = sig.xpath(f"//*[@Id='{uri[1:]}']")[0]
            dane = _c14n(el)
        if _b64sha256(dane) != ref.find(_ds("DigestValue")).text:
            bledy.append(f"niezgodny skrót referencji {uri!r}")
    try:
        _sprawdz_podpis(cert.public_key(), base64.b64decode(sig.find(_ds("SignatureValue")).text), _c14n(si))
    except Exception as e:  # noqa: BLE001
        bledy.append(f"niepoprawny podpis SignedInfo: {e}")
    return bledy


# ---------------------------------------------------------------- szyfrowanie
def _klucz_publiczny_z_certyfikatu(cert_b64: str):
    return x509.load_der_x509_certificate(base64.b64decode(cert_b64)).public_key()


def _oaep():
    return padding.OAEP(mgf=padding.MGF1(hashes.SHA256()), algorithm=hashes.SHA256(), label=None)


def zaszyfruj_token_ksef(token: str, timestamp_ms: int, cert_b64: str) -> str:
    """RSA-OAEP(SHA-256) z ciągu 'token|timestampMs' – do POST /auth/ksef-token."""
    pub = _klucz_publiczny_z_certyfikatu(cert_b64)
    return base64.b64encode(pub.encrypt(f"{token}|{timestamp_ms}".encode(), _oaep())).decode()


def sha256_b64(dane: bytes) -> str:
    return _b64sha256(dane)
