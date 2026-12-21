# DSC Direct 3.0.2 — mieszkania, klawiatura i sterowanie z Home Assistant

Wydanie eksperymentalne. Wymaga integracji DSC Direct **3.0.0** (API mostka v2). Starsza integracja zgłosi niezgodną odpowiedź mostka. Zrób kopię konfiguracji przed aktualizacją. Całe sterowanie jest domyślnie wyłączone; aplikacja bez zmian opcji tylko monitoruje centralę.

## Szybki start

1. Zaktualizuj aplikację i integrację do 3.0.0. Zachowaj `bridge_key`, hasło EVL4 i nazwy.
2. Opisz mieszkania w opcji `partitions` i linie w opcji `zones` (przykład niżej). Tylko opisane partycje są widoczne w HA i sterowalne; pozostałe partycje centrali są nadal zapisywane w historii.
3. Linie są **wykrywane automatycznie** z raportów centrali. Wpis w `zones` jest opcjonalny i dodaje nazwę, typ (`door`, `motion`, `smoke`, `glass_break`, `water`, `other`) oraz mieszkanie (`partition`). Bez `partition` mieszkanie linii jest uczone z raportów alarmowych (601–604) i zapamiętywane; wpis w opcji ma pierwszeństwo.
4. Ustaw `pin_length` (4 lub 6) i włącz potrzebne funkcje (wszystkie domyślnie `false`):
   - `ha_arming` — uzbrajanie: poza domem (033 z kodem), w domu (031) i bez zwłoki wejścia / noc (032). Dla 031/032 centrala żąda kodu (900); aplikacja odpowiada jednorazowo poleceniem 200 w ciągu 10 s, kod nie jest zapisywany.
   - `ha_disarming` — rozbrajanie kodem (040) w czuwaniu i w czasie na wejście.
   - `ha_keypad` — zdalna klawiatura. **Każde kliknięcie** jest od razu wysyłane do centrali poleceniem 071 (partycja + klawisz), w tej samej kolejności co na klawiaturze fizycznej. Dostępne: 0–9, `*`, `#`, klawisze funkcyjne F1–F5 (a–e), strzałki `<` `>` oraz F/A/P (pożar, pomoc, napad). Klawiatura nie ma ograniczeń — umożliwia też menu `*5`, `*6`, `*8`, jeśli znasz odpowiednie kody.
   - `ha_bypass` — bypass linii (`*1` + numer linii + `#`) dla rozbrojonego mieszkania. Stan bypassu pochodzi z raportu centrali 616. Jeśli centrala wymaga kodu do bypassu, użyj klawiatury.
   - `ha_chime` — gong (`*4`). Stan z raportów 663/664; do pierwszego raportu stan jest nieznany.
   - `ha_pgm` — wyjścia PGM (020, `*7`). Opisz wyjścia w `pgm_outputs` (przykład niżej). Gdy centrala wymaga kodu, podaj go w usłudze integracji.
5. Zapisz opcje i zrestartuj aplikację. W HA pojawi się osobne urządzenie dla każdego mieszkania z jego czujkami, panelem alarmu, bypassami, gongiem i przyciskami PGM.

Przykład (edytor YAML w zakładce Konfiguracja aplikacji):

```yaml
partitions:
  - partition: 1
    name: AlarmDom
  - partition: 2
    name: Alarm 4A
  - partition: 3
    name: Alarm 1a
zones:
  - zone: 1
    name: Tylne wejscie
    type: door
  - zone: 2
    name: pir Biuro
    type: motion
  - zone: 5
    name: Drzwi mieszkanie 1a
    type: door
    partition: 3
  - zone: 6
    name: pir Mieszkanie 1a
    type: motion
    partition: 3
  - zone: 13
    name: Drzwi mieszkanie 4a
    type: door
    partition: 2
pgm_outputs:
  - output: 1
    name: Brama
```

Opcje mają postać listy, bo Supervisor nie przyjmuje w opcjach map z numerami jako kluczami (`1:`, `2:`) — takie klucze są pomijane.

Starsze opcje tekstowe (`labels`, `zone_types`, `zone_partitions`, `arm_partition`) są nadal odczytywane, ale wpisy w `zones` i `partitions` mają pierwszeństwo.

## Panel Ingress

- Wszystkie mieszkania mają osobne płytki. Kliknij **Klawiatura** na płytce i sprawdź nazwę oraz numer partycji nad klawiaturą przed wpisaniem kodu. Na telefonie płytki są pod klawiaturą.
- Wyświetlacz 2×16 pokazuje stan i przewijane komunikaty na podstawie danych TPI, a nie dokładną treść fizycznego LCD. Cyfry są maskowane, a klawisze wysyłane kolejno. Klawisze F/A/P wymagają przytrzymania przez 2 s. W trybie Demo polecenia nie są wysyłane.
- TPI raportuje diody tylko dla partycji 1. Przy braku raportu diody Ready, Armed i Trouble odzwierciedlają dostępne dane o stanie partycji i usterkach systemu.
- Przyciski w nagłówku zmieniają motyw (beż lub CRT) i wyciszają dźwięk klawiszy w przeglądarce, nie syrenę centrali. Przeglądarka zapamiętuje ustawienia, jeśli pozwala na zapis lokalny.
- Przyciski gongu i wyjść PGM dla wybranego mieszkania.
- Linie pogrupowane według mieszkań, z przyciskiem Bypass/Cofnij bypass.
- Klawiatura wymaga HTTPS do Home Assistant, bo przesyła kod.

## Bezpieczeństwo

- Każdy, kto ma dostęp do klawiatury w HA (karta, usługa `dsc_direct.keypress`) lub panelu aplikacji, obsługuje centralę jak klawiaturą fizyczną. Ogranicz dostęp do zaufanych osób. Nie dodawaj klawiatury do asystentów głosowych ani automatyzacji bez potrzeby.
- Mostek HTTP i TPI w LAN nie szyfrują transmisji. Kod przechodzi przez HA i sieć lokalną do EVL4. Nie wystawiaj portów.
- Aplikacja nie zapisuje kodów ani naciśniętych klawiszy w historii, opcjach, diagnostyce ani logach.
- Wysłanie polecenia nie oznacza jego wykonania. Sprawdzaj stan raportowany przez centralę. Brak automatycznych powtórek; po uzbrojeniu lub rozbrojeniu kolejne próby w tym samym mieszkaniu są blokowane na 60 s.
- Alarm w jednym mieszkaniu blokuje zdalne uzbrajanie tylko tego mieszkania. Linie bez przypisania blokują wszystkie mieszkania. Panika F/A/P blokuje wszystkie mieszkania.

## Kontrakt mostka dla integracji HA (API v2)

`GET /snapshot` (bearer `bridge_key`) zwraca: `api_version: 2`, `addon_version`, `boot`, `seq`, `live`, `data_fresh`, `last_received`, `freshness_threshold_seconds` (30), `items`, `zone_types`, `events`, `events_gap`, `actions`, `storage_problem`, `connection_uptime_seconds`, `reconnect_count` oraz:

- `partitions` — dla każdej opisanej partycji: `name`, `state` (tekst), `status` (`disarmed`, `arming`, `pending`, `armed_away`, `armed_home`, `armed_night`, `triggered` lub `null`), `fresh`, `ready`, `alarm`, `trouble`, `arm_token`/`arm_reason`, `disarm_token`/`disarm_reason`, `chime` (`true`/`false`/`null`), `notice`;
- `features` — włączone funkcje (`arming`, `disarming`, `keypad`, `bypass`, `chime`, `pgm`);
- `digits`, `zone_partitions` (linia → partycja), `bypassed` (lista linii lub `null`, gdy centrala jeszcze nie raportowała), `pgm_outputs`, `keypad_leds`.

Polecenia `POST` (JSON, maks. 256 B, bearer): `/arm` `{partition, token, pin, mode: away|home|night}`, `/disarm` `{partition, token, pin}`, `/keypad` `{partition, keys}` (1–6 klawiszy), `/bypass` `{partition, zone, bypass}`, `/chime` `{partition, enabled}`, `/pgm` `{partition, output, pin?}`. Wyłączona funkcja zwraca 403, odmowa 409, błąd formatu 400, przyjęcie 202, brak zmiany 200.

`live` oznacza aktywną sesję TPI; `data_fresh` — ramkę z ostatnich 30 s. `events_gap: true` sygnalizuje utratę ciągłości kursora. `GET /diagnostics` zwraca eksport bez PIN-ów, haseł, klucza i adresu EVL4.

## Konfiguracja

- `evl_host`, `evl_port` (4025), `evl_password` (hasło lokalne EVL4, nie PIN), `bridge_key` (32–128 znaków A–Z, a–z, 0–9, `_`, `-`).
- `partitions`: lista `{partition: 1–8, name}`. `zones`: lista `{zone: 1–64, name?, type?, partition?}`. `pgm_outputs`: lista `{output: 1–4, name}`.
- `aliases`: np. `1=Domownik A` (numery kont, nigdy PIN-y).
- Typy linii są ręcznymi oznaczeniami — TPI ich nie podaje. W HA ustalają klasę czujnika alarmu linii (ruch, dym, zalanie itd.).
- `pin_length`: 4 lub 6. `diagnostics`: zamaskowany ślad 100 ramek TPI i eksport diagnostyczny.

Powtórzony numer linii, partycji lub wyjścia albo nazwa dłuższa niż 40 znaków zatrzymuje start aplikacji z komunikatem w logu.

## Przykład dashboardu Lovelace

Identyfikatory encji zależą od instalacji — sprawdź je w **Narzędzia deweloperskie → Stany**. Karta klawiatury jest dostarczana przez integrację 3.0.0.

```yaml
views:
  - title: Mieszkanie 1
    path: mieszkanie-1
    icon: mdi:shield-home-outline
    cards:
      - type: custom:dsc-keypad-card
        partition: 1
        entity: alarm_control_panel.mieszkanie_1_alarm
      - type: alarm-panel
        entity: alarm_control_panel.mieszkanie_1_alarm
        states:
          - arm_home
          - arm_away
          - arm_night
      - type: entities
        title: Czujki i bypass
        entities:
          - binary_sensor.mieszkanie_1_l01_drzwi_naruszenie
          - switch.mieszkanie_1_l01_drzwi_bypass
          - switch.mieszkanie_1_chime
          - button.mieszkanie_1_brama
```

## Historia i encje

Lokalna baza `/data/dsc/events.db` przechowuje 1000 ostatnich wpisów. Filtr partycji łączy się z kategorią i wyszukiwaniem. Pierwsze 10 s po połączeniu to okno synchronizacji; część raportów stanu trafia do osobnej karty. Lista wykrytych linii i nauczone przypisania linii do partycji są zapisywane w `/data/dsc/detected.json`. Dziennik nie jest pełnym audytem.

Testy offline: `uv run --python 3.13 --no-project python -m unittest discover -s tests -v` oraz `python tests/test_bridge.py` i `python tests/test_disarm.py` z katalogu repozytorium. Testy używają symulatora, nie rzeczywistej centrali.
