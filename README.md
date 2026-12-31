# KSeF do obsługi (Free_2t)

Darmowy program, który sam odbiera z KSeF faktury zakupu Twojej firmy, ostrzega przed podejrzanymi i robi raporty Excel.
Działa na małym komputerze z Debianem albo w maszynie wirtualnej na Proxmoxie, a obsługujesz go w przeglądarce.

> **To nie jest program Ministerstwa Finansów** ani innego urzędu. Korzysta z publicznego API KSeF 2.0.

![Lista faktur z ostrzeżeniami](docs/zrzuty/lista.png)

*Dane na wszystkich obrazkach są fikcyjne.*

## Co robi

- **Odbiera faktury** o ustalonych godzinach albo od razu po kliknięciu. Logowanie certyfikatem KSeF albo tokenem.
- **Zapisuje** oryginał XML, czytelny PDF z kodem QR i CSV w folderze, który widać w Windows. Każdy pobrany plik porównuje ze skrótem SHA-256 podanym przez KSeF.
- **Anty-scam:** wskazuje faktury do sprawdzenia przed przelewem: nowe firmy, zmianę NIP albo konta bankowego, możliwe duplikaty, podejrzane kwoty i opisy.
- **Biała lista VAT:** zakładka raportu ze statusem VAT sprzedawców i sprawdzeniem ich rachunków w wykazie Ministerstwa Finansów.
- **Raport Excel** za miesiąc, rok albo dowolne dni, z zakładkami do wyboru, także z danymi do przelewów. Może powstawać sam według harmonogramu.
- **Wykaz CSV dla księgowości** z kwotami netto i VAT osobno dla każdej stawki.
- **E-mail:** raporty i faktury do wybranych odbiorców, każdy z własnym terminem i okresem raportu.
- **Backup** całego folderu z fakturami na NAS i dysk USB.
- **Dyski serwera** w przeglądarce: moduł Cockpita „Przechowywanie danych” instaluje się razem z programem.

Program **tylko odbiera** faktury, dla **jednej firmy**. Nie wystawia faktur i niczego nie wysyła do KSeF, więc wystarczy mu prawo do przeglądania faktur.
Ostrzeżenie Anty-scam nie oznacza oszustwa, a jego brak nie gwarantuje, że faktura jest prawdziwa.

## Zrzuty ekranu

| Filtr Anty-scam | Raport Excel, zakładka Zestawienie |
|---|---|
| ![Filtr Anty-scam](docs/zrzuty/filtr.png) | ![Zestawienie faktur w Excelu](docs/zrzuty/zestawienie.png) |

Zakładka Przelewy, z terminami, rachunkami i ostrzeżeniami:

![Zakładka Przelewy](docs/zrzuty/przelewy.png)

## Instalacja

Potrzebny jest komputer z procesorem 64-bitowym Intel albo AMD i Debianem 13. Na serwerze z internetem:

```bash
sudo apt install -y git cockpit
git clone https://github.com/karol154/KSeF-do-obslugi-Free.git ksef-app
sudo bash ksef-app/deploy/install.sh
```

Potem w przeglądarce otwórz `https://ADRES-IP:9090`, wybierz w menu **KSeF** i w dziale **Firma i token**
wpisz NIP oraz certyfikat albo token z KSeF. Konta, uprawnienia, folder w Windows i wszystkie ustawienia opisuje [WDROZENIE.md](WDROZENIE.md).

### Proxmox

Program działa w osobnej maszynie wirtualnej z Debianem 13: 2 rdzenie, 2 GB pamięci, 32 GB dysku. W maszynie instaluje się go tak samo jak wyżej.
Wybierz maszynę wirtualną (VM), a nie kontener LXC: zwykły kontener nie ma uprawnień do montowania NAS i dysku USB, a instalacji w nim nie sprawdzono.
Instalację programu sprawdzono w maszynie QEMU o takich ustawieniach, ale nie na samym Proxmoxie.
Kopia maszyny zawiera faktury oraz token albo certyfikat, więc ją chroń.

### Bez internetu

Pobierz instalator `ksef-darmowa.sh` (ok. 248 MB) z działu [Releases](https://github.com/karol154/KSeF-do-obslugi-Free/releases/latest). Zawiera program i wszystkie potrzebne pakiety.
Pendrive (FAT32 albo exFAT) nazwij `KSEF`, skopiuj na niego ten plik, włóż pendrive do serwera i wpisz:

```bash
su -c 'mount -L KSEF /mnt;sh /mnt/ksef-darmowa.sh'
```

## Faktury testowe

> **UWAGA, WAŻNE: TYLKO ŚRODOWISKO TESTOWE**

Żeby wypróbować program bez prawdziwych faktur, wklej do Claude [gotowy tekst](docs/faktury-testowe/prompt_faktury_testowe_KSeF.txt).
Claude wyśle osobnym skryptem 10 zmyślonych faktur do testowego KSeF, a program je odbierze. Najpierw przeczytaj [opis](docs/faktury-testowe/opis_faktury_testowe_KSeF.txt).

## Bezpieczeństwo

Token, certyfikat i faktury zostają na Twoim serwerze. W zgłoszeniach na GitHub nie podawaj tokenów, certyfikatów ani prawdziwych faktur.

## Kontakt

Pytania, błędy i pomysły zgłaszaj w zakładce [Issues](https://github.com/karol154/KSeF-do-obslugi-Free/issues).
Nie wysyłaj tokenów, certyfikatów ani prawdziwych faktur.

## Dla programistów

- Python 3, klient KSeF w `ksef/`, okno Cockpita w `deploy/cockpit/`. Numer wersji: `ksef/__init__.py`, historia: [ZMIANY.md](ZMIANY.md).
- Testy bez sieci, na lokalnej atrapie KSeF:

```bash
pip install -r requirements.txt
for t in tests/test_*.py; do python3 "$t" || break; done
```

Źródła: [dokumentacja API KSeF](https://github.com/CIRFMF/ksef-docs), schemat FA(3) v1-0E.

## Licencja

Copyright (C) 2026 karol154

Program jest dostępny na licencji **GNU GPL, wersja 3**, bez żadnej gwarancji. Możesz go używać, zmieniać i rozpowszechniać, ale przerobiony program
rozpowszechniaj na tej samej licencji, razem z kodem. Pełna treść: [LICENSE](LICENSE).

Schematy XSD w `ksef/schemy/` pochodzą od Ministerstwa Finansów i nie są objęte tą licencją.
