"""Raport Excel (.xlsx) z odebranych faktur. Zakładki wybiera się w oknie (zestawy.py)."""
from __future__ import annotations

import datetime as dt
import glob
import os

from lxml import etree
from openpyxl import Workbook

from . import analizy, antyscam, arkusze, biala_lista, csv_faktura, odebrane, oznaczenia, weryfikacja, wykaz, zestawienie, zestawy


def _dane_faktury(xml: bytes, numer_ksef: str, stawki: bool = False) -> dict:
    doc = etree.fromstring(xml, etree.XMLParser(no_network=True, resolve_entities=False))
    fa = csv_faktura._xp(doc, "Fa")[0]
    p1, p2 = csv_faktura._xp(doc, "Podmiot1")[0], csv_faktura._xp(doc, "Podmiot2")[0]
    t = csv_faktura._t
    a = analizy.dane_faktury(doc, fa)
    w = wykaz.kwoty(fa, a)
    teksty = lambda *sciezki: [" ".join((x.text or "").split()) for s in sciezki for x in csv_faktura._xp(fa, s)]
    return {**({"odebrane": odebrane.wiersz(fa, numer_ksef, a, w)} if stawki else {}),
            "numer": t(fa, "P_2"), "data": t(fa, "P_1"), "przyjeta": csv_faktura.data_z_numeru(numer_ksef) or t(fa, "P_1"), "waluta": t(fa, "KodWaluty"),
            "sprzedawca_nip": t(p1, "DaneIdentyfikacyjne/NIP"), "sprzedawca": t(p1, "DaneIdentyfikacyjne/Nazwa"),
            "nabywca_nip": t(p2, "DaneIdentyfikacyjne/NIP"), "nabywca": t(p2, "DaneIdentyfikacyjne/Nazwa"),
            "netto": float(csv_faktura._suma(fa, csv_faktura.NETTO)),
            "vat": float(csv_faktura._suma(fa, csv_faktura.VAT)),
            "brutto": float(a["brutto"]), "a": a, "status": oznaczenia.status(a), "w": w, "csv": wykaz.wiersz(doc, fa, numer_ksef, a),
            "korygowane": [(t(k, "NrFaKorygowanej"), t(k, "NrKSeFFaKorygowanej") or "poza KSeF") for k in csv_faktura._xp(fa, "DaneFaKorygowanej")],
            "opisy": teksty("FaWiersz/P_7", "Zamowienie/ZamowienieWiersz/P_7Z", "DodatkowyOpis/Wartosc"),
            "z_umowa": bool(teksty("WarunkiTransakcji/Umowy/NrUmowy", "WarunkiTransakcji/Zamowienia/NrZamowienia")), "z_okresem": bool(teksty("OkresFa/P_6_Od")),
            "rachunki": [(n, faktor) for s, faktor in (("RachunekBankowy", False), ("RachunekBankowyFaktora", True)) for n in teksty(f"Platnosc/{s}/NrRB") if n],
            "przelew": _do_przelewu(fa, p1)}


def _do_przelewu(fa, sprzedawca) -> dict:
    """Pola potrzebne tylko w zakładce Przelewy."""
    t, xp = csv_faktura._t, csv_faktura._xp
    banki = {}
    for r in (*xp(fa, "Platnosc/RachunekBankowy"), *xp(fa, "Platnosc/RachunekBankowyFaktora")):
        swift = t(r, "SWIFT")
        banki[" ".join(t(r, "NrRB").split())] = ", ".join(x for x in (t(r, "NazwaBanku"), f"SWIFT {swift}" if swift else "") if x)
    return {"banki": banki, "adres": ", ".join(x for x in (t(sprzedawca, f"Adres/{k}") for k in ("AdresL1", "AdresL2", "KodKraju")) if x),
            "terminy": sorted(x for e in xp(fa, "Platnosc/TerminPlatnosci/Termin") if (x := (e.text or "").strip())),
            "skonto": " ".join(x for x in (t(fa, "Platnosc/Skonto/WysokoscSkonta"), t(fa, "Platnosc/Skonto/WarunkiSkonta")) if x),
            "mpp": t(fa, "Adnotacje/P_18A") == "1"}


def _numer(sciezka: str) -> str:
    return os.path.basename(sciezka)[:-4].rsplit("_", 1)[-1]


def _miesiac(sciezka: str) -> str:
    """Folder miesiąca: .../RRRR/RRRR-MM/XML/plik."""
    return os.path.basename(os.path.dirname(os.path.dirname(sciezka)))


def w_okresie(od, do, sciezka: str) -> bool:
    """Decyduje dzień z numeru KSeF, czyli ta sama data, którą widać na liście. Folder miesiąca bywał do wersji 1x o miesiąc późniejszy.
    Plik z nazwą bez numeru KSeF: folder miesiąca."""
    if not od:
        return True
    dzien = csv_faktura.data_z_numeru(_numer(sciezka))
    return f"{od}" <= dzien <= f"{do}" if dzien else f"{od:%Y-%m}" <= _miesiac(sciezka) <= f"{do:%Y-%m}"


def _pliki(katalog_odebrane, foldery) -> list[str]:
    return sorted(glob.glob(os.path.join(glob.escape(os.path.join(katalog_odebrane, foldery["zakup"])), "*", "*", "XML", "*.xml")))


def _bez_powtorzen(pliki: list[str], hashe: dict) -> tuple[list[str], dict[str, int]]:
    """Ta sama faktura (numer KSeF) w kilku plikach liczy się raz. Zostaje plik zgodny z KSeF, a gdy tego nie wiadomo, pierwszy czytelny.
    Drugi wynik: {numer KSeF: ile jest plików}. Pliki bez numeru KSeF w nazwie zostają wszystkie."""
    grupy = {}
    for p in pliki:
        nr = _numer(p)
        grupy.setdefault(nr if csv_faktura.data_z_numeru(nr) else p, []).append(p)

    def ocena(p):
        xml = xml_lub_nic(p)
        return 0 if hashe.get(_numer(p)) and weryfikacja.sprawdz(xml, hashe[_numer(p)])["zgodne"] else 1 if csv_faktura.czy_xml(xml) else 2
    return [l[0] if len(l) == 1 else min(l, key=ocena) for l in grupy.values()], {nr: len(l) for nr, l in grupy.items() if len(l) > 1}


def zbierz(katalog_odebrane: str, foldery: dict, katalog_danych: str, okres: str | None = None, nip: str | None = None, do_filtra: bool = False,
           stawki: bool = False) -> dict:
    """okres: 'RRRR', 'RRRR-MM', 'RRRR-MM-DD..RRRR-MM-DD' albo None (wszystko); nip: tylko faktury tej firmy.
    Według daty przyjęcia w KSeF (tak jak foldery). do_filtra: wynik filtra Anty-scam, bez okresu raportu; czyta tylko faktury
    potrzebne przy ustawionym w filtrze okresie i dodaje "filtr_od" oraz "starsze" (ile faktur jest sprzed niego).
    stawki: dodaje kwoty według stawek VAT ("odebrane"), potrzebne w zakładkach Odebrane i Stawki VAT."""
    od, do = analizy.granice(okres)
    zakres_dni = bool(okres and ".." in okres)
    hashe = weryfikacja.skroty(katalog_danych)
    sprawdzone, ozn = antyscam.wczytaj(katalog_danych), oznaczenia.wczytaj(katalog_danych)
    pliki, powtorzone = _bez_powtorzen(_pliki(katalog_odebrane, foldery), hashe)
    pierwsze = antyscam.pierwsze(_numer(p) for p in pliki)
    filtr_od, potrzebne, starsze = None, None, 0
    if do_filtra and (filtr_od := antyscam.poczatek(sprawdzone["filtr"]["okres"], dt.date.today())):
        potrzebne, starsze = antyscam.do_przeczytania(map(_numer, pliki), filtr_od, sprawdzone["sprawdzone"])
    faktury, nieczytelne = [], []

    def wczytaj(xml_p, nr):
        plik = os.path.relpath(xml_p, katalog_odebrane)
        try:
            with open(xml_p, "rb") as fh:
                xml = fh.read()
            d = _dane_faktury(xml, nr, stawki)
        except (OSError, *csv_faktura.NIECZYTELNA):        # jeden zły plik nie może wyłączyć listy, filtra i raportu
            nieczytelne.append({"plik": plik, "powod": "plik jest pusty albo uszkodzony" if not csv_faktura.czy_xml(xml_lub_nic(xml_p)) else "inny format niż FA (np. PEF)"})
            return None
        if (nip and d["nabywca_nip"] != nip) or (zakres_dni and not csv_faktura.data_z_numeru(nr) and not f"{od}" <= d["przyjeta"][:10] <= f"{do}"):
            return None
        wer = weryfikacja.sprawdz(xml, hashe.get(nr))
        zgodny = ("tak" if wer["zgodne"] else "NIE") if hashe.get(nr) else "brak skrótu KSeF"
        f = {**d, "numer_ksef": nr, "sha256": wer["sha256_pliku"], "sha_zgodny": zgodny, "miesiac": _miesiac(xml_p), "plik": plik}
        if stawki:
            f["odebrane"]["Plik"] = plik
        oznaczenia.naloz(f, ozn)
        faktury.append(f)
        antyscam.naloz(f, sprawdzone, pierwsze)
        return f
    pominiete = {}
    for xml_p in pliki:
        if not w_okresie(od, do, xml_p):
            continue
        nr = _numer(xml_p)
        if potrzebne is not None and nr not in potrzebne:
            pominiete[nr] = xml_p
            continue
        wczytaj(xml_p, nr)
    # najstarsza faktura firmy bywa bez konta: wtedy wzorem jest pierwsza, na której konto było
    for nr in antyscam.do_doczytania(faktury, pominiete, filtr_od):
        nip_dostawcy = antyscam.nip_i_dzien(nr)[0]
        if not any(f["rachunki"] for f in faktury if f["klucz_dostawcy"] == nip_dostawcy and antyscam.starsza(f["numer_ksef"], filtr_od)):
            wczytaj(pominiete[nr], nr)
    wynik = {"odebrane": faktury, "filtr": sprawdzone["filtr"], "nieczytelne": nieczytelne,
             "powtorzone": {f["numer_ksef"]: powtorzone[f["numer_ksef"]] for f in faktury if f["numer_ksef"] in powtorzone}}
    if do_filtra:
        antyscam.filtruj(faktury, sprawdzone, filtr_od)
        wynik.update(filtr_od=filtr_od, starsze=starsze)
    return wynik


def jedna(katalog_odebrane: str, foldery: dict, numer_ksef: str) -> dict | None:
    """Dane jednej faktury po numerze KSeF, bez czytania pozostałych."""
    p = next((p for p in _pliki(katalog_odebrane, foldery) if _numer(p) == numer_ksef), None)
    if not p:
        return None
    with open(p, "rb") as fh:
        return {**_dane_faktury(fh.read(), numer_ksef), "numer_ksef": numer_ksef}


def xml_lub_nic(sciezka: str) -> bytes:
    try:
        with open(sciezka, "rb") as fh:
            return fh.read()
    except OSError:
        return b""


def uwaga_nieczytelne(dane: dict) -> str:
    """Zdanie do raportu i wykazu: żadna odebrana faktura nie znika po cichu."""
    n = dane.get("nieczytelne") or []
    if not n:
        return ""
    lista = "; ".join(f"{os.path.basename(x['plik'])} ({x['powod']})" for x in n[:5]) + (f" i inne ({len(n) - 5})" if len(n) > 5 else "")
    return f"Pliki, których program nie umie odczytać, nie są tu policzone: {len(n)}. {lista}"


def uwagi(dane: dict) -> str:
    """Zdania o plikach do raportu i wykazu: nieczytelne i powtórzone."""
    p = dane.get("powtorzone") or {}
    ile = f"Faktury zapisane w kilku plikach, policzone raz: {len(p)}. {'; '.join(list(p)[:5])}" + (f" i inne ({len(p) - 5})" if len(p) > 5 else "") if p else ""
    return ". ".join(x for x in (uwaga_nieczytelne(dane), ile) if x)


def numery(katalog_odebrane: str, foldery: dict) -> set[str]:
    return {_numer(p) for p in _pliki(katalog_odebrane, foldery)}


def zapisz_xlsx(dane: dict, sciezka: str, okres: str | None, firma: dict | None, srodowisko="prod", zakladki=None, progi=None):
    """zakladki: nazwy z zestawy.ZAKLADKI, progi: {"dni", "spadek"} alertów. dane: "odebrane" faktury z okresu (z zbierz, dla Odebrane i Stawki VAT
    ze stawki=True), "historia" z zbierz(do_filtra=True) do porównań w Zestawieniu (kolor), Anty-scam i Przelewach, "archiwum" wszystkie faktury dla Dostawcy i Alerty,
    "biala_lista" wynik biala_lista.sprawdz()."""
    wb, dzis, o = Workbook(), dt.date.today(), dane["odebrane"]
    wb.remove(wb.active)
    zakladki = zakladki or zestawy.DOMYSLNE[zestawy.DOMYSLNA]
    firma_opis = f"{firma.get('nazwa')} ({firma.get('nip')})" if firma else "brak"
    okres_opis, uwaga = (okres or "wszystkie dane").replace("..", " do "), uwagi(dane)
    bez = wykaz.bez_stawek([f["csv"] for f in o])
    z_kwotami = " ".join(x for x in (uwaga and uwaga + ".", bez) if x) if bez else uwaga         # w zakładkach z kwotami netto i VAT
    opis_firmy = f"Firma: {firma_opis}." + (f" Środowisko KSeF: {srodowisko}, to nie są prawdziwe faktury." if srodowisko != "prod" else "")
    opis = f"Okres: {okres_opis} (według daty przyjęcia w KSeF). {opis_firmy}"
    if zestawienie.TYTUL in zakladki:
        filtr = dane.get("filtr") or antyscam.FILTR
        wlaczony = any(filtr[k] for k in antyscam.KRYTERIA)
        ostrzezenia = {f["numer_ksef"] for f in dane["historia"] if f.get("alerty")} if "historia" in dane and wlaczony else None
        zestawienie.arkusz(wb, o, opis, dzis, z_kwotami, ostrzezenia, dane.get("filtr_od"))
    if antyscam.TYTUL in zakladki:
        antyscam.arkusz(wb, dane.get("historia", []), o, opis, dzis, dane.get("filtr"), uwaga)
    if biala_lista.TYTUL in zakladki:
        biala_lista.arkusz(wb, o, dane.get("biala_lista"), opis, uwaga, srodowisko)
    if "Podsumowanie" in zakladki:
        arkusze.podsumowanie(wb, o, okres_opis, firma_opis, srodowisko, z_kwotami, dzis)
    if odebrane.TYTUL in zakladki:
        odebrane.arkusz(wb, o, opis, z_kwotami)
    arkusze.dodaj(wb, zakladki, o, dane.get("archiwum", []), okres, opis, progi or zestawy.sprawdz({}), uwaga, dzis,
                  {f["numer_ksef"]: f for f in dane.get("historia", [])}, dane.get("filtr_od"), bez)
    wb.active = 0
    tmp = sciezka + ".tmp"
    wb.save(tmp)
    os.replace(tmp, sciezka)
    return sciezka
