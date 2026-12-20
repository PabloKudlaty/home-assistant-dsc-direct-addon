# DSC Direct 2.3.0 · aplikacja dla Home Assistant OS

Panel tylko do odczytu. Aplikacja łączy się bezpośrednio z EVL4 przez DSC TPI. Nie potrzebuje standardowej integracji Envisalink. Komponent encji DSC Direct z Marketplace 2.2.0 pozostaje bez zmian. Wersja eksperymentalna dla amd64 i aarch64.

## Aktualizacja z 2.2.0

Przed aktualizacją zrób kopię HA, wyeksportuj potrzebny dziennik i zachowaj dotychczasowy klucz mostka. Aktualizuj istniejącą aplikację, bez odinstalowania i bez zmiany adresu repozytorium lub slug. Po aktualizacji otwórz Ustawienia → Aplikacje → DSC Direct → Konfiguracja. Nie konfiguruj połączenia w panelu HTML ani w Marketplace.

| Pole | Co wpisać |
|---|---|
| evl_host | Prywatny IPv4 modułu EVL4, bez prefiksu i portu |
| evl_port | Port TCP interfejsu DSC TPI, standardowo 4025 |
| evl_password | Lokalne hasło EVL4, z zachowaniem wielkości liter. Nie login, PIN centrali ani dane EyezOn. |
| bridge_key | Dotychczasowy klucz mostka, taki sam jak w integracji DSC Direct. Przy pierwszej instalacji wygeneruj osobny losowy klucz 32–128 znaków ASCII: litery, cyfry, podkreślenie lub myślnik. |
| aliases | Opcjonalne nazwy według numerów kont, np. 1=Domownik A;2=Domownik B. Nigdy nie wpisuj PIN-ów. |
| labels | Opcjonalne nazwy linii, np. 1=Drzwi;2=Salon. |

Zapisz opcje i zrestartuj aplikację. Włącz „Uruchamiaj przy starcie”, jeśli ma wracać po restarcie HA. Interfejs HTML służy wyłącznie do podglądu i eksportu. Zamknięcie panelu nie rozłącza EVL4. Aby zwolnić port, zatrzymaj aplikację. Nie uruchamiaj dwóch klientów TPI. Po utracie zestawionego połączenia aplikacja ponawia połączenie. Po odrzuceniu lub niepotwierdzeniu logowania zatrzymuje próby do restartu. Przy pustych polach EVL4 i prawidłowym kluczu panel pokaże komunikat o konfiguracji. Brak prawidłowego klucza mostka uniemożliwia start.

## Dlaczego nie ma pola loginu?

W protokole DSC TPI żądanie logowania 005 zawiera samo hasło. Strona WWW modułu może dodatkowo pytać o nazwę użytkownika, ale aplikacja nie korzysta z logowania WWW. Nie zmieniaj ani nie skracaj hasła na podstawie formularza. Zgodność z długością hasła zależy od firmware. Aplikacja przyjmuje od 1 do 32 drukowalnych znaków ASCII i przesyła je bez zmian. Źródło: [EnvisaLink TPI, sekcje 2.2 i 3.2](https://archive.org/download/manualzilla-id-5636227/5636227.pdf).

## Dane i bezpieczeństwo

Opcje są przechowywane przez Supervisor, również w kopiach zapasowych. Pole hasła maskuje wpis, nie szyfruje transmisji TPI. Chroń dostęp do HA i kopii. Używaj zaufanej sieci. Nie publikuj portów ani danych logowania. Nie edytuj publicznego config.yaml w celu podania danych. Aplikacja nie wysyła hasła ani klucza do dashboardu. W przypadku aktualizacji nie trzeba zmieniać ustawień integracji, jeżeli host i klucz są te same.

## Kontrola działania

Porównaj stan partycji z klawiaturą i sprawdź encję łączności EVL4. Przy rozbrojeniu można sprawdzić zwykły kontaktron niebędący linią całodobową. Nie wywołuj alarmu testowego. Wykrywanie linii opiera się na aktywności lub nazwach. Użytkownik to numer konta z raportu, nie potwierdzenie tożsamości. Dziennik przechowuje do 500 wpisów od startu, w tym stany początkowe. Restart kasuje bufor. Nie jest to pamięć centrali. Panel nie zastępuje monitoringu. Demo nie wysyła zdarzeń do HA.
