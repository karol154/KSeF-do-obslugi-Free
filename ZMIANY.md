# Zmiany w programie Free

Najnowsza wersja u góry. W oknie wersje nazywają się Free_1w, Free_1x… W nagłówkach niżej zostaje dawna nazwa
Darmowa, bo po niej numer rozpoznają starsze wersje programu. Numer jest też w `ksef/__init__.py`
(`__version__`), a nową wersję wydaje `deploy/wydaj.sh`. Pełna wersja programu ma osobną numerację (8, 9…).

## Darmowa 2t (2026-12-31)
- Każdy odbiorca raportu w części Wysyłanie e-mailem ma własny okres raportu: bieżący miesiąc, poprzedni miesiąc, dzień raportu, poprzedni dzień, ostatnie 7 dni, od dnia do dnia, bieżący rok albo wszystkie faktury. Ustawiasz go przyciskiem Dodaj odbiorcę albo Zmień.
- Na liście odbiorców widać wybrany okres, a przy terminie, za jakie dni będzie następny raport.
- Wyślij teraz podpowiada okres ustawiony u odbiorcy. Można wybrać inny.
- Dotychczasowi odbiorcy dostają raporty za ten sam okres co wcześniej: miesięczny za poprzedni miesiąc, codzienny i tygodniowy za bieżący.
- Odbiorca raportu i faktur dostaje faktury z dni, których dotyczą jego raporty. Po zmianie okresu na dłuższy starsze faktury nie wychodzą same.
- Odbiorca samych faktur nie ma okresu: dostaje każdą nową fakturę, tak jak dotąd.
- Po powrocie do wersji 2s okres znowu zależy od częstotliwości. Wybór wraca po ponownej aktualizacji.

## Darmowa 2s (2026-12-31)
- Zakładka Przelewy: liczba faktur z ostrzeżeniem Anty-scam nad tabelą obejmuje też część „Do wyjaśnienia, nie do przelewu”, np. „8, w tym 1 do wyjaśnienia, na dole”. Dzięki temu zgadza się z liczbą podświetlonych pozycji i z Zestawieniem.

## Darmowa 2r (2026-12-31)
- W zakładce Przelewy rachunek inny niż wcześniej jest znowu czerwony, tak jak przed wersją 2q. Czerwone są też, jak dotąd, miniony termin i brak rachunku. Reszta wiersza z ostrzeżeniem zostaje jasnopomarańczowa.

## Darmowa 2q (2026-12-31)
- Zakładka Anty-scam w raporcie Excel ma znowu kolory sprzed wersji 2p: żółte jest tylko kryterium, które zadziałało.
- W zakładkach Zestawienie i Przelewy faktura z ostrzeżeniem ma cały wiersz w jednym, jaśniejszym pomarańczowym kolorze, bez względu na kryterium. Nie ma już osobnego żółtego dla nowego dostawcy ani czerwonego dla zmienionego rachunku. Powód jest w zakładce Anty-scam i w kolumnie Anty-scam w Przelewach.
- Czerwony zostaje dla minionego terminu i dla braku rachunku na fakturze.
- Poprawka: w zakładce Przelewy kolor mają też faktury z ostrzeżeniem w części „Do wyjaśnienia, nie do przelewu”. Wcześniej go tam nie było.
- Nad tabelą w zakładce Przelewy jest opis kolorów.

## Darmowa 2p (2026-12-31)
- Każda faktura z ostrzeżeniem Anty-scam jest w raporcie Excel wyróżniona kolorem: cała pozycja jest pomarańczowa. Dotyczy to wszystkich kryteriów, także możliwego duplikatu.
- Kolor jest w zakładkach Anty-scam, Zestawienie i Przelewy. W zakładce Anty-scam ciemniejszy pomarańczowy pokazuje, które kryterium zadziałało.
- Nowy dostawca nadal jest żółty, a miniony termin czerwony, także w pomarańczowej pozycji. Opis kolorów jest nad tabelą w Zestawieniu.
- Kolor znika po kliknięciu Sprawdzone przy fakturze albo po wyłączeniu kryterium w filtrze.

## Darmowa 2o (2026-12-31)
- Możliwy duplikat jest podświetlony także w zakładce Zestawienie: numer faktury i kwota brutto mają kolor pomarańczowy. Wcześniej był oznaczony tylko w zakładce Anty-scam.
- Kolor ma faktura przyjęta później, ta sama co w zakładce Anty-scam. Znika po kliknięciu Sprawdzone albo po wyłączeniu kryterium „Możliwy duplikat”.

## Darmowa 2n (2026-12-31)
- Zakładka Anty-scam w raporcie Excel pokazuje tylko faktury z okresu raportu. Wcześniej były w niej wszystkie niezapłacone faktury, także z innych miesięcy.
- Program nadal porównuje te faktury z wcześniejszymi, więc zmianę konta, zmianę NIP i duplikat wykrywa tak samo. Ostrzeżenia przy fakturach z innych okresów są na liście w dziale Faktury i raport.
- W dziale Anty-scam nie ma już przycisku Pobierz raport Excel. Raport pobiera się w dziale Faktury i raport. Ustawienie „Sprawdzaj faktury z okresu” działa bez zmian.
- Gdy okres raportu sięga dalej niż okres ustawiony w filtrze, zakładka podaje, ilu niezapłaconych faktur filtr nie sprawdził.
- Tak samo działają raporty z harmonogramu i raporty e-mailem.

## Darmowa 2m (2026-12-31)
- Instalator dodaje do Cockpita zarządzanie dyskami: pozycja Przechowywanie danych w menu po lewej. Widać tam wszystkie dyski serwera i wolne miejsce, można też sformatować nowy dysk na faktury. Do zmian potrzebne jest konto z prawami administratora.
- Gdy na serwerze brakuje tego modułu, aktualizacja sama go doinstaluje. Potrzebny jest do tego internet, a bez niego program i tak się zaktualizuje.

## Darmowa 2l (2026-12-31)
- Poprawka w zakładce Biała lista VAT: nietypowy znak w nazwie firmy z wykazu Ministerstwa Finansów nie zatrzymuje już całego raportu Excel.
- Gdy zapamiętane odpowiedzi z danego dnia są uszkodzone, program pyta o te firmy jeszcze raz, a raport powstaje normalnie.

## Darmowa 2k (2026-12-31)
- W menu Cockpita po lewej program nazywa się teraz KSeF, bez numeru wersji. Numer wersji jest nadal u góry okna.
- Poza nazwą w menu program działa tak samo jak Free_2i. Numer 2j jest pominięty.

## Darmowa 2i (2026-12-30)
- Program nazywa się teraz Free_ i numer wersji, np. Free_2i. Tak jest w oknie, w menu Cockpita po lewej, w komunikatach, w e-mailu próbnym i w PDF.
- Raport Excel ma nową zakładkę Biała lista VAT. Program sprawdza w Wykazie podatników VAT Ministerstwa Finansów każdego sprzedawcę z faktur z okresu raportu: czy jest czynnym podatnikiem VAT i czy rachunek z faktury jest w wykazie przy tej firmie.
- Uwagi są na górze listy. Gdy czegoś nie udało się sprawdzić, zakładka pisze NIE SPRAWDZONO i podaje powód, a reszta raportu powstaje normalnie.
- Przy każdej firmie jest data i godzina sprawdzenia oraz identyfikator zapytania, który potwierdza sprawdzenie.
- Zapisane wcześniej zakładki się nie zmieniają: Biała lista VAT trzeba zaznaczyć w dziale Faktury i raport, Zakładki w raporcie Excel. Bez zapisanych ustawień jest w Excel_2.
- Program wysyła do Ministerstwa tylko NIP-y sprzedawców, a przy rachunkach wirtualnych także numer rachunku z faktury. Odpowiedzi z danego dnia pamięta, bo dzienna liczba zapytań jest ograniczona.
- Po powrocie do wersji 2h zapisany wybór z tą zakładką jest nieczytelny i działają zakładki z ustawień na start.

## Darmowa 2h (2026-12-28)
- Porządki przed umieszczeniem programu na GitHub: z opisów w kodzie i z przykładów zniknęły dane osobowe. Program działa tak samo jak Free_2g.

## Darmowa 2g (2026-12-27)
- Każda odebrana faktura trafia do raportu z harmonogramu. Gdy przyszła po raporcie, a jej okres już się skończył, program zapisuje za ten okres dodatkowy raport. Dotyczy to końcówki miesiąca, wieczoru po raporcie dziennym i dni, w których serwer był wyłączony. Tak samo działają raporty e-mailem.
- Tuż przed raportem z harmonogramu program sam odbiera nowe faktury z KSeF, więc godzina raportu może być wcześniejsza niż godzina odbioru.
- Okres „Ostatnie 7 dni” w harmonogramie to teraz siedem pełnych dni przed dniem raportu. Wcześniej raport tygodniowy gubił faktury z popołudnia dnia raportu.
- Raporty i e-maile z harmonogramu ruszają dopiero po pierwszym odbiorze faktur nowej firmy. Po czyszczeniu odbiorcy nie dostaną pustego raportu ani wszystkich faktur z pierwszego odbioru.
- Długi odbiór, który skończył się już po następnej ustawionej godzinie, nie powoduje pominięcia odbioru o tej godzinie.
- Gdy w KSeF nie było jeszcze żadnej faktury, a serwer długo nie działał, program szuka od dnia pierwszego odbioru, a nie tylko z ostatnich 30 dni.
- czyszczenie.sh pisze, że usuwa cały folder RAPORTY, także inne pliki, które w nim są.
- Pomoc nie opisuje już usuniętego przycisku Pobierz przy zapisanych raportach.

## Darmowa 2f (2026-12-27)
- Nad listą najnowszych raportów jest sama ścieżka do katalogu, bez przycisku Kopiuj ścieżkę.
- W dziale Usługa nie ma już części „Wersje programu”. Poprzednie wersje nadal zapisują się na serwerze, a wraca się do nich w terminalu poleceniem `ksef-wersja`.
- Opis wszystkich zmian jest w pliku PDF. Powstaje przy każdej nowej wersji.

## Darmowa 2e (2026-12-27)
- Nad listą najnowszych raportów jest ścieżka do katalogu z raportami i przycisk Kopiuj ścieżkę, do wklejenia w Eksploratorze Windows. Zastąpiły przyciski Pobierz przy zapisanych raportach.
- Nowy plik czyszczenie.sh usuwa po próbach firmę z tokenem i certyfikatem, wszystkie faktury i raporty. Najpierw pokazuje, co usunie, i czeka na potwierdzenie. Program i ustawienia zostają.

## Darmowa 2d (2026-12-27)
- Program sam zapisuje raport Excel w folderze RAPORTY według harmonogramu, bez wysyłania e-mailem. Wybierasz wersję raportu, okres, godzinę i czy raport ma powstawać codziennie, co tydzień, czy co miesiąc. Harmonogramów może być kilka.
- W dziale Faktury i raport widać najnowsze raporty z folderu RAPORTY: nazwę pliku, okres oraz datę i godzinę utworzenia. Każdy można pobrać.
- Po pobraniu raportu program pisze, za jaki okres go zrobił.
- Harmonogram jest w kopii ustawień (Kopia i import).

## Darmowa 2c (2026-12-27)
- Gdy dostawca wpisał na fakturze nadpłatę, raport nie każe już płacić całej kwoty. Faktura jest w zakładce Przelewy w części „Do wyjaśnienia, nie do przelewu”, a nadpłata ma kwotę na minus.
- Faktura zaliczkowa bez oznaczenia zapłaty nie jest już przelewem, bo zwykle potwierdza pieniądze już wpłacone. Jest w tej samej części, z uwagą. Gdy dostawca wpisał kwotę do zapłaty, zostaje przelewem.
- Ta sama faktura zapisana w kilku plikach liczy się raz, na liście, w raporcie i w wykazie CSV. Raport i wykaz podają jej numer.
- Przelewy: VAT przy podzielonej płatności nie jest większy niż kwota przelewu, a przy fakturze w walucie jest w PLN. Uwaga podaje VAT z całej faktury, gdy część jest już zapłacona.
- Raport Excel wymienia faktury, na których wystawca podał tylko brutto, bez netto i VAT.
- Korekta z kwotą 0, np. samego adresu, nie ma już statusu Opłacona.
- Suma netto w PLN jest taka sama we wszystkich zakładkach, także przy fakturach w walucie. Może się różnić o grosze od raportów z wcześniejszych wersji.
- Korekty: numer poprawianej faktury z przecinkiem nie jest już dzielony na dwa.

## Darmowa 2b (2026-12-27)
- Raport Excel ma nową zakładkę Przelewy: dane do przelewów według terminu płatności, czyli odbiorca, rachunek, kwota, waluta, tytuł, numer faktury, NIP, adres i bank.
- Tytułem przelewu jest numer KSeF, bo od 1 stycznia 2027 podaje go czynny podatnik VAT, który płaci innemu czynnemu podatnikowi VAT. Przy podzielonej płatności jest też kwota VAT.
- Przy fakturze z ostrzeżeniem Anty-scam jest powód, a rachunek inny niż dotąd jest na czerwono. Uwagi mówią o faktoringu, kilku terminach, skoncie i braku rachunku.
- Zakładkę włącza się ptaszkiem. Jeśli zakładki były już zapisane, trzeba ją zaznaczyć. Jeśli nie, jest od razu w Excel_2.

## Darmowa 2a (2026-12-27)
- Wraca kategoria kosztu. Wybierasz ją na liście w dziale Faktury i raport, a program zapamiętuje ją dla dostawcy, także na przyszłe faktury. Można też ustawić ją tylko dla jednej faktury.
- Listę kategorii zmienia przycisk „Kategorie kosztów”.
- W raporcie Excel, w zakładce Zestawienie, jest znowu kolumna „Kategoria kosztu” i sumy według kategorii.
- Kategorie ustawione w wersjach 1b–1k wracają. Status i termin płatności są nadal tylko z faktury.

## Darmowa 2 (2026-12-27)
- Raport Excel ma trzy wersje: Excel_1, Excel_2 i Excel_3. W każdej ptaszkami wybierasz zakładki (dział Faktury i raport, część Zakładki w raporcie Excel).
- Wracają zakładki z wersji 1k: Podsumowanie, Odebrane, Stawki VAT, Dostawcy, Alerty, Terminy płatności, Metody płatności i Korekty. Zestawienie i Anty-scam też można włączyć albo wyłączyć.
- Każdemu odbiorcy e-maila wybierasz jego wersję raportu. Wersję wybiera się też przy „Pobierz raport Excel” i „Wyślij e-mailem”.
- Po aktualizacji wszyscy dostają Excel_1 z zakładkami Zestawienie i Anty-scam, czyli to samo co dotąd. Excel_2 ma na start wszystkie zakładki, a Excel_3 Podsumowanie, Odebrane, Stawki VAT i Korekty.
- Nazwa wersji jest w nazwie pliku raportu. Ustawienia zakładek są w kopii ustawień (Kopia i import).
- Po 1z numeracja idzie dalej od 2, potem 2a, 2b.

## Darmowa 1z (2026-12-27)
- Filtr Anty-scam ma znowu kryterium „Podejrzane kwoty i opisy”, z własnym ptaszkiem: kwota dużo większa niż zwykle u firmy, pierwsza wysoka kwota, ten sam numer z inną kwotą, brak opisu, opis ogólny, adres strony albo podejrzany zwrot, np. „wpis do rejestru”.
- Progi kwot i zwroty w grupach zmienia się w dziale Anty-scam. Wracają ustawienia z wersji 1q, jeśli były zmieniane.
- Powód jest na liście faktur („Kwota lub opis”) i w raporcie Excel, w arkuszu Anty-scam. Pozostałe kryteria działają bez zmian.

## Darmowa 1y (2026-12-26)
- Dział Start pokazuje, że odbiór faktur się nie udał, i dlaczego. Po awarii internetu albo KSeF program ponawia po 15, 30, 60 i 120 minutach.
- Godzina odbioru, o której serwer był wyłączony, jest nadrabiana zaraz po włączeniu.
- Jedna faktura, której KSeF nie chce wydać, nie zatrzymuje już pozostałych. Program pobiera ją ponownie przy każdym odbiorze i pokazuje w dziale Start.
- Faktura pobrana z uszkodzeniem jest pobierana jeszcze raz. Program sam naprawia też puste i uszkodzone pliki faktur.
- Odbiór działa również wtedy, gdy przez ponad 100 dni nie było żadnej faktury.
- Uszkodzony plik albo faktura w innym układzie (PEF) nie wyłącza już listy, filtra Anty-scam, raportu ani wykazu. Program podaje, których plików nie umie odczytać.
- Synchronizacja z NAS i USB nie zastępuje dobrej kopii uszkodzoną fakturą, a „Przywróć faktury” naprawia uszkodzone faktury na serwerze.
- Anty-scam przy krótszym okresie ostrzega o zmianie konta także wtedy, gdy na najstarszej fakturze firmy nie było konta.
- Faktura z przełomu miesiąca nie znika z zakresu dni ani z e-maila. O miesiącu decyduje wszędzie data z numeru KSeF, ta sama, którą widać na liście. Nowe faktury trafiają do folderu tego miesiąca, dawne zostają na miejscu.
- PDF powstaje także przy znakach < i > w nazwie towaru. Brakujące PDF i CSV z dwóch ostatnich miesięcy tworzą się same, np. po braku miejsca na dysku.
- W plikach CSV w folderach miesięcy tekst wyglądający jak formuła Excela dostaje apostrof, tak jak dotąd w wykazie.
- Powrót do 1x jest możliwy. Faktury czekające na ponowne pobranie zostają wtedy zapisane i wracają po ponownym przejściu na 1y.

## Darmowa 1x (2026-12-26)
- Filtr Anty-scam ma ustawienie „Sprawdzaj faktury z okresu”: ostatnie 3 miesiące, 6 miesięcy, rok albo całe archiwum. Krótszy okres przyspiesza filtr i raport Excel, gdy faktur są tysiące. Po aktualizacji jest całe archiwum, czyli tak jak dotąd.
- Przy krótszym okresie nowe firmy są nadal rozpoznawane po całym archiwum, a NIP i konto porównywane też z najstarszą fakturą każdej firmy.
- Starsze faktury, także niezapłacone, nie mają wtedy ostrzeżeń. Dział Anty-scam pokazuje, ile ich jest, a na liście mają dopisek.

## Darmowa 1w (2026-12-26)
- Program ma nową nazwę, a wersja to Free_1w. Nazwa jest w oknie, w menu Cockpita po lewej, w menu tekstowym i w komunikatach aktualizacji.
- Polecenia, foldery i nazwy plików zostają bez zmian, np. konf_ksef, ksef-wersja free-1v i ksef_odebrane.
- Poprawiony opis „Możliwy duplikat” w Pomocy: KSeF sam odrzuca fakturę z identycznym numerem, a program wykrywa te, w których numer zapisano trochę inaczej.

## Darmowa 1v (2026-12-26)
- Program może logować się do KSeF certyfikatem, nie tylko tokenem. W dziale Firma i token dodaje się pliki .crt i .key z Aplikacji Podatnika KSeF i hasło do klucza.
- Można zapisać oba i wybrać, którego program używa. Drugi zostaje jako zapas, a program sam się nie przełącza.
- Certyfikat jest zapisywany dopiero po udanym logowaniu. Program odrzuca certyfikat do trybu offline, po terminie, z innego środowiska i niepasujący klucz, i mówi dlaczego.
- 30 dni przed końcem ważności certyfikatu przypomina o tym dział Start.
- Kopia .konf zawiera certyfikat. Hasło do klucza nie jest zapisywane.
- Wersje do 1u nie znają certyfikatu: po powrocie do nich program loguje się tokenem, więc token warto zostawić.

## Darmowa 1u (2026-12-26)
- Filtr Anty-scam ma czwarty ptaszek „Możliwy duplikat”: ten sam sprzedawca, numer faktury i kwota, ale inny numer KSeF. Po aktualizacji jest włączony.
- Ostrzeżenie widać na liście faktur i w raporcie Excel, w arkuszu Anty-scam, przy fakturze przysłanej później. Program niczego nie usuwa: obie faktury zostają w raporcie i wykazie CSV.

## Darmowa 1t (2026-12-25)
- Dział „CSV i ERP” nazywa się teraz „CSV i PDF”. Wybór programu księgowego (konwerter) usunięty z okna, menu i Pomocy.
- Po odbiorze powstają tylko pliki XML, PDF i CSV. Plików do programów księgowych program już nie tworzy, także gdy konwerter był wcześniej wybrany.
- Utworzone wcześniej foldery ERP zostają na dysku. Ustawienia konwertera wracają po powrocie do wersji 1s.

## Darmowa 1s (2026-12-25)
- Wykaz CSV dla księgowości ma nowy układ, jeden wiersz na fakturę: numery i typ dokumentu, daty, kontrahent z krajem, netto i VAT osobno dla każdej stawki, brutto, waluta i kurs, kody GTU, procedury (np. MPP), opis oraz forma i status płatności. Przy korektach jest numer i numer KSeF faktury korygowanej.
- Wszystkie dane pochodzą z faktury. Czego wystawca nie podał, to pole jest puste. Kurs nie jest pobierany z NBP, a opis to nazwy towarów i usług z faktury.
- Program sprawdza, czy suma stawek równa się kwocie brutto, i podaje numery faktur, w których tak nie jest.
- Dawny układ kolumn wraca po powrocie do wersji 1r. Raport Excel jest bez zmian.

## Darmowa 1r (2026-12-25)
- Raport Excel ma tylko dwa arkusze: Zestawienie i Anty-scam. W Zestawieniu nie ma już kategorii kosztu ani sum według niej.
- Filtr Anty-scam ma trzy kryteria: nowe firmy, zmiana NIP istniejącej firmy i podmiana konta bankowego istniejącej firmy. Każde włączasz ptaszkiem. Podejrzane kwoty i opisy zniknęły z filtra, raportu i ostrzeżeń na liście faktur.
- Faktury i raport: nie ma już ustawienia alertu (dni i procent), bo dotyczyło usuniętych arkuszy.
- Wykaz CSV dla księgowości jest bez zmian. Dawne ustawienia zostają w danych i działają po powrocie do starszej wersji.

## Darmowa 1q (2026-12-25)
- Backup: tylko synchronizacja folderu ksef_odebrane z NAS i z dyskiem USB. Kopie z datą i godziną, kopia całego systemu i dodatkowa kopia ZIP na USB zostały usunięte razem z harmonogramami. Zrobione wcześniej kopie zostają na NAS i dysku.
- Nowy przycisk „Przywróć faktury” przy każdej synchronizacji dogrywa na serwer brakujące faktury i raporty z NAS albo z dysku.
- Firma, token, certyfikat i ustawienia są zapisywane i wczytywane tylko w dziale Kopia i import.

## Darmowa 1p (2026-12-25)
- Usługa: nowa część „Miejsce na faktury”. Przenosi cały folder ksef_odebrane na inny dysk podłączony do serwera i z powrotem. Program najpierw kopiuje i sprawdza każdy plik, dopiero potem się przełącza. Stary folder zostaje, dopóki go nie usuniesz.
- Dysk nie jest formatowany, a adres folderu w sieci się nie zmienia. Dysk musi mieć format ext4.
- Gdy dysk z fakturami jest odłączony, program staje i niczego nie zapisuje na dysku systemowym. Po podłączeniu rusza sam.

## Darmowa 1o (2026-12-25)
- Backup: synchronizacja całego folderu ksef_odebrane z NAS i z dyskiem USB. Każda ma własne ustawienia i mogą działać razem: ręcznie, co godzinę albo codziennie. Kopiowane są tylko pliki nowe i zmienione, z serwera na NAS albo dysk. Pliki usunięte na serwerze zostają w kopii.
- Backup: kopie z datą i godziną w nazwie, na żądanie albo według harmonogramu, do wyboru: faktury i konfiguracja albo same faktury. Konfiguracja (firma, token, certyfikat, ustawienia) jest w pliku ZIP zaszyfrowana hasłem.
- Przycisk „Przywróć konfigurację” przenosi ją z kopii do działu Kopia i import.
- Dodatkowa, niezależna kopia samych faktur w ZIP na dysk USB, z własnym terminem.
- Kopia całego systemu została bez zmian. Dotychczasowe ustawienia i zrobione kopie zostają.

## Darmowa 1n (2026-12-25)
- Termin płatności i status na liście w dziale Faktury i raport pochodzą teraz z faktury i nie wybiera się ich ręcznie.
- Opłacona: wystawca tak zaznaczył na fakturze. Do zapłaty: faktura ma termin i nie ma oznaczenia zapłaty. Gdy faktura nie podaje ani terminu, ani zapłaty, pole jest puste.
- W raporcie Excel status też wynika tylko z faktury, a Wstrzymanych już nie ma. Statusy ustawione wcześniej ręcznie zostają w danych, ale program ich nie używa, także w filtrze Anty-scam.

## Darmowa 1m (2026-12-25)
- Na listę w dziale Faktury i raport wróciły termin płatności i status do wyboru: Do zapłaty, Wstrzymana albo Opłacona. Status zapisuje się od razu i jest też w raporcie Excel.
- Statusy ustawione w wersji 1k zostały zachowane. Kategorii kosztu nadal nie ma w oknie.

## Darmowa 1l (2026-12-25)
- Lista w dziale Faktury i raport pokazuje tylko numer faktury, datę wpływu, dostawcę i kwotę. Zniknęły kategoria kosztu, status Do zapłaty i termin płatności.
- Ostrzeżenia Anty-scam zostały na liście.
- Raport Excel jest bez zmian. Ustawione wcześniej kategorie i statusy zostają w danych i w raporcie.

## Darmowa 1k (2026-12-25)
- Wersja nazywa się teraz Free 1k, a nie Darmowa 1k. Starsze wersje na liście to te same co dotąd, na przykład Free 1j to Darmowa 1j. Nazwy plików się nie zmieniły.
- Anty-scam jest teraz filtrem z czterema kryteriami: nowe firmy, zmiana NIP istniejącej firmy, podmiana konta bankowego istniejącej firmy oraz podejrzane kwoty i opisy. Każde włączasz i wyłączasz osobno, a wyłączone nie trafia do raportu.
- Wynik jest w raporcie Excel, arkusz Anty-scam, z powodem przy każdej fakturze. W dziale Anty-scam są tylko ustawienia filtra i liczba znalezionych faktur.
- Na liście w dziale Faktury i raport przy znalezionej fakturze jest ostrzeżenie i przycisk „Pokaż powód”, a w nim „Sprawdzone”.
- Podejrzane opisy są w grupach: rejestry i urzędy, usługi IT i domeny, ogólnikowe usługi, presja czasu, dziwny język. Raport pokazuje, która grupa zadziałała i czego w opisie brakuje.
- Progi kwot i zwroty możesz zmienić.
- Zniknęło potwierdzanie odbioru towaru lub usługi. Zapisane potwierdzenia zostały w danych programu, ale nie są używane.
- Firmy oznaczone wcześniej jako znane zostają znane.

## Darmowa 1j (2026-12-25)
- Faktury i raport, „Wysyłanie e-mailem”: jedna lista odbiorców. Każdemu ustawiasz osobno, co dostaje (raport, raport i faktury albo same faktury), w jakich plikach i kiedy.
- Pliki faktur do wyboru: PDF, XML i CSV, także w oknie „Wyślij e-mailem”.
- W oknie „Wyślij e-mailem” wpisujesz, do kogo ma pójść. Podpowiedziane są osoby, które mają raport na liście.
- Gdy ktoś dostaje raport razem z fakturami, każda faktura przychodzi do niego tylko raz. Wcześniej przychodziły za każdym razem wszystkie z miesiąca.
- Zapisani dotąd odbiorcy raportu, jego termin i zawartość same przechodzą na nową listę.
- Usunięcie skrzynki w dziale E-mail nie usuwa już odbiorców.
- Po powrocie do wersji 1i działa raport ustawiony w tamtej wersji, a odbiorcy raportu dodani w 1j czekają na ponowne przejście na 1j.

## Darmowa 1i (2026-12-25)
- Dział E-mail służy tylko do ustawienia skrzynki. Wiadomość próbna przychodzi na adres tej skrzynki.
- Co, komu i kiedy wysyłać, ustawiasz w dziale Faktury i raport, w części „Wysyłanie e-mailem”: osoby dostające raport, raport automatyczny i wysyłanie faktur do odbiorców. Zapisane ustawienia zostają.

## Darmowa 1h (2026-12-25)
- E-mail z samymi fakturami ma tytuł „FAKTURY z dnia…, godzina…”, tak jak wysyłka do odbiorców. Przy raporcie z fakturami w tytule jest jedno i drugie.

## Darmowa 1g (2026-12-25)
- Wysyłanie e-mailem: wybierasz, co idzie w wiadomości: sam raport Excel, raport i faktury albo same faktury. Faktury w PDF, XML albo w obu, z tego samego okresu co raport.
- Ten sam wybór jest przy raporcie automatycznym (dział E-mail). Bez zmiany ustawień wychodzi sam raport, jak dotąd.

## Darmowa 1f (2026-12-25)
- Faktury i raport: nie ma już części „Co ma być w pliku Excel”. Zostało samo ustawienie alertu (dni i procent).
- Raport Excel jest bez zmian i zawsze ma wszystkie arkusze i kolumny, także gdy wcześniej coś było odznaczone.

## Darmowa 1e (2026-12-25)
- Nowy dział „Anty-scam”: niezapłacone faktury od nowych dostawców i bez potwierdzonego odbioru towaru lub usługi, do sprawdzenia przed przelewem. Odbiór potwierdzasz i znanych dostawców oznaczasz przyciskiem.
- Raport Excel ma zawsze arkusz „Anty-scam” z tą samą listą, bez względu na wybrany okres.
- Nowy dostawca jest oznaczony, dopóki jego faktury nie obejmują 30 dni albo nie klikniesz „Znam dostawcę”. Wcześniej program przez pierwszy miesiąc pracy nikogo nie oznaczał.
- Kopia .konf zawiera też potwierdzenia. Po powrocie do starszej wersji nie widać ich, ale zostają na serwerze.

## Darmowa 1d (2026-12-25)
- Raport Excel, arkusz Korekty: przy każdej korekcie jest jej numer KSeF i numer KSeF faktury korygowanej.

## Darmowa 1c (2026-12-25)
- Raport Excel: nie ma już arkuszy Zakupy w czasie, Historia dostawców oraz Towary i usługi.
- Arkusz Odebrane jest krótszy: bez faktur korygowanych, nabywcy, statusu i daty zapłaty oraz trybu i kontroli. Zostało miejsce pliku faktury.
- Wykaz CSV dla księgowości ma te kolumny nadal.

## Darmowa 1b (2026-12-25)
- Raport Excel: nowy pierwszy arkusz „Zestawienie”. Przy każdej fakturze są numer KSeF i numer faktury, data wpływu do KSeF, dostawca z NIP, kategoria kosztu, netto, VAT, brutto oraz termin płatności ze statusem. Na dole sumy według kategorii i statusu.
- Faktury i raport: na liście faktur wybierasz kategorię kosztu i status (Do zapłaty, Wstrzymana, Opłacona). Kategoria zapamiętuje się dla dostawcy. Przy fakturach do zapłaty widać, ile dni zostało albo minęło.
- Własna lista kategorii: przycisk „Kategorie kosztów”.
- Nowi dostawcy są zaznaczeni na liście i w raporcie.
- Terminy płatności i Podsumowanie nie liczą już faktur oznaczonych jako opłacone, a wstrzymane pokazują osobno.
- Kopia .konf zawiera też kategorie i statusy. Po powrocie do starszej wersji nie widać ich w oknie, ale zostają i wrócą po ponownej aktualizacji.

## Darmowa 1a (2026-12-25)
- Kopia i import: nie ma już przycisku „Zapisz ustawienia”. Zostaje jedna kopia: firma, token, certyfikat i ustawienia, zaszyfrowane hasłem. Faktury kopiuj osobno.

## Darmowa 1 (2026-12-25)
- Pierwsza wersja Free: program tylko odbiera faktury zakupu z KSeF. Wysyłania faktur, UPO, bufora i faktur z telefonu w niej nie ma.
- Jedna firma i jeden token. Wystarczy token z prawem do przeglądania faktur.
- Główny folder to `ksef_odebrane` (w Windows `\\adres-serwera\ksef_odebrane`), a w nim ODEBRANE_ZAKUP, RAPORTY i KOPIA_IMPORT.
- Nowa instalacja od razu łączy się z produkcyjnym KSeF. Środowisko testowe i produkcyjne mają osobne faktury, tokeny i postęp odbioru.
- Raport Excel dotyczy odebranych faktur: zakupy w czasie, stawki VAT, dostawcy, towary i usługi, terminy i metody płatności, korekty, alerty oraz pełny wykaz dla księgowości.
- Odbiór pilnuje limitów KSeF (około 60 faktur na godzinę). Gdy faktur jest więcej, usługa sama dokańcza pobieranie.
- Z pełnej wersji można przejść na wersję Free i wrócić. Faktury odebrane do tej pory są kopiowane do nowego folderu, a stary zostaje bez zmian.
