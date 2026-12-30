"""Generowanie i walidacja numerów NIP (do fikcyjnych firm testowych)."""
import random
import re

WAGI = (6, 5, 7, 2, 3, 4, 5, 6, 7)
# wzorzec z XSD (etd:TNrNIP)
WZORZEC_XSD = re.compile(r"^[1-9]((\d[1-9])|([1-9]\d))\d{7}$")


def suma_kontrolna(pierwsze9: str) -> int:
    return sum(int(c) * w for c, w in zip(pierwsze9, WAGI)) % 11


def czy_poprawny(nip: str) -> bool:
    nip = re.sub(r"[\s-]", "", nip)
    if not re.fullmatch(r"\d{10}", nip) or not WZORZEC_XSD.match(nip):
        return False
    k = suma_kontrolna(nip[:9])
    return k != 10 and k == int(nip[9])


def losowy_nip(rng: random.Random | None = None) -> str:
    """Zwraca losowy NIP z poprawną cyfrą kontrolną, zgodny ze wzorcem XSD."""
    rng = rng or random.SystemRandom()
    while True:
        cyfry = str(rng.randint(1, 9)) + "".join(str(rng.randint(0, 9)) for _ in range(8))
        k = suma_kontrolna(cyfry)
        if k == 10:
            continue
        nip = cyfry + str(k)
        if czy_poprawny(nip):
            return nip
