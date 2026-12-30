"""Zakładki raportu Excel: trzy wersje do wyboru (Excel_1, Excel_2, Excel_3), każda z własnymi ptaszkami.

Każdy odbiorca może dostawać inną wersję. dane/raport_zestawy.json: {"zestawy": {"Excel_1": [nazwy zakładek], ...}, "dni", "spadek"}; dni i spadek to progi
alertów, wspólne dla wszystkich wersji. Program do wersji 1z tego pliku nie zna i go nie rusza."""
from __future__ import annotations

PLIK = "raport_zestawy.json"
PLIK_PROGOW = "raport_darmowa.json"       # progi alertów z wersji 1f do 1q; tylko do odczytu
ZAKLADKI = {                              # kolejność taka jak w pliku Excel
    "Zestawienie": "Jeden wiersz na fakturę: dostawca, kategoria kosztu, kwoty, termin i status.",
    "Anty-scam": "Faktury znalezione przez filtr Anty-scam, z powodem.",
    "Biała lista VAT": "Status VAT sprzedawców i ich rachunki w wykazie Ministerstwa Finansów.",
    "Podsumowanie": "Sumy okresu, waluty i kwoty do zapłaty.",
    "Odebrane": "Pełny wykaz z kwotami według stawek VAT i rachunkiem.",
    "Stawki VAT": "Netto i VAT według stawek i miesięcy, z wykresem.",
    "Dostawcy": "Obrót, udział i ostatnia faktura każdego dostawcy, z wykresem.",
    "Alerty": "Dostawcy bez nowych faktur albo z mniejszymi zakupami.",
    "Terminy płatności": "Kwoty do zapłaty według terminu, z wykresem.",
    "Przelewy": "Dane do przelewów według terminu: odbiorca, rachunek, kwota i tytuł.",
    "Metody płatności": "Przelew, gotówka, karta i inne, z wykresem.",
    "Korekty": "Lista korekt z numerami KSeF, z wykresem.",
}
DOMYSLNA = "Excel_1"
DOMYSLNE = {DOMYSLNA: ["Zestawienie", "Anty-scam"],                      # to, co było w raporcie od 1r do 1z
            "Excel_2": list(ZAKLADKI),
            "Excel_3": ["Podsumowanie", "Odebrane", "Stawki VAT", "Korekty"]}
FILTR = "Anty-scam"                       # zamiast nazwy wersji: przycisk w dziale Anty-scam, zawsze DOMYSLNE[DOMYSLNA]
PROGI = (("dni", "Liczba dni w alertach", 7, 730, 90), ("spadek", "Spadek zakupów w alertach (%)", 1, 100, 30))


def wersja(nazwa) -> str:
    """Nazwa wersji raportu; brak = Excel_1."""
    if nazwa in (None, ""):
        return DOMYSLNA
    if not isinstance(nazwa, str) or nazwa not in DOMYSLNE:
        raise ValueError(f"Nieznana wersja raportu. Wybierz: {', '.join(DOMYSLNE)}")
    return nazwa


def sprawdz(u) -> dict:
    """Ustawienia z okna, z pliku albo z kopii .konf; brakujące pola = domyślne."""
    if not isinstance(u, dict) or not isinstance(u.get("zestawy") or {}, dict):
        raise ValueError("Niepoprawne ustawienia raportu Excel")
    wynik = {"zestawy": {}}
    for n, domyslne in DOMYSLNE.items():
        lista = (u.get("zestawy") or {}).get(n, domyslne)
        if not isinstance(lista, list) or any(not isinstance(x, str) or x not in ZAKLADKI for x in lista):
            raise ValueError(f"{n}: nieznana zakładka raportu")
        if not lista:
            raise ValueError(f"{n}: zaznacz co najmniej jedną zakładkę")
        wynik["zestawy"][n] = [x for x in ZAKLADKI if x in lista]
    for k, opis, mini, maks, dom in PROGI:
        v = u.get(k, dom)
        if isinstance(v, bool) or not isinstance(v, int) or not mini <= v <= maks:
            raise ValueError(f"{opis}: od {mini} do {maks}")
        wynik[k] = v
    return wynik


def zakladki(u: dict, nazwa) -> list[str]:
    return DOMYSLNE[DOMYSLNA] if nazwa == FILTR else u["zestawy"][wersja(nazwa)]
