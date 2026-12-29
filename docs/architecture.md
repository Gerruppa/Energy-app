# Architektura

Aplikacja jednoosobowa, uruchamiana lokalnie: Python + Streamlit + SQLite (ADR 0001). Pliki trafiają do aplikacji przez upload, są parsowane do obiektów domeny i zapisywane w bazie; widoki dashboardu czytają z bazy i liczą statystyki czystymi funkcjami.

## Przepływ danych

```
PDF faktury ──────┐
                  ├─► ingest ──► domain (obiekty) ──► storage (SQLite)
xlsx / CSV ───────┘                                        │
Ładowania (formularz) ────────────────────────────────┤
                                                      ▼
                         app (Streamlit) ◄── features (analizy + widoki)
```

## Układ repozytorium

```
src/pv_app/
  domain/     obiekty i czyste obliczenia, bez I/O
  ingest/     pliki → obiekty domeny
  storage/    zapis i odczyt obiektów domeny
  features/   jedna funkcja dashboardu = jeden pakiet
  app/        powłoka Streamlit
tests/
  fixtures/   syntetyczne / zanonimizowane faktury i eksporty
References/   prawdziwe faktury użytkownika (poza gitem)
data/         baza SQLite i archiwum wgranych plików (poza gitem)
```

Zależności płyną w jedną stronę: `app → features → storage → domain` oraz `ingest → domain`. `domain` nie importuje niczego z projektu.

## Moduły

### domain

Słownik projektu w kodzie: `MeteringPoint`, `Invoice`, `InvoiceLine`, `DebitNote`, `BillingPeriod`, `HourlyReading` i `HourlyValuesReport` (`domain/hourly_profile.py`), `DailyTotal` i `DailyExport` (`domain/daily_total.py`), `ChargingSession`. Obliczenia, które nie potrzebują I/O, mieszkają tutaj:

- `PeriodCosts` (`domain/period_cost.py`): które Faktury zastąpiły Faktury korygujące, której Fakturze Nota obciążeniowa pomniejsza Koszt okresu (data sprzedaży Noty w Okresie rozliczeniowym) i sam Koszt okresu.
- `ViewPeriod` (`domain/view_period.py`): Okres widoku, jego wartość w adresie strony (`caly`, `2026`, `2026-K4`, `2026-10`), sąsiednie okresy, ten sam okres rok wcześniej i widok na start (ostatni miesiąc objęty Fakturami w całości).
- Rozkład na miesiące (`domain/monthly_split.py`): `split_into_months(Faktura, Koszt okresu)` dzieli Fakturę na miesiące kalendarzowe, także każdą Grupę kosztów (`MonthShare.cost_groups`) i Opust (`MonthShare.discount_kwh`, po dniach jak Energia pobrana); części sumują się dokładnie do wartości z Faktury.
- Grupy kosztów (`domain/cost_groups.py`): `CostGroup`, `cost_group(Pozycja faktury)` i `group_totals(Faktura)`; pięć grup z `GLOSSARY.md` plus Pozycje nierozpoznane.

- `EnergyStore` (`domain/energy_store.py`): księga Magazynu energii. Porcje Energii oddanej × Współczynnik opustu z datą Wygaśnięcia, Opusty zdejmowane od najstarszej porcji, suma porcji dopasowana do stanu z Faktury. Interfejs: `EnergyStore.from_invoices(Faktury)` (pomija Faktury zastąpione), `movements` (ruch na każdą Fakturę i Wygaśnięcia między przylegającymi Fakturami, gdy spadek przekracza tolerancję bilansu; Opust jak `Invoice.discount_kwh`, a różnica do stanu z Faktury to `rounding_kwh`), `state_on(dzień)` (stan z ostatniej Faktury zakończonej do tego dnia, porcje i co wygaśnie w 3 miesiące).
- Ładowanie (`domain/charging.py`): `ChargingSession` (Energia ładowania z licznika przy gniazdku albo z `TimeAndPower` jako szacunek), `charging_errors` (dlaczego wpisu nie można zapisać), `odometer_warning` (stan licznika auta mniejszy niż w Ładowaniu z wcześniejszego dnia: ostrzeżenie, nie blokada) i `last_power_kw` (moc podpowiadana w formularzu).
- Ceny: Cena średnia kWh i Cena krańcowa kWh dla Faktury.
- Sumy dzienne (`domain/daily_total.py`): `combine_daily_totals(godziny, Sumy z eksportu)` łączy oba źródła — dzień z pełną dobą Profilu godzinowego (`hours_in_day` godzin) to suma jego godzin (`has_hours`), inny dzień to Suma dzienna z dziennego Eksportu eLicznika, a dzień z niepełną dobą bez niej nie ma Sumy.

Pozycje faktury są klasyfikowane do kategorii z `GLOSSARY.md` (Składnik zmienny / Składnik stały i ich rodzaje). Klasyfikacja jest częścią domeny, więc nowa nazwa pozycji na fakturze wymaga zmiany w jednym miejscu.

### ingest

Głęboki moduł z jednym wejściem: `import_file(path) -> ImportResult` (oraz `import_document(RawDocument)`, `import_sheet(wiersze arkusza)` i `import_csv(wiersze CSV)` dla surowych wierszy, używane w testach). `ImportResult` niesie Fakturę (rozliczeniową albo korygującą), Notę obciążeniową, Profil godzinowy (`HourlyValuesReport`: z Raportu wartości godzinowych z numerem PPE, z godzinowego Eksportu eLicznika bez niego — `ppe_number=None`, PPE dopisuje wywołujący przez `for_metering_point`) albo Sumy dzienne z dziennego Eksportu eLicznika (`DailyExport`, też bez PPE i z `for_metering_point`) z jednego pliku. `import_file` niczego nie zapisuje; zapis robi wywołujący (kreator, strona importu). W środku:

1. rozpoznaje rodzaj pliku (faktura Tauron PDF, Raport wartości godzinowych xlsx, godzinowy albo dzienny Eksport eLicznika CSV — po nagłówku),
2. wybiera parser (adapter) dla tego rodzaju,
3. zwraca obiekty domeny z odnośnikiem do źródła (plik, strona) oraz listę ostrzeżeń, gdy czegoś nie rozpoznał.

Seam leży między rozpoznaniem a parserem: gdy Tauron zmieni układ faktury, dochodzi nowy parser obok starego, a reszta aplikacji się nie zmienia.

Każdy parser faktur ma dwa etapy (ADR 0005): cienki adapter PDF → surowe wiersze i tabele (pdfplumber) oraz głęboki moduł surowe wiersze → Faktura. Adapter (`ingest/pdf_adapter.py`) daje dla każdej strony wiersze tekstu (`RawPage.lines`, czyta je parser nowego układu) i te same wiersze podzielone na komórki po odstępach między znakami (`RawPage.rows`, czyta je parser starego układu, `ingest/old_layout.py`). Faktura korygująca ma układ starej Faktury z częściami „policzono” i „należało policzyć”; parser starego układu czyta nagłówek z całego dokumentu, a resztę z części „należało policzyć”. Nota obciążeniowa ma własny parser (`ingest/debit_note.py`) i kontrolę kwot (`domain/debit_note.py`). Parsery zgłaszają nieczytelny dokument przez `ParseError` (`ingest/parse_error.py`). Głęboki moduł testowany jest na zanonimizowanych zrzutach w `tests/fixtures/` (JSON: `{"pages": [[wiersz, …], …]}`; wiersz to tekst albo lista komórek). Raport wartości godzinowych ma ten sam podział: `ingest/xlsx_adapter.py` (xlsx → wiersze komórek, bibliotekami standardowymi, daty jako liczby seryjne Excela) i `ingest/hourly_report.py` (wiersze → `HourlyValuesReport`, kolumny wybrane po oznaczeniach ECP/ECO/ECBP/ECBO w nagłówku), a godzinowy Eksport eLicznika `ingest/csv_adapter.py` (CSV w UTF-8 → wiersze tekstu) i `ingest/elicznik_export.py` (wiersze → `HourlyValuesReport` bez PPE; kolumny po nazwach z nagłówka, serie z kolumny „Rodzaj” jako ECP/ECO/ECBP/ECBO, `24:00` jako `0:00` następnego dnia, druga `3:00` w serii jako dodatkowa godzina; dzienny eksport → `DailyExport`). Po parsowaniu Faktura przechodzi kontrolę sum (`domain/invoice_checks.py`: pozycje = Wynik rozliczenia, Do zapłaty, bilans Magazynu energii); niezgodna jest odrzucana z opisem przyczyny. Każda część Faktury (nagłówek, odczyt, Pozycja, Rozliczenie OZE, podsumowanie, Prognoza) niesie `Source` (numer Faktury, strona PDF-a).

### storage

Interfejs `Repository`: zapis obiektów domeny i zapytania potrzebne funkcjom (Faktury i Noty obciążeniowe dla PPE, wgrany plik po hashu albo po numerze dokumentu, Profil godzinowy, czy PPE go ma i od którego do którego dnia sięga, Sumy dzienne PPE w zakresie dni — `list_daily_totals` łączy Profil godzinowy z Sumami z dziennego eksportu przez `combine_daily_totals` — czy PPE ma Sumy z eksportu i od którego do którego dnia sięgają (`daily_export_days`), Ładowania (`add_`, `update_` i `delete_charging_session`, `list_charging_sessions`)), zmiana ustawień PPE (`update_metering_point`) i usunięcie PPE ze wszystkimi jego dokumentami (`delete_metering_point`, zwraca wpisy wgranych plików, których kopie usuwa wywołujący). Wpis wgranego pliku (`SourceFile`) zna PPE swojego dokumentu. Wpisy „Ostatnie importy z folderu” (`FolderImport`: data i godzina, plik, wynik `FolderImportOutcome` — zaimportowany, duplikat, odrzucony — z powodem, PPE, numer i rodzaj dokumentu) zapisuje `add_folder_imports`, a `list_folder_imports` podaje od najnowszego; zostaje `FOLDER_IMPORT_LIMIT` (50) najnowszych. Usunięcie PPE usuwa wpisy z jego numerem, a `clear_documents` (przebudowa bazy) ich nie rusza. Tak samo jest z Ładowaniami: są tylko w bazie, bez pliku w archiwum. `add_invoice`, `add_debit_note`, `add_hourly_readings` i `add_daily_totals` przyjmują `source_file=`: dokument (albo godziny Raportu wartości godzinowych) i wpis jego pliku zapisują się w jednej transakcji, razem albo wcale. Dwa adaptery: SQLite (aplikacja) i w pamięci (testy funkcji).

Adapter SQLite zapisuje Fakturę i Notę obciążeniową w całości jako JSON (`storage/codec.py`) z kolumnami do zapytań obok; pole dodane do obiektu domeny później ma wartość domyślną, więc starszy JSON dalej się odczytuje. Schemat ma wersje (`PRAGMA user_version`) i migruje się przy starcie. Import jest idempotentny: Faktura i Nota identyfikowane numerem, odczyt godzinowy trójką (PPE, koniec godziny, dodatkowa godzina) — nowszy raport nadpisuje wartości tej samej godziny, Suma dzienna z eksportu parą (PPE, dzień) — nowszy plik nadpisuje ten sam dzień, plik źródłowy hashem. Faktura korygująca zastępuje wartości korygowanej Faktury, a obie zostają w bazie. Wgrany plik jest kopiowany do `data/archive/`, żeby bazę dało się odbudować z plików.

### features

Każda funkcja dashboardu to pakiet `features/<nazwa>/` z dwiema częściami:

- `analysis.py`: czyste funkcje `(Repository, Filters) → wynik`, testowane bez Streamlita na adapterze w pamięci;
- `page.py`: obiekt `Feature` (id — stały identyfikator w adresie strony, po polsku bez znaków diakrytycznych, niezależny od tytułu; tytuł, kolejność, `is_available(repository, ppe)`, `render(context)`), który rysuje wynik analizy. `is_available` decyduje, czy zakładka pojawia się dla danego PPE. Reguły leżą w `features/visibility.py`, wspólne dla zakładek i ustawień PPE: Magazyn energii przy net-meteringu, Dzień po dniu po wgraniu danych z eLicznika tego PPE (Profilu godzinowego albo Sum dziennych), Auto po włączeniu ładowania auta.

`Filters` (`features/base.py`) to jeden PPE i Okres widoku (cały okres, rok, kwartał, miesiąc); `FeatureContext.filters` podaje go każdej zakładce. Analizy zwracają też stan na koniec Okresu widoku i ten sam okres rok wcześniej. Granice przełącznika Okresu widoku daje `view_extent` w `features/base.py` (Faktury i dane z eLicznika razem, a w PPE z zakładką Auto także Ładowania), a widok na start `invoice_extent` (tylko Faktury). Zakładki otwierają Fakturę przez `features/navigation.py` (klucze adresu `okres`, `zakladka`, `faktura` i `podsumowanie`), bez importowania innej zakładki; stamtąd też otwierają stronę „Wgraj pliki” (`open_import`). Widok zawsze dotyczy jednego PPE, bez sum ani porównań między PPE. PPE, ich nazwy i ustawienia (np. ładowanie auta) są danymi w `storage`, dodawanymi przez kreator, nie stałymi w kodzie. Funkcje rejestrują się w `features/__init__.py`; dodanie funkcji to nowy pakiet plus jedna linia w rejestrze, bez zmian w `app` ani w innych funkcjach. Funkcja z własnymi danymi w czasie (eLicznik, Ładowania) dokłada też ich zakres do `view_extent`.

### app

Powłoka Streamlit: wybór PPE (adres `?ppe=…`, zawsze ustawiany na oglądany PPE, żeby dało się go zapisać w zakładkach przeglądarki; w pasku bocznym przyciski PPE i „Dodaj punkt poboru”; nieznany adres pokazuje pierwszy PPE z komunikatem), przełącznik Okresu widoku pod nazwą PPE (`app/view_period_switcher.py`, adres `&okres=…`, wspólny dla zakładek), zakładki z wybraną zakładką w adresie (`app/feature_tabs.py`, `&zakladka=…` z `Feature.id`; Przegląd bez klucza, zakładka ukryta dla PPE albo nieznana otwiera Przegląd), kreator dodawania PPE, strona importu (upload → `ingest` → `storage`, pokazuje ostrzeżenia parsera i pyta o nowy PPE), zakładki z rejestru `features` dostępne dla wybranego PPE albo, z `&faktura=…` w adresie, widok Faktury, a z `&podsumowanie=…` Podsumowanie roku. Widoki, które zastępują zakładki (import, kreator, „Dane”, „Ustawienia”, Faktura, Podsumowanie roku), mają na górze przycisk „Wróć do widoku głównego” (`app/home_button.py`): zamyka stronę i otwiera Przegląd z tym samym Okresem widoku, a gdy Faktury z importu czekają na nowy PPE, najpierw pyta na stronie importu. Angielskie napisy wbudowane w kontrolki Streamlita podmienia `app/streamlit_texts.py`. Uruchamiana dwuklikiem w `Start.bat`. Nie zawiera logiki obliczeń.

„Dziś” aplikacji ma jedno źródło: `today()` w `app/settings.py` (data z `PV_APP_TODAY` w zapisie RRRR-MM-DD, bez niej `date.today()`; wzorem jest `PV_APP_DATA_DIR` i `data_dir()`). Powłoka czyta je raz na przebieg i podaje stronom w `FeatureContext.today`. `python -m pv_app --today RRRR-MM-DD` przekazuje datę przez `PV_APP_TODAY` (`configure` w `__main__.py`; nieprawidłowa data, także w samej zmiennej, kończy start błędem). `Start.bat` i UI jej nie ustawiają: służy testom AppTest (fixture `app` w `tests/conftest.py` ustala `APP_TODAY`, a test stanu zależnego od daty nadpisuje zmienną) i podglądowi „demo-pozniej” w `.claude/launch.json`, który na tych samych `demo-data` pokazuje Brakującą Fakturę i Zaległe dane z eLicznika.

## Szczegóły modułów

Opisy, które dotyczą jednego pakietu, leżą osobno. Czytaj tylko sekcję tego, co zmieniasz:

- [`architecture/features.md`](architecture/features.md): każdy pakiet `features/` (zakładki, widok Faktury, Podsumowanie roku, oś czasu Faktur, porównanie z eLicznikiem) i moduły wspólne dla zakładek (historia miesięczna, Saldo, Wygaśnięcie, Zaległe dane z eLicznika).
- [`architecture/import.md`](architecture/import.md): import paczki plików, Folder do importu, strony „Dane” i „Ustawienia”.
