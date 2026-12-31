#!/bin/bash
# Instalacja programu Free (tylko odbiór faktur, jedna firma) na Debianie (bez środowiska graficznego, zarządzanie przez Cockpit). Uruchom jako root
# z rozpakowanego katalogu ksef-app:   sudo bash deploy/install.sh
set -euo pipefail
ZRODLO="$(cd "$(dirname "$0")/.." && pwd)"
APP=/opt/ksef-app
FAKTURY=/srv/ksef_odebrane        # osobny folder: pełna wersja programu ma /srv/ksef_faktury i zostaje on nietknięty

[ "$(id -u)" -eq 0 ] || { echo "Uruchom jako root (sudo)."; exit 1; }

SYSTEMD=0; [ -d /run/systemd/system ] && SYSTEMD=1     # w chroot/kontenerze bez systemd pomijamy systemctl
sc() { if [ "$SYSTEMD" = 1 ]; then systemctl "$@"; else echo "  (bez systemd – pominięto: systemctl $*)"; fi; }

if [ "${KSEF_BEZ_APT:-0}" = 1 ]; then
  echo "== Pakiety: zainstalowane wcześniej (instksef)"
else
  echo "== Pakiety"
  apt-get update -qq
  apt-get install -y -qq --no-install-recommends python3 python3-requests python3-cryptography python3-lxml \
      python3-reportlab python3-openpyxl fonts-dejavu-core tzdata samba sudo util-linux \
      cockpit-ws cockpit-system cockpit-bridge cockpit-storaged e2fsprogs
  sc enable --now cockpit.socket || true
fi
# zarządzanie dyskami w Cockpicie (Przechowywanie danych): strona z cockpit-storaged, usługa udisks2
[ ! -d /usr/share/cockpit/storaged ] || sc enable --now udisks2 || true

echo "== Strefa czasowa Europe/Warsaw"
timedatectl set-timezone Europe/Warsaw 2>/dev/null || ln -sf /usr/share/zoneinfo/Europe/Warsaw /etc/localtime

# faktury na osobnym dysku (dział Usługa w oknie): bez niego instalacja poprawiałaby prawa w pustym folderze pod spodem
if awk -v f="$FAKTURY" '$1!~/^#/ && $2==f{j=1} END{exit !j}' /etc/fstab 2>/dev/null && ! mountpoint -q "$FAKTURY"; then
  echo "BŁĄD: dysk z fakturami jest odłączony. Podłącz go i uruchom jeszcze raz. Nic się nie zmieniło."; exit 1
fi

echo "== Użytkownicy i grupy"
# ksef          – konto usługi (bez logowania); jedyny, kto zmienia dane, tokeny i archiwum faktur
# ksef-faktury  – osoby z dostępem do folderu faktur (SMB/konsola): czytają faktury i raporty
# ksef-admin    – osoby, które mogą uruchomić `sudo konf_ksef` (bez pełnego sudo)
getent group ksef >/dev/null || groupadd --system ksef
getent group ksef-faktury >/dev/null || groupadd --system ksef-faktury
getent group ksef-admin >/dev/null || groupadd --system ksef-admin
id ksef >/dev/null 2>&1 || useradd --system --gid ksef --home-dir "$APP" --shell /usr/sbin/nologin ksef
usermod -aG ksef-faktury ksef

echo "== Program -> $APP"
[ "$ZRODLO" != "$APP" ] || { echo "Uruchom install.sh z rozpakowanej paczki, nie z $APP."; exit 1; }
# przejście z pełnej wersji: jej usługa staje, żeby nic nie wysłała ani nie odebrała w trakcie zmiany
Z_PELNEJ=0; DZIALALA=0
if grep -qsE '^__version__ = "[0-9]+(\.0\.0)?"$' "$APP/ksef/__init__.py"; then
  Z_PELNEJ=1
  if [ "$SYSTEMD" = 1 ] && systemctl is-active --quiet ksef-harmonogram; then DZIALALA=1; systemctl stop ksef-harmonogram; fi
  trap '[ "$DZIALALA" = 0 ] || systemctl start ksef-harmonogram' EXIT        # także wtedy, gdy instalacja się przerwie
fi
if [ "$Z_PELNEJ" = 1 ]; then
  # Program pamięta, które faktury już pobrał, i nie pobierze ich drugi raz, więc trzeba je skopiować do nowego folderu.
  { read -r STARE; read -r ZAKUP; } < <(python3 -I -c 'import json;c=json.load(open("/opt/ksef-app/config.json"));print(c.get("katalog_faktur") or "/srv/ksef_faktury");print((c.get("foldery") or {}).get("zakup") or "ODEBRANE_ZAKUP")')
  if [ -d "$STARE/$ZAKUP" ]; then
    mkdir -p "$FAKTURY/$ZAKUP"
    MB=$(du -sm "$STARE/$ZAKUP" | cut -f1); WOLNE=$(df -Pm "$FAKTURY" | awk 'NR==2{print $4}')
    [ "$WOLNE" -ge $((MB + 200)) ] || { echo "BŁĄD: za mało miejsca na skopiowanie odebranych faktur: potrzeba $((MB + 200)) MB, wolne $WOLNE MB. Nic nie zostało zmienione."; exit 1; }
    echo "== Odebrane faktury z pełnej wersji ($MB MB) -> $FAKTURY/$ZAKUP (oryginały zostają)"
    cp -a --update=none "$STARE/$ZAKUP/." "$FAKTURY/$ZAKUP/"
  fi
fi
# dotychczasowa wersja -> /opt/ksef-wersje (powrót: ksef-wersja OZNACZENIE)
[ -n "${KSEF_BEZ_ZAPISU:-}" ] || python3 -I -B "$ZRODLO/ksef/wersje.py" zapisz
mkdir -p "$APP"
if [ -f "$APP/config.json" ]; then KONFIG_ISTNIEJE=1; else KONFIG_ISTNIEJE=0; fi
rm -rf "$APP/ksef" "$APP/deploy"        # bez plików, których nowa wersja już nie ma
cp -r "$ZRODLO"/ksef "$ZRODLO"/ksef_app.py "$ZRODLO"/konf_ksef.py "$ZRODLO"/requirements.txt "$ZRODLO"/README.md "$ZRODLO"/WDROZENIE.md "$ZRODLO"/ZMIANY.md "$ZRODLO"/deploy "$APP"/
[ "$KONFIG_ISTNIEJE" = 1 ] || cp "$ZRODLO"/config.json "$APP"/config.json
mkdir -p "$APP/dane" "$APP/wyniki"
# kod należy do root: usługa (ksef) nie może go podmienić, a konf_ksef startuje przez sudo jako root
chown -R root:root "$APP"
chmod -R u=rwX,go=rX "$APP"
find "$APP" -name __pycache__ -prune -exec rm -rf {} +
# config: root:ksef 640 – usługa czyta, zmienia tylko konf_ksef (root); bez tokenów, ale z listą NIP
chown root:ksef "$APP/config.json"; chmod 640 "$APP/config.json"
# dane prywatne (klucze, tokeny, dziennik) – tylko ksef
chown -R ksef:ksef "$APP/dane" "$APP/wyniki"
chmod 700 "$APP/dane"; chmod 750 "$APP/wyniki"
find "$APP/dane" -type d -exec chmod 700 {} +; find "$APP/dane" -type f -exec chmod 600 {} +

echo "== Folder faktur $FAKTURY (udział SMB)"
mkdir -p "$FAKTURY"/{ODEBRANE_ZAKUP,RAPORTY,KOPIA_IMPORT}
chown -R ksef:ksef-faktury "$FAKTURY"
# odebrane faktury i raporty: grupa tylko czyta, nikt przez SMB nie zmieni ani nie usunie faktury
find "$FAKTURY" -type d -exec chmod 2750 {} +
find "$FAKTURY" -type f -exec chmod 0640 {} +
# kopie i pliki importu: grupa może dodawać i usuwać pliki
find "$FAKTURY/KOPIA_IMPORT" -type d -exec chmod 2770 {} +
find "$FAKTURY/KOPIA_IMPORT" -type f -exec chmod 0660 {} +

echo "== Udział Samba [ksef_odebrane]"
if grep -q '^\[ksef_odebrane\]' /etc/samba/smb.conf 2>/dev/null; then
  # aktualizacja: sekcja zastępowana nową. Udział [ksef_faktury] pełnej wersji zostaje, żeby stare faktury były dostępne
  python3 - /etc/samba/smb.conf <<'PY'
import re, sys
p = sys.argv[1]; s = open(p).read()
s = re.sub(r"\n?\[ksef_odebrane\][^\[]*", "\n", s)
open(p, "w").write(s.rstrip() + "\n")
PY
fi
grep -v '^#' "$ZRODLO/deploy/smb-ksef_odebrane.conf" >> /etc/samba/smb.conf
# --no-block: bez podłączonej sieci nmbd/smbd czekają na nią bez końca i zatrzymałyby instalację
testparm -s >/dev/null 2>&1 && sc --no-block restart smbd || echo "UWAGA: sprawdź /etc/samba/smb.conf (testparm)"

echo "== Polecenie konf_ksef i sudo dla grupy ksef-admin"
cat > /usr/local/bin/konf_ksef <<'SH'
#!/bin/sh
# konf_ksef wymaga root (montowanie USB, usługa, config); zwykły użytkownik jest kierowany do sudo
if [ "$(id -u)" -ne 0 ]; then exec sudo /usr/local/bin/konf_ksef "$@"; fi
# -B: bez __pycache__ w katalogu programu (-E pomija PYTHONDONTWRITEBYTECODE)
exec /usr/bin/python3 -B -E -s /opt/ksef-app/konf_ksef.py "$@"
SH
chown root:root /usr/local/bin/konf_ksef; chmod 755 /usr/local/bin/konf_ksef
cat > /etc/sudoers.d/konf_ksef <<'SU'
# Członkowie ksef-admin mogą uruchomić konfigurator KSeF jako root (hasło własne). konf_ksef sam przełącza się
# na użytkownika ksef, a pliki na USB / w katalogu wskazanym ręcznie czyta i zapisuje z uprawnieniami tej osoby.
%ksef-admin ALL=(root) /usr/local/bin/konf_ksef
SU
# osobny plik i polecenie poza /opt/ksef-app: zostają także po powrocie do pełnej wersji 1, która ich nie znała
rm -f /usr/local/sbin/ksef-wersja               # nowy plik, nie nadpisanie: ksef-wersja może być właśnie uruchomiona
cp "$ZRODLO/ksef/wersje.py" /usr/local/sbin/ksef-wersja
sed -i '1s|.*|#!/usr/bin/python3 -IB|' /usr/local/sbin/ksef-wersja
chown root:root /usr/local/sbin/ksef-wersja; chmod 755 /usr/local/sbin/ksef-wersja
cat > /etc/sudoers.d/ksef-wersja <<'SU'
# Członkowie ksef-admin mogą wrócić do poprzedniej wersji programu, wyłącznie z /opt/ksef-wersje (zapisuje tam tylko root).
%ksef-admin ALL=(root) /usr/local/sbin/ksef-wersja
SU
for f in konf_ksef ksef-wersja; do
  chmod 440 "/etc/sudoers.d/$f"
  visudo -cf "/etc/sudoers.d/$f" >/dev/null || { rm -f "/etc/sudoers.d/$f"; echo "BŁĄD sudoers $f – usunięto plik"; exit 1; }
done

echo "== Okno KSeF w Cockpicie (menu: KSeF)"
# /usr/local/share: pliki własne, nie kolidują z pakietami Cockpita; strona tylko wywołuje konf_ksef api przez sudo
OKNO=/usr/local/share/cockpit/ksef
rm -rf "$OKNO"; mkdir -p "$OKNO"
cp "$ZRODLO"/deploy/cockpit/{manifest.json,index.html,ksef.css,ksef.js} "$OKNO"/
chown -R root:root "$OKNO"; chmod 755 /usr/local/share/cockpit "$OKNO"; chmod 644 "$OKNO"/*

echo "== Usługa systemd"
cp "$ZRODLO/deploy/ksef-harmonogram.service" "$ZRODLO/deploy/ksef-backup@.service" "$ZRODLO/deploy/ksef-backup.timer" /etc/systemd/system/
mkdir -p /var/lib/ksef-backup; chown root:root /var/lib/ksef-backup; chmod 700 /var/lib/ksef-backup    # ustawienia i hasła synchronizacji
# kopie ZIP i kopia systemu z wersji do 1p: trwająca ma nie zostać w tle
sc stop ksef-backup@teraz.service ksef-backup@teraz-usb.service 2>/dev/null || true
sc daemon-reload
sc enable --now ksef-backup.timer || true       # bez ustawień z okna (dział Backup) nic nie robi
sc --no-block try-restart ksef-harmonogram      # aktualizacja: działająca usługa przechodzi na nowy kod

echo "== Autotest"
sudo -u ksef python3 "$APP/ksef_app.py" autotest

cat <<TXT

Gotowe. Dalsze kroki (szczegóły w $APP/WDROZENIE.md):
  1) Dostęp do faktur (SMB):  usermod -aG ksef-faktury <uzytkownik> && smbpasswd -a <uzytkownik>
  2) Konfigurator bez pełnego sudo:  usermod -aG ksef-admin <uzytkownik>   (potem: konf_ksef)
  3) Konfiguracja:  Cockpit https://<IP>:9090 -> KSeF, albo w terminalu: sudo konf_ksef   (firma, token, godziny, raport Excel)
  4) Start:         systemctl enable --now ksef-harmonogram
TXT
