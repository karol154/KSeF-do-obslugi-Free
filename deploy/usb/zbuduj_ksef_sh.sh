#!/bin/bash
# Buduje JEDEN plik instalacyjny na pendrive (program + pakiety Debiana 13, bez internetu):
#   bash zbuduj_ksef_sh.sh KATALOG_Z_ksef-app_I_pakiety [ksef-darmowa.sh]
# Pendrive: FAT32/exFAT o nazwie KSEF, plik ksef-darmowa.sh w głównym katalogu. Uruchomienie na serwerze:
#   su -c 'mount -L KSEF /mnt;sh /mnt/ksef-darmowa.sh'
set -euo pipefail
USB="$(cd "${1:?katalog pendrive}" && pwd)"; CEL="$(readlink -f "${2:-ksef-darmowa.sh}")"
[ -f "$USB/pakiety/debian-13-amd64/Packages" ] || { echo "Brak pakietów offline w $USB/pakiety"; exit 1; }
T=$(mktemp -d); trap 'rm -rf "$T"' EXIT
mkdir "$T/p"
cp -rL "$USB/pakiety" "$T/p/pakiety"          # -L: katalog pakietów może być dowiązaniem
[ -n "$(find "$T/p/pakiety" -name "*.deb" -print -quit)" ] || { echo "Pakiety nie zostały skopiowane"; exit 1; }
cp "$USB/ksef-app/deploy/usb/instksef" "$T/p/"
tar -c -C "$USB" --exclude=__pycache__ --exclude=ksef-app/tests --exclude=ksef-app/dane --exclude=ksef-app/wyniki ksef-app | tar -x -C "$T/p"
( cd "$T/p" && find . -type f ! -name SUMY -print0 | sort -z | xargs -0 sha256sum > SUMY )
cat > "$T/naglowek" <<'SH'
#!/bin/sh
# Instalator Free: tylko odbiór faktur, jedna firma (Debian 13 amd64), jeden plik, bez internetu. Ponowne uruchomienie = aktualizacja programu.
# Pendrive nazwij KSEF. Uruchomienie:   su -c 'mount -L KSEF /mnt;sh /mnt/ksef-darmowa.sh'
PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin; export PATH
PLIK=$(readlink -f "$0")
if [ "$(id -u)" -ne 0 ]; then
  if command -v sudo >/dev/null && sudo -v; then exec sudo sh "$PLIK" "$@"; fi
  echo "Potrzebne jest konto root:  su -c 'sh $PLIK'"; exit 1
fi
WOLNE=$(df -Pm /var/tmp | awk 'NR==2{print $4}')
[ "$WOLNE" -ge @MB@ ] || { echo "Za mało miejsca na dysku: wolne $WOLNE MB, potrzeba @MB@ MB."; exit 1; }
# /var/tmp, nie /tmp: w Debianie 13 /tmp leży w pamięci RAM
rm -rf /var/tmp/instksef.*
T=$(mktemp -d /var/tmp/instksef.XXXXXX) || exit 1
trap 'rm -rf "$T"' EXIT; trap 'exit 130' INT TERM HUP
chmod 755 "$T"
echo "Kopiuję i sprawdzam pliki z pendrive'a (ok. @ROZM@ MB), to chwilę potrwa..."
if ! tail -c +@OD@ "$PLIK" | tar -x -C "$T" --no-same-owner || ! ( cd "$T" && sha256sum -c --quiet SUMY ); then
  echo "BŁĄD: plik ksef-darmowa.sh jest uszkodzony lub niepełny. Skopiuj go na pendrive jeszcze raz."; exit 1
fi
ZAMONT=$(findmnt -nro TARGET -T "$PLIK"); URZ=$(findmnt -nro SOURCE -T "$PLIK")
INSTKSEF_ROZPAKOWANE=1 INSTKSEF_PENDRIVE="$URZ" bash "$T/instksef" "$@"; KOD=$?
if [ "$ZAMONT" = /mnt ]; then cd /; umount -l /mnt && echo " Pendrive można wyjąć."; fi
exit $KOD
SH
tar -cf "$T/p.tar" --owner=0 --group=0 -C "$T/p" .
ROZM=$(( $(stat -c %s "$T/p.tar") / 1048576 ))
# rozpakowane pliki + do 600 MB (z zapasem) na zainstalowane pakiety
sed -i "s/@ROZM@/$ROZM/; s/@MB@/$((ROZM + 600))/g" "$T/naglowek"
# długość nagłówka z wpisaną już liczbą (stała szerokość 6 cyfr)
D=$(( $(stat -c %s "$T/naglowek") - 4 + 6 + 1 )); sed -i "s/@OD@/$(printf '%6d' "$D" | tr ' ' '0')/" "$T/naglowek"
cat "$T/naglowek" "$T/p.tar" > "$CEL.tmp"; mv "$CEL.tmp" "$CEL"
echo "$CEL ($(du -h "$CEL" | cut -f1)), sha256 $(sha256sum "$CEL" | cut -d' ' -f1)"
