#!/bin/bash
# Free: czyszczenie po próbach. Usuwa z programu firmę (z tokenem i certyfikatem), wszystkie odebrane faktury i raporty.
# Uruchom jako root:   bash czyszczenie.sh
# Najpierw pokazuje, co usunie, i czeka na wpisanie USUN. Program, jego ustawienia, folder KOPIA_IMPORT i kopie na NAS i USB zostają.
set -u
[ "$(id -u)" = 0 ] || { echo "Uruchom jako root: najpierw  su -"; exit 1; }
exec python3 -I -c "$(cat <<'PY'
import contextlib, fcntl, glob, json, os, shutil, subprocess, sys
APP, PROBA = "/opt/ksef-app", "/root/.ksef-proba-certyfikatu.json"      # PROBA: zapis z proba-certyfikatu.sh
NAZWY = {"test": "testowe", "demo": "demo", "prod": "PRODUKCJA"}

def api(akcja, **kw):
    # program po każdej zmianie może uruchomić usługę od nowa, a systemd odmawia przy kilku startach w ciągu paru sekund
    subprocess.run(["systemctl", "reset-failed", "ksef-harmonogram"], capture_output=True)
    w = subprocess.run(["konf_ksef", "api"], input=json.dumps({"akcja": akcja, **kw}), capture_output=True, text=True)
    try:
        o = json.loads(w.stdout)
    except ValueError:
        sys.exit("Program nie odpowiada: " + (w.stderr or w.stdout)[-500:])
    if not o.get("ok"):
        sys.exit(f"Nie udało się ({akcja}): {o.get('blad')}")
    return o

def pliki(kat, *konce):
    return sum(n.lower().endswith(konce) for _, _, l in os.walk(kat) for n in l)

def oproznij(kat):
    """Usuwa zawartość, sam folder zostaje. Dowiązanie jest usuwane, a nie to, na co wskazuje."""
    if os.path.isdir(kat) and not os.path.islink(kat):
        with os.scandir(kat) as l:
            for w in list(l):
                shutil.rmtree(w.path) if w.is_dir(follow_symlinks=False) else os.remove(w.path)

if not os.path.exists(APP + "/config.json"):
    sys.exit("Na tym komputerze nie ma tego programu.")
with open(APP + "/config.json", encoding="utf-8") as fh:
    cfg = json.load(fh)
F, dane, zakup = cfg.get("katalog_odebrane", "/srv/ksef_odebrane"), os.path.join(APP, cfg.get("katalog_danych", "dane")), (cfg.get("foldery") or {}).get("zakup") or "ODEBRANE_ZAKUP"
with open(APP + "/ksef/__init__.py", encoding="utf-8") as fh:
    if '"Darmowa ' not in fh.read():
        sys.exit("Działa pełna wersja programu KSeF. Ten plik jest tylko do wersji Free. Nic nie zostało zmienione.")
if not os.path.isabs(F) or os.path.realpath(F).count("/") < 2:
    sys.exit(f"Nieoczekiwany folder faktur: {F}. Nic nie zostało zmienione.")
with open("/etc/fstab") as fh:
    if any(w.split()[1:2] == [F] for w in fh if not w.lstrip().startswith("#")) and not os.path.ismount(F):
        sys.exit("Dysk z fakturami jest odłączony. Podłącz go i uruchom jeszcze raz. Nic nie zostało zmienione.")

# ---- co jest do usunięcia
obecne = cfg.get("srodowisko", "prod")
foldery = [(os.path.join(F, zakup), obecne)] + [(p, s) for s in NAZWY if os.path.isdir(p := os.path.join(F, f"{zakup}_{s.upper()}"))]
RAP, firmy = os.path.join(F, "RAPORTY"), []
for k in sorted(glob.glob(dane + "/firmy/*")):
    try:
        with open(k + "/firma.json", encoding="utf-8") as fh:
            nazwa = json.load(fh).get("nazwa") or ""
    except (OSError, ValueError):
        nazwa = ""
    firmy.append((os.path.basename(k), nazwa))
print("CZYSZCZENIE PROGRAMU, wersja Free. Zostanie usunięte:\n")
for n, nazwa in firmy:
    print(f"  Firma:    {nazwa}, NIP {n}, z tokenem i certyfikatem")
if not firmy:
    print("  Firma:    brak")
ile = {p: pliki(p, ".xml") for p, _ in foldery}
for p, s in foldery:
    print(f"  Faktury:  {ile[p]}, środowisko {NAZWY.get(s, s)} (XML, PDF i CSV z {p})")
raporty = pliki(RAP, ".xlsx", ".csv")
print(f"  Raporty:  {raporty} (cały folder {RAP}, także inne pliki, które w nim są)\n")
if any(ile[p] and s == "prod" for p, s in foldery):
    print("UWAGA: są tu faktury ze środowiska PRODUKCJA, czyli prawdziwe.\n")
print("Zostaną: program, ustawienia, harmonogramy, odbiorcy e-maili, KOPIA_IMPORT oraz kopie na NAS i USB.")
if not firmy and not raporty and not any(os.path.isdir(p) and os.listdir(p) for p, _ in foldery):
    sys.exit("\nNie ma czego usuwać.")
try:
    odp = input("Tego nie można cofnąć. Wpisz USUN, aby usunąć: ")
except (EOFError, KeyboardInterrupt):
    odp = ""
if odp.strip().upper() not in ("USUN", "USUŃ"):
    sys.exit("\nPrzerwano, nic nie zostało usunięte.")

# ---- synchronizacja z NAS i USB ani przenoszenie folderu nie mogą trwać w trakcie
os.makedirs("/run/ksef-backup", mode=0o700, exist_ok=True)
kopie = os.open("/run/ksef-backup/.blokada", os.O_RDWR | os.O_CREAT, 0o600)
try:
    fcntl.flock(kopie, fcntl.LOCK_EX | fcntl.LOCK_NB)
except BlockingIOError:
    sys.exit("Trwa synchronizacja albo przenoszenie folderu. Poczekaj, aż się skończy, i uruchom jeszcze raz. Nic nie zostało usunięte.")
if subprocess.run(["systemctl", "stop", "ksef-harmonogram"]).returncode:
    sys.exit("Nie udało się zatrzymać usługi. Nic nie zostało usunięte.")

# ---- firma: najpierw nieczynne po pełnej wersji, na końcu działająca
aktywna = cfg.get("firma_nip")
aktywna = (aktywna if isinstance(aktywna, list) else [aktywna])[0:1]
for n, _ in sorted(firmy, key=lambda x: [x[0]] == aktywna):
    if os.path.exists(f"{dane}/firmy/{n}/firma.json"):
        api("firma_usun", nip=n)
oproznij(dane + "/firmy")
subprocess.run(["systemctl", "stop", "ksef-harmonogram"])
b = None
if os.path.isdir(dane):
    with contextlib.suppress(FileNotFoundError):        # odbiór uruchomiony z okna
        b = os.open(dane + "/.blokada", os.O_RDONLY)
        fcntl.flock(b, fcntl.LOCK_EX)

# ---- faktury i raporty
for p, _ in foldery:
    oproznij(p)
    if p != os.path.join(F, zakup):
        os.rmdir(p)
oproznij(RAP)
if b is not None:
    os.close(b)

# ---- próba z proba-certyfikatu.sh: wraca filtr Anty-scam i wysyłanie do odbiorców sprzed próby
if os.path.exists(PROBA):
    with open(PROBA) as fh:
        przed = json.load(fh)
    if przed.get("filtr"):
        api("antyscam_filtr", filtr=przed["filtr"])
    for p in (dane + "/rozsylka.json", dane + "/odbiorcy_raportu.json"):
        if os.path.exists(p):
            with open(p, "r+", encoding="utf-8") as fh:
                l = json.load(fh)
                for o in l:
                    o["kiedy"] = (przed.get("kiedy") or {}).get(o["id"], o["kiedy"])
                fh.seek(0)
                json.dump(l, fh, ensure_ascii=False, indent=2)
                fh.truncate()
    os.remove(PROBA)

# ---- harmonogram raportów i odbiorcy zaczynają od nowa: bez zaległego raportu i starych faktur zaraz po dodaniu firmy
for n in ("raporty_harmonogram_stan.json", "rozsylka_stan.json", "biala_lista.json"):
    with contextlib.suppress(FileNotFoundError):
        os.remove(os.path.join(dane, n))

zostalo = sum(pliki(p, "") for p, _ in foldery) + pliki(RAP, "") + len(os.listdir(dane + "/firmy") if os.path.isdir(dane + "/firmy") else [])
if zostalo:
    sys.exit(f"UWAGA: nie wszystko się usunęło, zostało: {zostalo}. Uruchom plik jeszcze raz.")
print(f"\nGOTOWE. Usunięte: firmy {len(firmy)}, faktury {sum(ile.values())}, raporty {raporty}. Odśwież okno (F5).\n\nCo dalej:")
if obecne != "prod":
    print(f"  - Środowisko jest nadal {NAZWY.get(obecne, obecne)}. Do prawdziwych faktur wybierz Produkcja w dziale Godziny i środowisko.")
print(f"  - Dodaj swoją firmę i token albo certyfikat w dziale Firma i token. Pierwszy odbiór sięga {cfg.get('odbior_dni_wstecz', 30)} dni wstecz,\n    zmienisz to w dziale Godziny i środowisko. Raporty i e-maile z harmonogramu ruszą dopiero po nim.")
if any(os.path.exists(f"/var/lib/ksef-backup/{x}.json") for x in ("synchronizacja", "synchronizacja_usb")):
    print("  - Na NAS albo USB zostały kopie próbnych faktur. Usuń je tam ręcznie, bo przycisk Przywróć faktury wgrałby je z powrotem.")
konf = sorted(glob.glob(glob.escape(F) + "/KOPIA_IMPORT/*.konf"))
if konf:
    print("  - W KOPIA_IMPORT są kopie .konf, które mogą zawierać próbną firmę: " + ", ".join(map(os.path.basename, konf)))
PY
)"
