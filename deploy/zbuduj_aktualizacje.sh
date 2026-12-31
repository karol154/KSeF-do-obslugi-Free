#!/bin/bash
# Buduje jeden plik aktualizacji (program bez pakietów systemowych), do uruchomienia na serwerze jako root:
#   bash deploy/zbuduj_aktualizacje.sh [plik]        (domyślnie: aktualizuj-darmowa.sh obok katalogu programu)
# Aktualizacja uruchamia deploy/install.sh: config.json, tokeny i faktury zostają.
set -euo pipefail
TU="$(cd "$(dirname "$0")/.." && pwd)"; CEL="${1:-$TU/../aktualizuj-darmowa.sh}"
{ cat <<'SH'
#!/bin/bash
# Free: instalacja w miejsce obecnej wersji. Uruchom:  sudo bash aktualizuj-darmowa.sh
set -euo pipefail
[ "$(id -u)" -eq 0 ] || exec sudo bash "$0" "$@"
[ -f /opt/ksef-app/config.json ] || { echo "Na tym komputerze nie ma programu KSeF. Najpierw zainstaluj go plikiem ksef-darmowa.sh."; exit 1; }
T=$(mktemp -d); trap 'rm -rf "$T"' EXIT
sed '1,/^#DANE$/d' "$0" | base64 -d > "$T/p.tgz"
SUMA=@SUMA@; WERSJA="@WERSJA@"
echo "$SUMA  $T/p.tgz" | sha256sum -c --quiet || { echo "BŁĄD: plik jest uszkodzony, skopiuj go jeszcze raz."; exit 1; }
tar -xzf "$T/p.tgz" -C "$T" --no-same-owner
if grep -qsE '^__version__ = "[0-9]+(\.0\.0)?"$' /opt/ksef-app/ksef/__init__.py && [ "${1:-}" != --tak ]; then
  cat <<'TXT'
Na tym komputerze działa PEŁNA wersja programu KSeF. Wersja Free ją zastąpi:
  - będzie tylko odbierać faktury, dla jednej firmy; wysyłanie faktur do KSeF się zatrzyma,
  - faktury trafią do nowego folderu ksef_odebrane; odebrane do tej pory zostaną tam skopiowane,
  - stary folder ksef_faktury, firmy i tokeny zostaną. Do pełnej wersji można wrócić poleceniem: sudo ksef-wersja.
TXT
  BUFOR=$(find /srv/ksef_faktury/DO_WYSYLKI_BUFOR -type f -iname '*.xml' 2>/dev/null | wc -l)
  [ "$BUFOR" = 0 ] || echo "UWAGA: w DO_WYSYLKI_BUFOR czekają faktury ($BUFOR). Wersja Free ich nie wyśle."
  [ -t 0 ] || { echo "Aby potwierdzić bez pytania, dopisz --tak."; exit 1; }
  read -r -p "Wpisz TAK, aby zainstalować wersję $WERSJA: " ODP
  [ "${ODP^^}" = TAK ] || { echo "Przerwano, nic się nie zmieniło."; exit 1; }
fi
echo "Instalacja wersji $WERSJA, to chwilę potrwa..."
if ! KSEF_BEZ_APT=1 bash "$T/ksef-app/deploy/install.sh" > /var/log/ksef-aktualizacja.log 2>&1; then
  tail -20 /var/log/ksef-aktualizacja.log; echo "BŁĄD aktualizacji. Pełny zapis: /var/log/ksef-aktualizacja.log"
  [ ! -x /usr/local/sbin/ksef-wersja ] || echo "Zapisane poprzednie wersje pokaże:  sudo ksef-wersja"; exit 1
fi
# serwer instalowany bez pendrive'a mógł nie mieć modułu dysków; bez internetu aktualizacja i tak jest udana
if [ -d /usr/share/cockpit ] && [ ! -d /usr/share/cockpit/storaged ]; then
  echo "Doinstalowuję zarządzanie dyskami w Cockpicie..."
  export DEBIAN_FRONTEND=noninteractive; L=/var/log/ksef-aktualizacja.log
  O="-o Acquire::http::Timeout=20 -o Acquire::https::Timeout=20 -o Acquire::Retries=1 -o DPkg::Lock::Timeout=60"
  { apt-get $O update && apt-get $O install -y --no-install-recommends cockpit-storaged && systemctl enable --now udisks2; } </dev/null >> "$L" 2>&1 || true
  [ -d /usr/share/cockpit/storaged ] || echo "UWAGA: nie udało się (potrzebny jest internet). Później jako root:  apt install cockpit-storaged"
fi
[ ! -d /usr/share/cockpit/storaged ] || echo "Dyski: Cockpit, w menu po lewej Przechowywanie danych."
bash /opt/ksef-app/deploy/sprawdz_uprawnienia.sh | grep -E "BŁĄD|WYNIK" || true
echo; echo "GOTOWE. Działa $WERSJA. Odśwież Cockpit w przeglądarce (F5) i wybierz KSeF w menu po lewej."
echo "Powrót do poprzedniej wersji: sudo ksef-wersja   (samo polecenie pokazuje listę)"
exit 0
#DANE
SH
} > "$CEL.tmp"
TGZ=$(mktemp); tar -czf "$TGZ" --exclude=__pycache__ --exclude=tests --exclude=dane --exclude=wyniki -C "$TU/.." "$(basename "$TU")"
WERSJA=$(sed -n 's/^__version__ = "Darmowa \([0-9]*[a-z]\{0,1\}\)"$/Free_\1/p' "$TU/ksef/__init__.py"); [ -n "$WERSJA" ] || { echo "Brak numeru wersji w ksef/__init__.py"; exit 1; }
sed -i "s/@WERSJA@/$WERSJA/; s/@SUMA@/$(sha256sum "$TGZ" | cut -d' ' -f1)/" "$CEL.tmp"
base64 "$TGZ" >> "$CEL.tmp"; rm -f "$TGZ"; mv "$CEL.tmp" "$CEL"
echo "$CEL ($(du -h "$CEL" | cut -f1))"
