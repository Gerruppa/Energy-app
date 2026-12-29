# Funkcje dashboardu: pakiety `features/`

Szczegóły każdego pakietu w `src/pv_app/features/`. Wspólne reguły (`Feature`, `Filters`, kierunek zależności, rejestr) są w [`../architecture.md`](../architecture.md). Przeczytaj sekcję pakietu, który zmieniasz, i sekcje modułów wspólnych, których używa. Nowy pakiet dostaje tu własną sekcję.

## Moduły wspólne dla zakładek

### Historia miesięczna (`features/monthly.py`, `features/monthly_figure.py`)

Wspólna dla zakładek historia miesięczna leży w `features/monthly.py`: `History` (niezastąpione Faktury PPE rozłożone na miesiące; `totals` i `compare` dają sumy Okresu widoku — kWh, w tym Opust, Koszt okresu i średnio na miesiąc, Grupy kosztów, Cena średnia kWh — i ten sam okres rok wcześniej), wykres miesiąc po miesiącu (`monthly_chart`: słupek dla miesiąca z własną Fakturą, blok ze średnią miesięczną dla Faktury za kilka miesięcy, z kWh i Kosztem okresu, kontur roku wcześniej, luki) i porównanie rok do roku (`year_over_year`: „analogiczny okres” z Faktury jako zapas i kontrola). `features/monthly_figure.py` rysuje ten wykres w Plotly jako energię (`energy_figure`) albo koszt (`cost_figure`).

### Saldo w czasie (`features/balance.py`)

Saldo w czasie (`features/balance.py`, wspólne dla Kosztów i Przeglądu): `balance_history(repository, ppe)` daje Saldo po każdej niezastąpionej Fakturze i Nocie obciążeniowej w kolejności wystawienia (Faktura bez Salda: tylko „do zapłaty / do zwrotu”, Noty po niej bez punktu), a `notes_after` regułę, które Noty zmieniają Saldo Faktury (ta sama dla kafelka Salda); `costs/chart.py` rysuje `balance_figure`.

### Zaległe dane z eLicznika (`features/elicznik_status.py`)

Zaległe dane z eLicznika liczy `features/elicznik_status.py` (wspólne dla Przeglądu i Dnia po dniu, jak `store_expiry.py`): `elicznik_status(repository, ppe, dziś)` (`None` bez danych z eLicznika) daje ostatni dzień z Sumą dzienną i liczbę dni od niego, `overdue` powyżej `ELICZNIK_OVERDUE_DAYS`, `reminds_in(zakres Okresu widoku)` dla zakładki, `reminder_text` zdanie przypomnienia; przycisk prowadzi do „Wgraj pliki”.

### Podpowiedzi (`features/terms.py`)

Podpowiedzi wspólne dla kilku widoków (np. „Magazyn energii to nie bateria…”, opisy Grup kosztów) są w `features/terms.py`.

### Klikane wiersze (`features/clickable_rows.py`)

Tabela, której wiersz coś otwiera, ma `selection_mode=ROW_CLICK`, a jej `on_select` bierze numer wiersza z `take_clicked_row(klucz)`: działa kliknięcie w dowolną komórkę, a po powrocie do tabeli zaznaczenia nie ma. Tabela, która po kliknięciu zostaje na ekranie (lista Ładowań), dostaje przy każdym kliknięciu nowy klucz, bo inaczej przeglądarka trzyma zaznaczenie.

### Pytanie „na pewno?” (`features/confirmation.py`)

`confirmed(klucz, pytanie, tak)` rysuje pytanie z przyciskami „tak” i „Anuluj” przed krokiem, którego nie da się cofnąć (usunięcie Faktury i Ładowania, przebudowa bazy); wywołujący pokazuje je, dopóki klucz jest w `st.session_state`.

## Zakładki

### Przegląd (`features/overview/`)

Przegląd (`features/overview/`) pokazuje wykres energii i rok do roku.

Górną część Przeglądu liczy `overview/tiles.py`: `invoice_status(repository, ppe, dziś)` (aktualne / Brakująca Faktura: koniec oczekiwanego okresu — miesiąc albo koniec harmonogramu Prognoz — plus 14 dni / odczyt szacunkowy), `next_payment(repository, ppe, dziś)` (pierwsza Prognoza z terminem od dziś, bez harmonogramu „do zapłaty” z Faktury), `covered_by(Faktura)` (z czego pokryto Fakturę bez dopłaty: Prognozy, nadpłata, wcześniejsze wpłaty) oraz ze stanem na koniec Okresu widoku `balance` (Saldo z Faktury plus Noty wystawione po niej), `overpayment_signal(repository, filters, dziś)` (Rosnąca nadpłata przy harmonogramie Prognoz z wpłatami od dziś; na ile miesięcy wystarczy przy średnim Koszcie okresu z 12 miesięcy z `History`) i `last_invoice`; „dziś” podaje wywołujący, więc testy go ustalają. Strony i zakładki biorą je z `FeatureContext.today`, nigdy z `date.today()`. `overview/top.py` rysuje je w HTML (`st.html`, podpowiedzi „?” jako `<details>`, kolory dziedziczone z motywu). `forecast_chart` w `overview/analysis.py` daje Prognozy z najnowszego harmonogramu jako linie obok Faktur; Prognozy nie wchodzą do żadnych sum.

### Koszty i Faktury (`features/costs/`)

Koszty i Faktury (`features/costs/`): `cost_summary` (Koszt okresu, Cena średnia kWh, Grupy kosztów, Bonifikaty i Akcyza w Okresie widoku, rok wcześniej), `unit_price_history` (ceny jednostkowe netto z Pozycji faktury, seria na składnik i strefę; `chart.py` rysuje je w czasie), lista Faktur i Not obciążeniowych.

### Magazyn energii (`features/energy_store/`, `features/store_expiry.py`)

Magazyn energii (`features/energy_store/`, tylko PPE z net-meteringiem) pokazuje `EnergyStore` w Okresie widoku; kafelek Magazynu energii w Przeglądzie bierze stan z `EnergyStore.state_on`, bez importu tej zakładki. Obie strony pokazują też Wygaśnięcie w przeliczeniu na dni poboru z `features/store_expiry.py` (wspólne, jak `balance.py`): `expiry_outlook(repository, ppe, stan)` szacuje pobór do Wygaśnięcia każdej porcji wygasającej wkrótce (ten sam miesiąc rok wcześniej z `History`, inaczej średnia dzienna z Faktur z ostatnich 12 miesięcy) i ile z niej wygaśnie; `lost_kwh` sumuje to dla kafelka „Wygaśnie do …”, `validity` wybiera słowa przed datą porcji („wygaśnie” tylko, gdy przepadnie cała, inaczej „ważne do”), `outlook_line` i `outlook_help` dają zdanie i podpowiedź „?”, a `daily_imported(repository, ppe, dzień stanu, miesiąc)` ten sam szacunek poboru na dzień (Podsumowanie roku przelicza nim Wygaśnięcia roku na dni).

### Dzień po dniu (`features/day_by_day/`)

Dzień po dniu (`features/day_by_day/`, tylko PPE z danymi z eLicznika): `day_by_day(repository, filters)` (`None` bez Profilu godzinowego i Sum dziennych) daje dni Okresu widoku objęte danymi z eLicznika (`elicznik_extent` w `features/base.py`: Profil godzinowy i Sumy z dziennego eksportu razem), każdy z Sumą dzienną z `list_daily_totals` (dzień bez niej — bez danych albo z niepełną dobą, `hours_in_day` — oznaczony) i godzinami, jeśli Profil je ma (dzień z samą Sumą dzienną ich nie ma), Typową dobę (średnia każdej godziny doby z godzin obecnych w Profilu; pusta bez dni z godzinami) i ciągłe przedziały godzin nadwyżki paneli; ilości po Zbilansowaniu godzinowym. `chart.py` rysuje dni, godziny dnia i Typową dobę w Plotly z serii wybranych raz (`series`: bez net-meteringu tylko pobrane); kliknięty dzień trzyma `st.session_state`, a dzień bez godzin pokazuje Sumę dzienną z notką.

### Auto (`features/car/`)

Auto (`features/car/`, tylko PPE z „Ładuję tu auto”): rejestr Ładowań. `charging_log(repository, filters)` daje Ładowania Okresu widoku od najnowszego. `page.py` rysuje przycisk „Dodaj Ładowanie”, formularz i listę; otwarty formularz trzyma `st.session_state[FORM]` jako (numer PPE, identyfikator Ładowania albo `None` dla nowego), a kliknięty wiersz listy otwiera w nim swoje Ładowanie do poprawienia albo usunięcia. Reguły wpisu są w `domain/charging.py`. Po zapisie Ładowania spoza Okresu widoku komunikat ma przycisk do jego miesiąca. Kosztu ładowania zakładka jeszcze nie liczy.

## Strony bez zakładki

### Widok Faktury (`features/invoice_view/`)

Widok Faktury (`features/invoice_view/`) nie jest zakładką: powłoka pokazuje go zamiast zakładek, gdy adres ma `&faktura=…`; `invoice_sheet(repository, ppe, numer)` zbiera „Fakturę po ludzku” (Grupy kosztów, Koszt okresu z Notami, sąsiednie Faktury, ten sam okres rok wcześniej, plik w archiwum), a `page.py` rysuje ją razem ze stylem druku (`features/print_style.py`, wspólny dla stron do druku).

### Podsumowanie roku (`features/year_summary/`)

Podsumowanie roku (`features/year_summary/`) też nie jest zakładką: powłoka pokazuje je zamiast zakładek, gdy adres ma `&podsumowanie=RRRR`, a przycisk „Podsumowanie roku do druku” pod przełącznikiem przy Okresie widoku „Rok” je otwiera. `year_summary(repository, ppe, rok, dziś)` (`None`, gdy Faktury nie obejmują w całości żadnego miesiąca roku) składa `History.compare` dla miesięcy roku (te same liczby co Przegląd i Koszty dla Okresu widoku „Rok”, rok wcześniej za te same miesiące) i oś czasu Faktur (Luki, odczyt szacunkowy) w `YearSummary` z zakresem danych i zdaniem o brakach (`data_gaps_sentence`), 12 miesiącami (`months`: `History.totals` miesiąca objętego Fakturami w całości, ≈ z Faktur za dłuższy okres, 🟡), wykresem roku (`chart`: `build_chart` dla 12 miesięcy z rokiem wcześniej, te same bloki co na ekranie) listą źródeł (`invoice_sources`, `debit_notes`: Okresy rozliczeniowe i Noty z osi czasu Faktur, także zastąpione i korygujące) i Magazynem energii w roku (`energy_store`: `StoreYear` z ruchów `EnergyStore` od stanu przed pierwszym ruchem roku do stanu z ostatniej Faktury w roku: przybyło, Opust, wygasło, Udział Sprzedawcy, Wygaśnięcia w dniach poboru, zapowiedź z `expiry_outlook` od stanu na koniec i stan na koniec każdego miesiąca z `EnergyStore.state_on`, jak kafelek w Przeglądzie; `None` bez Rozliczenia OZE), Saldem na koniec roku i Rosnącą nadpłatą (`balance` i `overpayment_signal` z `overview/tiles.py` dla Okresu widoku „Rok” i tego samego „dziś”: jedyny import z pakietu zakładki, żeby wydruk i kafelek Salda nie rozjechały się; `balance_sentence`), Grupami kosztów za rok (`cost_groups`: `CostGroupRow` z udziałem w Koszcie roku i rokiem wcześniej; z Bonifikatami `current.discounts` dają Koszt roku, jak w zakładce Koszty; opisy w jednej linii z `group_line` w `features/terms.py`) i zdaniami na start (`lead_sentences`: fakty z progami — Energia pobrana a rok wcześniej, udział Opustu w poborze, Wygaśnięcie w roku; bez net-meteringu Koszt roku a rok wcześniej); `page.py` rysuje stronę 1 (nagłówek, zdanie o brakach, zdania na start, kafelki, bilans Magazynu energii, Saldo, Grupy kosztów) i po wymuszonym podziale strony stronę 2 (wykresy `energy_figure` i `cost_figure` ze stylem do druku, obok kosztu stan Magazynu energii na koniec miesiąca, tabela miesięcy z wierszem sumy i rokiem wcześniej, źródła drobnym drukiem). `scripts/print_check.py --podsumowanie` pilnuje 2 stron A4.

### Oś czasu Faktur (`features/invoice_timeline/`)

Oś czasu Faktur (`features/invoice_timeline/`) też nie jest zakładką, tylko częścią strony „Dane” w powłoce: `invoice_timeline(repository, ppe, dziś)` daje Okresy rozliczeniowe z Podstawą rozliczenia i korektami, Luki i Nakładanie się (z Faktur niezastąpionych), Noty obciążeniowe w dniu sprzedaży, Prognozy z aktualnych harmonogramów po ostatniej Fakturze (`current_forecasts` w `features/monthly.py`, wspólne z wykresem Prognoz w Przeglądzie) i miesiące z ostatnich 12 na odczycie szacunkowym (także z Faktur zastąpionych: korekta nie zdejmuje 🟡) oraz bez Faktury; `chart.py` rysuje ją w Plotly, a kliknięty Okres rozliczeniowy otwiera widok Faktury.

### Porównanie danych z eLicznika z Fakturami (`features/elicznik_comparison/`)

Porównanie danych z eLicznika z Fakturami (`features/elicznik_comparison/`) to także część strony „Dane”, bez zakładki: `elicznik_comparison(repository, ppe)` (`None` bez Profilu godzinowego i Sum dziennych) daje dla każdego niezastąpionego Okresu rozliczeniowego od pierwszego dnia danych z eLicznika (wcześniejsze tylko liczy), Energię pobraną i oddaną z Faktury i z Sum dziennych (`list_daily_totals`, po Zbilansowaniu godzinowym), różnicę, „do sprawdzenia” powyżej 2% i liczbę dni bez Sumy dziennej (ani pełnej doby — `hours_in_day` w `domain/hourly_profile.py`: 23 i 25 godzin w dniach zmiany czasu — ani Sumy z dziennego eksportu) zamiast różnicy.
