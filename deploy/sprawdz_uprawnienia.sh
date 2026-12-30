#!/bin/bash
# Kontrola uprawnień instalacji ksef-app (tylko odczyt, nic nie zmienia). Uruchom: sudo bash /opt/ksef-app/deploy/sprawdz_uprawnienia.sh
APP=/opt/ksef-app; F=/srv/ksef_odebrane; ZLE=0
ok()  { echo "[OK]   $1"; }
zle() { echo "[BŁĄD] $1"; ZLE=$((ZLE+1)); }
spr() { local opis="$1" ocz="$2" jest="$3"; [ "$jest" = "$ocz" ] && ok "$opis ($jest)" || zle "$opis: jest '$jest', powinno być '$ocz'"; }
[ "$(id -u)" -eq 0 ] || { echo "Uruchom przez sudo."; exit 1; }

echo "== Konta i grupy"
id ksef >/dev/null 2>&1 && ok "użytkownik usługi ksef istnieje" || zle "brak użytkownika ksef"
spr "ksef bez logowania" "/usr/sbin/nologin" "$(getent passwd ksef | cut -d: -f7)"
for g in ksef ksef-faktury ksef-admin; do getent group $g >/dev/null && ok "grupa $g" || zle "brak grupy $g"; done
id -nG ksef | grep -qw ksef-faktury && ok "ksef w grupie ksef-faktury" || zle "ksef nie jest w ksef-faktury"
echo "   ksef-faktury (folder faktur/SMB): $(getent group ksef-faktury | cut -d: -f4)"
echo "   ksef-admin   (sudo konf_ksef):    $(getent group ksef-admin | cut -d: -f4)"
echo "   sudo (pełny root):               $(getent group sudo | cut -d: -f4)"

echo "== Program /opt/ksef-app"
Z=$(find $APP -path $APP/dane -prune -o -path $APP/wyniki -prune -o ! -user root -print | grep -v "^$APP/config.json$" | head -3)
[ -z "$Z" ] && ok "kod należy do root" || zle "pliki programu nie należą do root (usługa mogłaby podmienić kod): $Z"
W=$(find $APP -path $APP/dane -prune -o -path $APP/wyniki -prune -o -perm /022 ! -type l -print | head -3)
[ -z "$W" ] && ok "kod niezapisywalny dla grupy/innych" || zle "zapisywalne przez grupę/innych: $W"
spr "config.json" "root:ksef 640" "$(stat -c '%U:%G %a' $APP/config.json)"
spr "dane (tokeny, klucze)" "ksef:ksef 700" "$(stat -c '%U:%G %a' $APP/dane)"
P=$(find $APP/dane -type f \( -name 'token.json' -o -name 'klucz.pem' -o -name 'certyfikat_ksef_*.json' -o -name 'poczta*.json' \) ! -perm 600 | head -3)
[ -z "$P" ] && ok "token.json, klucz.pem, certyfikat KSeF i poczta.json mają 600" || zle "za szerokie prawa: $P"
O=$(find $APP/dane ! -user ksef | head -3); [ -z "$O" ] && ok "wszystko w dane należy do ksef" || zle "obcy właściciel w dane: $O"
spr "polecenie konf_ksef" "root 755" "$(stat -c '%U %a' /usr/local/bin/konf_ksef)"
spr "sudoers konf_ksef" "root 440" "$(stat -c '%U %a' /etc/sudoers.d/konf_ksef 2>/dev/null)"
visudo -cf /etc/sudoers.d/konf_ksef >/dev/null 2>&1 && ok "sudoers poprawny" || zle "sudoers niepoprawny"

spr "polecenie ksef-wersja" "root 755" "$(stat -c '%U %a' /usr/local/sbin/ksef-wersja 2>/dev/null)"
spr "sudoers ksef-wersja" "root 440" "$(stat -c '%U %a' /etc/sudoers.d/ksef-wersja 2>/dev/null)"
if [ -d /opt/ksef-wersje ]; then
  P=$(find /opt/ksef-wersje \( ! -user root -o -perm /022 -o -name config.json -path '/opt/ksef-wersje/*/config.json' ! -path '*/program/*' ! -perm 600 \) ! -type l | head -3)
  [ -z "$P" ] && ok "zapisane wersje programu należą do root" || zle "zapisane wersje programu: złe prawa: $P"
fi

spr "ustawienia synchronizacji (hasła)" "root:root 700" "$(stat -c '%U:%G %a' /var/lib/ksef-backup 2>/dev/null)"
P=$(find /var/lib/ksef-backup -type f \( ! -user root -o ! -perm 600 \) 2>/dev/null | head -3)
[ -z "$P" ] && ok "pliki synchronizacji tylko dla root" || zle "za szerokie prawa: $P"

O=/usr/local/share/cockpit/ksef
[ -f $O/index.html ] && [ -z "$(find $O \( ! -user root -o -perm /022 \) -print)" ] && ok "okno programu w Cockpicie należy do root" || zle "okno programu w Cockpicie: brak albo złe prawa ($O)"

echo "== Folder faktur $F"
spr "katalog główny" "ksef:ksef-faktury 2750" "$(stat -c '%U:%G %a' $F)"
for d in ODEBRANE_ZAKUP RAPORTY; do spr "$d (tylko odczyt dla grupy)" "ksef:ksef-faktury 2750" "$(stat -c '%U:%G %a' $F/$d)"; done
for d in KOPIA_IMPORT; do spr "$d (zapis dla grupy)" "ksef:ksef-faktury 2770" "$(stat -c '%U:%G %a' $F/$d)"; done
A=$(find $F/ODEBRANE_ZAKUP $F/RAPORTY \( -perm /022 -o ! -user ksef \) ! -type l | head -3)
[ -z "$A" ] && ok "archiwum: pliki ksef, bez zapisu dla grupy" || zle "archiwum do poprawy: $A"
L=$(find $F -type l | head -3); [ -z "$L" ] && ok "brak dowiązań symbolicznych" || zle "dowiązania symboliczne w folderze faktur: $L"
I=$(find $F -perm -o=r ! -type l | head -3); [ -z "$I" ] && ok "inni użytkownicy nie mają dostępu" || zle "dostępne dla wszystkich: $I"

echo "== Usługa i Samba"
U=/etc/systemd/system/ksef-harmonogram.service
grep -q '^User=ksef' $U && ok "usługa działa jako ksef" || zle "usługa nie jako ksef"
grep -q '^UMask=0027' $U && ok "UMask 0027" || zle "brak UMask=0027"
grep -q '^ProtectSystem=strict' $U && ok "ProtectSystem=strict" || zle "brak ProtectSystem=strict"
S=$(testparm -s --section-name=ksef_odebrane 2>/dev/null)
echo "$S" | grep -q 'valid users = @ksef-faktury' && ok "SMB: tylko grupa ksef-faktury" || zle "SMB: valid users inne niż @ksef-faktury"
echo "$S" | grep -qi 'follow symlinks = no' && ok "SMB: follow symlinks = no" || zle "SMB: dowiązania dozwolone"
echo "   konta SMB: $(pdbedit -L 2>/dev/null | cut -d: -f1 | tr '\n' ' ')"
echo; [ $ZLE -eq 0 ] && echo "WYNIK: wszystko OK" || echo "WYNIK: $ZLE problemów (napraw: sudo bash deploy/install.sh z aktualnej wersji)"
