#!/bin/bash
# Wydanie nowej wersji Free: testy, a potem pliki do instalacji i aktualizacji. Przed uruchomieniem:
#   1) zmień __version__ w ksef/__init__.py na następny: "Darmowa 1", "Darmowa 1a", "Darmowa 1b" ... (albo "Darmowa 2"),
#   2) dopisz na górze ZMIANY.md:  ## Darmowa 1a (RRRR-MM-DD)  i punkty "- ..." zrozumiałe dla użytkownika.
#   3) wpisz tę samą nazwę, np. Free_1a, w deploy/cockpit/manifest.json (menu Cockpita; pilnuje tego tests/test_okno.py).
#      W __version__ i ZMIANY.md zostaje słowo Darmowa (rozpoznają je starsze wersje), a użytkownik widzi wszędzie Free_1a.
#   bash deploy/wydaj.sh KATALOG PAKIETY
#     KATALOG = folder ksef/darmowa projektu; tylko tu powstają pliki, pełna wersja programu zostaje nietknięta
#     PAKIETY = katalog z pakietami Debiana dla instalatora (ksef/usb-instksef/pakiety), tylko do odczytu
# Każda wydana wersja zostaje w KATALOG/wersje/1a i nie jest już zmieniana.
set -euo pipefail
TU="$(cd "$(dirname "$0")/.." && pwd)"; K="$(cd "${1:?podaj folder ksef/darmowa projektu}" && pwd)"; PAK="$(cd "${2:?podaj katalog z pakietami}" && pwd)"
[ "$(basename "$K")" = darmowa ] || { echo "Folder wydań musi nazywać się darmowa (to nie jest pełna wersja programu)."; exit 1; }
[ -f "$PAK/debian-13-amd64/Packages" ] || { echo "Brak pakietów w $PAK"; exit 1; }
N=$(sed -n 's/^__version__ = "Darmowa \([0-9]\+[a-z]\?\)"$/\1/p' "$TU/ksef/__init__.py")
[ -n "$N" ] || { echo "Numer w ksef/__init__.py musi mieć postać: Darmowa 1 albo Darmowa 1a"; exit 1; }
[ "$(basename "$TU")" = ksef-app ] || { echo "Katalog z programem musi nazywać się ksef-app."; exit 1; }
OST=$(ls "$K/wersje" 2>/dev/null | grep -xE '[0-9]+[a-z]?' | sort -V | tail -1 || true)
WOLNO=$(python3 -I -c '
import re, sys
o = sys.argv[1]
if not o: print("1"); sys.exit()
n, l = re.fullmatch(r"(\d+)([a-z]?)", o).groups()
print(*([n + (chr(ord(l) + 1) if l else "a")] if l != "z" else []), int(n) + 1)' "$OST")
[[ " $WOLNO " == *" $N "* ]] || { echo "Ostatnia wydana wersja to Free_${OST:-(brak)}, więc następna może być: $WOLNO. W programie jest: $N."; exit 1; }
grep -m1 '^## ' "$TU/ZMIANY.md" | grep -qE "^## Darmowa $N \([0-9]{4}-[0-9]{2}-[0-9]{2}\)$" || { echo "Najwyższy wpis w ZMIANY.md musi mieć postać: ## Darmowa $N (RRRR-MM-DD)"; exit 1; }

echo "== Testy"
cd "$TU"
L=$(mktemp -d); trap 'rm -rf "$L"' EXIT; P=()
for t in tests/test_*.py; do python3 -B "$t" > "$L/$(basename "$t")" 2>&1 & P+=("$!:$t"); done       # każdy ma własny port i katalog
for x in "${P[@]}"; do
  wait "${x%%:*}" && echo "  ${x#*:} OK" || { tail -30 "$L/$(basename "$x")"; echo "BŁĄD: ${x#*:}"; exit 1; }
done
find "$TU" -name __pycache__ -prune -exec rm -rf {} +

T=$(mktemp -d); trap 'rm -rf "$T" "$L"' EXIT; cd /
mkdir "$T/u"; cp -r "$TU" "$T/u/"; rm -rf "$T/u/ksef-app/dane" "$T/u/ksef-app/wyniki" "$T/u/ksef-app/.git"
echo "== Pliki"
( cd "$T/u" && zip -qr "$T/ksef-app.zip" ksef-app )
bash "$T/u/ksef-app/deploy/zbuduj_aktualizacje.sh" "$T/aktualizuj-darmowa.sh"
python3 -B "$TU/deploy/zmiany_pdf.py" "$T/zmiany.pdf"
ln -s "$PAK" "$T/u/pakiety"
bash "$T/u/ksef-app/deploy/usb/zbuduj_ksef_sh.sh" "$T/u" "$T/ksef-darmowa.sh"

echo "== Zapis w $K"
kopiuj() { mkdir -p "$(dirname "$2")"; cp "$1" "$2.tmp"; cmp -s "$1" "$2.tmp" || { echo "BŁĄD zapisu $2"; exit 1; }; mv "$2.tmp" "$2"; echo "  $2"; }
kopiuj "$T/aktualizuj-darmowa.sh" "$K/aktualizuj-darmowa.sh"
kopiuj "$T/ksef-darmowa.sh" "$K/ksef-darmowa.sh"
kopiuj "$T/ksef-app.zip" "$K/ksef-app.zip"
kopiuj "$TU/WDROZENIE.md" "$K/WDROZENIE.md"
kopiuj "$T/zmiany.pdf" "$K/Free_zmiany.pdf"
kopiuj "$TU/deploy/czyszczenie.sh" "$K/czyszczenie.sh"
c="$K/ksef-app"
[ "$c" -ef "$TU" ] || { rm -rf "$c"; cp -r "$T/u/ksef-app" "$c"; diff -rq "$T/u/ksef-app" "$c" || { echo "BŁĄD zapisu $c"; exit 1; }; echo "  $c"; }
kopiuj "$T/aktualizuj-darmowa.sh" "$K/wersje/$N/aktualizuj-darmowa.sh"      # na końcu: dopiero to zamyka numer
kopiuj "$T/ksef-app.zip" "$K/wersje/$N/ksef-app.zip"
kopiuj "$T/zmiany.pdf" "$K/wersje/$N/Free_zmiany.pdf"
echo "WYDANA WERSJA Free_$N"
