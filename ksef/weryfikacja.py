"""Kontrola zgodności: skrót SHA-256 pliku faktury i skrót podany przez KSeF (invoiceHash)."""
from __future__ import annotations

import base64
import glob
import hashlib
import json
import os


def sha256_b64(dane: bytes) -> str:
    return base64.b64encode(hashlib.sha256(dane).digest()).decode()


def sprawdz(xml: bytes, skrot_ksef: str | None = None) -> dict:
    """'zgodne' = True tylko wtedy, gdy skrót z KSeF jest znany i taki sam jak skrót pliku."""
    lokalny = sha256_b64(xml)
    return {"sha256_pliku": lokalny, "skrot_ksef": skrot_ksef, "zgodne": skrot_ksef == lokalny}


def skroty(katalog_danych: str) -> dict:
    """{numer KSeF: skrót podany przez KSeF} wszystkich firm."""
    hashe = {}
    for p in glob.glob(os.path.join(glob.escape(katalog_danych), "firmy", "*", "hashe_zakup.json")):
        with open(p, encoding="utf-8") as fh:
            hashe.update(json.load(fh))
    return hashe
