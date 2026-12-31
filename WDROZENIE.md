# Free, wdrożenie: Debian (bez GUI) + Cockpit + udział SMB

Program tylko **odbiera** faktury zakupu z KSeF, dla **jednej firmy**, i loguje się tokenem albo certyfikatem KSeF. Niczego nie wysyła do KSeF.
Na jednym serwerze działa jedna wersja programu: Free albo pełna.

## 1. Serwer
- Debian 13 (12 też) bez środowiska graficznego, z Cockpitem (panel pod `https://<IP>:9090`). Cockpit z modułem dysków instaluje `install.sh`.
- Stały adres IP: klienci SMB łączą się na `\\<IP>\ksef_odebrane`.
- Wyjście HTTPS (443) do `api.ksef.mf.gov.pl`, a do prób także do `api-test.ksef.mf.gov.pl`. Zakładka Biała lista VAT łączy się z `wykazpodatnikowvat.mf.gov.pl`.

## 2. Instalacja
### 2a. Nowy serwer: `ksef-darmowa.sh` z pendrive'a
1. Pendrive (FAT32/exFAT) nazwij w Windows `KSEF` (wielkimi literami) i skopiuj na niego jeden plik `ksef-darmowa.sh`.
2. Na Debianie 13 amd64, także bez `sudo` i bez internetu, ze zwykłego konta:
```bash
su -c 'mount -L KSEF /mnt;sh /mnt/ksef-darmowa.sh'          # pyta o hasło root
```
Plik zawiera program i wszystkie pakiety. Można go uruchamiać wielokrotnie: ustawienia, token i faktury zostają.
Na dodatkowy dysk na faktury instalator zapyta, gdy go znajdzie (montowany jako `/srv/ksef_odebrane`).
Log: `/var/log/instksef.log`.

Zarządzanie dyskami serwera jest w Cockpicie, w menu **Przechowywanie danych** (pakiet `cockpit-storaged`, usługa `udisks2`; konto z grupy `sudo`).
Instaluje je `ksef-darmowa.sh` i `install.sh`, a `aktualizuj-darmowa.sh` doinstalowuje, gdy go brakuje i jest internet. Ręcznie: `apt install cockpit-storaged`.

### 2b. Serwer, na którym program już działa: `aktualizuj-darmowa.sh`
```bash
su -
bash /ścieżka/aktualizuj-darmowa.sh
```
Gdy działa **pełna** wersja, skrypt mówi, co się zmieni, i czeka na wpisanie TAK. Potem:
- wysyłanie faktur do KSeF się zatrzymuje. Faktury czekające w `DO_WYSYLKI_BUFOR` zostają tam niewysłane,
- odebrane faktury są kopiowane z `ksef_faktury/ODEBRANE_ZAKUP` do `ksef_odebrane/ODEBRANE_ZAKUP`. Oryginały i cały stary
  folder z udziałem `ksef_faktury` zostają,
- firmy, tokeny i środowisko (test albo produkcja) zostają. Gdy firm było kilka, w oknie wybiera się jedną.

### 2c. Wersje i powrót do poprzedniej
Numery: Free 1, Free 1a, Free 1b… Wcześniej wersja nazywała się Darmowa; numery i nazwy plików są te same. Numer widać w oknie u góry, a opisy zmian w pliku `Free_zmiany.pdf` i w `ZMIANY.md`.
Przed zmianą `install.sh` zapisuje działającą wersję i jej `config.json` w `/opt/ksef-wersje`. Powrót poleceniem w terminalu
(przycisk w oknie, w dziale Usługa, był do 2e):
```bash
sudo ksef-wersja                      # lista wersji
sudo ksef-wersja 8                    # powrót do pełnej wersji 8
sudo ksef-wersja free-1               # z nowszej Free do Free 1 (działa też zapis darmowa-1)
sudo ksef-wersja free-1 --ustawienia      # razem z godzinami, CSV i PDF z tamtego czasu
```
- Z pełnej wersji na Free przechodzi się zawsze plikiem `aktualizuj-darmowa.sh`, bo pełna wersja 8 nie zna oznaczeń wersji Free.
- Przy powrocie do pełnej wersji faktury odebrane w międzyczasie są kopiowane do `ksef_faktury/ODEBRANE_ZAKUP`.
- Powrót do pełnej wersji jest możliwy tylko w tym samym środowisku, w którym ona działała. Program odmówi na przykład
  powrotu z produkcji do pełnej wersji ustawionej na test, żeby nie pomieszać faktur. Najpierw zmień środowisko w oknie.
- Do powrotu używaj listy wersji, a nie `aktualizuj.sh` pełnej wersji. Ten plik nie zna folderu `ksef_odebrane` i nie
  zatrzyma wysyłki starych faktur z bufora w środowisku, które jest akurat ustawione.

## 3. Użytkownicy i uprawnienia

| Kto | Co może | Jak nadać |
|---|---|---|
| **root** | wszystko | `usermod -aG sudo <osoba>` |
| **ksef** (konto usługi, bez logowania) | czyta `config.json`; zmienia `dane/` i folder faktur; nie zmieni kodu ani `config.json` | tworzy go `install.sh` |
| **ksef-faktury** (np. jan) | przez SMB **czyta** faktury i raporty, **zapisuje** tylko w `KOPIA_IMPORT`; nie widzi tokena | `usermod -aG ksef-faktury jan` i `smbpasswd -a jan` |
| **ksef-admin** (np. jan) | okno programu i `konf_ksef` własnym hasłem: firma, token, godziny, raporty, usługa; bez pełnego roota | `usermod -aG ksef-admin jan` |
| inni | nie widzą faktur, danych ani `config.json` | nic |

- `/opt/ksef-app` należy do root, `config.json` ma `root:ksef 640`, `dane` mają `ksef 700`, a token i certyfikat z kluczem `600`.
- `/srv/ksef_odebrane` należy do `ksef:ksef-faktury`: katalogi `2750`, pliki `640`, `KOPIA_IMPORT` `2770`.
- Usługa zapisuje tylko w `dane`, `wyniki` i `/srv/ksef_odebrane`. Gdy zmienisz `katalog_odebrane`, popraw `ReadWritePaths`
  w `/etc/systemd/system/ksef-harmonogram.service` i uruchom `systemctl daemon-reload`.
- Kontrola (nic nie zmienia): `sudo bash /opt/ksef-app/deploy/sprawdz_uprawnienia.sh`.

## 4. Konfiguracja
### 4a. Pierwsze uruchomienie
1. W Aplikacji Podatnika KSeF wygeneruj token z prawem **przeglądania faktur** (prawo do wystawiania nie jest potrzebne) albo
   certyfikat z przeznaczeniem **Uwierzytelnienie w systemie KSeF** (punkt 4a-1).
2. Otwórz `https://<IP>:9090` → **KSeF** → **Firma i token**: wpisz NIP i nazwę, potem token albo certyfikat. Program od razu sprawdza logowanie.
3. W dziale Start naciśnij **Odbierz teraz**. Dalej odbiera usługa o godzinach z działu Godziny i środowisko (domyślnie 9:00 i 15:00).

Pierwszy odbiór sięga 30 dni wstecz (`odbior_dni_wstecz` w `config.json`). Kolejne zaczynają tam, gdzie skończył się poprzedni.
Godzina odbioru, o której serwer był wyłączony, jest nadrabiana po włączeniu. Po awarii internetu albo KSeF usługa ponawia odbiór po 15, 30, 60
i 120 minutach. Faktura, której KSeF nie wydał albo wydał uszkodzoną, nie zatrzymuje pozostałych: czeka w `stan.json` (pole `zalegle`) i jest pobierana
przy każdym następnym odbiorze. Tak samo naprawiane są puste pliki XML w całym archiwum i niezgodne ze skrótem z KSeF z dwóch ostatnich miesięcy,
a brakujące PDF i CSV z tych miesięcy są tworzone od nowa. Nieudany odbiór pokazuje dział Start.

### 4a-1. Logowanie certyfikatem (od wersji 1v)
- Aplikacja Podatnika KSeF → Certyfikaty → Wnioskuj o certyfikat. Klucz `.key` zapisuje się podczas składania wniosku i nie da się go
  pobrać drugi raz, plik `.crt` pobiera się po wydaniu certyfikatu. Hasło do klucza trzeba zapamiętać.
- Okno: **Firma i token** → **Dodaj certyfikat**. Terminal:
  `sudo konf_ksef certyfikat-ustaw --nip 1234567890 --crt plik.crt --klucz plik.key` (pyta o hasło do klucza).
- Token i certyfikat mogą być zapisane oba. Wybór w oknie albo `sudo konf_ksef logowanie --nip 1234567890 --sposob certyfikat`.
  Program sam się nie przełącza, gdy wybrany sposób zawiedzie.
- Certyfikat nie jest przypisany do firmy, tylko do osoby albo podmiotu. Jego właściciel musi mieć w KSeF uprawnienie do przeglądania
  faktur firmy, inaczej KSeF odpowie „Brak przypisanych uprawnień”.
- Certyfikat i klucz leżą w `dane/firmy/<NIP>/certyfikat_ksef_<środowisko>.json` (600, tylko `ksef`). Klucz jest tam bez hasła, bo usługa
  loguje się sama. Kopia `.konf` też go zawiera, zaszyfrowany hasłem kopii.
- Wersje do 1u używają tylko tokenu.

### 4b. Limity KSeF
KSeF na produkcji pozwala pobrać 64 faktury i zadać 20 pytań o listę na godzinę. Program sam się w tym mieści. Gdy faktur jest
więcej, przerywa odbiór, w dziale Start widać, kiedy go wznowi, i usługa dokańcza bez pomocy. Żadna faktura nie jest pomijana.

### 4c. Środowiska
Nowa instalacja używa **produkcji**. Test i demo mają osobne foldery (`ODEBRANE_ZAKUP_TEST`, `ODEBRANE_ZAKUP_DEMO`), tokeny
i postęp odbioru, więc próbne faktury nie mieszają się z prawdziwymi. Token ani certyfikat z jednego środowiska nie działa w innym.

### 4d. Działy okna
- **E-mail**: tylko skrzynka, z której program wysyła. Co, komu i kiedy wysyłać, ustawia się w dziale Faktury i raport, w części
  „Wysyłanie e-mailem”.
  - Połączenie jest zawsze szyfrowane (465: TLS, inne porty: STARTTLS). Bez szyfrowania albo z niepoprawnym certyfikatem
    program nic nie wysyła. Potrzebny jest ruch wychodzący na port 465 albo 587.
  - Gmail przyjmuje tylko hasło do aplikacji (16 liter, <https://myaccount.google.com/apppasswords>, wymaga weryfikacji
    dwuetapowej). Zwykłe hasło program odrzuca już przy zapisie, a odstępy w haśle do aplikacji usuwa sam.
  - Hasło leży w `dane/poczta.json` (600, tylko `ksef`), obok tokenów. Nie ma go w `config.json`, w dzienniku ani w pliku
    ustawień JSON. Jest w zaszyfrowanej kopii `.konf`.
- **Odbiorcy (dział Faktury i raport, „Wysyłanie e-mailem”)**: jedna lista, najwyżej 30 pozycji. Każda ma własny adres, zawartość (raport,
  raport i faktury albo same faktury), pliki faktur (PDF, XML, CSV) i termin: codziennie, co tydzień, co miesiąc albo tylko ręcznie,
  a przy samych fakturach także od razu po odebraniu. Wysyła usługa `ksef-harmonogram` (sprawdza co minutę).
  - Od 2t każdy odbiorca raportu ma własny okres: bieżący miesiąc (1. dnia: cały poprzedni), poprzedni miesiąc, dzień raportu, poprzedni dzień,
    ostatnie 7 dni (pełne dni przed dniem raportu), stałe dni od–do, bieżący rok albo wszystko. Odbiorcy sprzed 2t zostają przy tym, co mieli:
    miesięczny ma poprzedni miesiąc, pozostali bieżący. Od 2g, gdy do zamkniętego okresu doszły faktury po ostatnim raporcie, wychodzi też raport
    za tamten okres. Nie dotyczy to stałych dni i wszystkich faktur. Z raportem idą tylko faktury z dni, których dotyczą raporty tego odbiorcy.
    Po powrocie do wersji 2s okres znowu wynika z częstotliwości, a po ponownym przejściu na 2t wraca wybór (o ile odbiorca nie był w 2s zmieniany).
  - Od 2g raporty i e-maile z harmonogramu ruszają po pierwszym pełnym odbiorze firmy (w danym środowisku) i liczą się od niego: faktury z pierwszego
    odbioru nie idą do odbiorcy „od razu”.
  - Program pamięta, które faktury odbiorca już dostał, i sam żadnej nie wysyła drugi raz. Nowy odbiorca samych faktur dostaje tylko te,
    które przybędą po dodaniu. Z raportem dostaje na początek także wcześniejsze faktury z okresu pierwszego raportu.
  - Każdy odbiorca dostaje osobny e-mail. Tytuły: „RAPORT KSeF <okres>”, „RAPORT KSeF <okres> i FAKTURY z dnia RRRR-MM-DD, godzina GG:MM”
    albo „FAKTURY z dnia RRRR-MM-DD, godzina GG:MM”. W treści przy każdej fakturze data wystawienia, od kogo i kwota.
    Powyżej 10 faktur załącznikiem jest jeden ZIP, a powyżej 200 faktur albo 10 MB program dzieli wysyłkę na części.
  - Gdy poczta nie działa: ponowienie co 15 minut, po 5 próbach co 6 godzin, tylko z tym, co jeszcze nie wyszło. Termin, który minął przy
    wyłączonym komputerze, jest wykonywany po uruchomieniu (jeden, najnowszy).
  - Pliki w `dane/` (600): `rozsylka.json` (odbiorcy samych faktur), `odbiorcy_raportu.json` (odbiorcy z raportem),
    `rozsylka_stan.json` (co już wyszło). Kopia `.konf` zawiera całą listę.
  - Aktualizacja z wersji do 1i sama przenosi odbiorców raportu, jego termin i zawartość na tę listę, każdy adres osobno. Powrót do 1i
    przywraca tamten wspólny raport; odbiorcy raportu dodani w 1j wracają po ponownym przejściu na 1j.
- **Przycisk „Wyślij e-mailem”**: wysyła od razu za wybrany okres, na adresy wpisane w oknie (podpowiedziani są odbiorcy wybranej wersji raportu).
- **Raport Excel (Faktury i raport)**: miesiąc, rok, dowolne dni od–do albo wszystko. Dotyczy faktur odebranych, według daty przyjęcia
  w KSeF (z tej daty wynika też folder). Okres w JPK_V7 może być inny.
  - Od wersji 2 są trzy wersje raportu: **Excel_1**, **Excel_2** i **Excel_3**, każda z własnymi zakładkami zaznaczanymi ptaszkiem
    („Zakładki w raporcie Excel”). Wersję wybiera się przy pobieraniu, przy „Wyślij e-mailem” i osobno u każdego odbiorcy. Na start: Excel_1 Zestawienie
    i Anty-scam (jak w 1r–1z), Excel_2 wszystkie, Excel_3 Podsumowanie, Odebrane, Stawki VAT, Korekty. Dział Anty-scam nie ma od 2n własnego przycisku raportu.
  - Zakładki: Zestawienie, Anty-scam, Biała lista VAT, Podsumowanie, Odebrane, Stawki VAT, Dostawcy, Alerty, Terminy płatności, Przelewy, Metody płatności, Korekty.
    Dostawcy (ostatnia faktura) i Alerty są liczone z całego archiwum, więc przy tysiącach faktur taki raport powstaje dłużej.
  - **Biała lista VAT** (od 2i): sprzedawcy z faktur z okresu raportu i ich rachunki sprawdzone w Wykazie podatników VAT, stan na dzień raportu. Jeden wiersz
    na sprzedawcę i rachunek: wynik, status VAT, czy rachunek jest w wykazie, nazwa z wykazu, numery faktur, godzina i identyfikator zapytania.
    UWAGA: brak statusu Czynny, brak rachunku w wykazie albo błędny NIP. Zwolniony bez VAT na fakturach to nie uwaga. Rachunków zagranicznych i rachunków faktora
    program nie ocenia. Rachunek wirtualny sprawdza osobnym zapytaniem. Limit serwisu to 100 zapytań na dobę po 30 firm, dlatego odpowiedzi z danego dnia
    są w `dane/biala_lista.json` (600), a po błędzie program nie pyta dalej: wtedy jest NIE SPRAWDZONO z powodem, a raport powstaje. Wysyłany jest tylko NIP sprzedawcy,
    a przy rachunku wirtualnym także jego numer. W środowisku test i demo pytany jest testowy wykaz Ministerstwa. Zapisane wcześniej zakładki się nie zmieniają,
    tę trzeba zaznaczyć. Po powrocie do 2h działają zakładki z ustawień na start.
  - **Przelewy** (od 2b): faktury z okresu raportu, na których zostało coś do zapłaty, według terminu, z odbiorcą, rachunkiem, kwotą w walucie faktury
    i tytułem przelewu. Tytułem jest numer KSeF (art. 108g ustawy o VAT, od 1 stycznia 2027 między czynnymi podatnikami VAT). Przy faktoringu jest rachunek
    faktora. Kwoty na minus, nadpłaty (`Rozliczenie/DoRozliczenia`, od 2c), faktury zaliczkowe bez `DoZaplaty` (od 2c)
    i faktury z inną formą płatności bez rachunku są w osobnej tabeli niżej. VAT przy podzielonej płatności jest w PLN i nie większy niż kwota przelewu (od 2c). Ostrzeżenia Anty-scam liczy filtr, więc
    program czyta wtedy faktury z okresu filtra. Zapisane wcześniej zakładki się nie zmieniają: Przelewy trzeba zaznaczyć. Bez zapisanych ustawień są w Excel_2.
    Po powrocie do 2 albo 2a zapisany wybór z Przelewami jest nieczytelny i do ponownego przejścia na 2b działają zakładki z ustawień na start.
  - Od 2c ta sama faktura (numer KSeF) w kilku plikach liczy się raz: zostaje plik zgodny ze skrótem z KSeF, a gdy go nie ma, pierwszy czytelny. Pliki nie są usuwane.
    Netto w PLN faktury w walucie to suma stawek zaokrąglonych osobno, więc wszystkie zakładki dają tę samą sumę.
  - Ustawienia: `dane/raport_zestawy.json` (600), także w kopii `.konf`; progi alertów (dni, procent) wspólne dla trzech wersji. Wersje do 1z tego pliku
    nie znają: po powrocie raport ma dwie zakładki, a odbiorca zmieniony w starszej wersji ma potem znowu Excel_1.
  - **Raporty zapisywane na serwerze** (od 2d): harmonogram zapisuje raport w `RAPORTY` bez e-maila. Każda pozycja ma wersję, okres (bieżący albo poprzedni miesiąc,
    dzień raportu, poprzedni dzień, 7 dni, rok, wszystko), częstotliwość i godzinę. Robi to usługa, najwyżej minutę po terminie i nigdy w trakcie odbioru faktur. Po przerwie w pracy
    serwera powstaje raport z ostatniego terminu.
    Od 2g: tuż przed raportem program odbiera faktury (gdy ustawiona jest choć jedna godzina odbioru), „Ostatnie 7 dni” to pełne dni przed dniem raportu,
    a faktury, które przyszły po raporcie i należą do zamkniętego okresu, dostają dodatkowy raport: w następnym terminie albo zaraz po odbiorze.
    Pilnują tego pola `ujete` (numery KSeF, z ostatnich 100 dni przed okresem) i `ujete_od` w pliku stanu, tak samo dla raportów e-mailem. Po błędzie próba co 15 minut, po pięciu co 6 godzin. Starych raportów program nie usuwa.
    Pliki: `dane/raporty_harmonogram.json` (także w kopii `.konf`) i `raporty_harmonogram_stan.json` (600). Wersje do 2c ich nie znają: po powrocie raporty same nie powstają,
    a po ponownym przejściu na 2d harmonogram działa dalej. Lista najnowszych bierze datę z nazwy pliku, a przy innych nazwach z daty pliku.
    Od 2e nad listą jest ścieżka `\\<IP>\ksef_odebrane\RAPORTY` do wklejenia w Eksploratorze Windows (wcześniej przycisk Pobierz).
  - **Zestawienie** ma jeden wiersz na fakturę: numer KSeF i numer faktury, data wpływu do KSeF, dostawca i NIP,
    kategoria kosztu, netto, VAT, brutto, termin płatności, status i dni do terminu. Od 2p każda faktura z ostrzeżeniem Anty-scam ma cały wiersz pomarańczowy (od 2q jaśniejszy),
    tak samo w zakładce Przelewy, także w części „Do wyjaśnienia”. Kolor jest jeden dla wszystkich kryteriów: od 2q nie ma osobnego koloru nowego dostawcy. W Przelewach czerwone są miniony termin i rachunek inny niż wcześniej albo jego brak. Liczba ostrzeżeń nad tabelą obejmuje od 2s także część „Do wyjaśnienia”, więc jest taka jak w Zestawieniu (w 2q zmieniony rachunek nie był czerwony). W zakładce Anty-scam żółte jest tylko kryterium, które zadziałało (w 2p cały wiersz był pomarańczowy; w 2o w Zestawieniu tylko możliwy duplikat), więc Zestawienie czyta też faktury z okresu filtra. Pod nim sumy według waluty, kategorii i statusu.
  - Termin i status (lista w oknie i raport) są tylko z faktury, bez ustawiania ręcznego: Opłacona, gdy wystawca tak ją oznaczył, Do zapłaty,
    gdy jest termin bez oznaczenia zapłaty, puste pole, gdy nie ma ani jednego, ani drugiego albo kwota to 0. Nadpłata wpisana na fakturze to też Opłacona. Statusy ustawione w wersjach do 1m
    zostają w `dane/oznaczenia.json`, ale program ich nie używa.
  - Kategoria kosztu (1b–1k i znowu od 2a) jest wybierana na liście faktur, dla dostawcy albo jednej faktury, i zapisana w `dane/oznaczenia.json`
    (także w kopii `.konf`). W raporcie jest w zakładce Zestawienie; w wykazie CSV jej nie ma. Wersje 1r–2 jej nie pokazują, ale plik zostaje.
    Przy wczytaniu kopii oznaczenia obecne w programie zostają, a brakujące są uzupełniane.
  - **Anty-scam**: wynik filtra z działu okna o tej samej nazwie. Zawiera niezapłacone faktury z okresu
    raportu (od 2n; wcześniej wszystkie z okresu filtra), z powodem przy każdej. Porównanie nadal obejmuje wcześniejsze faktury. Gdy okres raportu
    sięga dalej niż okres filtra, zakładka podaje, ilu niezapłaconych faktur filtr nie sprawdził. Kryteria włącza się osobno:
    - nowe firmy: między pierwszą a ostatnią fakturą z NIP jest mniej niż 30 dni,
    - zmiana NIP: ta sama nazwa (bez formy prawnej) albo to samo konto, a wcześniej inny NIP; konta faktorów się nie liczą,
    - podmiana konta: rachunek inny niż na pierwszej fakturze firmy i niesprawdzony; ostrzega też przy następnych fakturach,
    - możliwy duplikat (od wersji 1u): ten sam sprzedawca, numer faktury, kwota i waluta, a inny numer KSeF. Ostrzeżenie ma faktura
      przyjęta później. KSeF sam odrzuca identyczny numer (kod 440), więc chodzi o numery zapisane trochę inaczej, np. 21/2026 i 21-2026. Program niczego nie usuwa: obie faktury są w raporcie i wykazie CSV, a korektę wystawia sprzedawca.
    - podejrzane kwoty i opisy (1k–1q i znowu od 1z): kwota 3 razy większa niż mediana co najmniej 3 wcześniejszych faktur, pierwsza u firmy kwota
      od 15 000 PLN brutto, ten sam numer z inną kwotą albo ta sama kwota i data, brak opisu albo opis ogólny, adres strony, podejrzane zwroty.
      Bez korekt. Zwroty są w grupach: rejestry i urzędy, usługi IT i domeny, ogólnikowe usługi (tylko bez numeru umowy albo zamówienia),
      presja czasu, dziwny język, inne. Progi i zwroty zmienia się w oknie; przy krótszym okresie filtra porównanie obejmuje faktury z okresu.
  - Okres filtra (od wersji 1x): ostatnie 3, 6 albo 12 miesięcy lub całe archiwum (domyślnie), pole `okres` w `dane/antyscam_filtr.json`.
    Przy krótszym program czyta tylko faktury z okresu, najstarszą fakturę każdej firmy i faktury sprawdzone. „Nowa firma” liczy się
    z nazw plików, więc z całego archiwum. Starsze faktury nie mają ostrzeżeń, a ich duplikatów filtr może nie zauważyć. Zestawienie i wykaz CSV bez zmian.
  - „Sprawdzone” na liście faktur (Faktury i raport) usuwa ostrzeżenia tej faktury, a jej NIP i konto stają się znane.
    Filtr porównuje tylko faktury, które ma, i nie pyta żadnych baz. Białą listę VAT sprawdza osobna zakładka raportu.
  - Zapis w `dane/antyscam.json` (znani dostawcy) i `dane/antyscam_filtr.json` (filtr, sprawdzone faktury), 600, w kopii `.konf` też.
    Potwierdzenia odbioru z wersji do 1j zostają w pierwszym pliku, ale filtr ich nie używa. Progi i zwroty „podejrzanych kwot i opisów” są w drugim pliku; wersje 1r–1y ich nie używają, ale nie kasują.
  - **Pobierz wykaz CSV** daje jeden wiersz na fakturę, kolumny w stałej kolejności (od wersji 1s): Numer_KSeF, Numer_Faktury, Typ_Dokumentu,
    Numer_Faktury_Korygowanej, Numer_KSeF_Korygowanej, Data_Wystawienia, Data_Sprzedazy, Data_Wplywu_KSeF, NIP_Kontrahenta, Nazwa_Kontrahenta,
    Kod_Kraju, Netto_ i VAT_ dla stawek 23, 8, 5, Netto_0, Netto_ZW, Netto_NP, Brutto, Waluta, Kurs_Waluty, Kody_GTU, Procedury_JPK, Opis,
    Forma_i_Status_Platnosci. Przed Brutto dochodzą Netto_0_WDT, Netto_0_EKSPORT, Netto_NP_UE, Netto_OO, Netto_MARZA, Netto_/VAT_TAXI i Netto_/VAT_OSS,
    ale tylko, gdy występują w danym okresie, więc import najlepiej ustawić według nazw kolumn, a nie według ich numerów.
    Wszystko pochodzi z faktury (kurs też), puste pole = wystawca nie podał. Faktury, w których suma stawek różni się od brutto, program wymienia
    po utworzeniu wykazu. Tekst zaczynający się od = + - @ dostaje na początku apostrof, żeby Excel nie potraktował go jak formuły.
  - Kwoty są w walucie faktury, a suma całości w PLN, po kursie z faktury. Faktura bez kursu nie wchodzi do niej, a raport podaje, ile ich jest.
  - Program nie widzi przelewów, więc faktura zapłacona bez oznaczenia wystawcy nadal jest sprawdzana, aż klikniesz Sprawdzone. Rachunek na białej liście sprawdza tylko zakładka Biała lista VAT.
- **Kopia i import**: jedna kopia `.konf` (firma, token, certyfikat i ustawienia), zaszyfrowana hasłem, w `ksef_odebrane/KOPIA_IMPORT`.
  Faktury kopiuje się osobno (dział Backup).
- **Backup**: synchronizacja całego folderu `ksef_odebrane` (także `KOPIA_IMPORT`) z NAS (udział SMB2/SMB3) i z dyskiem USB. Obie są niezależne,
  działają ręcznie, co godzinę albo codziennie i zapisują do folderu `ksef_odebrane` w wybranym miejscu.
  - Tylko z serwera do kopii: nowe i zmienione pliki są kopiowane i odczytywane z powrotem, usunięte na serwerze zostają, a zmienione w kopii
    wracają do treści z serwera. Po zmianie środowiska (test, produkcja) w `ODEBRANE_ZAKUP` w kopii zostają też faktury z poprzedniego
    środowiska, więc przed przejściem na produkcję wybierz inny folder na NAS.
  - „Synchronizuj teraz” robi to, co widać w formularzu: niezapisane zmiany najpierw zapisuje i sprawdza.
  - „Przywróć faktury” dogrywa na serwer brakujące pliki z `ODEBRANE_ZAKUP` i `RAPORTY`. Naprawia też faktury puste albo niezgodne ze skrótem z KSeF,
    jeśli w kopii są dobre. Innych istniejących plików nie zmienia. Synchronizacja nie zastępuje dobrej kopii uszkodzonym plikiem i zgłasza to w dziale Start.
  - Robi to usługa `ksef-backup@.service`, a `ksef-backup.timer` co 5 minut sprawdza, czy minął termin. Termin, który wypadł przy wyłączonym
    serwerze, jest nadrabiany po włączeniu. Po błędzie są jeszcze 4 próby co 15 minut. Wynik: dział Backup, dział Start i `journalctl -u 'ksef-backup@*'`.
  - Ustawienia z hasłem do NAS: `/var/lib/ksef-backup` (700, root). Nie wchodzą do kopii `.konf`.
  - **Kopie z wersji do 1p** (folder `KSEF_BACKUP`) zostają na NAS i dysku, ale nowe nie powstają. Faktury z pliku `.zip`: otwórz go w Windows, skopiuj
    `ODEBRANE_ZAKUP` i `RAPORTY` do folderu `ksef_odebrane` na NAS albo dysku i naciśnij „Przywróć faktury”. Plik `.konf` z folderu `KONFIGURACJA`
    skopiuj do `KOPIA_IMPORT` i wczytaj w dziale Kopia i import, podając hasło kopii. Cały system (`.tar.gz.enc`): `PRZYWROC_SYSTEM.sh` i `CZYTAJ_MNIE.txt` obok kopii.
  - Ustawienia dawnych kopii (`ustawienia.json`, `usb_ustawienia.json`) zostają w `/var/lib/ksef-backup`. Ta wersja ich nie wykonuje, a po powrocie
    do 1p kopie i ich harmonogram znowu działają.
- **Usługa, Miejsce na faktury**: przenosi folder `ksef_odebrane` na inny dysk podłączony do serwera (USB, SSD) i z powrotem.
  - Dysk musi mieć format ext4 (uprawnienia do plików). Program nigdy go nie formatuje, przy nieprzygotowanym dysku pokazuje polecenie
    `mkfs.ext4 -L FAKTURY /dev/…`, które kasuje cały dysk. Inne pliki na gotowym dysku zostają, faktury są w jego folderze `ksef_odebrane`.
  - Zamiast tego polecenia można użyć Cockpita: **Przechowywanie danych**, menu przy dysku, Sformatuj, typ EXT4, pusty punkt montowania, **Tylko sformatuj**.
    Z wpisanym punktem montowania dysk trafia do `/etc/fstab`, a wtedy program go nie proponuje. Potem w oknie KSeF: Odśwież dyski, Przenieś folder.
  - Kolejność: zatrzymanie usługi, kopia, odczyt każdego pliku z nowego dysku, dogranie zmian, przełączenie, start usługi. Przy błędzie wszystko wraca na dawne miejsce.
  - Ścieżka `/srv/ksef_odebrane` i udział SMB się nie zmieniają: dysk jest zamontowany w tym miejscu przez `/etc/fstab` (`X-mount.subdir`).
  - Stary folder zostaje jako `/srv/ksef_odebrane_stary_DATA`, dopóki ktoś nie naciśnie „Usuń stary folder”.
  - Odłączony dysk: usługa staje, a w udziale widać tylko plik z informacją. Folder pod spodem ma zakaz zapisu (`chattr +i`), więc nic nie
    trafi do pamięci systemowej, także w starszych wersjach programu. Po podłączeniu dysk montuje się sam i usługa rusza.
    Bez tego dysku nie działa też aktualizacja ani zmiana wersji.
  - Dysk używany do synchronizacji nie może być jednocześnie dyskiem z fakturami.
- Przycisk **Pomoc** w prawym górnym rogu opisuje dział, który jest otwarty.

### 4e. Menu tekstowe i polecenia
`sudo konf_ksef` otwiera menu z tymi samymi funkcjami. Bez menu:
```bash
sudo konf_ksef firma-dodaj --nip 1234567890 --nazwa "Firma"
sudo konf_ksef token-ustaw --nip 1234567890          # token z klawiatury, niewidoczny
sudo konf_ksef harmonogram --odbior 09:00,15:00
sudo konf_ksef eksport --plik /mnt/konf_ksef_usb/ksef.konf
sudo konf_ksef ustawienia-eksport --plik /mnt/konf_ksef_usb/ksef_ustawienia.json
sudo konf_ksef raport --miesiac 2026-12              # z --email także wysyła, z --csv daje wykaz CSV
sudo konf_ksef raport --miesiac 2026-12 --excel Excel_2     # wersja raportu; --email bez --excel: każdemu jego wersja
sudo konf_ksef raport --od 2026-10-01 --do 2026-12-15
```

### 4z. Czyszczenie po próbach (`czyszczenie.sh`, od 2e)
Plik działa z każdą wersją Free. Skopiuj go do `KOPIA_IMPORT` i uruchom jako root: `bash /srv/ksef_odebrane/KOPIA_IMPORT/czyszczenie.sh`. Jest też w `/opt/ksef-app/deploy`.
- **Usuwa:** wszystkie firmy z tokenem, certyfikatem i postępem odbioru, faktury ze wszystkich środowisk (`ODEBRANE_ZAKUP` i odłożone `_TEST`, `_DEMO`, `_PROD`) i zawartość `RAPORTY`.
  Najpierw pokazuje listę i liczby, a rusza po wpisaniu USUN. Tego nie można cofnąć.
- **Od 2g** zeruje też stan harmonogramu raportów i odbiorców, więc po dodaniu firmy nie wychodzi zaległy raport.
- **Zostawia:** program, ustawienia i środowisko, harmonogramy, odbiorców e-maili, filtr Anty-scam, kategorie, `KOPIA_IMPORT`, kopie na NAS i USB, zapisane wersje i folder `ksef_faktury` pełnej wersji.
- Po próbie z `proba-certyfikatu.sh` przywraca też filtr Anty-scam i wysyłanie do odbiorców sprzed próby.
- Usługa staje i rusza sama po dodaniu firmy. Pierwszy odbiór sięga tylu dni wstecz, ile jest w dziale Godziny i środowisko (najwyżej 90).

## 5. Struktura `ksef_odebrane` (udział SMB)
```
ksef_odebrane/
├── ODEBRANE_ZAKUP/2026/2026-12/
│   ├── XML/   FV_77_2026_<nr KSeF>.xml    (oryginał z KSeF)
│   ├── PDF/   FV_77_2026_<nr KSeF>.pdf    (wizualizacja z kodem QR)
│   └── CSV/   FV_77_2026_<nr KSeF>.csv    (wiersz = pozycja) i zestawienia miesiąca
├── RAPORTY/        raporty Excel
└── KOPIA_IMPORT/   kopie i pliki do wczytania z okna programu
```
- Miesiąc to miesiąc, w którym KSeF przyjął fakturę, czyli datę jej otrzymania.
- **Kontrola SHA-256:** skrót pobranego pliku jest porównywany ze skrótem podanym przez KSeF. Ponowne sprawdzenie wszystkich:
  `sudo -u ksef python3 /opt/ksef-app/ksef_app.py weryfikuj`.
- **CSV zakupów.** Ustawienia zmieniasz w `konf_ksef` → *8. Ustawienia CSV* (albo `konf_ksef csv ...`):
  - separator `;`: kwoty z przecinkiem dziesiętnym (1234,56), wygodne w polskim Excelu. To ustawienie domyślne.
  - separator `,`: kwoty zawsze z kropką (1234.56). To standard CSV dla programów i importu, więc przecinek
    nigdy nie myli się z separatorem. Teksty z przecinkiem (np. adres) trafiają w cudzysłów.
  - kodowanie UTF-8 (domyślne, z BOM do wyboru) albo Windows-1250 dla starszych programów księgowych (zawsze bez BOM).
  - po zmianie ustawień `konf_ksef` może od razu przeliczyć wszystkie istniejące pliki CSV.
  - **Zestawienie miesiąca.** Po każdym odbiorze program odświeża
    w `CSV/` trzy pliki, połączone kolumną **Nr KSeF** (unikalny klucz, chroni też przed podwójnym importem).
    To ten sam podział, którego używają rejestry VAT i JPK_V7:
    1. `faktury_RRRR-MM.csv`: jeden wiersz na fakturę. Zawiera kontrahenta, daty, **datę otrzymania (KSeF)**,
       sumy netto i VAT w podziale na stawki (23, 8, 5, 4 taxi, OSS, 0 kraj/WDT/eksport, zw, np, odwrotne
       obciążenie, marża), razem netto/VAT/brutto, VAT w PLN, oznaczenia MPP, metody kasowej, odwrotnego
       obciążenia i podstawy zwolnienia, dane korekty (przyczyna, typ, numer, Nr KSeF i data faktury korygowanej),
       płatność (termin, forma, rachunek, zapłacono), liczbę pozycji, SHA-256 i ścieżki do plików XML/PDF.
       Służy do księgowania, rejestru VAT i rozliczania płatności.
    2. `stawki_vat_RRRR-MM.csv`: jeden wiersz na stawkę VAT faktury (netto, VAT, VAT w PLN). Tak wygląda
       tabela VAT dokumentu w programach księgowych, więc import nie wymaga mapowania kolumn na stawki.
    3. `pozycje_RRRR-MM.csv`: jeden wiersz na pozycję, dokładnie 35 kolumn w czterech grupach:
       *Kontekst faktury* (Nr KSeF, Numer faktury, Data wystawienia, Data sprzedaży, NIP sprzedawcy, Sprzedawca,
       NIP nabywcy, Nabywca, Waluta, Typ faktury); *Identyfikacja pozycji* (Nr pozycji, ID pozycji (UU_ID), Nazwa,
       Indeks, EAN/GTIN, PKWiU, CN, PKOB); *Ilości, ceny i wartości* (Data dostawy/wykonania, Jednostka, Ilość,
       Cena jedn. netto, Cena jedn. brutto, Rabat/opust, Wartość netto, Wartość brutto, Kurs waluty);
       *VAT i oznaczenia* (Kwota VAT, Stawka VAT, Stawka VAT (OSS), Załącznik 15, Akcyza, GTU, Procedura,
       Stan przed korektą). Bez sum faktury, więc w analizie nic się nie dubluje. Służy do analizy kosztów i towarów.
  - Sumy w plikach faktur i stawek są przepisane z pól faktury (P_13_x, P_14_x, P_15), czyli tak, jak je policzył
    wystawca. Rejestr VAT zgadza się wtedy z fakturą co do grosza. VAT pozycji w pliku pozycji jest liczony od jej
    wartości, więc jego suma może różnić się od sumy faktury o grosze (ustawa pozwala liczyć VAT od sumy w stawce).
  - **Data otrzymania (KSeF)** to data nadania numeru KSeF. Według art. 106na ust. 3 ustawy o VAT faktura jest
    wtedy otrzymana, więc ta data wyznacza okres odliczenia VAT i miesiąc folderu zakupu.
  - Faktury w walucie obcej: VAT w PLN pochodzi z pól P_14_xW. Gdy faktura ich nie ma, program liczy go z kursu
    podanego na fakturze. Kwoty bez separatora tysięcy, korekty ze znakiem minus tak jak na fakturze.
  - `CSV/<faktura>.csv` to dodatkowo pozycje pojedynczej faktury (35 kolumn). Opcja
    `"csv_kolumny_dodatkowe": true` dopisuje do nich na końcu dane nagłówka (domyślnie wyłączona).
  - Przy imporcie do Excela ustaw kolumny Nr KSeF, NIP i Rachunek bankowy jako tekst, inaczej Excel zamieni
    długie numery na notację naukową. Programy księgowe czytają je poprawnie.
  - Daty mają format RRRR-MM-DD.
  - Po aktualizacji programu pliki CSV w nowym formacie dla już pobranych faktur utworzy
    `sudo -u ksef python3 /opt/ksef-app/ksef_app.py csv-uzupelnij --odswiez`.
- **Bez konwerterów.** Od wersji 1t program tworzy tylko pliki CSV i PDF, bez plików do programów księgowych (ERP), także
  gdy konwerter był wcześniej wybrany. Utworzone wcześniej foldery `ERP` zostają na dysku. Konwerter z jego ustawieniami
  wraca po powrocie do wersji 1s: `sudo ksef-wersja free-1s`.
- Certyfikaty, klucze, tokeny i dziennik są w `/opt/ksef-app/dane` (uprawnienia 700) i nie są udostępniane przez SMB.

## 6. Terminy zmian w KSeF
- Do 15.06.2027 KSeF utrzymuje używany teraz sposób sprawdzania logowania, a do 30.09.2027 stare adresy do obsługi tokenów
  (sprawdzone w dokumentacji 25.12.2026). Przed tymi datami trzeba wydać nową wersję programu.
