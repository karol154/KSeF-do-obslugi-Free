"""Klient KSeF 2.0 (Krajowy System e-Faktur), wersja Free: tylko odbiór faktur, jedna firma."""

ENVIRONMENTS = {
    "test": "https://api-test.ksef.mf.gov.pl/v2",
    "demo": "https://api-demo.ksef.mf.gov.pl/v2",
    "prod": "https://api.ksef.mf.gov.pl/v2",
}

# każda wydana zmiana ma nowy numer: Darmowa 1, Darmowa 1a ... Darmowa 1z, Darmowa 2, Darmowa 2a... Opis w ZMIANY.md, wydanie: deploy/wydaj.sh.
# Numery 1, 2, 3... bez słowa "Darmowa" należą do pełnego programu, który jest osobno.
# W oknie i komunikatach program nazywa się "Free_2l" (NAZWA), a w menu Cockpita zawsze "KSeF", bez numeru (deploy/cockpit/manifest.json). Tutaj i w nagłówkach ZMIANY.md zostaje słowo "Darmowa": po nim
# rozpoznają numer programy Darmowa 1 do 1k, które są już na serwerach, więc bez niego nie dałoby się wrócić i zaktualizować.
__version__ = "Darmowa 2l"
NAZWA = __version__.replace("Darmowa ", "Free_")
