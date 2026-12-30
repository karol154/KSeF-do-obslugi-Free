#!/bin/bash
# UWAGA: tylko w kontenerze testowym z systemd, po instalacji pełnej wersji (8 lub nowszej)! Konta: jan (hasło Haslo123)
# i obcy. Kontener uruchom z --cap-drop SYS_TIME, inaczej install.sh przestawi zegar komputera.
#   bash test_wersje_kontener.sh AKTUALIZUJ-DARMOWA.SH KATALOG_Z_20_FIKCYJNYMI_XML
AKT="$1"; XML="$2"; APP=/opt/ksef-app; ARCH=/opt/ksef-wersje; S=/srv/ksef_faktury; O=/srv/ksef_odebrane; ZLE=0
t() { local o="$1"; shift; if "$@" >/tmp/t.log 2>&1; then echo "[OK]  $o"; else echo "[BŁĄD] $o"; tail -8 /tmp/t.log; ZLE=$((ZLE+1)); fi; }
nie() { local o="$1"; shift; if "$@" >/tmp/t.log 2>&1; then echo "[BŁĄD] $o"; ZLE=$((ZLE+1)); else echo "[OK]  $o"; fi; }
jan() { runuser -u jan -- sh -c "cd /tmp; echo Haslo123 | sudo -S -p '' $*"; }
cfg() { python3 -c 'import json,sys;c=json.load(open("/opt/ksef-app/config.json"));print(c.get(sys.argv[1]))' "$1"; }
ustaw() { python3 - "$1" "$2" <<'PY'
import json,sys
p="/opt/ksef-app/config.json"; c=json.load(open(p)); c[sys.argv[1]]=json.loads(sys.argv[2]); open(p,"w").write(json.dumps(c))
PY
}
wer() { sed -n 's/^__version__ = "\(.*\)"/\1/p' $APP/ksef/__init__.py; }
suma() { (cd "$1" && find ksef deploy *.py *.md -type f | sort | xargs sha256sum); }
pliki() { (cd "$1" && find . -type f | sort | xargs -d '\n' sha256sum); }
okno() { echo "$1" | konf_ksef api; }
usermod -aG ksef-faktury,ksef-admin jan; printf 'x\nx\n' | smbpasswd -s -a jan >/dev/null
P=$(wer); NIP=9996731084
konf_ksef firma-dodaj --nip $NIP --nazwa Alfa --cert-testowy >/dev/null
M=$S/ODEBRANE_ZAKUP/2026/2026-12/XML; mkdir -p $M; cp "$XML"/*.xml $M/; mkdir -p $S/WYSLANE_SPRZEDAZ/2026/2026-12/XML; echo sprzedaz > $S/WYSLANE_SPRZEDAZ/2026/2026-12/XML/s.xml
chown -R ksef:ksef-faktury $S; cp "$XML"/$(ls "$XML" | head -1) $S/OFFLINE_AWARIA/czeka.xml; chown ksef $S/OFFLINE_AWARIA/czeka.xml
systemctl enable --now -q ksef-harmonogram; ustaw odbior_dni_wstecz 11
suma $APP > /tmp/suma1; pliki $S > /tmp/stare; cp -a $APP/dane /tmp/dane1

nie "z pełnej wersji bez TAK: nic nie robi" bash "$AKT" </dev/null; [ "$(wer)" = "$P" ] || ZLE=$((ZLE+1))
t "pełna $P -> Darmowa" bash "$AKT" --tak; N=$(wer); F="Free_${N#Darmowa }"       # w programie jest Darmowa 1k, użytkownik widzi Free_1k
grep -q "GOTOWE. Działa $F" /tmp/t.log && grep -q "WYNIK: wszystko OK" /tmp/t.log && echo "[OK]  komunikat i uprawnienia ($N)" || { cat /tmp/t.log; ZLE=$((ZLE+1)); }
t "20 odebranych faktur w ksef_odebrane" test "$(ls $O/ODEBRANE_ZAKUP/2026/2026-12/XML | wc -l)" = 20
t "stary folder bez zmian" diff /tmp/stare <(pliki $S)
t "firma i ustawienia zostały" test "$(cfg odbior_dni_wstecz) $(cfg katalog_faktur) $(cfg srodowisko)" = "11 $S test"
t "usługa działa" sh -c 'sleep 2; systemctl is-active ksef-harmonogram'
nie "usługa nie zna wysyłki" grep -rqiE 'OFFLINE_AWARIA|DO_WYSYLKI_BUFOR' $APP/ksef_app.py
t "okno odpowiada: wersja i firma" sh -c "echo '{\"akcja\":\"stan\"}' | konf_ksef api | tee /dev/stderr | grep -q '\"wersja\": \"$F\"'"
t "raport Excel z 20 faktur" sh -c "konf_ksef raport --miesiac 2026-12 && ls $O/RAPORTY/*.xlsx"
t "SMB: jan czyta odebrane" sh -c "smbclient //127.0.0.1/ksef_odebrane -U jan%x -c 'cd ODEBRANE_ZAKUP\2026\2026-12\XML; ls' | grep -q FIKCYJNA"
nie "SMB: jan nie zapisze w odebranych" sh -c "smbclient //127.0.0.1/ksef_odebrane -U jan%x -c 'cd ODEBRANE_ZAKUP; put /etc/hostname h' | tee /dev/stderr | grep -vq NT_STATUS_ACCESS_DENIED"
t "SMB: jan zapisze w KOPIA_IMPORT" sh -c "smbclient //127.0.0.1/ksef_odebrane -U jan%x -c 'cd KOPIA_IMPORT; put /etc/hostname h; rm h'"
t "SMB: stary udział nadal działa" sh -c "smbclient //127.0.0.1/ksef_faktury -U jan%x -c 'cd WYSLANE_SPRZEDAZ; ls'"
nie "jan: zmiana wersji bez sudo odmówiona" runuser -u jan -- ksef-wersja $P --tak
nie "obcy: sudo ksef-wersja odmówione" runuser -u obcy -- sh -c "echo x | sudo -S ksef-wersja $P --tak"
suma $APP > /tmp/suma2

# faktura odebrana już w Darmowej
sed 's/<P_2>[^<]*/<P_2>NOWA-1/' "$XML/$(ls "$XML" | head -1)" > $O/ODEBRANE_ZAKUP/2026/2026-12/XML/NOWA_9991860747-20261220-BACCF9151AF1-CA.xml; chown -R ksef:ksef-faktury $O
ustaw srodowisko '"prod"'
nie "powrót do pełnej przy innym środowisku odmówiony" jan ksef-wersja $P --tak; tail -2 /tmp/t.log
t "po odmowie działa $N, usługa też" sh -c "test '$(wer)' = '$N' && systemctl is-active ksef-harmonogram"
ustaw srodowisko '"test"'; ustaw odbior_dni_wstecz 22
t "jan: powrót do pełnej $P" jan ksef-wersja $P --tak
t "działa program pełnej wersji, plik w plik" diff /tmp/suma1 <(suma $APP)
t "nowa faktura skopiowana do starego folderu" ls $S/ODEBRANE_ZAKUP/2026/2026-12/XML/NOWA_9991860747-20261220-BACCF9151AF1-CA.xml
t "reszta starego folderu bez zmian" diff /tmp/stare <(pliki $S | grep -v NOWA_)
t "usługa pełnej wersji działa" sh -c 'sleep 2; systemctl is-active ksef-harmonogram'
t "okno pełnej wersji odpowiada" sh -c 'echo "{\"akcja\":\"stan\"}" | konf_ksef api | grep -q "\"ok\": true"'
t "z pełnej znowu $N plikiem (pełna nie zna oznaczeń Darmowej)" bash "$AKT" --tak
t "działa program $N, plik w plik" diff /tmp/suma2 <(suma $APP)

cp -r $ARCH/$P/program /tmp/dobry; sed -i 's/^echo "== Usługa systemd"/exit 7/' $ARCH/$P/program/deploy/install.sh
nie "uszkodzona zapisana wersja: powrót zgłasza błąd" ksef-wersja $P --tak; tail -3 /tmp/t.log
t "po nieudanym powrocie działa $N" diff /tmp/suma2 <(suma $APP)
rm -rf $ARCH/$P/program; mv /tmp/dobry $ARCH/$P/program
nie "nieistniejąca wersja" ksef-wersja 99 --tak
t "ponowna instalacja tej samej wersji bez pytania" bash "$AKT"
t "klucze i dane firmy bez zmian" sh -c "for f in \$(cd /tmp/dane1/firmy && find . -type f); do cmp /tmp/dane1/firmy/\$f $APP/dane/firmy/\$f || exit 1; done"
t "kontrola uprawnień" sh -c 'bash /opt/ksef-app/deploy/sprawdz_uprawnienia.sh | tee /dev/stderr | grep -q "WYNIK: wszystko OK"'
t "usługa działa po wszystkich zmianach" systemctl is-active ksef-harmonogram
ksef-wersja | head -12
echo; [ $ZLE = 0 ] && echo "WYNIK: wszystko OK" || { echo "WYNIK: błędów $ZLE"; exit 1; }
