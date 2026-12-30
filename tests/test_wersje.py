"""Wersje programu: Darmowa obok zapisanych pełnych, powrót do pełnej tylko w tym samym środowisku i z fakturami (bez systemd i bez instalacji)."""
import json, os, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from ksef import __version__, wersje as w
ok = True
def sprawdz(n, x, info=""):
    global ok; ok &= bool(x); print(f"[{'OK' if x else 'BŁĄD'}] {n} {'' if x else info}")
def blad(*a):
    try: w.wroc(*a)
    except w.Blad as e: return str(e)
    return ""
tmp = tempfile.mkdtemp(); w.APP, w.ARCHIWUM = os.path.join(tmp, "app"), os.path.join(tmp, "arch"); PELNE, DARM = os.path.join(tmp, "ksef_faktury"), os.path.join(tmp, "ksef_odebrane")
def program(kat, ver, zm):
    os.makedirs(os.path.join(kat, "ksef"), exist_ok=True); open(os.path.join(kat, "ksef/__init__.py"), "w").write(f'__version__ = "{ver}"\n'); open(os.path.join(kat, "ZMIANY.md"), "w").write(zm)
def cfg(**k): json.dump({"katalog_faktur": PELNE, "katalog_odebrane": DARM, "firma_nip": "1", **k}, open(os.path.join(w.APP, "config.json"), "w"))
zainst = []; w._instaluj = lambda n: (zainst.append(n), program(w.APP, *{"8": ("8", "")}.get(n, (n.replace("darmowa-", "Darmowa "), ""))), True)[-1]

katalog = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); n0 = w.numer(katalog)
sprawdz("numer tej wersji ma opis w ZMIANY.md", n0 == w.oznaczenie(__version__) and w.zmiany(katalog)[n0]["opis"] and not any(w.pelna(x) for x in w.zmiany(katalog)), n0)
program(w.APP, "8", "## Wersja 8 (2026-12-25)\n- pełna\n\n## Wersja 7 (2026-12-25)\n- starsza\n"); cfg(srodowisko="test"); sprawdz("pełna zapisana pod swoim numerem", w.zapisz() == "8")
program(w.APP, "Darmowa 1", "## Darmowa 1 (2026-12-25)\n- pierwsza\n"); w.zapisz()
program(w.APP, "Darmowa 1a", "## Darmowa 1a (2026-12-26)\n- druga\n\n## Darmowa 1 (2026-12-25)\n- pierwsza\n")
l = w.lista(); sprawdz("lista: Free od najnowszej, pełna na końcu, bez pełnych, których nie ma", [(x["id"], x["nazwa"], x["obecna"], x["dostepna"]) for x in l] ==
        [("darmowa-1a", "Free_1a", True, False), ("darmowa-1", "Free_1", False, True), ("8", "8 (pełna)", False, True)], l)
sprawdz("kolejność oznaczeń", sorted(["2", "darmowa-1", "darmowa-2", "darmowa-1b", "10", "darmowa-1a"], key=w._kolejnosc) == ["2", "10", "darmowa-1", "darmowa-1a", "darmowa-1b", "darmowa-2"])

os.makedirs(DARM + "/ODEBRANE_ZAKUP/2026"); open(DARM + "/ODEBRANE_ZAKUP/2026/nowa.xml", "w").write("nowa"); open(DARM + "/ODEBRANE_ZAKUP/2026/stara.xml", "w").write("inna")
os.makedirs(PELNE + "/ODEBRANE_ZAKUP/2026"); open(PELNE + "/ODEBRANE_ZAKUP/2026/stara.xml", "w").write("stara")
cfg(srodowisko="prod"); b = blad("8"); sprawdz("pełna z testu nie ruszy na produkcji", "środowisku test" in b and not zainst and w.numer(w.APP) == "darmowa-1a", b)
sprawdz("free-1a, Free 1a i Darmowa 1a to ta sama wersja", {w.oznaczenie(x) for x in ("free-1a", "Free 1a", "KSeFka Free_1a", "free_1a", "Darmowa 1a", "darmowa-1a")} == {"darmowa-1a"} and w.skrot("darmowa-1a") == "free-1a" and w.oznaczenie("8") == w.skrot("8") == "8")
sprawdz("nieznana wersja i ta sama", "nie ma zapisanej" in blad("9") and "już działa" in blad("darmowa-1a"))
sprawdz("powrót do Free 1 na produkcji działa", w.wroc("darmowa-1") == "darmowa-1a" and w.wroc("darmowa-1a") == "darmowa-1")
cfg(srodowisko="test"); r = w.wroc("8"); p = lambda x: open(PELNE + "/ODEBRANE_ZAKUP/2026/" + x).read()
sprawdz("powrót do pełnej: nowe faktury dograne, istniejące bez zmian", r == "darmowa-1a" and w.numer(w.APP) == "8" and p("nowa.xml") == "nowa" and p("stara.xml") == "stara")
c = json.load(open(os.path.join(w.APP, "config.json"))); sprawdz("pełna wersja ma dalej swój folder", c["katalog_faktur"] == PELNE)
print("\nWYNIK:", "wszystko OK" if ok else "są błędy"); sys.exit(not ok)
