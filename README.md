# DSC Direct 2.5.0 — sterowanie z Home Assistant

Wydanie eksperymentalne. Nie instaluj jako jednego repozytorium. Zrób kopię obu wersji i konfiguracji. Nie usuwaj istniejących wpisów integracji ani aplikacji.

1. Do repozytorium aplikacji przenieś zawartość home-assistant-dsc-direct-addon (repository.yaml w głównym katalogu). Zaktualizuj aplikację. Zachowaj istniejące opcje, w tym bridge_key, hasło i nazwy. Ustaw numer sprawdzonej partycji arm_partition (1–8; 0 wyłącza panel), pin_length (4 lub 6) i na początku ha_arming: false. Zapisz i zrestartuj aplikację.
2. Do osobnego repozytorium Marketplace przenieś zawartość home-assistant-dsc-direct. W manifest.json zachowaj własne documentation, issue_tracker i codeowners, z nową wersją 2.4.2. Dla standardowej nazwy repozytorium możesz przed wgraniem wykonać lokalnie `python przygotuj.py TWOJ_LOGIN_GITHUB`. Nie publikuj haseł ani pliku opcji. Jeśli używasz wydań, opublikuj wydanie 2.4.2. Pobierz aktualizację integracji i zrestartuj HA. Nie zmieniaj hosta ani klucza. Tylko aplikacja łączy się z EVL4.
3. W urządzeniu DSC Direct znajdź encję typu alarm_control_panel dla wybranej partycji. Jej rzeczywisty identyfikator zależy od HA. Dodaj ją do karty alarmu. Sprawdź zgodność stanów i usterki na fizycznej klawiaturze. Po zmianie partycji poprzednia encja może pozostać niedostępna. Starsza aplikacja 2.4.0 udostępnia tylko wcześniejsze czujniki.
4. Aby włączyć sterowanie, ustaw w aplikacji `ha_arming: true` i uruchom ją ponownie. Wymaga gotowości bez wymuszenia. HA pokazuje przycisk „Poza domem” — w tym wydaniu wykonuje standardowe uzbrojenie kodem DSC (033), NIE wymusza trybu. Centrala może ustawić czuwanie domowe. Nie traktuj naciśnięcia przycisku ani czasu na wyjście jako potwierdzenia. Zweryfikuj końcowy tryb na klawiaturze oraz w encji (raport 652). Nie używaj akcji do automatyzacji wymagających pewnego trybu Away. Rozbrajanie wymaga osobnego włączenia. Brak kontaktu oznacza niedostępność, nie rozbrojenie. Stan nieznany nie jest potwierdzeniem bezpieczeństwa.

## Rozbrojenie w natywnej karcie HA
Po aktualizacji obu części ustaw `ha_disarming: true` w opcjach aplikacji i uruchom ją ponownie. Domyślnie false. Opcja niezależna od ha_arming. Ustaw właściwą partycję arm_partition i długość pin_length (4 lub 6). Nie zapisuj PIN-u w konfiguracji. Klawiatura HTML nadal tylko uzbraja.

W encji alarmu wybierz Rozbrój i podaj zwykły autoryzowany kod użytkownika DSC. Dostępne w czuwaniu domowym, poza domem i w czasie na wejście. Przy wykrytym alarmie, nieznanym stanie, czasie na wyjście, utracie sesji lub błędzie skorzystaj z fizycznej klawiatury. Nie czekaj na rozstrzygnięcie podczas odliczania wejścia. Polecenie DSC 040 może również wyciszyć alarm, jeśli stan zmieni się w trakcie transmisji. Blokada w aplikacji nie gwarantuje wyeliminowania takiego zbiegu zdarzeń. Nie używaj do kasowania alarmów.

Wysłanie nie oznacza rozbrojenia. Zweryfikuj stan na centrali. Brak automatycznych powtórek; po próbie rozbrojenia kolejne są blokowane przez 60 s w bieżącym procesie. Atrybuty ready_to_disarm i disarm_blocked_reason pokazują dostępność. Nie ustawiaj kodu domyślnego w HA — może on zostać użyty bez ręcznego wpisania. Nie przyznawaj dostępu niezaufanym osobom, asystentom głosowym ani automatyzacjom. Sprawdź najpierw działanie przy fizycznej klawiaturze. Aby wrócić do poprzedniego zachowania, ustaw ha_disarming: false i zrestartuj aplikację.

## Prywatność i ograniczenia
Używaj HTTPS do HA, tylko zaufanych użytkowników i odizolowanej sieci. HA przetwarza kod jako dane akcji; nie zapisuj go jako kodu domyślnego encji, w automatyzacjach ani logach debug. Wewnętrzny mostek HTTP i TPI nie szyfrują transmisji. Nie wystawiaj portów. Klucz mostka po włączeniu opcji daje również dostęp do wysłania żądania z PIN-em. Nie udostępniaj go. W razie niepewności pozostaw ha_arming wyłączone. Wyłączenie ha_arming nie wyłącza ha_disarming ani klawiatury aplikacji. arm_partition: 0 wyłącza całe sterowanie. Nie zmienia to stanu alarmu. Przy pierwszej próbie miej dostęp do fizycznej klawiatury. W razie błędu nie powtarzaj bez sprawdzenia. Usterki ogólne nie zawsze blokują operację.

Atrybuty: ready_to_arm — gotowość do wysłania polecenia, blocked_reason — przyczyna blokady, last_request — komunikat ostatniej próby, trouble — zgłoszone problemy. Identyfikacja kont pozostaje w czujnikach i zdarzeniach 700/750. Testy: symulator, nie rzeczywisty HA ani centrala.


## Kontrakt mostka dla integracji HA

`GET /snapshot` zachowuje pola `items`, `control`, `events`, `actions`, `boot` i `seq`; API v1 udostępnia też `api_version: 1`, `addon_version: "2.5.0"`, `live`, `data_fresh`, `last_received`, `freshness_threshold_seconds` (30), `events_gap`, `zone_types`, `storage_problem`, `connection_uptime_seconds` i `reconnect_count`. `live` oznacza aktywną sesję TPI, a nie świeżość danych. `data_fresh` jest prawdziwe tylko wtedy, gdy sesja TPI jest aktywna i odebrano ramkę w ciągu ostatnich 30 sekund. `control.fresh` używa tego samego warunku. Encje HA powinny opierać dostępność na `data_fresh`, nie tylko na `live`; przy nieświeżych danych stanów nie należy traktować jako bieżących. `zone_types` zawiera wyłącznie ręcznie skonfigurowane typy, nie rozpoznanie z TPI. `storage_problem` jest prawdziwe, gdy lokalny zapis historii zgłasza błąd. `connection_uptime_seconds` to pełne sekundy od ostatniego udanego logowania TPI (0 po rozłączeniu); `reconnect_count` liczy udane logowania po pierwszym od uruchomienia procesu, nie nieudane próby.

Mostek zachowuje numer uruchomienia `boot`, licznik `seq` i limit 500 zdarzeń. `events_gap: true` sygnalizuje cursor z innego uruchomienia, niepoprawny/przyszły cursor albo lukę poza buforem; klient powinien wtedy pobrać stan bazowy ze snapshotu zamiast zakładać ciągłość historii. `GET /diagnostics` jest chroniony tym samym kluczem bearer i daje eksport bez PIN-ów, haseł, klucza ani adresu EVL4. W panelu eksport jest widoczny, gdy `diagnostics: true`; surowe ramki pozostają zamaskowane. Panel oznacza dane jako nieaktualne po 30 s, ukrywa wtedy stany linii i blokuje sterowanie. Przejściowe błędy sieci są ponawiane z rosnącą przerwą; błędne logowanie lub ramki wymagają poprawy konfiguracji i ręcznego restartu. Sterowanie nie ponawia komend automatycznie.

## Konfiguracja typów linii

Opcjonalne `zone_types` opisuje ręcznie znane urządzenia, np. `1=door;2=motion;3=smoke`. Dozwolone wartości to `door`, `motion`, `smoke`, `glass_break`, `water` i `other`; numery linii 1–64. TPI DSC nie przesyła skonfigurowanego typu urządzenia, więc te etykiety są wyłącznie ręcznymi metadanymi. Nie używaj ich jako potwierdzenia rodzaju czujnika — zweryfikuj instalację. Typ pojawia się w panelu Ingress, a mostek przekazuje mapę w `zone_types`. Niepoprawne mapowanie jest pomijane, a panel pokazuje ostrzeżenie; monitoring pozostaje aktywny. Opcja nie zmienia zachowania centrali ani dostępności encji.

## Konfiguracja
- evl_host: prywatny IPv4 EVL4; evl_port: 4025; evl_password: hasło lokalne EVL4, nie PIN. bridge_key: niezależny losowy sekret mostka (32–128 znaków A–Z, a–z, cyfry, _ lub -). Nie publikuj opcji w repozytorium.
- labels: np. `2=Drzwi;6=Salon`. aliases: np. `1=Domownik A;2=Domownik B`. Używaj numerów kont, nigdy PIN-ów. Zdarzenia 700/750 wskazują konto, a nie osobę. Bez identyfikatora nie ma przypisania.
- arm_partition: 0 = tylko odczyt (domyślnie). Ustaw 1–8 wyłącznie po potwierdzeniu numeru partycji na miejscu. pin_length: wybierz dokładnie 4 lub 6 zgodnie z centralą; schemat odrzuca inną wartość. Zapisane wcześniej numeryczne wartości 4 i 6 są normalizowane. diagnostics: true pokazuje do 100 odebranych komunikatów z ukrytymi danymi poza maskami 510, 511 i 849. Wyłącz po sprawdzeniu. Zapisz opcje i zrestartuj aplikację.
- zone_types: ręczne mapowanie numeru linii do typu, np. `1=door;2=motion`. TPI nie podaje tych informacji.

## Przykłady dashboardu Lovelace

Identyfikatory encji zależą od instalacji. W każdym przykładzie podmień przykładowe `entity` na istniejący identyfikator z **Narzędzia deweloperskie → Stany**. Nie dodawaj pola `code` ani PIN-u.

Karta alarmu dla sprawdzonej partycji:

```yaml
type: alarm-panel
entity: alarm_control_panel.dsc_direct_partition_1
states:
  - arm_home
  - arm_away
```

Widok z kartą alarmu, stanami linii i historią:

```yaml
views:
  - title: Alarm DSC
    path: alarm-dsc
    icon: mdi:shield-home-outline
    cards:
      - type: alarm-panel
        entity: alarm_control_panel.dsc_direct_partition_1
        states:
          - arm_home
          - arm_away
      - type: entities
        title: Linie DSC
        entities:
          - entity: binary_sensor.dsc_direct_l1_open
            name: Linia 1
          - entity: binary_sensor.dsc_direct_l2_open
            name: Linia 2
      - type: history-graph
        title: Ostatnia doba
        hours_to_show: 24
        entities:
          - alarm_control_panel.dsc_direct_partition_1
          - binary_sensor.dsc_direct_l1_open
```

Zachowaj domyślne sterowanie wyłączone, dopóki nie zweryfikujesz stanów na fizycznej klawiaturze. Dostępność encji po stronie integracji powinna korzystać z `data_fresh`.

## Uzbrajanie
Korzystaj wyłącznie przez HTTPS i panel administratora HA Ingress. Dostęp do aplikacji ogranicz do zaufanych osób. TPI w LAN jest nieszyfrowane: PIN przechodzi przez HA i sieć lokalną do EVL4. Stosuj izolowaną, zaufaną sieć, bez publikacji portów ani rejestrowania treści żądań. Aplikacja nie zapisuje PIN-u w historii, opcjach ani logach. Nie wprowadzaj kodu pod przymusem ani kodów serwisowych.

Przed pierwszym użyciem porównaj stan z klawiaturą, sprawdź usterki oraz blokady linii i zapewnij dostęp do fizycznej klawiatury. Przy gotowości 650 wybierz Uzbrój kodem, wpisz zwykły PIN i potwierdź numer partycji. Po 30 s bezczynności okno się zamyka. Jedno żądanie 033, bez powtarzania. Nie wysyła dowolnych klawiszy, rozbrojenia ani wymuszenia. Tryb zależy od centrali. Wysłanie i czas na wyjście nie oznaczają uzbrojenia: sprawdź stan 652 i tryb na miejscu. Przy utracie połączenia lub błędzie nie powtarzaj w ciemno. Odstęp prób min. 60 s w procesie, oczekiwanie na wynik do ok. 180 s. Wykryte usterki ogólne ostrzegają, nie wszystkie blokują polecenie. Aby wyłączyć klawiaturę, ustaw arm_partition na 0 i uruchom aplikację ponownie. Nie zmieni to stanu alarmu.

## Historia i encje
Filtr partycji w panelu Ingress łączy się z filtrem kategorii i wyszukiwaniem: wybierz P1–P8, wszystkie partycje lub zdarzenia bez numeru partycji. Dopasowanie korzysta z numeru Pn w opisie zdarzenia; wpis bez niego nie jest przypisywany do partycji.
Lokalna baza w /data/dsc/events.db zawiera ostatnie 1000 wpisów łącznie, z widokiem dla bieżącego IP. Chroń kopie zapasowe. Nie importuje starych CSV. Widok operacji zawiera stany i konta; nie sumuj ich jako osobnych uzbrojeń. Ostatnie operacje na kartach dotyczą sesji aplikacji. Grupowanie kolejnych podobnych wpisów dotyczy widoku, nie eksportu. Pierwsze 10 s po połączeniu to heurystyczne okno synchronizacji: część raportów stanu trafia do osobnej karty w pamięci, nie na magistralę zdarzeń. Alarmy, usterki i raporty kont pozostają w historii. Pierwszy stan może przypaść na rzeczywistą zmianę. Nie traktuj dziennika jako pełnego audytu.

Sam raport usterki 840 nie dodaje już partycji do listy stanów. Nie usuwa starych encji z rejestru HA. Linie wykrywane po aktywności lub nazwie; samo 610 nie wystarcza. 849 jest wstępną interpretacją maski, nie dowodem sabotażu. Porównaj z fizyczną klawiaturą. Przy problemach wróć do poprzedniego wydania z kopii. Testy offline: `uv run --python 3.13 --no-project python -m unittest discover -s tests -v` z katalogu repozytorium.
