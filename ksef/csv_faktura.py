"""Eksport faktury FA(2)/FA(3) do CSV (separator ';', UTF-8) – jeden wiersz na pozycję faktury."""
from __future__ import annotations

import csv
import io
import os
import re
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from lxml import etree

from . import weryfikacja

# Układ kolumn pozycji: 4 grupy, 35 kolumn
KOLUMNY_POZYCJI = [
    # 1. Kontekst faktury
    "Nr KSeF", "Numer faktury", "Data wystawienia", "Data sprzedaży", "NIP sprzedawcy", "Sprzedawca",
    "NIP nabywcy", "Nabywca", "Waluta", "Typ faktury",
    # 2. Identyfikacja pozycji
    "Nr pozycji", "ID pozycji (UU_ID)", "Nazwa", "Indeks", "EAN/GTIN", "PKWiU", "CN", "PKOB",
    # 3. Ilości, ceny i wartości
    "Data dostawy/wykonania", "Jednostka", "Ilość", "Cena jedn. netto", "Cena jedn. brutto", "Rabat/opust",
    "Wartość netto", "Wartość brutto", "Kurs waluty",
    # 4. VAT i oznaczenia
    "Kwota VAT", "Stawka VAT", "Stawka VAT (OSS)", "Załącznik 15", "Akcyza", "GTU", "Procedura", "Stan przed korektą",
]
# kolumny spoza projektu – opcjonalnie na końcu wiersza pliku pojedynczej faktury (config "csv_kolumny_dodatkowe",
# domyślnie wyłączone: te dane są w pliku nagłówków faktury_RRRR-MM.csv)
KOLUMNY_DODATKOWE = [
    "Data przyjęcia w KSeF", "Adres sprzedawcy", "Razem netto", "Razem VAT", "Razem brutto",
    "Termin płatności", "Forma płatności", "Rachunek bankowy", "SHA-256 pliku",
]
KOLUMNY = KOLUMNY_POZYCJI + KOLUMNY_DODATKOWE
# sumy faktury – tylko w pierwszym wierszu faktury (tabela przestawna nie zdubluje kwot)
TYLKO_PIERWSZY = ("Razem netto", "Razem VAT", "Razem brutto")


def kolumny(dodatkowe=False) -> list[str]:
    return KOLUMNY if dodatkowe else KOLUMNY_POZYCJI


FORMY_PLATNOSCI = {"1": "gotówka", "2": "karta", "3": "bon", "4": "czek", "5": "kredyt", "6": "przelew", "7": "mobilna"}
# pola sum netto (P_13_*) i VAT (P_14_*) w FA(2)/FA(3); P_14_xW to VAT w PLN przy innej walucie – pomijamy
NETTO = ["P_13_1", "P_13_2", "P_13_3", "P_13_4", "P_13_5", "P_13_6_1", "P_13_6_2", "P_13_6_3",
         "P_13_7", "P_13_8", "P_13_9", "P_13_10", "P_13_11"]
VAT = ["P_14_1", "P_14_2", "P_14_3", "P_14_4", "P_14_5"]


def _xp(el, sciezka):
    return el.xpath("./" + "/".join(f"*[local-name()='{k}']" for k in sciezka.split("/")))


def _t(el, sciezka):
    r = _xp(el, sciezka)
    return (r[0].text or "").strip() if r else ""


def _liczba(v: str, przecinek: bool) -> str:
    if v in ("", None):
        return ""
    return v.replace(".", ",") if przecinek else v


def _dec(v: str) -> Decimal | None:
    try:
        return Decimal(v) if v not in ("", None) else None
    except InvalidOperation:
        return None


def kwoty_pozycji(poz) -> tuple[Decimal | None, Decimal | None, Decimal | None]:
    """(netto, VAT, brutto) pozycji. VAT: P_11Vat, a gdy go brak – z wartości i stawki P_12
    (stawki nienumeryczne: zw, np, oo, 0 KR… -> VAT 0). Faktury w cenach brutto (P_11A) – VAT wyliczony od brutto."""
    netto, brutto, vat = _dec(_t(poz, "P_11")), _dec(_t(poz, "P_11A")), _dec(_t(poz, "P_11Vat"))
    st = _t(poz, "P_12")
    stawka = Decimal(st) if re.fullmatch(r"\d+(\.\d+)?", st or "") else Decimal(0)
    q = Decimal("0.01")
    if vat is None:
        if netto is not None:
            vat = (netto * stawka / 100).quantize(q, ROUND_HALF_UP)
        elif brutto is not None:
            vat = (brutto * stawka / (100 + stawka)).quantize(q, ROUND_HALF_UP)
    if netto is None and brutto is not None and vat is not None:
        netto = brutto - vat
    if brutto is None and netto is not None and vat is not None:
        brutto = netto + vat
    return netto, vat, brutto


def data_z_numeru(numer_ksef: str) -> str:
    """Numer KSeF zawiera datę jego nadania (RRRRMMDD). Wg art. 106na ust. 3 ustawy o VAT faktura w KSeF
    jest otrzymana w dniu nadania numeru – ta data decyduje o okresie odliczenia VAT."""
    if re.match(r"^\d{10}-\d{8}-", numer_ksef or ""):
        d = numer_ksef.split("-")[1]
        return f"{d[:4]}-{d[4:6]}-{d[6:]}"
    return ""


def _suma(fa, pola) -> Decimal:
    s = Decimal(0)
    for p in pola:
        try:
            s += Decimal(_t(fa, p) or "0")
        except InvalidOperation:
            pass
    return s


SEPARATORY = (";", ",")
KODOWANIA = {"utf-8": "utf-8", "windows-1250": "cp1250"}


def _koduj(tekst: str, kodowanie: str, bom: bool) -> bytes:
    """UTF-8 (opcjonalnie z BOM) albo Windows-1250 (bez BOM; znaki spoza strony kodowej -> '?')."""
    kod = KODOWANIA.get(kodowanie.lower())
    if not kod:
        raise ValueError("kodowanie CSV: utf-8 albo windows-1250")
    if kod == "utf-8":
        return (b"\xef\xbb\xbf" if bom else b"") + tekst.encode("utf-8")
    return tekst.encode("cp1250", errors="replace")


def faktura_do_csv(xml: bytes, numer_ksef: str = "", data_ksef: str = "", przecinek_dziesietny=True,
                   bom=True, separator=";", kodowanie="utf-8", dodatkowe=False) -> bytes:
    """separator ';' -> kwoty z przecinkiem dziesiętnym (polski Excel; opcja przecinek_dziesietny);
    separator ',' -> kwoty zawsze z kropką (standard CSV), bez konfliktu z separatorem."""
    if separator not in SEPARATORY:
        raise ValueError("separator CSV: ';' albo ','")
    if separator == ",":
        przecinek_dziesietny = False
    doc = etree.fromstring(xml, etree.XMLParser(no_network=True, resolve_entities=False))
    fa = _xp(doc, "Fa")[0]
    p1, p2 = _xp(doc, "Podmiot1")[0], _xp(doc, "Podmiot2")[0]
    adres = ", ".join(x for x in (_t(p1, "Adres/AdresL1"), _t(p1, "Adres/AdresL2")) if x)
    netto, vat = _suma(fa, NETTO), _suma(fa, VAT)
    brutto = _t(fa, "P_15")
    kurs_fa = _t(fa, "KursWalutyZ")
    data_ksef = data_ksef or data_z_numeru(numer_ksef)
    wspolne = {
        "Nr KSeF": numer_ksef, "Numer faktury": _t(fa, "P_2"), "Data wystawienia": _t(fa, "P_1"),
        "Data sprzedaży": _t(fa, "P_6"),
        "NIP sprzedawcy": _t(p1, "DaneIdentyfikacyjne/NIP"), "Sprzedawca": _t(p1, "DaneIdentyfikacyjne/Nazwa"),
        "NIP nabywcy": _t(p2, "DaneIdentyfikacyjne/NIP"), "Nabywca": _t(p2, "DaneIdentyfikacyjne/Nazwa"),
        "Waluta": _t(fa, "KodWaluty"), "Typ faktury": _t(fa, "RodzajFaktury"),
        "Data przyjęcia w KSeF": data_ksef, "Adres sprzedawcy": adres,
        "Termin płatności": _t(fa, "Platnosc/TerminPlatnosci/Termin"),
        "Forma płatności": FORMY_PLATNOSCI.get(_t(fa, "Platnosc/FormaPlatnosci"), _t(fa, "Platnosc/FormaPlatnosci")),
        "Rachunek bankowy": _t(fa, "Platnosc/RachunekBankowy/NrRB"),
        "SHA-256 pliku": weryfikacja.sha256_b64(xml),
    }
    sumy = {"Razem netto": _liczba(f"{netto:.2f}", przecinek_dziesietny),
            "Razem VAT": _liczba(f"{vat:.2f}", przecinek_dziesietny),
            "Razem brutto": _liczba(brutto, przecinek_dziesietny)}
    L = lambda v: _liczba(v if isinstance(v, str) else (f"{v:.2f}" if v is not None else ""), przecinek_dziesietny)
    wiersze = _xp(fa, "FaWiersz") or [None]   # faktura bez pozycji (np. zaliczkowa) – jeden wiersz nagłówka
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=kolumny(dodatkowe), delimiter=separator, quoting=csv.QUOTE_MINIMAL,
                       lineterminator="\r\n", extrasaction="ignore")
    w.writeheader()
    for i, poz in enumerate(wiersze):
        r = dict(wspolne)
        r["Kurs waluty"] = L(kurs_fa) if kurs_fa else ""
        if poz is not None:
            pn, pv, pb = kwoty_pozycji(poz)
            r.update({
                "Nr pozycji": _t(poz, "NrWierszaFa"), "ID pozycji (UU_ID)": _t(poz, "UU_ID"), "Nazwa": _t(poz, "P_7"),
                "Indeks": _t(poz, "Indeks"), "EAN/GTIN": _t(poz, "GTIN"), "PKWiU": _t(poz, "PKWiU"),
                "CN": _t(poz, "CN"), "PKOB": _t(poz, "PKOB"),
                "Data dostawy/wykonania": _t(poz, "P_6A"), "Jednostka": _t(poz, "P_8A"), "Ilość": L(_t(poz, "P_8B")),
                "Cena jedn. netto": L(_t(poz, "P_9A")), "Cena jedn. brutto": L(_t(poz, "P_9B")),
                "Rabat/opust": L(_t(poz, "P_10")), "Wartość netto": L(pn), "Wartość brutto": L(pb),
                "Kwota VAT": L(pv), "Stawka VAT": _t(poz, "P_12"), "Stawka VAT (OSS)": _t(poz, "P_12_XII"),
                "Załącznik 15": _t(poz, "P_12_Zal_15"), "Akcyza": L(_t(poz, "KwotaAkcyzy")), "GTU": _t(poz, "GTU"),
                "Procedura": _t(poz, "Procedura"), "Stan przed korektą": _t(poz, "StanPrzed"),
            })
            if _t(poz, "KursWaluty"):
                r["Kurs waluty"] = L(_t(poz, "KursWaluty"))
        if i == 0:
            r.update(sumy)
        w.writerow({n: bez_formul(v) for n, v in r.items()})
    return _koduj(buf.getvalue(), kodowanie, bom)


def zapisz_csv(xml: bytes, sciezka: str, numer_ksef="", data_ksef="", przecinek_dziesietny=True, bom=True,
               separator=";", kodowanie="utf-8", dodatkowe=False):
    dane = faktura_do_csv(xml, numer_ksef, data_ksef, przecinek_dziesietny, bom, separator, kodowanie, dodatkowe)
    return _podmien(sciezka, dane)


def _podmien(cel: str, dane: bytes) -> str:
    tmp = cel + ".tmp"
    try:
        with open(tmp, "wb") as f:
            f.write(dane)
        os.replace(tmp, cel)
    finally:                            # np. pełny dysk
        if os.path.exists(tmp):
            os.remove(tmp)
    return cel


def _czytaj(sciezka) -> list[dict]:
    """Czyta CSV programu w dowolnym z obsługiwanych kodowań i separatorów."""
    surowe = open(sciezka, "rb").read()
    try:
        tekst = surowe.decode("utf-8-sig")
    except UnicodeDecodeError:
        tekst = surowe.decode("cp1250", errors="replace")
    naglowek = tekst.split("\n", 1)[0]
    sep = ";" if ("Nr KSeF;" in naglowek or "NumerKSeF;" in naglowek) else ","
    return list(csv.DictReader(io.StringIO(tekst, newline=""), delimiter=sep))


def data_ksef_z_csv(sciezka) -> str:
    """DataPrzyjeciaKSeF z istniejącego CSV (przy odświeżaniu do nowego formatu)."""
    try:
        if not os.path.exists(sciezka):
            return ""
        r = _czytaj(sciezka)[0]
        return r.get("Data przyjęcia w KSeF") or r.get("DataPrzyjeciaKSeF") or ""
    except (OSError, IndexError, csv.Error):
        return ""


def _korzen(xml: bytes) -> str:
    try:
        return etree.QName(etree.fromstring(xml, etree.XMLParser(no_network=True, resolve_entities=False))).localname
    except (etree.XMLSyntaxError, ValueError):
        return ""


def czy_xml(xml: bytes) -> bool:
    return bool(_korzen(xml))


def czy_fa(xml: bytes) -> bool:
    """Faktura FA(2)/FA(3). Faktury z PEF (zamówienia publiczne) KSeF też przekazuje, ale mają inny układ."""
    return _korzen(xml) == "Faktura"


def bez_formul(v):
    """Tekst z faktury zaczynający się jak formuła dostaje apostrof, inaczej Excel by ją wykonał. Liczby (także ujemne) bez zmian."""
    return "'" + v if isinstance(v, str) and v[:1] in ("=", "+", "-", "@", "\t", "\r") and not re.fullmatch(r"[-+]?[\d\s.,]+", v) else v


def aktualny_uklad(sciezka, dodatkowe=False) -> bool:
    """Czy plik CSV ma bieżący układ kolumn (inaczej trzeba go przeliczyć z XML)."""
    try:
        with open(sciezka, "rb") as f:
            surowe = f.readline()
        try:
            n = surowe.decode("utf-8-sig")
        except UnicodeDecodeError:
            n = surowe.decode("cp1250", errors="replace")
        sep = ";" if "Nr KSeF;" in n else ","
        return next(csv.reader([n.strip()], delimiter=sep)) == kolumny(dodatkowe)
    except (OSError, StopIteration):
        return False


# ---------------------------------------------------------------------------------------------
# Zestawienie miesięczne (model jak w JPK_V7 i rejestrach VAT):
#   faktury_RRRR-MM.csv    – 1 wiersz = 1 faktura (nagłówek: kontrahent, daty, sumy wg stawek, płatność, korekta)
#   stawki_vat_RRRR-MM.csv – 1 wiersz = 1 stawka VAT faktury (tabela VAT do rejestru zakupu, kwoty VAT w PLN)
#   pozycje_RRRR-MM.csv    – 1 wiersz = 1 pozycja (35 kolumn), do analizy kosztów i towarów
# Pliki łączy kolumna "Nr KSeF" (unikalny klucz, też do wykrywania duplikatów przy imporcie).
# Sumy w nagłówku i tabeli VAT są przepisane z pól faktury P_13_x/P_14_x (tak jak je liczy wystawca),
# a nie sumowane z pozycji – rejestr VAT musi zgadzać się z fakturą co do grosza.
# ---------------------------------------------------------------------------------------------
NIECZYTELNA = (etree.XMLSyntaxError, IndexError, ValueError, ArithmeticError)       # co rzuca uszkodzony plik albo faktura w innym formacie (PEF)
PREFIKSY_ZBIORCZE = ("zakupy_", "faktury_", "pozycje_", "stawki_vat_")

# pole netto, pole VAT, pole VAT w PLN, etykieta stawki, domyślna stawka (dla P_13_1/2 bierzemy stawkę z pozycji)
STAWKI = [
    ("P_13_1", "P_14_1", "P_14_1W", "23", ("23", "22")),
    ("P_13_2", "P_14_2", "P_14_2W", "8", ("8", "7")),
    ("P_13_3", "P_14_3", "P_14_3W", "5", ("5",)),
    ("P_13_4", "P_14_4", "P_14_4W", "4 (ryczałt taxi)", ()),
    ("P_13_5", "P_14_5", "", "OSS", ()),
    ("P_13_6_1", "", "", "0 KR", ()),
    ("P_13_6_2", "", "", "0 WDT", ()),
    ("P_13_6_3", "", "", "0 EX", ()),
    ("P_13_7", "", "", "zw", ()),
    ("P_13_8", "", "", "np I (poza krajem)", ()),
    ("P_13_9", "", "", "np II (art. 100)", ()),
    ("P_13_10", "", "", "oo (odwrotne obciążenie)", ()),
    ("P_13_11", "", "", "marża", ()),
]

KOLUMNY_FAKTURY = [
    "Nr KSeF", "Numer faktury", "Rodzaj faktury", "Data wystawienia", "Data sprzedaży", "Data otrzymania (KSeF)",
    "Okres od", "Okres do", "Miejsce wystawienia",
    "NIP sprzedawcy", "Prefiks VAT sprzedawcy", "Sprzedawca", "Kraj sprzedawcy", "Adres sprzedawcy",
    "NIP nabywcy", "Nabywca", "Waluta", "Kurs waluty",
    "Netto 23%", "VAT 23%", "Netto 8%", "VAT 8%", "Netto 5%", "VAT 5%", "Netto 4% taxi", "VAT 4% taxi",
    "Netto OSS", "VAT OSS", "Netto 0% kraj", "Netto 0% WDT", "Netto 0% eksport", "Netto zw",
    "Netto np poza krajem", "Netto np art. 100", "Netto odwrotne obciążenie", "Netto marża",
    "Razem netto", "Razem VAT", "Razem brutto", "Razem VAT w PLN",
    "MPP (split payment)", "Metoda kasowa", "Samofakturowanie", "Odwrotne obciążenie", "Podstawa zwolnienia",
    "Procedura marży",
    "Przyczyna korekty", "Typ korekty", "Korygowana: numer", "Korygowana: Nr KSeF", "Korygowana: data wystawienia",
    "Termin płatności", "Forma płatności", "Rachunek bankowy", "Zapłacono", "Data zapłaty",
    "Liczba pozycji", "SHA-256 pliku", "Plik XML", "Plik PDF",
]
_NAGLOWEK_STAWKI = {"P_13_1": ("Netto 23%", "VAT 23%"), "P_13_2": ("Netto 8%", "VAT 8%"),
                    "P_13_3": ("Netto 5%", "VAT 5%"), "P_13_4": ("Netto 4% taxi", "VAT 4% taxi"),
                    "P_13_5": ("Netto OSS", "VAT OSS"), "P_13_6_1": ("Netto 0% kraj", None),
                    "P_13_6_2": ("Netto 0% WDT", None), "P_13_6_3": ("Netto 0% eksport", None),
                    "P_13_7": ("Netto zw", None), "P_13_8": ("Netto np poza krajem", None),
                    "P_13_9": ("Netto np art. 100", None), "P_13_10": ("Netto odwrotne obciążenie", None),
                    "P_13_11": ("Netto marża", None)}

KOLUMNY_STAWKI = ["Nr KSeF", "Numer faktury", "Data wystawienia", "Data otrzymania (KSeF)", "NIP sprzedawcy",
                  "Sprzedawca", "Rodzaj faktury", "Stawka VAT", "Pole FA", "Netto", "VAT", "Waluta", "Kurs waluty",
                  "VAT w PLN"]


def _tak(v):
    return "tak" if v == "1" else ""


def naglowek_i_stawki(xml: bytes, numer_ksef="", data_ksef="", plik_xml="", plik_pdf=""):
    """(wiersz nagłówka faktury, lista wierszy tabeli VAT) – wartości liczbowe jako Decimal/str."""
    doc = etree.fromstring(xml, etree.XMLParser(no_network=True, resolve_entities=False))
    fa = _xp(doc, "Fa")[0]
    p1, p2 = _xp(doc, "Podmiot1")[0], _xp(doc, "Podmiot2")[0]
    waluta = _t(fa, "KodWaluty") or "PLN"
    pozycje = _xp(fa, "FaWiersz")
    stawki_poz = {_t(p, "P_12") for p in pozycje}
    kurs = _t(fa, "KursWalutyZ") or next((_t(p, "KursWaluty") for p in pozycje if _t(p, "KursWaluty")), "")
    data_ksef = data_ksef or data_z_numeru(numer_ksef)
    kor = _xp(fa, "DaneFaKorygowanej")
    zw = _xp(fa, "Adnotacje/Zwolnienie")
    podstawa = ""
    if zw:
        podstawa = " ".join(x for x in (_t(zw[0], "P_19A"), _t(zw[0], "P_19B"), _t(zw[0], "P_19C")) if x)
    r = {
        "Nr KSeF": numer_ksef, "Numer faktury": _t(fa, "P_2"), "Rodzaj faktury": _t(fa, "RodzajFaktury"),
        "Data wystawienia": _t(fa, "P_1"), "Data sprzedaży": _t(fa, "P_6"), "Data otrzymania (KSeF)": data_ksef,
        "Okres od": _t(fa, "OkresFa/P_6_Od"), "Okres do": _t(fa, "OkresFa/P_6_Do"), "Miejsce wystawienia": _t(fa, "P_1M"),
        "NIP sprzedawcy": _t(p1, "DaneIdentyfikacyjne/NIP"), "Prefiks VAT sprzedawcy": _t(p1, "PrefiksPodatnika"),
        "Sprzedawca": _t(p1, "DaneIdentyfikacyjne/Nazwa"), "Kraj sprzedawcy": _t(p1, "Adres/KodKraju"),
        "Adres sprzedawcy": ", ".join(x for x in (_t(p1, "Adres/AdresL1"), _t(p1, "Adres/AdresL2")) if x),
        "NIP nabywcy": _t(p2, "DaneIdentyfikacyjne/NIP"), "Nabywca": _t(p2, "DaneIdentyfikacyjne/Nazwa"),
        "Waluta": waluta, "Kurs waluty": kurs,
        "Razem brutto": _dec(_t(fa, "P_15")),
        "MPP (split payment)": _tak(_t(fa, "Adnotacje/P_18A")), "Metoda kasowa": _tak(_t(fa, "Adnotacje/P_16")),
        "Samofakturowanie": _tak(_t(fa, "Adnotacje/P_17")), "Odwrotne obciążenie": _tak(_t(fa, "Adnotacje/P_18")),
        "Podstawa zwolnienia": podstawa,
        "Procedura marży": _tak(_t(fa, "Adnotacje/PMarzy/P_PMarzy")),
        "Przyczyna korekty": _t(fa, "PrzyczynaKorekty"), "Typ korekty": _t(fa, "TypKorekty"),
        "Korygowana: numer": " | ".join(_t(k, "NrFaKorygowanej") for k in kor),
        "Korygowana: Nr KSeF": " | ".join(_t(k, "NrKSeFFaKorygowanej") for k in kor),
        "Korygowana: data wystawienia": " | ".join(_t(k, "DataWystFaKorygowanej") for k in kor),
        "Termin płatności": " | ".join(t.text.strip() for t in _xp(fa, "Platnosc/TerminPlatnosci/Termin") if t.text),
        "Forma płatności": FORMY_PLATNOSCI.get(_t(fa, "Platnosc/FormaPlatnosci"), _t(fa, "Platnosc/FormaPlatnosci")),
        "Rachunek bankowy": _t(fa, "Platnosc/RachunekBankowy/NrRB"),
        "Zapłacono": _tak(_t(fa, "Platnosc/Zaplacono")), "Data zapłaty": _t(fa, "Platnosc/DataZaplaty"),
        "Liczba pozycji": str(len(pozycje)), "SHA-256 pliku": weryfikacja.sha256_b64(xml),
        "Plik XML": plik_xml, "Plik PDF": plik_pdf,
    }
    netto_razem = vat_razem = vat_pln = Decimal(0)
    stawki = []
    for pn, pv, pw, etykieta, z_pozycji in STAWKI:
        n, v, w = _dec(_t(fa, pn)), _dec(_t(fa, pv)) if pv else None, _dec(_t(fa, pw)) if pw else None
        kol_n, kol_v = _NAGLOWEK_STAWKI[pn]
        r[kol_n] = n
        if kol_v:
            r[kol_v] = v
        if n is None and v is None:
            continue
        netto_razem += n or 0
        vat_razem += v or 0
        if w is None:
            w = (v or Decimal(0)) if waluta == "PLN" else (
                ((v or 0) * Decimal(kurs)).quantize(Decimal("0.01"), ROUND_HALF_UP) if kurs and v else Decimal(0))
        vat_pln += w
        stawka = next((s for s in z_pozycji if s in stawki_poz), etykieta)
        stawki.append({"Nr KSeF": numer_ksef, "Numer faktury": r["Numer faktury"],
                       "Data wystawienia": r["Data wystawienia"], "Data otrzymania (KSeF)": data_ksef,
                       "NIP sprzedawcy": r["NIP sprzedawcy"], "Sprzedawca": r["Sprzedawca"],
                       "Rodzaj faktury": r["Rodzaj faktury"], "Stawka VAT": stawka, "Pole FA": pn,
                       "Netto": n or Decimal(0), "VAT": v if pv else None, "Waluta": waluta, "Kurs waluty": kurs,
                       "VAT w PLN": w if pv else None})
    r.update({"Razem netto": netto_razem, "Razem VAT": vat_razem, "Razem VAT w PLN": vat_pln})
    return r, stawki


def _wiersze_pozycji(xml, numer_ksef, data_ksef, przecinek):
    b = faktura_do_csv(xml, numer_ksef, data_ksef, przecinek, bom=False, separator=";", kodowanie="utf-8")
    return list(csv.DictReader(io.StringIO(b.decode("utf-8"), newline=""), delimiter=";"))


def _formatuj(wiersz: dict, przecinek: bool) -> dict:
    out = {}
    for k, v in wiersz.items():
        if isinstance(v, Decimal):
            v = f"{v:.2f}"
            out[k] = v.replace(".", ",") if przecinek else v
        elif v is None:
            out[k] = ""
        elif k.startswith("Kurs") and przecinek:
            out[k] = v.replace(".", ",")
        else:
            out[k] = bez_formul(v)
    return out


def _zapisz(cel, kolumny_, wiersze, separator, kodowanie, bom):
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=kolumny_, delimiter=separator, quoting=csv.QUOTE_MINIMAL,
                       lineterminator="\r\n", extrasaction="ignore")
    w.writeheader()
    w.writerows(wiersze)
    return _podmien(cel, _koduj(buf.getvalue(), kodowanie, bom))


def zbiorczy_miesiac(katalog_miesiaca: str, miesiac: str, bom=True, separator=";", kodowanie="utf-8",
                     przecinek_dziesietny=True, katalog_bazowy: str | None = None) -> list[str]:
    """Buduje w <miesiąc>/CSV pliki faktury_, stawki_vat_ i pozycje_<RRRR-MM>.csv z plików XML miesiąca.
    Nazwa pliku XML kończy się numerem KSeF (…_<NrKSeF>.xml). Zwraca listę zapisanych plików."""
    if separator not in SEPARATORY:
        raise ValueError("separator CSV: ';' albo ','")
    przecinek = przecinek_dziesietny and separator == ";"
    kx, kc = os.path.join(katalog_miesiaca, "XML"), os.path.join(katalog_miesiaca, "CSV")
    if not os.path.isdir(kx):
        return []
    faktury, stawki, pozycje = [], [], []
    for f in sorted(os.listdir(kx)):
        if not f.endswith(".xml"):
            continue
        px = os.path.join(kx, f)
        nr = f[:-4].rsplit("_", 1)[-1]
        nr = nr if re.match(r"^\d{10}-\d{8}-", nr) else ""
        pp = os.path.join(katalog_miesiaca, "PDF", f[:-4] + ".pdf")
        rel = (lambda p: os.path.relpath(p, katalog_bazowy)) if katalog_bazowy else os.path.basename
        xml = open(px, "rb").read()
        try:
            n, s = naglowek_i_stawki(xml, nr, "", rel(px), rel(pp) if os.path.exists(pp) else "")
            poz = _wiersze_pozycji(xml, nr, n["Data otrzymania (KSeF)"], przecinek)
        except NIECZYTELNA as e:                # jeden zły plik nie zabiera zestawienia pozostałym
            print(f"  CSV zbiorczy: pominięty plik {f} ({type(e).__name__})")
            continue
        faktury.append(n)
        stawki.extend(s)
        pozycje.extend(poz)
    if not faktury:
        return []
    os.makedirs(kc, exist_ok=True)
    klucz = lambda r: (r.get("Data otrzymania (KSeF)") or "", r.get("Nr KSeF") or "")
    faktury.sort(key=klucz)
    stawki.sort(key=klucz)
    kol = {r["Nr KSeF"]: i for i, r in enumerate(faktury)}
    pozycje.sort(key=lambda r: (kol.get(r["Nr KSeF"], 0), int(r.get("Nr pozycji") or 0)))
    stary = os.path.join(kc, f"zakupy_{miesiac}.csv")      # dawny jeden plik zbiorczy – zastąpiony przez trzy
    if os.path.exists(stary):
        os.remove(stary)
    return [
        _zapisz(os.path.join(kc, f"faktury_{miesiac}.csv"), KOLUMNY_FAKTURY,
                [_formatuj(r, przecinek) for r in faktury], separator, kodowanie, bom),
        _zapisz(os.path.join(kc, f"stawki_vat_{miesiac}.csv"), KOLUMNY_STAWKI,
                [_formatuj(r, przecinek) for r in stawki], separator, kodowanie, bom),
        _zapisz(os.path.join(kc, f"pozycje_{miesiac}.csv"), KOLUMNY_POZYCJI, pozycje, separator, kodowanie, bom),
    ]
