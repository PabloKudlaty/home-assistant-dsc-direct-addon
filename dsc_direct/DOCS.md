# DSC Direct 2.4.0 · aplikacja Home Assistant OS

Wersja eksperymentalna. Sprawdzono na symulatorze, nie na rzeczywistej centrali. Nie zastępuje klawiatury, monitoringu ani sygnalizacji alarmowej.

## Aktualizacja z 2.3.x
Zrób kopię konfiguracji i zachowaj poprzednią wersję. W tym samym repozytorium aplikacji zastąp pliki zawartością rozpakowanej paczki: repository.yaml i katalog dsc_direct muszą leżeć w głównym katalogu. Nie dodawaj ich do repozytorium Marketplace. Odśwież sklep aplikacji w HA, zaktualizuj DSC Direct i sprawdź opcje przed uruchomieniem. Nie uruchamiaj drugiego klienta TPI. Zachowaj istniejący bridge_key i konfigurację komponentu 2.2.0. Nie usuwaj aplikacji przy aktualizacji.

## Konfiguracja
- evl_host: prywatny IPv4 EVL4; evl_port: 4025; evl_password: hasło lokalne EVL4, nie PIN. bridge_key: niezależny losowy sekret mostka (32–128 znaków A–Z, a–z, cyfry, _ lub -). Nie publikuj opcji w repozytorium.
- labels: np. `2=Drzwi;6=Salon`. aliases: np. `1=Domownik A;2=Domownik B`. Używaj numerów kont, nigdy PIN-ów. Zdarzenia 700/750 wskazują konto, a nie osobę. Bez identyfikatora nie ma przypisania.
- arm_partition: 0 = tylko odczyt (domyślnie). Ustaw 1–8 wyłącznie po potwierdzeniu numeru partycji na miejscu. pin_length: ustaw 4 lub 6 zgodnie z centralą; wartość 5 nie uruchomi klawiatury. diagnostics: true pokazuje do 100 odebranych komunikatów z ukrytymi danymi poza maskami 510, 511 i 849. Wyłącz po sprawdzeniu. Zapisz opcje i zrestartuj aplikację.

## Uzbrajanie
Korzystaj wyłącznie przez HTTPS i panel administratora HA Ingress. Dostęp do aplikacji ogranicz do zaufanych osób. TPI w LAN jest nieszyfrowane: PIN przechodzi przez HA i sieć lokalną do EVL4. Stosuj izolowaną, zaufaną sieć, bez publikacji portów ani rejestrowania treści żądań. Aplikacja nie zapisuje PIN-u w historii, opcjach ani logach. Nie wprowadzaj kodu pod przymusem ani kodów serwisowych.

Przed pierwszym użyciem porównaj stan z klawiaturą, sprawdź usterki oraz blokady linii i zapewnij dostęp do fizycznej klawiatury. Przy gotowości 650 wybierz Uzbrój kodem, wpisz zwykły PIN i potwierdź numer partycji. Po 30 s bezczynności okno się zamyka. Jedno żądanie 033, bez powtarzania. Nie wysyła dowolnych klawiszy, rozbrojenia ani wymuszenia. Tryb zależy od centrali. Wysłanie i czas na wyjście nie oznaczają uzbrojenia: sprawdź stan 652 i tryb na miejscu. Przy utracie połączenia lub błędzie nie powtarzaj w ciemno. Odstęp prób min. 60 s w procesie, oczekiwanie na wynik do ok. 180 s. Wykryte usterki ogólne ostrzegają, nie wszystkie blokują polecenie. Aby wyłączyć klawiaturę, ustaw arm_partition na 0 i uruchom aplikację ponownie. Nie zmieni to stanu alarmu.

## Historia i encje
Lokalna baza w /data/dsc/events.db zawiera ostatnie 1000 wpisów łącznie, z widokiem dla bieżącego IP. Chroń kopie zapasowe. Nie importuje starych CSV. Widok operacji zawiera stany i konta; nie sumuj ich jako osobnych uzbrojeń. Ostatnie operacje na kartach dotyczą sesji aplikacji. Grupowanie kolejnych podobnych wpisów dotyczy widoku, nie eksportu. Pierwsze 10 s po połączeniu to heurystyczne okno synchronizacji: część raportów stanu trafia do osobnej karty w pamięci, nie na magistralę zdarzeń. Alarmy, usterki i raporty kont pozostają w historii. Pierwszy stan może przypaść na rzeczywistą zmianę. Nie traktuj dziennika jako pełnego audytu.

Sam raport usterki 840 nie dodaje już partycji do listy stanów. Nie usuwa starych encji z rejestru HA. Linie wykrywane po aktywności lub nazwie; samo 610 nie wystarcza. 849 jest wstępną interpretacją maski, nie dowodem sabotażu. Porównaj z fizyczną klawiaturą. Przy problemach wróć do poprzedniego wydania z kopii. Testy offline: python -B tests/test_panel.py z katalogu repozytorium.
