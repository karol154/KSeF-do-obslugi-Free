"""Raporty Excel zapisywane według harmonogramu w folderze RAPORTY, bez e-maila, oraz lista najnowszych plików z tego folderu.

Pliki w katalogu danych (600): PLIK – pozycje harmonogramu, PLIK_STANU – wynik ostatniej próby
każdej z nich. Wersje do 2c tych plików nie znają i ich nie ruszają."""
from __future__ import annotations

import contextlib
import datetime as dt
import os
import re
import secrets

from . import nosnik, poczta, rozsylka, zestawy

PLIK, PLIK_STANU, FOLDER = "raporty_harmonogram.json", "raporty_harmonogram_stan.json", "RAPORTY"
KIEDY = {x: poczta.KIEDY[x] for x in ("codziennie", "co_tydzien", "co_miesiac")}
OKRESY = {"biezacy": "Bieżący miesiąc", "poprzedni": "Poprzedni miesiąc", "dzis": "Dzień raportu", "wczoraj": "Poprzedni dzień",
          "7": "Ostatnie 7 dni", "rok": "Bieżący rok", "wszystko": "Wszystkie faktury"}
DOMYSLNE = {"excel": zestawy.DOMYSLNA, "okres": "biezacy", "kiedy": "codziennie", "godzina": "16:00", "dzien_tygodnia": 1, "dzien_miesiaca": 1}
MAKS_POZYCJI = 10
_NAZWA = re.compile(r"(?:raport_KSeF|wykaz_faktur_KSeF)(?:_(Excel_\d|Anty-scam))?_(wszystko|\d{4}(?:-\d\d(?:-\d\d_\d{4}-\d\d-\d\d)?)?)_(\d{8}_\d{4})\.(?:xlsx|csv)", re.ASCII)


# ------------------------------------------------------------------ pozycje harmonogramu
def sprawdz_pozycje(z) -> dict:
    if not isinstance(z, dict):
        raise ValueError("Brak danych harmonogramu")
    p = {x: z.get(x, d) for x, d in DOMYSLNE.items()}
    p["excel"] = zestawy.wersja(p["excel"])
    if not isinstance(p["okres"], str) or p["okres"] not in OKRESY:
        raise ValueError("Nieznany okres raportu")
    if not isinstance(p["kiedy"], str) or p["kiedy"] not in KIEDY:
        raise ValueError("Nieznana częstotliwość raportu")
    a = poczta.sprawdz_auto({x: p[x] for x in ("kiedy", "godzina", "dzien_tygodnia", "dzien_miesiaca")})
    return {**p, **{x: a[x] for x in ("godzina", "dzien_tygodnia", "dzien_miesiaca")}}


def okres(p: dict, termin: dt.datetime) -> str | None:
    """Okres raportu z danego terminu. Bieżący miesiąc i rok liczą się od dnia przed terminem, tak jak w raporcie e-mailem:
    pierwszego dnia miesiąca wychodzi cały poprzedni miesiąc, a nie pusty nowy. Ostatnie 7 dni to pełne dni przed dniem raportu:
    z dniem raportu dzień sprzed tygodnia wypadałby z raportu tygodniowego, a dzisiejszy byłby niepełny."""
    d = termin.date()
    przed = d - dt.timedelta(days=1)
    return {"biezacy": f"{przed:%Y-%m}", "poprzedni": f"{d.replace(day=1) - dt.timedelta(days=1):%Y-%m}", "dzis": f"{d}..{d}", "wczoraj": f"{przed}..{przed}",
            "7": f"{d - dt.timedelta(days=7)}..{przed}", "rok": f"{przed:%Y}", "wszystko": None}[p["okres"]]


def okresy_dodatkowe(p: dict, dni: list[str]) -> list[str]:
    """Okresy raportów, które nadrobią faktury z tych dni: całe miesiące, całe lata albo dni od pierwszego do ostatniego."""
    if not dni:
        return []
    if p["okres"] in ("biezacy", "poprzedni"):
        return sorted({d[:7] for d in dni})
    return sorted({d[:4] for d in dni}) if p["okres"] == "rok" else [f"{min(dni)}..{max(dni)}"]


def _json(k, cfg, plik, brak):
    return k.app.czytaj_json(os.path.join(k.app._abs(cfg, "katalog_danych"), plik), brak)


def pozycje(k, cfg) -> list[dict]:
    """Pozycja, której ta wersja nie rozumie (np. zapisana przez nowszą), jest pomijana, a reszta działa."""
    wynik = []
    for p in _json(k, cfg, PLIK, []):
        with contextlib.suppress(ValueError):
            wynik.append({**sprawdz_pozycje(p), "id": str(p["id"])})
    return wynik


@contextlib.contextmanager
def _zmiana(k, cfg):
    """Okno i usługa zapisują te same pliki."""
    with rozsylka._blokada(k, cfg, ".blokada_raportow_zapis"):
        l, s = pozycje(k, cfg), _json(k, cfg, PLIK_STANU, {})
        przed = repr(l), repr(s)
        yield l, s
        if repr(l) != przed[0]:
            k._dane_zapisz(cfg, PLIK, l)
        if repr(s) != przed[1]:
            k._dane_zapisz(cfg, PLIK_STANU, s)


def _nowy_stan(k, cfg) -> dict:
    """Od teraz: terminy sprzed dodania albo zmiany się nie liczą."""
    od = rozsylka._iso(k, cfg)
    return {"od": od, "zalatwiony": "", "prob": 0, "proba": "", "blad": "", "plik": "", "zapisano": "", "ujete": [], "ujete_od": od[:10]}


def od_nowa(k, cfg):
    """Po pierwszym odbiorze firmy: terminy sprzed niego się nie liczą, bo raport byłby pusty."""
    with _zmiana(k, cfg) as (l, s):
        s.clear()
        s.update({p["id"]: _nowy_stan(k, cfg) for p in l})


def zapisz(k, cfg, z) -> dict:
    p = sprawdz_pozycje(z)
    ident = str(z.get("id") or "")
    with _zmiana(k, cfg) as (l, s):
        stara = next((x for x in l if x["id"] == ident), None)
        if ident and not stara:
            raise ValueError("Tego harmonogramu już nie ma na liście")
        if not stara and len(l) >= MAKS_POZYCJI:
            raise ValueError(f"Najwyżej {MAKS_POZYCJI} harmonogramów raportu")
        p["id"] = ident or secrets.token_hex(4)
        if any(p == {**x, "id": p["id"]} for x in l if x is not stara):
            raise ValueError("Taki sam harmonogram już jest na liście")
        if stara:
            l[l.index(stara)] = p
        else:
            l.append(p)
        st = s.get(ident)
        s[p["id"]] = {**_nowy_stan(k, cfg), **({**{x: st[x] for x in ("plik", "zapisano", "ujete") if x in st}, "ujete_od": rozsylka._ujete_od(st)} if st else {})}
    return p


def usun(k, cfg, ident):
    with _zmiana(k, cfg) as (l, s):
        if not any(x["id"] == ident for x in l):
            raise ValueError("Tego harmonogramu już nie ma na liście")
        l[:] = [x for x in l if x["id"] != ident]
        s.pop(ident, None)


def wczytaj_z_kopii(k, cfg, lista):
    """Harmonogram z kopii .konf zastępuje obecny i zaczyna od teraz."""
    if not isinstance(lista, list):
        return
    nowe = [{**sprawdz_pozycje(x), "id": str(x["id"])} for x in lista[:MAKS_POZYCJI] if isinstance(x, dict) and re.fullmatch(r"[0-9a-f]{8}", str(x.get("id")))]
    with _zmiana(k, cfg) as (l, s):
        l[:] = nowe
        s.clear()
        s.update({x["id"]: _nowy_stan(k, cfg) for x in nowe})


# ------------------------------------------------------------------ zapisywanie
def sprawdz(k, cfg):
    """Wywoływane przez usługę co minutę. Po przerwie w działaniu powstaje raport z ostatniego terminu, który minął. Faktury, których nie
    było w żadnym raporcie tej pozycji, bo przyszły po nim albo z powodu przerwy, dostają dodatkowy raport: w terminie albo zaraz po odbiorze."""
    if not pozycje(k, cfg):
        return
    with rozsylka._blokada(k, cfg, ".blokada_raportow", czekaj=False) as moja:
        if not moja:
            return
        with rozsylka._blokada(k, cfg, ".blokada", czekaj=False) as wolne:       # trwa odbiór: raport ma objąć i te faktury
            if not wolne:
                return
        with _zmiana(k, cfg) as (l, s):
            for p in l:
                s.setdefault(p["id"], _nowy_stan(k, cfg))
            odbior, dysk = rozsylka.ostatni_odbior(k, cfg), nosnik.podlaczony(k.app._abs(cfg, "katalog_odebrane"))
            do_zrobienia = [(p, t or "", dict(s[p["id"]])) for p in l
                            if (t := rozsylka._termin(p, s[p["id"]], k._teraz(cfg))) or dysk and rozsylka.po_nowym_odbiorze(s[p["id"]], odbior)]
        for p, t, stan in do_zrobienia:
            plik, blad, numery, chwila = "", "", [], dt.datetime.fromisoformat(t or stan["zalatwiony"])
            glowny = okres(p, chwila)
            try:
                if not dysk:                                                        # inaczej raport trafiłby na dysk systemowy
                    raise ValueError(nosnik.ODLACZONY)
                pom = rozsylka.pominiete(k, cfg, stan, rozsylka.zamkniete_do(glowny, chwila, bool(t)))
                numery = [n for _, n in pom]
                for o in okresy_dodatkowe(p, [d for d, _ in pom]) + [glowny] * bool(t):
                    sciezka, dane = k.zrob_raport(cfg, o, excel=p["excel"])
                    plik = os.path.basename(sciezka)
                    numery += [f["numer_ksef"] for f in dane["odebrane"]]
            except Exception as e:  # noqa: BLE001 – jedna pozycja nie może zatrzymać pozostałych
                blad = str(e) or type(e).__name__
            teraz = f"{k._teraz(cfg):%Y-%m-%d %H:%M}"
            if t or plik or blad:
                print(f"[{teraz}] raport według harmonogramu " + (f"nie powstał: {blad}" if blad else f"zapisany: {plik}"), flush=True)
            with _zmiana(k, cfg) as (l, s):
                if p not in l or not (st := s.get(p["id"])):                         # w tym czasie zmieniony albo usunięty w oknie
                    continue
                if blad:
                    st.update(prob=st["prob"] + 1, proba=rozsylka._iso(k, cfg), blad=f"{teraz}: {blad[:500]}")
                    continue
                if plik:
                    rozsylka.ujmij(st, numery, glowny)
                    st.update(plik=plik, zapisano=teraz)
                st.update(prob=0, proba="", blad="", zalatwiony=t or st["zalatwiony"], po_odbiorze=odbior)


def raport_czeka(k, cfg) -> str:
    """Najpóźniejszy termin, który minął, a raport jeszcze nie powstał."""
    s = _json(k, cfg, PLIK_STANU, {})
    return max((rozsylka._termin(p, s[p["id"]], k._teraz(cfg)) or "" for p in pozycje(k, cfg) if p["id"] in s), default="")


# ------------------------------------------------------------------ lista plików i okno
def _folder(k, cfg) -> str:
    return os.path.join(k.app._abs(cfg, "katalog_odebrane"), FOLDER)


def _dobra_nazwa(n) -> bool:
    return isinstance(n, str) and n == os.path.basename(n) and n[:1] not in ("", ".", "~") and n.lower().endswith((".xlsx", ".csv"))


def lista(k, cfg) -> list[dict]:
    """Raporty i wykazy CSV z folderu, od najnowszego. Czas jest z nazwy pliku, bo data pliku zmienia się po przywróceniu z kopii."""
    from zoneinfo import ZoneInfo
    wynik = []
    try:
        with os.scandir(_folder(k, cfg)) as kat:
            for w in kat:
                if not _dobra_nazwa(w.name) or not w.is_file(follow_symlinks=False):
                    continue
                m, czas = _NAZWA.fullmatch(w.name), None
                if m:
                    with contextlib.suppress(ValueError):
                        czas = dt.datetime.strptime(m[3], "%Y%m%d_%H%M")
                pelny = dt.datetime.fromtimestamp(w.stat(follow_symlinks=False).st_mtime, ZoneInfo(cfg["strefa_czasowa"])).replace(tzinfo=None)
                wynik.append((czas or pelny, pelny, {"nazwa": w.name, "okres": m[2].replace("_", "..") if m else "", "czas": f"{czas or pelny:%Y-%m-%d %H:%M}"}))
    except OSError:                         # folderu jeszcze nie ma
        return []
    return [x[2] for x in sorted(wynik, key=lambda x: (x[0], x[1], x[2]["nazwa"]), reverse=True)]


def info(k, cfg, dysk=True) -> dict:
    """Dla okna. dysk=False: folder z fakturami jest odłączony, więc plików nie widać."""
    s, wynik, teraz = _json(k, cfg, PLIK_STANU, {}), [], k._teraz(cfg)
    for p in pozycje(k, cfg):
        t = poczta.nastepny_termin(p, teraz)
        wynik.append({**p, "nastepny": f"{t:%Y-%m-%d %H:%M}", "nastepny_okres": okres(p, t) or "", **{x: (s.get(p["id"]) or {}).get(x, "") for x in ("plik", "zapisano", "blad")}})
    return {"pozycje": wynik, "kiedy": KIEDY, "okresy": OKRESY, "domyslne": DOMYSLNE, "pliki": lista(k, cfg) if dysk else []}
