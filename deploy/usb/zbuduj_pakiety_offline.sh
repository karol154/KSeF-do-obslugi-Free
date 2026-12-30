#!/bin/bash
# Buduje pakiety offline (.deb + indeks Packages + SHA256SUMS) dla instksef.
# Uruchom na komputerze z internetem:
#   bash zbuduj_pakiety_offline.sh                 # przez Dockera, obraz debian:trixie (amd64)
#   bash zbuduj_pakiety_offline.sh --lokalnie      # na samym Debianie 13 (bez Dockera), jako root
# Wynik: pakiety/<system>-<wersja>-<arch>/ obok tego skryptu – skopiuj cały katalog na pendrive obok instksef.
# Pobierane jest pełne domknięcie zależności (także biblioteki z bazowego systemu), więc instalacja
# działa na czystym Debianie 13 z dowolnego wydania punktowego, bez dostępu do internetu.
set -euo pipefail
TU="$(cd "$(dirname "$(readlink -f "$0")")" && pwd)"
OBRAZ="${OBRAZ:-debian:trixie}"
# musi zgadzać się z listą PAKIETY w instksef
PAKIETY="python3 python3-requests python3-cryptography python3-lxml python3-reportlab python3-openpyxl
 fonts-dejavu-core tzdata samba sudo util-linux cockpit-ws cockpit-system cockpit-bridge cockpit-storaged
 exfatprogs ntfs-3g e2fsprogs"

wewnatrz() {   # wykonywane na Debianie 13 (w kontenerze albo lokalnie), $1 = katalog wyjściowy
  set -euo pipefail
  OUT="$1"; export DEBIAN_FRONTEND=noninteractive
  apt-get update -qq
  apt-get install -y -qq --no-install-recommends dpkg-dev ca-certificates >/dev/null
  . /etc/os-release; CEL="$OUT/${ID}-${VERSION_ID}-$(dpkg --print-architecture)"
  rm -rf "$CEL"; mkdir -p "$CEL"; cd "$CEL"
  # domknięcie zależności (Depends + PreDepends), bez Recommends – tak jak instaluje instksef
  LISTA=$(apt-cache depends --recurse --no-recommends --no-suggests --no-conflicts --no-breaks --no-replaces \
          --no-enhances $PAKIETY | grep -v '^ ' | grep -v '^<' | sort -u)
  # pakiet po pakiecie: wirtualne / niedostępne w tej architekturze są pomijane, reszta pobierana
  for p in $LISTA; do apt-get download "$p" >/dev/null 2>&1 || echo "  (pominięto $p)"; done
  dpkg-scanpackages --multiversion . /dev/null > Packages 2>/dev/null
  sha256sum *.deb Packages > SHA256SUMS
  echo "$(ls *.deb | wc -l) pakietów, $(du -sh . | cut -f1) -> $CEL"
}

if [ "${1:-}" = --wewnatrz ]; then wewnatrz "$2"; exit; fi
mkdir -p "$TU/pakiety"
if [ "${1:-}" = --lokalnie ]; then
  [ "$(id -u)" -eq 0 ] || { echo "Uruchom jako root"; exit 1; }
  wewnatrz "$TU/pakiety"
else
  docker run --rm --platform linux/amd64 -v "$TU":/b "$OBRAZ" bash /b/zbuduj_pakiety_offline.sh --wewnatrz /b/pakiety
fi
