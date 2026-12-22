# 3.2.1

- Rozbrojenie działa także w czasie na wyjście, więc uzbrajanie można anulować z HA. Integracja nie wymaga aktualizacji.

# 3.2.0

- Bypass z kodem: nowa opcja `bypass_code` dla central, które po `*1` pytają o kod. Panel prosi o kod administratora i wysyła `*1` + kod + numer linii + `#`. Domyślnie wyłączona — włącz ją tylko, gdy centrala rzeczywiście pyta o kod.
- Odrzucony kod lub błąd TPI przerywa bypass i jest pokazywany od razu, bez czekania 10 s.
- Komunikaty o wyniku poleceń są widoczne także po wyłączeniu karty klawiatury (`panel_keypad`).
- Przełączniki bypassu w HA i pole `code` usługi `bypass_zone` obsługuje integracja 3.2.0.

# 3.1.0

**Ważne poprawki bezpieczeństwa:**

- Alarmy pożar/pomoc/napad (621–626) były odczytywane odwrotnie: początek alarmu jako jego koniec. Klucze `fault_620/622/624` w API mostka zastąpiły `fault_621/623/625`. Sprawdź automatyzacje używające tych encji.
- Uszkodzona ramka TPI lub przerwane logowanie nie zatrzymuje już monitorowania do ręcznego restartu.
- Użycie PGM (912) i zajęta partycja (673, 680) nie kasują stanu uzbrojenia i nie blokują rozbrojenia.
- 660 (wyjście PGM w toku) nie jest już traktowane jako błąd uzbrojenia; rozpoznawane są właściwe raporty 658 i 659. Błąd jednej partycji nie przerywa uzbrajania innej.

Pozostałe:

- Nowe encje: czujka dymu 2-przewodowa (631), łączność ze stacją monitorowania (814), sabotaż modułu (829), obwód pożarowy (842). Kod pod przymusem (620) jest zdarzeniem alarmowym.
- Poprawione opisy raportów 674, 680, 912, 921 i 922.
- Gong ustawia się zgodnie z żądaniem także przy nieznanym stanie początkowym.
- Po błędzie wysyłki klawiatura odrzuca resztę sekwencji zamiast wysłać niepełny kod.
- Panel: opcje `panel_*` do wyłączania kart i dźwięku oraz karta kont z opcji `aliases`.
- Uruchamianie razem z systemem (`boot: auto`).
- Wymaga integracji 3.1.0.

# 3.0.2

- Panel Ingress: klawiatura retro obok płytek mieszkań, przewijany LCD 2×16, wyciszanie klawiszy i motywy beżowy oraz CRT.
- Dziennik w formie wydruku, widok mobilny i lista czujek wybranego mieszkania pod klawiaturą.

# 3.0.1
Options partitions, zones and pgm_outputs are lists (see documentation). Version bump so Supervisor offers the update over an earlier 3.0.0 build with text options.

# 3.0.0
Breaking: bridge API v2 (requires integration 3.0.0). Partitions described in `partitions` act as apartments with per-partition control; zones grouped per partition (`zone_partitions` plus learning from alarm reports). Arm away/home/night, disarm, remote keypad sending every key press (TPI 071), zone bypass (*1, state from 616), chime (*4, state from 663/664), PGM outputs (020 with one-time 200 code reply) and keypad LEDs. Structured options: `partitions`, `zones` (auto-detected zones with optional name, type and partition) and `pgm_outputs` as lists; older text options remain readable. Ingress panel rebuilt with apartment tabs and a physical-style keypad. `arm_partition` is still read as a fallback.

# 2.5.0
Versioned bridge snapshots, explicit data freshness, cursor-gap reporting, redacted diagnostic export, connection/storage metrics, and 4-or-6 PIN validation. Added manual per-zone device-type mapping, a partition history filter and Lovelace examples; TPI does not report configured zone types.

# 2.4.2
Opcjonalne rozbrajanie przez encję HA, niezależne od uzbrajania.
# 2.4.1
Dodano opcjonalne uzbrajanie przez integrację i stany panelu.

# 2.4.0
Opcjonalne uzbrajanie kodem przez Ingress, historia lokalna, zakładki, filtrowanie wykrywania i maski diagnostyczne. Domyślnie tylko odczyt.

# 2.3.1

Osobne komunikaty dla etapów TCP, powitania DSC, logowania i sesji.

# 2.3.0

Połączenie w opcjach aplikacji, automatyczny start sesji i ponowne połączenie po awarii sieci. Usunięto formularz i operacje zapisu z panelu. Po aktualizacji uzupełnij dane EVL4 lokalnie w HA.

# 2.2.0
Oddzielna dystrybucja integracji przez Marketplace.

# 2.1.0

Obsługa instalacji z repozytorium GitHub, host mostka w panelu i w konfiguracji komponentu. Wymaga komponentu 2.1.0.
