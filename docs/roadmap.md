# Roadmapa

Statusy: **pomysł** → **do doprecyzowania** → **gotowe do implementacji** → **w trakcie** → **zrobione**.

## Ustalone fakty

- Fotowoltaika jest w PPE Dom (net-metering, 0,8). Mieszkanie nie ma fotowoltaiki.
- Oba PPE: grupa taryfowa G11. Moc umowna: Dom 13 kW, Mieszkanie 5 kW.
- Historia w `References/`: Dom od XII 2022, Mieszkanie od IX 2024.
- eLicznik jest dostępny tylko dla Domu; Mieszkanie ma wyłącznie Faktury.

## Pierwsza wersja (MVP)

**Status:** zrobione (spec #1, zamknięta po odbiorze XI 2026). Szkielet aplikacji (#2): start dwuklikiem, ekran powitalny, `Repository` (SQLite i w pamięci), testy w CI; pierwsza Faktura przez kreator (#3): import Faktury w nowym układzie z kontrolą sum, kreator „Dodaj punkt poboru”, lista Faktur w Koszty i Faktury; import paczki (#4): strona „Wgraj Faktury”, duplikaty po hashu pliku i numerze Faktury, pytanie o nowy PPE, archiwum plików; Faktury w starym układzie (#5); Faktury korygujące i Noty obciążeniowe (#6); Okres widoku i wykres miesiąc po miesiącu (#8): rozkład Faktur na miesiące, przełącznik Okresu widoku w adresie strony, zakładka Przegląd z wykresem oddane/pobrane i tabelą rok do roku. Magazyn energii (#9): model porcji `EnergyStore`, zakładka Magazyn energii, kafelek w Przeglądzie. Górna część Przeglądu (#10): status Faktur (aktualne / Brakująca Faktura z przyciskiem „Wgraj Fakturę” / odczyt szacunkowy), zdanie na start z ostatniej Faktury, pasek porcji Magazynu energii, kafelki Saldo, Najbliższa płatność i Ostatnia Faktura, wykres „Prognozy Taurona a rzeczywistość” dla PPE bez fotowoltaiki. Zakładka Koszty (#11): Koszt okresu i Cena średnia kWh w Okresie widoku z rokiem wcześniej, wykres „Koszt miesięcznie” (blok ze średnią miesięczną dla Faktury za kilka miesięcy, kontur roku wcześniej), 5 Grup kosztów z opisem i Bonifikatami, Akcyza informacyjnie, ceny jednostkowe w czasie, Cena średnia kWh przy każdej Fakturze, odznaka 🟡 tylko przy odczycie szacunkowym. Strona danych (#12): przycisk „Dane” w pasku bocznym, oś czasu Faktur (kolor Podstawy rozliczenia, Luki, Nakładanie się, Faktury zastąpione i korygujące, Noty obciążeniowe, przyszłe Prognozy; kliknięcie otwiera Fakturę), liczba miesięcy z ostatnich 12 na odczycie szacunkowym i bez Faktury, usunięcie Faktury po potwierdzeniu (razem z kopią w archiwum), przebudowa bazy z archiwum z podsumowaniem jak przy imporcie. Ustawienia PPE (#13): przycisk „Ustawienia” w pasku bocznym (nazwa, ikona, ładowanie auta, adres strony, widoczne zakładki z podpowiedzią o eLiczniku, usunięcie PPE z jego danymi i archiwum po wpisaniu nazwy), przełączanie PPE i „Dodaj punkt poboru” w pasku bocznym, reguły widoczności zakładek (także Dzień po dniu i Auto, zanim powstaną te zakładki). Odbiór MVP (XI 2026, prawdziwe Faktury obu PPE, porównanie z prototypem): kreator kończy się na stronie „Wgraj pliki” z prośbą o pozostałe Faktury, tabela rok do roku w Przeglądzie ma wiersz „Do Magazynu energii” (przyrost z Faktur).

F1 + F1a + F0 + F2 + F3 w osobnych widokach PPE. Ustalenia z grillowania (XI 2026):
- Import obu układów faktur (stary 2022–2025 i nowy), Faktur korygujących i Not obciążeniowych.
- Faktura trafia do bazy tylko, gdy sumy się zgadzają: pozycje = Wynik rozliczenia, Magazyn energii początek + przyrost − odbiór = koniec (tolerancja bilansowania). Spadek Magazynu energii między kolejnymi Fakturami zapisywany jako Wygaśnięcie.
- Upload wielu PDF-ów naraz; PPE rozpoznawany z faktury, nazwa nadawana raz; duplikaty pomijane; podsumowanie: zaimportowane / duplikaty / odrzucone z powodem.
- Rozkład na miesiące: kWh i Składniki zmienne proporcjonalnie do dni, Składniki stałe po równo na miesiące okresu; miesiące z rozkładu oznaczone na wykresach.
- Magazyn energii: porcja wygasa 12 miesięcy po końcu okresu, w którym ją oddano; odbiór zdejmowany od najstarszej porcji; stan łączny zawsze z Faktury, podział na porcje i daty Wygaśnięcia oznaczone jako szacunek.
- Osobny podgląd dla każdego PPE (własny adres, np. `?ppe=dom`), bez porównań i sum między PPE — Dom oglądają rodzice. Zakładki: Przegląd, Magazyn energii (tylko Dom), Koszty i Faktury, Dzień po dniu (eLicznik, tylko Dom), Auto (od 2027, tylko Dom).
- Przegląd: status Faktur (aktualne / brakuje Faktury za okres / odczyt szacunkowy); kafelki: Magazyn energii z przyrostem w ostatnim miesiącu i Wygaśnięciem w 3 mies. (Dom), Saldo, najbliższa płatność, ostatnia Faktura; wykres miesięczny Energii oddanej (w górę) i pobranej (w dół) z konturem tego samego miesiąca rok wcześniej; tabela „ten miesiąc a rok temu”.
- Składniki kosztów tylko w zakładce Koszty i Faktury, po kliknięciu Faktury, z opisem każdej grupy prostym językiem.
- Pojęcia na ekranie mają podpowiedź „?” z wyjaśnieniem dla osób nieznających rozliczeń.
- Prototyp: `data/prototype-dashboard/index.html`, wariant D (lokalnie, poza gitem).
- Saldo = ostatni stan konta z Faktury; dla starszych okresów tylko „do zapłaty / do zwrotu”; bez ręcznego wpisywania wpłat.
- Cena średnia kWh liczona według GLOSSARY, nie przepisywana z Faktury (Tauron pomija kWh pokryte Opustem).
- Każda liczba ma źródło (Faktura, strona, link do PDF z archiwum); liczby wyliczone mają opis sposobu wyliczenia.
- Koszty w 5 grupach: Energia; Dystrybucja zmienna (składnik zmienny + jakościowa); Opłaty od kWh (OZE + kogeneracyjna); Opłata mocowa; Opłaty stałe (składnik stały, przejściowa, abonamentowa). Akcyza tylko informacyjnie. Pełne Pozycje faktury w szczegółach.
- F2 zawiera historię cen jednostkowych w czasie.
- Rok do roku liczony z własnej historii; wartość „analogiczny okres” z Faktury jako zapas przy braku historii i jako kontrola przy różnicy > 5%.
- Strona danych: oś czasu Faktur na PPE (luki, nakładanie, korekty, odczyty szacunkowe), usunięcie Faktury, przebudowa bazy z archiwum.
- Podstawa rozliczenia widoczna przy każdej Fakturze i każdym okresie (tabela, oś czasu, podpowiedzi wykresów): 🟢 odczyt rzeczywisty, 🟡 odczyt szacunkowy, ⚪ Prognoza.
- Prognozy z harmonogramów na wykresach jako przerywana linia obok rzeczywistości; nigdy nie wchodzą do Kosztu okresu ani kWh.
- Okres rozliczony na odczycie szacunkowym zostaje oznaczony 🟡 także po wyrównaniu kolejną Fakturą i po zastąpieniu Fakturą korygującą na odczycie rzeczywistym (XI 2026); strona danych pokazuje, ile z ostatnich 12 miesięcy opierało się na szacunku.
- Na ekranie „oddane do sieci” i „pobrane z sieci”; słowa „produkcja” i „zużycie” tylko w znaczeniu z GLOSSARY, gdy będą dane z falownika.
- Rodzice korzystają z aplikacji u Ciebie albo z własnej kopii repozytorium na swoim komputerze; aplikacja działa po skopiowaniu folderu, bez serwera, start dwuklikiem w `Start.bat`. Każda kopia ma własne `data/` i sama decyduje, które PPE monitoruje; Faktury można wgrywać w każdej kopii.
- Punkty poboru dodaje się w aplikacji (pierwsze uruchomienie i później w ustawieniach), nie w kodzie — szczegóły w F8.
- „Faktura po ludzku” w wersji do druku (F7) wchodzi do MVP.
- Przełącznik Okresu widoku i pełny widok Faktury (F9) wchodzą do MVP.
- Kolejność pracy: `/prototype` (lokalnie, prawdziwe liczby, poza gitem) → `/to-spec` → `/to-tickets`.

## Otwarte pytania ogólne

- Jaka jest moc instalacji PV i od kiedy działa?

## F1. Import faktur Tauron (PDF)

**Status:** zrobione. Faktura rozliczeniowa w nowym układzie (#3; warianty i pułapki w `docs/invoice-structure.md`), import paczki z duplikatami i archiwum (#4), Faktura rozliczeniowa w starym układzie (#5; tabele czytane z komórek po położeniu na stronie), Faktury korygujące i Noty obciążeniowe korekty (#6). Ograniczenia paczki (#14): Faktury czekające na nowy PPE dołączają do kolejnej paczki, a wyjście ze strony przy czekających pyta o potwierdzenie; dokument i wpis jego pliku zapisują się w jednej transakcji; kreator dla PPE, który już jest w aplikacji, importuje do niego czekające Faktury.

Otwarte pytania:
- Nota obciążeniowa nie podaje okresu, którego dotyczy; przypisujemy ją do Faktury, w której Okresie rozliczeniowym leży data sprzedaży Noty. Czy to zgodne z tym, jak Tauron rozumie premię prądową (np. przyznaną za 2024)?
- Pierwotna Nota obciążeniowa (bez słowa KOREKTA) i Faktura korygująca w nowym układzie: brak przykładów w danych, parser ich nie rozpoznaje.

Upload PDF → Faktura z Pozycjami faktury, Okresem rozliczeniowym, odczytami, Rozliczeniem OZE (Energia pobrana i oddana, Magazyn energii na początku i końcu, Udział Sprzedawcy), Saldem i harmonogramem Prognoz. Dwa układy faktur (stary i nowy), Faktury korygujące, Noty obciążeniowe. Ostrzeżenie przy nierozpoznanej pozycji.

## F1a. Rozkład okresów na miesiące

**Status:** zrobione (#8). Rozkład: kWh i Składniki zmienne proporcjonalnie do dni, Składniki stałe po równo na miesiące okresu, reszta Kosztu okresu (zaokrąglenia, Bonifikaty) proporcjonalnie do dni. Na wykresach Faktura za kilka miesięcy to jeden płaski blok ze średnią miesięczną (suma / dni × 30,44), nie słupki z rozkładu; rozkład służy tabelom, Okresowi widoku i porównaniom. Dokładniejszy podział z Profilu godzinowego dojdzie z F4.

Okresy rozliczeniowe mają od 1 do 12 miesięcy. Każdy okres rozkładany na miesiące kalendarzowe proporcjonalnie do liczby dni (później dokładniej z Profilu godzinowego), żeby wykresy miesięczne i porównania rok do roku były uczciwe. W UI zawsze widać, które miesiące pochodzą z rozkładu, a które z miesięcznej Faktury.

## F0. Saldo z Tauronem

**Status:** zrobione. Saldo na koniec Okresu widoku (#10; z Faktury, z Notami obciążeniowymi wystawionymi po niej; gdy Faktura nie podaje Salda, tylko jej „do zapłaty / do zwrotu”), najbliższa płatność z harmonogramu Prognoz, Prognozy przerywaną linią obok Faktur (PPE bez fotowoltaiki). Saldo w czasie (#19): wykres w zakładce Koszty i Faktury, kropka na każdą Fakturę (kolor Podstawy rozliczenia) i Notę obciążeniową w dniu wystawienia, podpowiedź z numerem i stroną; Faktury bez Salda pustym kółkiem z kwotą do zapłaty / do zwrotu, bez linii. Sygnał Rosnącej nadpłaty w kafelku Salda (#19): nadpłata większa na każdej z 3 ostatnich Faktur (`RISING_OVERPAYMENT_INVOICES`) i Prognoza z harmonogramu ostatniej Faktury z kwotą do zapłaty od dziś; „Wystarczy na ok. X mies.” = nadpłata ÷ średni Koszt okresu na miesiąc z miesięcy objętych Fakturami w całości spośród ostatnich 12 (do miesiąca końca ostatniej Faktury), z opisem w „?”.

Otwarte pytania:
- Czy Saldo na następnej Fakturze zawiera już Noty obciążeniowe wystawione przed nią? Model tak zakłada (Nota liczy się w Saldzie tylko do następnej Faktury); Saldo w czasie stosuje tę samą regułę. Do sprawdzenia, gdy w danych pojawi się Nota wystawiona między dwiema Fakturami nowego układu (dziś Noty są tylko przy Fakturach bez Salda, więc na wykresie nie mają punktu).
- Sygnał Rosnącej nadpłaty nie działa przy rozliczeniu miesięcznym bez harmonogramu Prognoz (Dom od IX 2026): Tauron wtedy nie pobiera Prognoz, więc nie ma czego obniżać; nadpłata może rosnąć tylko z Not obciążeniowych.
- Termin płatności samej Faktury nie jest odczytywany; bez harmonogramu Prognoz kafelek pokazuje kwotę bez terminu.

Saldo każdego PPE w czasie, Prognozy zapłacone vs. rzeczywisty koszt, nadchodzące płatności z harmonogramu. Sygnał, gdy nadpłata rośnie bez potrzeby (w PPE Dom nadpłata narasta, bo Opusty pokrywają pobór, a Prognozy były płacone).

## F2. Przegląd kosztów

**Status:** w trakcie. Zrobione (#11): zakładka Koszty i Faktury z Kosztem okresu, Ceną średnią kWh, rokiem wcześniej, 5 Grupami kosztów (część dłuższej Faktury według rozkładu na miesiące: grupy Składników zmiennych po dniach, Opłata mocowa i Opłaty stałe po równo) i historią cen jednostkowych (netto, jak na Fakturze; Faktura z kilkoma podokresami dzieli kreskę na równe części, bo nie podaje ich dat). Zostało: Cena krańcowa kWh (potrzebna do Ładowań, F5).

Koszt miesięczny dla każdego PPE i łącznie, podział na Składniki zmienne i stałe, Cena średnia kWh i Cena krańcowa kWh, porównanie rok do roku.

## F3. Magazyn energii

**Status:** zrobione (#9). Model porcji (`domain/energy_store.py`): porcja = przyrost z Faktury, wygasa 12 miesięcy po końcu Okresu rozliczeniowego, Opust zdejmowany od najstarszej porcji, suma porcji zawsze dopasowana do stanu z Faktury. Opust jak w widoku Faktury: Energia pobrana − kWh energii czynnej na Fakturze (to decyduje o pieniądzach); różnicę do bilansu Magazynu (zwykle 1 kWh, bilansowanie godzinowe) tabela pokazuje jako „Zaokrąglenie Taurona”. Wygaśnięcie to spadek stanu na start poniżej stanu na koniec poprzedniej Faktury, tylko gdy Faktury przylegają (przy luce spadek może być Opustem) i spadek przekracza tolerancję bilansu z kontroli sum (2 kWh; mniejszy to zaokrąglenie Taurona); w tabeli ruchu to osobny wiersz, żeby każdy wiersz się domykał. Na ekranie Opust to „w tym z Magazynu energii” obok pobranych z sieci (zamiast „− zużyte” z issue: „zużycie” to w GLOSSARY inne pojęcie, a „Opust” jest dla rodziców niejasny). Zakładka: stan na koniec Okresu widoku, porcje i co wygaśnie w 3 miesiące (szacunek), Udział Sprzedawcy, wykres stanu w czasie, tabela ruchu na każdą Fakturę. Kafelek w Przeglądzie: stan, przyrost z Faktury, z której jest stan (podpisany jej okresem, przy Fakturze za kilka miesięcy to przyrost za cały okres), co wygaśnie w 3 miesiące.

Otwarte pytania:
- Tauron rozlicza Wygaśnięcie zapewne miesiącami oddania, a model traktuje Fakturę za kilka miesięcy jako jedną porcję; dokładniejszy podział da Profil godzinowy (F4).

Zrobione (XI 2026, #20): Wygaśnięcie w przeliczeniu na dni poboru. Przy każdej porcji wygasającej w 3 miesiące zdanie prostym językiem: ⚠ i ile wygaśnie, w dniach poboru domu w miesiącu Wygaśnięcia, albo ✓ „zdąży się wykorzystać”, gdy szacowany pobór zużyje ją wcześniej; czerwony segment paska i czerwony słupek na wykresie w czasie tylko przy porcji, z której coś wygaśnie. Pobór do Wygaśnięcia: ten sam miesiąc rok wcześniej z Faktur (rozkład na miesiące), a miesiąc bez pełnej historii rok wcześniej — średnia dzienna z Faktur z ostatnich 12 miesięcy przed dniem stanu; porcje zdejmowane od najstarszej, wygasła część poboru nie pokrywa. Podpowiedź „?” opisuje sposób wyliczenia. W Przeglądzie i w zakładce Magazyn energii.

Stan Magazynu energii w czasie, przyrosty i odbiory na okres, Udział Sprzedawcy, Wygaśnięcia wyliczone z różnicy stanu końcowego i początkowego kolejnych Faktur, porcje wygasające w najbliższych 12 miesiącach.

## F4. Import Profilu godzinowego

**Status:** zrobione (eksport CSV w F4a). Zrobione (XI 2026): import Raportu wartości godzinowych (xlsx od Tauron Dystrybucji) na stronie „Wgraj pliki”, zapis Profilu godzinowego w bazie (nowszy raport nadpisuje te same godziny), raport nieznanego PPE odrzucany. Lokalny test na prawdziwych danych: sumy po Zbilansowaniu godzinowym zgadzają się z Fakturami (różnica poniżej 1%), sumy przed zbilansowaniem są o kilkadziesiąt procent wyższe. Porównanie sum z Fakturami na stronie „Dane” (#16): dla każdego niezastąpionego Okresu rozliczeniowego, który Profil pokrywa choć jednym dniem, Energia pobrana i oddana z obu źródeł i różnica; powyżej 2% „do sprawdzenia”, przy niepełnym pokryciu liczba brakujących dni (doba pełna przy 23, 24 albo 25 godzinach); okresy po końcu Profilu mają wiersz z brakującymi dniami (przypomnienie o nowym Raporcie), a okresy sprzed jego początku są tylko policzone. Zakładka Dzień po dniu (#15): słupek na każdy dzień Okresu widoku (oddane w górę, pobrane w dół; dzień bez pełnego Profilu kreskowany), godziny klikniętego dnia (na start ostatni dzień z Profilem; 23 albo 25 słupków przy zmianie czasu), Typowa doba z podpowiedzią, w których godzinach panele dają nadwyżkę; tylko ilości po Zbilansowaniu godzinowym, podpowiedź „?” z prostym wyjaśnieniem. Przełącznik Okresu widoku sięga do ostatniego dnia Profilu (`view_extent`), widok na start dalej z Faktur. Zaległy Profil godzinowy (#18, od #24 Zaległe dane z eLicznika — zob. F4a): gdy ostatni pełny dzień Profilu jest starszy niż 14 dni, Przegląd pokazuje pod statusem Faktur zdanie z datą końca danych z eLicznika i przycisk „Wgraj Raport” do strony „Wgraj pliki”; to samo nad wykresem w Dniu po dniu, gdy Okres widoku sięga za koniec Profilu (przy aktualnym Profilu bez komunikatu, bo wykres kończy się na wczoraj z natury). Eksport CSV z eLicznika: F4a.

Ustalenia z triage #15 (XI 2026):
- Zakładka Dzień po dniu: dni w Okresie widoku (oddane w górę, pobrane w dół), godziny klikniętego dnia, Typowa doba; tylko ilości po Zbilansowaniu godzinowym.
- Przełącznik Okresu widoku sięga do końca Profilu godzinowego, więc dni po ostatniej Fakturze są widoczne; widok na start bez zmian.
- Przegląd i Koszty biorą kWh z Faktur, nie z Profilu godzinowego (dokładniejszy rozkład na miesiące z Profilu — ewentualnie później).
- Porównanie z Fakturami tylko na stronie „Dane”: narzędzie dla osoby wgrywającej pliki.

Upload xlsx → Profil godzinowy dla PPE Dom (Mieszkanie nie ma eLicznika). Porównanie sum z Fakturami (ADR 0003).

Otwarte pytania:
- Profil godzinowy zapisuje czas lokalny jak w raporcie (koniec godziny i flaga dodatkowej godziny); analizy dobowe muszą pamiętać o dniach z 23 i 25 godzinami (Dzień po dniu: dodatkowa godzina to jeszcze jedna próbka w Typowej dobie, brakująca jej nie zaniża).

## F4a. Eksport eLicznika (CSV, godzinowy i dzienny)

**Status:** zrobione. Zrobione (XII 2026): #22 godzinowy CSV z wyborem PPE na stronie „Wgraj pliki” (domyślnie PPE z danymi z eLicznika), zapis do Profilu godzinowego jak Raport xlsx, przebudowa bazy pamięta wybrany PPE; lokalny test: październikowy eksport zgadza się z Raportem godzina po godzinie. #23 dzienny CSV zapisuje Sumy dzienne wybranego PPE (nowszy plik nadpisuje ten sam dzień, przebudowa bazy pamięta PPE); odczyt Sum dziennych łączy oba źródła (pełna doba Profilu godzinowego wygrywa); lokalny test: styczniowy dzienny eksport równy sumom dób Raportu co do 1 Wh. #24 Sumy dzienne w widokach: Dzień po dniu ze słupkami z Sum dziennych (kreskowany tylko dzień bez danych albo z niepełną dobą bez Sumy; kliknięty dzień bez godzin pokazuje Energię pobraną i oddaną z notką; Typowa doba tylko z dni z godzinami), zakładka i przełącznik Okresu widoku także przy samych Sumach dziennych, porównanie z Fakturami na stronie „Dane” z Sum dziennych, Zaległy Profil godzinowy zastąpiony Zaległymi danymi z eLicznika (ostatni dzień z Sumą dzienną, przycisk „Wgraj pliki”); `seed_demo.py` dokłada wymyślone eksporty: 4 tygodnie godzin, potem 4 tygodnie Sum dziennych.

Cel: wgrywać dane z eLicznika bez Raportu wartości godzinowych. Użytkownik odzyskał dostęp do eLicznika (XII 2026); godzinowy Eksport eLicznika obejmuje najwyżej jeden miesiąc kalendarzowy, a rozdzielczość godzinowa nie jest mu na co dzień potrzebna, więc ma działać także eksport dzienny (Sumy dzienne).

Format (sprawdzony na plikach Domu, XII 2026): CSV w UTF-8, separator `;`, przecinek dziesiętny, średnik na końcu wiersza, spacje w nagłówku. Kolumna „Rodzaj”: `pobór [kWh]`, `oddanie [kWh]`, `pobrana po zbilansowaniu [kWh]`, `oddana po zbilansowaniu [kWh]` (= ECP, ECO, ECBP, ECBO z Raportu wartości godzinowych); każda seria to osobny blok wierszy.
- Godzinowy: nagłówek `Data; Strefa; Wartość ;Rodzaj;Status;`, data `RRRR-MM-DD G:00` z godziną oznaczoną końcem (`1:00`…`24:00`; `24:00` zamyka dzień), przy zmianie czasu na zimowy godzina `3:00` dwa razy (druga = dodatkowa godzina), strefa `T1`, status `licznik`.
- Dzienny: nagłówek `Data; Wartość ;Rodzaj;`, data `RRRR-MM-DD`.
- Brak numeru PPE w pliku.
- Lokalny test: godzinowy eksport za październik zgadza się z Raportem wartości godzinowych godzina po godzinie (wszystkie 4 serie, także podwójna `3:00`), dzienny za styczeń — z sumami dób Raportu co do 1 Wh.

Ustalenia z użytkownikiem (XII 2026):
- Punkt poboru dla CSV wybiera się na stronie „Wgraj pliki” (lista PPE przy każdym CSV, domyślnie PPE, który ma już dane z eLicznika).
- Godzinowy CSV zasila Profil godzinowy jak Raport xlsx (nowszy plik nadpisuje te same godziny).
- Dzienny CSV zapisuje Sumy dzienne. Suma dzienna dnia z pełnym Profilem godzinowym wynika z godzin; dzienna z CSV liczy się dla dni bez pełnego Profilu. Nowszy plik nadpisuje ten sam dzień.
- Dzień po dniu: dzień z samą Sumą dzienną ma zwykły słupek; kliknięty pokazuje Energię pobraną i oddaną dnia i notkę, że godzin brak (wgrano dane dzienne). Typowa doba tylko z dni z godzinami.
- Porównanie sum z Fakturami na stronie „Dane” liczy pokrycie i sumy z Sum dziennych (dzień pokryty, gdy ma pełny Profil albo Sumę dzienną).
- Zaległy Profil godzinowy staje się Zaległymi danymi z eLicznika: liczy się ostatni dzień z Sumą dzienną, więc sam dzienny eksport wyłącza przypomnienie; przycisk prowadzi do „Wgraj pliki”.
- Zakładka Dzień po dniu widoczna także po wgraniu samych Sum dziennych.

Otwarte pytania:
- Czy dzienny eksport eLicznika obejmuje dowolnie długi zakres (np. rok)? Do sprawdzenia przy imporcie; parser nie zakłada długości.

## F5. Profil zużycia

**Status:** w trakcie. Zrobione: Typowa doba w zakładce Dzień po dniu (#15). Zostało: dzień tygodnia, sezonowość, godziny szczytu.

Rozkład Energii pobranej i oddanej w ciągu doby i tygodnia, sezonowość, godziny szczytu.

## F6. Ładowanie auta

**Status:** w trakcie (spec #38, ustalenia z użytkownikiem XII 2026; auto od początku 2027). Zrobione (#40): zakładka „Auto” z rejestrem Ładowań — dodanie z kWh albo z czasu i mocy (≈ szacunek), lista w Okresie widoku, poprawianie i usuwanie, ostrzeżenie o mniejszym stanie licznika auta. Zostały: Cena krańcowa kWh, Koszt ładowania i kafelki, wykres auto / Reszta domu, CSV.

Rejestr Ładowań wprowadzanych ręcznie i zakładka „Auto”: Koszt ładowania, udział w Energii pobranej, koszt prądu na 100 km, zużycie auta obok Reszty domu i roku wcześniej.

Obserwacja z faktur: w PPE Dom, dopóki Magazyn energii pokrywa pobór, Cena krańcowa kWh to tylko opłata OZE i kogeneracyjna (≈ 0,013 zł brutto/kWh w 2026), a w Mieszkaniu ok. 1 zł/kWh. Koszt ładowania zależy więc głównie od tego, czy Magazyn energii wystarczy.

Ustalenia:
- kWh z licznika przy gniazdku albo ładowarce; bez odczytu czas × moc, oznaczone jako szacunek. Liczą się wszystkie kWh z gniazdka, także prąd wprost z paneli, więc przy ładowaniu w słońcu koszt to górna granica.
- Rejestr działa w każdym PPE z zaznaczonym „Ładuję tu auto”; głównie Dom.
- Stan licznika auta jest nieobowiązkowy; „koszt prądu na 100 km” obejmuje też kilometry na benzynie.
- Koszt po Cenie krańcowej kWh. kWh po pełnej cenie z Faktury przypadają najpierw autu, resztę pokrył Magazyn energii. Bez Faktury za okres szacunek z ostatniej Faktury.
- Porównanie z tym samym okresem rok wcześniej, z podziałem na auto i Resztę domu.
- Rejestr prowadzony w jednej kopii aplikacji; plik CSV przenosi wpisy i jest kopią zapasową. Przebudowa bazy go nie rusza.
- Wszystko o aucie jest na zakładce „Auto”; Przegląd się nie zmienia.

Później: ładowania publiczne, koszt benzyny, ładowanie w słońcu z danych godzinowych, auto w Podsumowaniu roku, import z aplikacji auta.

## F7. Zestawienie do druku

**Status:** zrobione. „Faktura po ludzku” (#7): widok Faktury drukuje się na 1 stronie A4 bez nawigacji, rozwinięta pełna lista Pozycji faktury na 2. stronie. Podsumowanie roku (F7a, spec #31, XII 2026): 2 strony A4 na PPE i rok.

Wydruk dla jednego PPE do segregatora: A4, z przeglądarki (Ctrl+P → drukarka albo „Zapisz jako PDF”), osobny styl druku bez zakładek i przycisków, czytelny w czerni i bieli, prostym językiem.
- **Faktura po ludzku** (MVP): jedna strona na Fakturę — okres, Podstawa rozliczenia, pobrane i oddane, ruch w Magazynie energii, Koszt okresu z opisem grup kosztów, Saldo po Fakturze, ten sam miesiąc rok wcześniej.
- **Podsumowanie roku** (zaraz po MVP): 2 strony A4 na PPE i rok kalendarzowy, szczegóły w F7a.

### F7a. Podsumowanie roku do druku

**Status:** zrobione (spec #31, ustalenia z użytkownikiem XII 2026). Zrobione (#32): przycisk „Podsumowanie roku do druku” pod przełącznikiem przy Okresie widoku „Rok”, strona `&podsumowanie=RRRR` zamiast zakładek (rok bez danych albo nieprawidłowy: zdanie i „Wróć”; „Wróć” prowadzi do Przeglądu z tym rokiem), styl druku bez nawigacji, nagłówek z nazwą PPE, zdanie o brakach w danych (do kiedy są dane, które miesiące obejmują liczby, miesiące bez Faktury, odczyt szacunkowy 🟡, Luka) i kafelki z rokiem wcześniej za te same miesiące: pobrane z sieci z „w tym z Magazynu energii” (Opust z Rozkładu na miesiące), oddane, Koszt roku ze średnią na miesiąc, Cena średnia kWh; części Faktury za dłuższy okres oznaczone ≈ z przypisem. Zrobione (#33): strona 2 po wymuszonym podziale strony: wykresy energii (oddane w górę, pobrane w dół) i kosztu miesiąc po miesiącu z przerywanym konturem roku wcześniej, Faktura za kilka miesięcy blokiem ze średnią miesięczną, czytelne w czerni i bieli; tabela 12 miesięcy (pobrane, w tym z Magazynu energii, oddane, koszt; ≈ z przypisem „część Faktury nr … za okres …”, 🟡 także tekstem, „brak Faktury”) z wierszem sumy i rokiem wcześniej; drobnym drukiem lista Faktur i Not obciążeniowych roku z Podstawą rozliczenia (Faktura zastąpiona i korekta rozróżnione); `print_check.py --podsumowanie` pilnuje 2 stron A4. Zrobione (#34): Magazyn energii za rok na stronie 1 (bilans od stanu przed pierwszą Fakturą roku do stanu z ostatniej Faktury w roku: przybyło, Opust, wygasło; Udział Sprzedawcy; Wygaśnięcia w kWh i w dniach poboru jak w zakładce; zapowiedź na 3 miesiące od końca danych roku jako szacunek) i obok wykresu kosztu stan Magazynu energii na koniec każdego miesiąca (jak kafelek w Przeglądzie dla miesiąca). Zrobione (#35): 2–3 zdania na start pod zdaniem o brakach (Energia pobrana a rok wcześniej za te same miesiące, z progiem „prawie tyle samo” poniżej 1%; udział Magazynu energii w poborze; Wygaśnięcie w roku albo jego brak; bez net-meteringu zamiast dwóch ostatnich Koszt roku a rok wcześniej; same fakty, bez ocen), zdanie o Saldzie na koniec roku (ta sama reguła co kafelek Salda w Przeglądzie dla Okresu widoku „Rok”: Faktura zakończona do 31 XII z Notami obciążeniowymi wystawionymi po niej; Faktura bez Salda: tylko jej „do zapłaty / do zwrotu”) z Rosnącą nadpłatą, gdy Przegląd pokazuje ją tego samego dnia, i tabela „Za co płacicie”: 5 Grup kosztów za rok w zł i w % Kosztu roku z rokiem wcześniej i opisem w jednej linii, Bonifikaty osobnym wierszem jak w zakładce Koszty, bez Akcyzy.

Cel: jeden wydruk na PPE i rok kalendarzowy, który prostym językiem odpowiada na pytania: ile prądu pobraliśmy i oddaliśmy, ile to kosztowało, co działo się z Magazynem energii i jak to wypada względem roku wcześniej. Trafia do segregatora obok „Faktur po ludzku” i jest czytelny w czerni i bieli.

Dane wejściowe: bez nowych importów, tylko to, co już liczą zakładki. `History` z `features/monthly.py` (Rozkład na miesiące, sumy i rok wcześniej), wykresy miesięczne z `features/monthly_figure.py`, `EnergyStore` (stan, przyrosty, Opusty, Wygaśnięcia) i `features/store_expiry.py`, Saldo i Rosnąca nadpłata z `features/balance.py` i `overview/tiles.py`, Grupy kosztów z `features/costs/`, Podstawa rozliczenia, Luki i miesiące bez Faktury z osi czasu Faktur. Styl druku i kontrola stron działają jak w widoku Faktury (`features/invoice_view/page.py`, `scripts/print_check.py`).

Ustalenia z użytkownikiem (XII 2026):
- Czytelnikami są przede wszystkim rodzice oglądający Dom, a poziom szczegółów odpowiada „Fakturze po ludzku”: proste zdania, bez Pozycji faktury. Mieszkanie (bez fotowoltaiki) dostaje ten sam wydruk bez Energii oddanej i Magazynu energii.
- Rok to tylko rok kalendarzowy I–XII, czyli ten sam co „Rok” w przełączniku Okresu widoku. Nie ma dowolnych 12 miesięcy ani „roku Magazynu energii”.
- Wydruk otwiera się na osobnej stronie w powłoce, która nie jest zakładką, tak jak widok Faktury. Rok jest w adresie strony (np. `&podsumowanie=2026`). Przycisk „Podsumowanie roku do druku” pojawia się, gdy Okres widoku to rok. Drukuje się z przeglądarki (Ctrl+P), bez nawigacji i przycisków.
- Wydruk ma 2 strony A4. Strona 1 to liczby, zdania i rok wcześniej. Strona 2 to wykresy, tabela miesięcy i lista Faktur. `scripts/print_check.py` sprawdza liczbę stron także dla Podsumowania roku.
- Faktury przechodzące przez granicę roku dzielone są Rozkładem na miesiące, tak jak przy Okresie widoku „Rok”: te same liczby co w Przeglądzie, części dłuższej Faktury oznaczone ≈, z przypisem „część Faktury nr … za okres …”.
- Rok niepełny (rok bieżący, pierwszy rok PPE, Luka, odczyty szacunkowe) też się drukuje. Na górze strony 1 stoi zdanie o brakach: do kiedy są dane, za które miesiące nie ma Faktury, ile miesięcy opiera się na odczycie szacunkowym 🟡, czy jest Luka. Rok wcześniej liczony jest tylko za te same miesiące, które są w danych.
- Źródła: na końcu strony 2 drobnym drukiem lista Faktur (i Not obciążeniowych), z których złożono rok: numer, okres, Podstawa rozliczenia. Przy pojedynczych liczbach nie ma odsyłaczy.
- Strona 1, kafelki, przy każdym rok wcześniej i różnica w %:
  - Energia pobrana z sieci, w tym z Magazynu energii (Opust);
  - Energia oddana (tylko PPE z fotowoltaiką);
  - Koszt roku (suma Kosztów okresu z Bonifikatami) i średnio na miesiąc;
  - Cena średnia kWh.
  Bez Ceny krańcowej kWh, cen jednostkowych i Prognoz.
- Strona 1, zdania na start: 2–3 zdania wyliczone z tych liczb, o faktach i bez ocen, np. o ile mniej / więcej pobrano niż rok wcześniej, jaką część poboru pokrył Magazyn energii, czy coś wygasło.
- Strona 1, Magazyn energii (tylko net-metering), bilans roku: stan na 1 I → przybyło (Energia oddana × Współczynnik opustu) → odebrane jako Opust → wygasło → stan na 31 XII (z ostatniej Faktury w roku). Obok Udział Sprzedawcy w kWh i Wygaśnięcia w roku w kWh i w dniach poboru (jak w zakładce). Na koniec zdanie o tym, co wygaśnie w pierwszych 3 miesiącach następnego roku, oznaczone jako szacunek.
- Strona 1, Saldo: jedno zdanie „na koniec roku nadpłata / niedopłata X zł (Faktura nr …)”, a jeśli występuje, także Rosnąca nadpłata. Bez wykresu Salda i bez sumy wpłat.
- Strona 1, Grupy kosztów: 5 grup za rok w zł i w % Kosztu roku, z rokiem wcześniej. Opis każdej grupy w jednej linii. Akcyza się nie pojawia.
- Strona 2, wykresy po 12 miesięcy, zachowujące się jak na ekranie (Faktura za kilka miesięcy jako blok ze średnią miesięczną):
  - energia: oddane w górę, pobrane w dół, kontur roku wcześniej;
  - koszt miesięcznie z konturem roku wcześniej;
  - stan Magazynu energii na koniec każdego miesiąca (tylko net-metering).
  Mieszkanie ma tylko pobrane i koszt.
- Strona 2, tabela miesięcy: miesiąc, pobrane, w tym z Magazynu energii, oddane, koszt, oznaczenia ≈ (Rozkład na miesiące) i 🟡 (odczyt szacunkowy), wiersz sumy z rokiem wcześniej.
- Czerń i biel: pobrane i oddane różnią się kierunkiem słupka i jasnością wypełnienia, nie samym kolorem. Rok wcześniej to przerywany kontur. Znaczniki ≈ i 🟡 mają odpowiednik tekstowy.

Otwarte pytania: brak.

## F8. Punkty poboru w aplikacji

**Status:** zrobione. Kreator z pierwszej Faktury (#3), pytanie o nowy PPE przy imporcie (#4), kolejne PPE z paska bocznego, ustawienia i usunięcie PPE, reguły widoczności zakładek (#13). Adres strony PPE (`?ppe=dom`) nie zmienia się po zmianie nazwy. Pasek boczny pokazuje wszystkie PPE tej kopii, bez ukrywania: każda kopia sama decyduje, które PPE dodaje (XI 2026).

Kreator przy pierwszym uruchomieniu i dodawanie kolejnych PPE w ustawieniach. Dodany później PPE działa tak samo jak pierwszy.
- Kreator zaczyna od Faktury: „Dodaj punkt poboru” → wgraj dowolną Fakturę → aplikacja odczytuje i pokazuje do potwierdzenia numer PPE, adres, grupę taryfową, moc umowną i rodzaj rozliczenia (net-metering = fotowoltaika, Współczynnik opustu) → użytkownik podaje tylko nazwę, ikonę (dom / mieszkanie / inne) i czy ładuje tu auto → wgraj pozostałe Faktury → Przegląd.
- Zakładki wynikają z danych PPE: Magazyn energii gdy Faktura mówi „net-metering”; Dzień po dniu po wgraniu pierwszego eksportu eLicznika (wcześniej podpowiedź w ustawieniach PPE); Auto po włączeniu w ustawieniach PPE.
- Faktura z nieznanego PPE przy zwykłym imporcie: pytanie „To Faktura z nowego punktu poboru (adres…). Dodać go?” → kreator od kroku z nazwą. Usunięcie PPE w ustawieniach usuwa jego dane z tej kopii, po potwierdzeniu.

## F9. Okresy i widok Faktury

**Status:** zrobione (MVP). Przełącznik Okresu widoku w adresie strony, Przegląd i Koszty i Faktury filtrowane Okresem widoku, informacja, z której Faktury wyliczono Okres widoku (#8); widok Faktury (`&faktura=…`) otwierany z listy Faktur i z Przeglądu, strzałki poprzednia / następna, „pokaż ten okres w Przeglądzie” (najmniejszy miesiąc, kwartał albo rok obejmujący Okres rozliczeniowy), rok wcześniej z rozkładu na miesiące (≈ dla części dłuższej Faktury) obok wartości Taurona (#7). Kafelek Magazynu energii ze stanem na koniec Okresu widoku (#9). Kafelki Salda i Ostatniej Faktury ze stanem na koniec Okresu widoku (#10). Wejście z osi czasu na stronie „Dane” (#12). „Analogiczny okres” z Faktury używany tylko, gdy Faktury pokrywają Okres widoku dokładnie (np. miesiąc z własną Fakturą). Wybrana zakładka w adresie strony (`&zakladka=…`, stały identyfikator zakładki; ukryta albo nieznana otwiera Przegląd, przełączenie PPE i „pokaż ten okres w Przeglądzie” wracają do Przeglądu, „Wróć” z widoku Faktury do zakładki albo strony „Dane”, z której ją otwarto) (#17). Przycisk „Wróć do widoku głównego” na górze każdego widoku, który zastępuje zakładki (XII 2026).

- Przełącznik Okresu widoku pod nazwą PPE: Cały okres · Rok · Kwartał · Miesiąc, strzałki ◀ ▶ do sąsiednich okresów; działa we wszystkich zakładkach. Kafelki ze stanem (Magazyn energii, Saldo) pokazują stan na koniec Okresu widoku; rok do roku = ten sam Okres widoku rok wcześniej.
- Okres widoku wycięty z dłuższej Faktury oznaczony ≈ ze zdaniem, z której Faktury wyliczony; okresy pokryte miesięcznymi Fakturami są dokładne.
- Widok Faktury (z listy, osi czasu, strzałkami poprzednia / następna): nagłówek (numer, data wystawienia, okres, rodzaj dokumentu i co koryguje, Podstawa rozliczenia, taryfa, moc, rodzaj rozliczenia); liczniki (stany, data, Typ odczytu); Rozliczenie OZE (pobrane, oddane, Magazyn energii start, ×0,8, przybyło, Udział Sprzedawcy, koniec); 5 grup kosztów z opisem i rozwijana pełna lista Pozycji faktury jak w oryginale (z podokresami); rozliczenie (Wynik, Prognozy/wpłaty, do zapłaty/zwrotu, Saldo, akcyza, Cena średnia kWh); harmonogram Prognoz; ten sam okres rok wcześniej (także wartość Taurona); „Pobierz oryginał PDF”.
- Widok Faktury = strona „Faktura po ludzku” (F7); na wydruku pozycje zwinięte do 5 grup na 1 stronie A4, pełna lista Pozycji opcjonalnie na 2. stronie.
- Miesiąc i Faktura połączone linkami: widok miesiąca → „Faktura za ten okres” (lub „część Faktury rocznej …”), widok Faktury → „pokaż ten okres w Przeglądzie”.

## F10. Folder do importu

**Status:** zrobione (spec #26; #27 zrobione: Faktury, Noty i Raporty wartości godzinowych z folderu; #28 zrobione: Eksport eLicznika do jedynego PPE z danymi z eLicznika, bez niego wybór PPE w sekcji „Czeka w Folderze do importu” na stronie „Wgraj pliki”; #29 zrobione: Faktura nowego PPE w folderze prowadzi do kroku nazwy kreatora, także z ekranu powitalnego; #30 zrobione: „Ostatnie importy z folderu” na stronie „Dane”)

Cel: pliki zapisane do jednego folderu (Faktury PDF, Raport wartości godzinowych xlsx, Eksport eLicznika CSV) importują się same, bez wchodzenia na stronę „Wgraj pliki”. Pobieranie plików z Taurona zostaje ręczne (ADR 0002); folder jest też miejscem, do którego później może zapisywać automat pobierający Faktury z e-maila.

Dane wejściowe: te same pliki co na stronie „Wgraj pliki”; import przez istniejący seam `import_files` (`app/batch_import.py`), z tymi samymi duplikatami, kontrolą sum i archiwum.

Ustalenia z użytkownikiem (XII 2026):
- Folder do importu jest stały: `Do importu` w katalogu danych kopii (obok bazy i archiwum), osobny w każdej kopii; aplikacja tworzy go przy starcie, a pasek boczny ma skrót otwierający go w Eksploratorze. Bez wyboru innego folderu (np. Pobrane), żeby aplikacja nie ruszała cudzych plików.
- Aplikacja sprawdza folder przy starcie i przy każdym przebiegu strony (sam odczyt listy plików, import tylko przy nowych), plus przycisk „Sprawdź folder”. Nic nie działa w tle.
- Po próbie importu: zaimportowany plik i duplikat znikają z folderu (kopia jest w archiwum); odrzucony trafia do podfolderu `Odrzucone` z plikiem tekstowym z powodem, żeby nie był importowany w kółko.
- Eksport eLicznika trafia do PPE, który jako jedyny ma dane z eLicznika (Profil godzinowy albo Sumy dzienne; dziś Dom). Gdy takiego PPE nie da się wskazać jednoznacznie, plik zostaje w folderze, a aplikacja prosi o wgranie go na stronie „Wgraj pliki”.
- Faktura z nowego PPE zostaje w folderze; na górze strony zdanie o nowym punkcie poboru (adres z Faktury) z przyciskiem do kreatora, który importuje Faktury tego PPE z folderu.
- Podsumowanie: krótki komunikat na górze strony po imporcie (zaimportowane, duplikaty, odrzucone z powodem) i lista ostatnich importów z folderu na stronie „Dane”.
- Plik jeszcze zapisywany (przeglądarka, synchronizacja) jest pomijany do kolejnego przebiegu: pliki tymczasowe (`.crdownload`, `.tmp`, `.part`, `~$…`), ukryte i zmienione w ostatnich 5 sekundach (#27).

## Pomysły

- Dane z falownika: Produkcja i autokonsumpcja w Domu.

- Symulacja zmiany taryfy (G11 ↔ G12) na Profilu godzinowym.
- Prognoza kosztu następnej Faktury.
