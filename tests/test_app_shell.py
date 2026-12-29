"""Powłoka Streamlit: co widzi użytkownik po starcie."""

import os
import time
from calendar import monthrange
from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from factories import daily_totals, days, forecast, invoice_for
from pv_app.app.settings import TODAY_ENV, database_path, import_folder_dir
from pv_app.domain.daily_total import DailyTotal
from pv_app.domain.invoice import DateRange
from pv_app.domain.metering_point import MeteringPoint, SiteIcon
from pv_app.domain.view_period import ViewPeriodKind
from pv_app.features.elicznik_status import ELICZNIK_OVERDUE_DAYS
from pv_app.ingest import import_document
from pv_app.ingest.raw import RawDocument
from pv_app.storage.sqlite import SqliteRepository

FIXTURES = Path(__file__).parent / "fixtures"

HOME = MeteringPoint(
    ppe_number="590000000000000001",
    name="Dom",
    slug="dom",
    icon=SiteIcon.HOUSE,
    charges_car=False,
    address="UL. PRZYKŁADOWA 1, 00-001 TESTOWO",
    net_metering=True,
)


def test_without_data_shows_welcome_screen_with_add_metering_point_button(
    app: AppTest,
) -> None:
    app.run()

    assert not app.exception
    assert [b.label for b in app.button] == ["Dodaj punkt poboru"]


def test_add_metering_point_button_opens_wizard_asking_for_an_invoice(
    app: AppTest,
) -> None:
    app.run()

    app.button[0].click().run()

    assert not app.exception
    assert app.title[0].value == "Dodaj punkt poboru"
    assert "Faktur" in app.markdown[0].value


def test_with_a_metering_point_does_not_show_welcome_screen(app: AppTest) -> None:
    repo = SqliteRepository(database_path())
    repo.add_metering_point(HOME)
    repo.close()

    app.run()

    assert not app.exception
    assert "Dodaj punkt poboru" not in [b.label for b in app.main.button]
    assert "Dom" in app.title[0].value


def test_costs_tab_lists_invoices_of_the_metering_point(app: AppTest) -> None:
    invoice = import_document(
        RawDocument.from_json(FIXTURES / "new_layout_net_metering_monthly.json")
    ).invoice
    assert invoice is not None
    repo = SqliteRepository(database_path())
    repo.add_metering_point(HOME)
    repo.add_invoice(invoice)
    repo.close()

    app.run()

    assert not app.exception
    assert [t.label for t in app.tabs] == ["Przegląd", "Magazyn energii", "Koszty i Faktury"]
    table = app.tabs[2].dataframe[0].value
    assert list(table["Okres"]) == ["01.10.2026 – 31.10.2026"]
    # Podstawę rozliczenia oznaczamy tylko przy wyjątkach (odczyt szacunkowy).
    assert "Podstawa rozliczenia" not in table.columns
    assert list(table["Koszt okresu"]) == ["32,04 zł"]
    assert list(table["Cena średnia kWh"]) == ["0,21 zł"]
    assert "Faktura rozliczeniowa" in table["Dokument"][0]


def test_import_page_accepts_many_files_and_summarises_rejected_ones(app: AppTest) -> None:
    repo = SqliteRepository(database_path())
    repo.add_metering_point(HOME)
    repo.close()
    app.run()
    app.sidebar.button[0].click().run()
    assert app.title[0].value == "Wgraj pliki"

    app.file_uploader[0].set_value(
        [("a.pdf", b"to nie PDF", "application/pdf"), ("b.pdf", b"ani to", "application/pdf")]
    ).run()
    next(b for b in app.button if b.label == "Wgraj").click().run()

    assert not app.exception
    metrics = {m.label: m.value for m in app.metric}
    assert metrics == {"Zaimportowane": "0", "Duplikaty": "0", "Odrzucone": "2"}
    assert [e.value for e in app.error] == [
        "**a.pdf**: Plik nie jest czytelnym PDF-em.",
        "**b.pdf**: Plik nie jest czytelnym PDF-em.",
    ]


def test_import_page_assigns_elicznik_export_to_the_chosen_metering_point(
    app: AppTest,
) -> None:
    flat = replace(HOME, ppe_number="590000000000000002", name="Mieszkanie", slug="mieszkanie")
    repo = SqliteRepository(database_path())
    repo.add_metering_point(HOME)
    repo.add_metering_point(flat)
    # Mieszkanie ma już dane z eLicznika, więc lista PPE przy CSV podpowiada właśnie je.
    repo.add_hourly_readings(
        [replace(r, ppe_number=flat.ppe_number) for r in days(date(2026, 9, 1), date(2026, 9, 1))]
    )
    repo.close()
    app.run()
    next(b for b in app.sidebar.button if b.label == "Wgraj pliki").click().run()

    csv = (FIXTURES / "elicznik_hourly.csv").read_bytes()
    app.file_uploader[0].set_value([("Dane.csv", csv, "text/csv")]).run()

    (choice,) = app.selectbox
    assert choice.options == ["Dom", "Mieszkanie"]
    assert choice.value == flat.ppe_number
    choice.set_value(HOME.ppe_number).run()
    next(b for b in app.button if b.label == "Wgraj").click().run()

    assert not app.exception
    metrics = {m.label: m.value for m in app.metric}
    assert metrics == {"Zaimportowane": "1", "Duplikaty": "0", "Odrzucone": "0"}
    assert [s.value for s in app.success] == [
        "**Dane.csv**: Eksport eLicznika 24.10.2026–25.10.2026 do punktu poboru Dom "
        "(nowe godziny: 49)"
    ]
    repo = SqliteRepository(database_path())
    assert len(repo.list_hourly_readings(HOME.ppe_number)) == 49
    assert len(repo.list_hourly_readings(flat.ppe_number)) == 24
    repo.close()


def test_import_page_saves_daily_elicznik_export_to_the_metering_point_with_daily_totals(
    app: AppTest,
) -> None:
    flat = replace(HOME, ppe_number="590000000000000002", name="Mieszkanie", slug="mieszkanie")
    repo = SqliteRepository(database_path())
    repo.add_metering_point(HOME)
    repo.add_metering_point(flat)
    # Mieszkanie ma już Sumę dzienną, więc lista PPE przy CSV podpowiada właśnie je.
    zero = Decimal("0")
    repo.add_daily_totals([DailyTotal(flat.ppe_number, date(2025, 12, 31), zero, zero, zero, zero)])
    repo.close()
    app.run()
    next(b for b in app.sidebar.button if b.label == "Wgraj pliki").click().run()

    csv = (FIXTURES / "elicznik_daily.csv").read_bytes()
    app.file_uploader[0].set_value([("Dzienne.csv", csv, "text/csv")]).run()

    (choice,) = app.selectbox
    assert choice.value == flat.ppe_number
    next(b for b in app.button if b.label == "Wgraj").click().run()

    assert not app.exception
    assert [s.value for s in app.success] == [
        "**Dzienne.csv**: Eksport eLicznika 01.01.2026–03.01.2026 do punktu poboru Mieszkanie "
        "(nowe dni: 3)"
    ]
    repo = SqliteRepository(database_path())
    january = DateRange(date(2025, 12, 1), date(2026, 1, 31))
    assert len(repo.list_daily_totals(flat.ppe_number, january)) == 4
    repo.close()


def _home_with_october_invoice() -> None:
    invoice = import_document(
        RawDocument.from_json(FIXTURES / "new_layout_net_metering_monthly.json")
    ).invoice
    assert invoice is not None
    repo = SqliteRepository(database_path())
    repo.add_metering_point(HOME)
    repo.add_invoice(invoice)
    repo.close()


def test_view_period_defaults_to_month_of_latest_invoice_with_chart_and_comparison(
    app: AppTest,
) -> None:
    _home_with_october_invoice()

    app.run()

    assert not app.exception
    assert app.segmented_control[0].value == ViewPeriodKind.MONTH
    assert "**październik 2026**" in [m.value for m in app.markdown]
    overview = app.tabs[0]
    assert len(overview.get("plotly_chart")) == 1
    table = overview.dataframe[0].value
    assert list(table[""]) == [
        "Pobrane z sieci",
        "Oddane do sieci",
        "Do Magazynu energii",
        "Koszt okresu",
    ]
    assert list(table["październik 2026"]) == ["150 kWh", "300 kWh", "240 kWh", "32,04 zł"]
    # Bez własnej historii: „analogiczny okres” z Faktury (170 kWh w fixture'ze).
    assert list(table["październik 2025"])[0] == "170 kWh (Tauron)"
    # Widok na start trafia do adresu strony, więc da się go udostępnić.
    assert app.query_params["okres"] == "2026-10"


def test_view_period_is_kept_in_page_address_and_filters_every_tab(app: AppTest) -> None:
    _home_with_october_invoice()
    app.query_params["okres"] = "2026-09"

    app.run()

    assert not app.exception
    assert "**wrzesień 2026**" in [m.value for m in app.markdown]
    costs = app.tabs[2]
    assert [i.value for i in costs.info] == ["Brak Faktur za wrzesień 2026."]

    next(b for b in app.button if b.label == "▶").click().run()

    assert app.query_params["okres"] == "2026-10"
    assert len(app.tabs[2].dataframe) == 1


def test_energy_store_tab_and_overview_tile_show_state_from_invoice(app: AppTest) -> None:
    _home_with_october_invoice()

    app.run()

    assert not app.exception
    overview, store = app.tabs[0], app.tabs[1]
    hero = [h.proto.body for h in overview.get("html") if "pv-hero" in h.proto.body]
    assert len(hero) == 1 and "Magazyn energii" in hero[0] and "pv-tank" in hero[0]
    assert store.metric[0].label == "Magazyn energii"
    assert "nie bateria" in (store.metric[0].help or "")
    movements = store.dataframe[0].value
    assert list(movements.columns[:7]) == [
        "Okres",
        "Na początku",
        "+ przybyło (×0,8)",
        "Pobrane z sieci",
        "− w tym z Magazynu",
        "− wygasło",
        "Na koniec",
    ]


def test_switching_kind_keeps_the_viewed_moment(app: AppTest) -> None:
    _home_with_october_invoice()
    app.run()

    app.segmented_control[0].set_value(ViewPeriodKind.QUARTER).run()

    assert not app.exception
    assert app.query_params["okres"] == "2026-K4"
    assert "**IV kwartał 2026**" in [m.value for m in app.markdown]


def test_default_view_is_last_month_fully_covered_by_invoices(app: AppTest) -> None:
    # Okres rozliczeniowy fixture'a: 20.09.2025 – 9.03.2026.
    invoice = import_document(
        RawDocument.from_json(FIXTURES / "new_layout_standard_half_year.json")
    ).invoice
    assert invoice is not None
    repo = SqliteRepository(database_path())
    repo.add_metering_point(replace(HOME, ppe_number=invoice.header.ppe_number, net_metering=False))
    repo.add_invoice(invoice)
    repo.close()

    app.run()

    assert not app.exception
    assert "**luty 2026**" in [m.value for m in app.markdown]
    # Bez net-meteringu nie ma zakładki Magazyn energii ani kafelka w Przeglądzie.
    assert [t.label for t in app.tabs] == ["Przegląd", "Koszty i Faktury"]
    assert not [m for m in app.metric if m.label == "Magazyn energii"]


def test_invoice_page_opened_from_page_address_shows_invoice_in_plain_language(
    app: AppTest,
) -> None:
    invoice = import_document(
        RawDocument.from_json(FIXTURES / "new_layout_net_metering_monthly.json")
    ).invoice
    assert invoice is not None
    repo = SqliteRepository(database_path())
    repo.add_metering_point(HOME)
    repo.add_invoice(invoice)
    repo.close()
    app.query_params["faktura"] = invoice.number

    app.run()

    assert not app.exception
    assert not app.tabs
    assert invoice.number in app.title[0].value
    headings = [h.value for h in app.main.subheader]
    assert headings == [
        "Liczniki",
        "Rozliczenie OZE",
        "Za co płacicie: 32,04 zł",
        "Rozliczenie",
        "Ten sam okres rok wcześniej",
    ]
    assert "Wróć" in [b.label for b in app.button]


def test_unknown_invoice_in_page_address_says_so_and_offers_way_back(app: AppTest) -> None:
    repo = SqliteRepository(database_path())
    repo.add_metering_point(HOME)
    repo.close()
    app.query_params["faktura"] = "T/NIE/MA/TAKIEJ"

    app.run()

    assert not app.exception
    assert "T/NIE/MA/TAKIEJ" in app.warning[0].value
    assert "Wróć" in [b.label for b in app.button]


def test_overview_opens_invoice_of_the_viewed_period_and_back_returns_to_tabs(
    app: AppTest,
) -> None:
    invoice = import_document(
        RawDocument.from_json(FIXTURES / "new_layout_net_metering_monthly.json")
    ).invoice
    assert invoice is not None
    repo = SqliteRepository(database_path())
    repo.add_metering_point(HOME)
    repo.add_invoice(invoice)
    repo.close()
    app.run()

    next(b for b in app.button if b.label == "Pokaż Fakturę").click().run()

    assert app.query_params["faktura"] == invoice.number
    assert invoice.number in app.title[0].value
    next(b for b in app.button if b.label == "Wróć").click().run()
    assert "faktura" not in app.query_params
    assert [t.label for t in app.tabs] == ["Przegląd", "Magazyn energii", "Koszty i Faktury"]


def _home_with_invoices_of_2026() -> None:
    repo = SqliteRepository(database_path())
    repo.add_metering_point(HOME)
    for number in range(1, 11):
        start = date(2026, number, 1)
        end = date(2026, number, monthrange(2026, number)[1])
        repo.add_invoice(invoice_for(DateRange(start, end), "100", "50", variable_gross="40.00"))
    repo.close()


def test_year_summary_in_page_address_shows_summary_instead_of_tabs(app: AppTest) -> None:
    _home_with_invoices_of_2026()
    app.query_params["podsumowanie"] = "2026"

    app.run()

    assert not app.exception
    assert not app.tabs
    assert app.title[0].value == "Podsumowanie roku 2026"
    assert "**Dom**" in app.markdown[0].value
    assert [m.label for m in app.metric] == [
        "Pobrane z sieci",
        "Oddane do sieci",
        "Koszt roku",
        "Cena średnia kWh",
    ]
    assert app.metric[0].value == "1 000 kWh"
    captions = " ".join(c.value for c in app.caption)
    assert "brak danych z poprzedniego roku" in captions
    assert "Dane z Faktur do 31.10.2026" in " ".join(m.value for m in app.markdown)


def test_year_summary_has_energy_store_balance_of_the_year(app: AppTest) -> None:
    _home_with_invoices_of_2026()
    app.query_params["podsumowanie"] = "2026"

    app.run()

    assert not app.exception
    assert "Magazyn energii w roku" in [h.value for h in app.subheader]
    text = " ".join(m.value for m in app.markdown)
    assert "Stan na początku" in text and "stan na koniec" in text
    assert "Udział Sprzedawcy" in text
    assert "Szacunek od stanu na 31.10.2026" in text


def test_year_summary_first_page_has_lead_sentences_balance_and_cost_groups(app: AppTest) -> None:
    _home_with_invoices_of_2026()
    app.query_params["podsumowanie"] = "2026"

    app.run()

    assert not app.exception
    text = " ".join(m.value for m in app.markdown)
    assert "Pobraliście z sieci 1 000 kWh; brak danych z poprzedniego roku do porównania." in text
    assert "Saldo na koniec roku:" in text
    assert "Za co płacicie" in [h.value for h in app.subheader]
    groups = next(m.value for m in app.markdown if "| Grupa |" in m.value)
    assert "| Dystrybucja zmienna |" in groups
    assert "**Koszt roku**" in groups
    assert "Akcyza" not in groups


def test_year_summary_second_page_has_charts_month_table_and_sources(app: AppTest) -> None:
    _home_with_invoices_of_2026()
    app.query_params["podsumowanie"] = "2026"

    app.run()

    assert not app.exception
    assert len(app.get("plotly_chart")) == 3
    assert "Magazyn energii na koniec miesiąca" in [h.value for h in app.subheader]
    table = next(m.value for m in app.markdown if "| Miesiąc |" in m.value)
    assert "Oddane" in table
    assert "| październik | 100 kWh |" in table
    assert "| **Razem (10 mies.)** | **1 000 kWh** |" in table
    assert "Rok wcześniej" in table
    captions = " ".join(c.value for c in app.caption)
    assert "Faktury i Noty obciążeniowe użyte w podsumowaniu" in captions


def test_year_summary_without_net_metering_has_no_exported_energy_tile(app: AppTest) -> None:
    repo = SqliteRepository(database_path())
    repo.add_metering_point(replace(HOME, net_metering=False))
    for number in range(1, 13):
        start = date(2026, number, 1)
        end = date(2026, number, monthrange(2026, number)[1])
        repo.add_invoice(invoice_for(DateRange(start, end), "100", variable_gross="40.00"))
    repo.close()
    app.query_params["podsumowanie"] = "2026"

    app.run()

    assert not app.exception
    assert [m.label for m in app.metric] == ["Pobrane z sieci", "Koszt roku", "Cena średnia kWh"]
    assert "Magazynu energii" not in " ".join(c.value for c in app.caption)
    table = next(m.value for m in app.markdown if "| Miesiąc |" in m.value)
    assert "Oddane" not in table and "Magazynu" not in table
    assert "Energia pobrana z sieci miesięcznie" in [h.value for h in app.subheader]
    assert not any("Magazyn energii" in h.value for h in app.subheader)
    text = " ".join(m.value for m in app.markdown)
    assert "Koszt roku: 480,00 zł" in text
    assert "Magazyn energii pokrył" not in text
    assert len(app.get("plotly_chart")) == 2


def test_year_summary_button_shows_for_year_view_period_and_opens_the_summary(
    app: AppTest,
) -> None:
    _home_with_invoices_of_2026()
    app.query_params["okres"] = "2026-10"
    app.run()
    assert "Podsumowanie roku do druku" not in [b.label for b in app.button]

    app.query_params["okres"] = "2026"
    app.run()
    next(b for b in app.button if b.label == "Podsumowanie roku do druku").click().run()

    assert app.query_params["podsumowanie"] == "2026"
    assert app.title[0].value == "Podsumowanie roku 2026"


def test_back_from_year_summary_opens_overview_of_that_year(app: AppTest) -> None:
    _home_with_invoices_of_2026()
    app.query_params["okres"] = "2026-03"
    app.query_params["zakladka"] = "koszty"
    app.query_params["podsumowanie"] = "2026"
    app.run()

    next(b for b in app.button if b.label == "Wróć").click().run()

    assert "podsumowanie" not in app.query_params
    assert "zakladka" not in app.query_params
    assert app.query_params["okres"] == "2026"
    assert app.tabs[0].label == "Przegląd"


def test_year_without_data_in_page_address_says_so_and_offers_way_back(app: AppTest) -> None:
    _home_with_invoices_of_2026()
    app.query_params["podsumowanie"] = "2019"

    app.run()

    assert not app.exception
    assert "2019" in app.warning[0].value
    next(b for b in app.button if b.label == "Wróć").click().run()
    assert "podsumowanie" not in app.query_params
    assert app.tabs


def test_correcting_invoice_page_shows_amount_after_correction(app: AppTest) -> None:
    invoice = import_document(
        RawDocument.from_json(FIXTURES / "old_layout_correcting_standard.json")
    ).invoice
    assert invoice is not None
    repo = SqliteRepository(database_path())
    repo.add_metering_point(replace(HOME, ppe_number=invoice.header.ppe_number))
    repo.add_invoice(invoice)
    repo.close()
    app.query_params["faktura"] = invoice.number

    app.run()

    assert not app.exception
    due = app.metric[-1]
    assert (due.label, due.value) == ("Do zwrotu", "12,30 zł")
    first_columns = [str(v) for t in app.table for v in t.value.iloc[:, 0]]
    assert "Do zwrotu po korekcie" in first_columns


def test_data_page_from_sidebar_shows_timeline_and_invoice_list(app: AppTest) -> None:
    invoice = import_document(
        RawDocument.from_json(FIXTURES / "new_layout_net_metering_monthly.json")
    ).invoice
    assert invoice is not None
    repo = SqliteRepository(database_path())
    repo.add_metering_point(HOME)
    repo.add_invoice(invoice)
    repo.close()
    app.run()

    next(b for b in app.sidebar.button if b.label == "Dane").click().run()

    assert not app.exception
    assert app.title[0].value == "Dane: 🏠 Dom"
    assert list(app.dataframe[0].value["Okres"]) == ["01.10.2026 – 31.10.2026"]
    assert [b.label for b in app.button if b.label.startswith("Przebuduj")] == [
        "Przebuduj bazę z archiwum…"
    ]
    assert "Dane z eLicznika a Faktury" not in [h.value for h in app.subheader]


def test_back_from_invoice_opened_on_data_page_returns_to_data_page(app: AppTest) -> None:
    _home_with_invoices_of_2026()
    app.run()
    next(b for b in app.sidebar.button if b.label == "Dane").click().run()
    number = str(app.dataframe[0].value["Dokument"][0]).removeprefix("Faktura rozliczeniowa ")
    # Jak kliknięcie Faktury na stronie „Dane”: strona zostaje otwarta pod Fakturą.
    app.query_params["faktura"] = number
    app.run()
    assert number in app.title[0].value

    next(b for b in app.button if b.label == "Wróć").click().run()

    assert app.title[0].value.startswith("Dane")
    app.query_params["faktura"] = number
    app.run()
    next(b for b in app.button if b.label == "Pokaż ten okres w Przeglądzie").click().run()
    assert app.tabs


def test_overview_link_of_invoice_opened_from_year_summary_and_data_page(app: AppTest) -> None:
    _home_with_invoices_of_2026()
    app.query_params["podsumowanie"] = "2026"
    app.run()
    next(b for b in app.sidebar.button if b.label == "Dane").click().run()
    number = str(app.dataframe[0].value["Dokument"][0]).removeprefix("Faktura rozliczeniowa ")
    app.query_params["faktura"] = number
    app.run()

    next(b for b in app.button if b.label == "Pokaż ten okres w Przeglądzie").click().run()

    assert app.tabs
    assert "podsumowanie" not in app.query_params


def test_data_page_button_leaves_an_open_invoice(app: AppTest) -> None:
    _home_with_invoices_of_2026()
    app.query_params["faktura"] = "T/NIE/MA"
    app.run()

    next(b for b in app.sidebar.button if b.label == "Dane").click().run()

    assert app.title[0].value.startswith("Dane")
    assert "faktura" not in app.query_params


def test_day_by_day_before_first_day_of_data_asks_for_an_older_export(app: AppTest) -> None:
    repo = SqliteRepository(database_path())
    repo.add_metering_point(HOME)
    repo.add_hourly_readings(days(date(2026, 10, 1), date(2026, 10, 20)))
    repo.close()
    app.query_params["okres"] = "2026-05"
    app.query_params["zakladka"] = "dzien"

    app.run()

    texts = [i.value for i in app.info]
    assert any("zaczynają się 01.10.2026" in t for t in texts)
    assert not any("nowszy" in t for t in texts)


def test_data_page_with_hourly_profile_compares_it_with_invoices(app: AppTest) -> None:
    invoice = import_document(
        RawDocument.from_json(FIXTURES / "new_layout_net_metering_monthly.json")
    ).invoice
    assert invoice is not None
    repo = SqliteRepository(database_path())
    repo.add_metering_point(HOME)
    repo.add_invoice(invoice)
    repo.add_hourly_readings(days(date(2026, 10, 1), date(2026, 10, 20)))
    repo.close()
    app.run()

    next(b for b in app.sidebar.button if b.label == "Dane").click().run()

    assert not app.exception
    assert "Dane z eLicznika a Faktury" in [h.value for h in app.subheader]
    table = app.dataframe[-1].value
    assert list(table["Okres rozliczeniowy"]) == ["01.10.2026 – 31.10.2026"]
    assert list(table["Porównanie"]) == ["brakuje 11 dni w danych z eLicznika"]


def test_day_by_day_tab_reaches_days_after_the_last_invoice(app: AppTest) -> None:
    _home_with_october_invoice()
    repo = SqliteRepository(database_path())
    repo.add_hourly_readings(days(date(2026, 10, 1), date(2026, 11, 5)))
    repo.close()

    app.run()

    assert not app.exception
    # Widok na start bez zmian: ostatni miesiąc objęty Fakturami.
    assert app.query_params["okres"] == "2026-10"
    assert [t.label for t in app.tabs][-1] == "Dzień po dniu"
    day_by_day = app.tabs[3]
    assert [s.value for s in day_by_day.subheader] == [
        "Dzień po dniu: październik 2026",
        "Godzina po godzinie: 31.10.2026",
        "Typowa doba: październik 2026",
    ]
    assert "Zbilansowaniu godzinowym" in (day_by_day.subheader[0].help or "")

    next(b for b in app.button if b.label == "▶").click().run()

    assert not app.exception
    assert app.query_params["okres"] == "2026-11"
    assert [i.value for i in app.tabs[2].info] == ["Brak Faktur za listopad 2026."]
    assert app.tabs[3].subheader[1].value == "Godzina po godzinie: 05.11.2026"
    assert app.button(key="view_period_next").disabled


def test_clicked_day_with_daily_total_alone_shows_its_totals_and_a_note(app: AppTest) -> None:
    _home_with_october_invoice()
    repo = SqliteRepository(database_path())
    repo.add_hourly_readings(days(date(2026, 10, 1), date(2026, 10, 20)))
    repo.add_daily_totals(daily_totals(date(2026, 10, 21), date(2026, 10, 31), "12.5", "6"))
    repo.close()
    app.session_state["day_by_day_selected"] = date(2026, 10, 25)

    app.run()

    assert not app.exception
    day_by_day = app.tabs[3]
    assert [s.value for s in day_by_day.subheader] == [
        "Dzień po dniu: październik 2026",
        "Dzień: 25.10.2026",
        "Typowa doba: październik 2026",
    ]
    assert any(
        "Oddane do sieci: 6,0 kWh" in c.value and "Pobrane z sieci: 12,5 kWh" in c.value
        for c in day_by_day.caption
    )
    assert any("Brak godzin z tego dnia" in i.value for i in day_by_day.info)


def test_view_period_with_daily_totals_alone_has_no_typical_day(app: AppTest) -> None:
    _home_with_october_invoice()
    repo = SqliteRepository(database_path())
    repo.add_daily_totals(daily_totals(date(2026, 10, 1), date(2026, 10, 31)))
    repo.close()

    app.run()

    assert not app.exception
    day_by_day = app.tabs[3]
    assert [s.value for s in day_by_day.subheader] == [
        "Dzień po dniu: październik 2026",
        "Dzień: 31.10.2026",
        "Typowa doba: październik 2026",
    ]
    assert any("Typowa doba potrzebuje godzin" in i.value for i in day_by_day.info)


def _active_tab(app: AppTest) -> str:
    """Tytuł zakładki, którą strona otwiera (``default`` w ``st.tabs``)."""
    tab_containers = [node for node in app.main if getattr(node, "type", None) == "tab_container"]
    assert len(tab_containers) == 1
    index: int = tab_containers[0].proto.tab_container.default_tab_index
    label: str = app.tabs[index].label
    return label


def test_tab_from_page_address_opens_with_the_view_period(app: AppTest) -> None:
    _home_with_october_invoice()
    app.query_params["okres"] = "2026-10"
    app.query_params["zakladka"] = "koszty"

    app.run()

    assert not app.exception
    assert _active_tab(app) == "Koszty i Faktury"
    assert app.query_params["zakladka"] == "koszty"
    assert "**październik 2026**" in [m.value for m in app.markdown]


def test_hidden_or_unknown_tab_in_page_address_opens_overview(app: AppTest) -> None:
    # Bez Profilu godzinowego nie ma zakładki Dzień po dniu; Przegląd nie ma klucza w adresie.
    _home_with_october_invoice()
    for requested in ("dzien", "nie-ma-takiej", "przeglad"):
        app.query_params["zakladka"] = requested

        app.run()

        assert not app.exception
        assert _active_tab(app) == "Przegląd"
        assert "zakladka" not in app.query_params


def test_switching_metering_point_returns_to_overview(app: AppTest) -> None:
    _home_with_october_invoice()
    repo = SqliteRepository(database_path())
    repo.add_metering_point(
        replace(HOME, ppe_number="590000000000000002", name="Mieszkanie", slug="mieszkanie")
    )
    repo.close()
    app.query_params["zakladka"] = "koszty"
    app.run()

    next(b for b in app.sidebar.button if "Mieszkanie" in b.label).click().run()

    assert not app.exception
    assert "zakladka" not in app.query_params


def test_back_from_invoice_keeps_the_tab_and_overview_link_opens_overview(
    app: AppTest,
) -> None:
    _home_with_october_invoice()
    invoice_number = SqliteRepository(database_path()).list_invoices(HOME.ppe_number)[0].number
    app.query_params["zakladka"] = "koszty"
    app.query_params["faktura"] = invoice_number
    app.run()

    next(b for b in app.button if b.label == "Wróć").click().run()
    assert app.query_params["zakladka"] == "koszty"
    assert _active_tab(app) == "Koszty i Faktury"

    app.query_params["faktura"] = invoice_number
    app.run()
    next(b for b in app.button if b.label == "Pokaż ten okres w Przeglądzie").click().run()
    assert "zakladka" not in app.query_params
    assert _active_tab(app) == "Przegląd"


def test_rising_overpayment_shows_balance_chart_and_signal_on_balance_tile(app: AppTest) -> None:
    repo = SqliteRepository(database_path())
    repo.add_metering_point(HOME)
    for index, amount in enumerate(("100.00", "200.00", "300.00", "400.00")):
        month = 7 + index
        period = DateRange(date(2026, month, 1), date(2026, month, monthrange(2026, month)[1]))
        invoice = invoice_for(period, "150", "300", number=f"S/{index}", fixed_gross="40.00")
        invoice = replace(
            invoice,
            header=replace(invoice.header, issue_date=date(2026, month + 1, 5)),
            summary=replace(invoice.summary, account_balance=Decimal(amount)),
        )
        if index == 3:
            schedule = DateRange(date(2099, 1, 1), date(2099, 1, 31))
            invoice = replace(invoice, forecasts=(forecast("S/3/1", schedule, date(2099, 1, 15)),))
        repo.add_invoice(invoice)
    repo.close()

    app.run()

    assert not app.exception
    tiles = [h.proto.body for h in app.tabs[0].get("html") if "pv-facts" in h.proto.body]
    assert len(tiles) == 1 and "Nadpłata rośnie" in tiles[0] and "Wystarczy na ok." in tiles[0]
    costs = app.tabs[2]
    assert "Saldo w czasie" in [s.value for s in costs.subheader]


def _home_with_profile(first: date, last: date) -> None:
    _home_with_october_invoice()
    repo = SqliteRepository(database_path())
    repo.add_hourly_readings(days(first, last))
    repo.close()


def _home_with_profile_then_daily_totals(first: date, last_hourly: date, last: date) -> None:
    _home_with_profile(first, last_hourly)
    repo = SqliteRepository(database_path())
    repo.add_daily_totals(daily_totals(last_hourly + timedelta(days=1), last))
    repo.close()


def test_overdue_elicznik_data_remind_about_a_new_export_in_overview_and_day_by_day(
    app: AppTest, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Dzień po progu Zaległych danych z eLicznika, licząc od ostatniego dnia z Sumą dzienną.
    monkeypatch.setenv(TODAY_ENV, str(date(2026, 11, 1) + timedelta(ELICZNIK_OVERDUE_DAYS + 1)))
    _home_with_profile_then_daily_totals(date(2026, 9, 22), date(2026, 10, 20), date(2026, 11, 1))
    app.query_params["okres"] = "caly"

    app.run()

    assert not app.exception
    overview = app.tabs[0]
    reminder = [h.proto.body for h in overview.get("html") if "eLicznika" in h.proto.body]
    assert len(reminder) == 1 and "kończą się 01.11.2026" in reminder[0]
    assert "Eksport eLicznika" in reminder[0]
    assert any("kończą się 01.11.2026" in w.value for w in app.tabs[3].warning)

    app.button(key="elicznik_import").click().run()

    assert not app.exception
    assert "Wgraj pliki" in [t.value for t in app.title]


def test_elicznik_data_on_the_overdue_threshold_show_no_reminder(
    app: AppTest, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Dokładnie próg dni od ostatniego pełnego dnia to jeszcze nie Zaległe dane z eLicznika.
    monkeypatch.setenv(TODAY_ENV, str(date(2026, 11, 1) + timedelta(ELICZNIK_OVERDUE_DAYS)))
    _home_with_profile(date(2026, 9, 22), date(2026, 11, 1))
    app.query_params["okres"] = "caly"

    app.run()

    assert not app.exception
    assert not [h for h in app.tabs[0].get("html") if "eLicznika" in h.proto.body]
    assert not app.tabs[3].warning


def test_missing_invoice_is_shown_in_overview_with_import_button(
    app: AppTest, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Po październikowej Fakturze listopadowa zwykle przychodzi do ok. 14 grudnia.
    monkeypatch.setenv(TODAY_ENV, "2026-12-15")
    _home_with_october_invoice()

    app.run()

    assert not app.exception
    status = [h.proto.body for h in app.tabs[0].get("html") if "Brakuje Faktury" in h.proto.body]
    assert len(status) == 1 and "14.12.2026" in status[0]

    app.button(key="status_import").click().run()

    assert not app.exception
    assert "Wgraj pliki" in [t.value for t in app.title]


def test_invoice_expected_on_the_day_it_usually_arrives_is_not_missing(
    app: AppTest, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(TODAY_ENV, "2026-12-14")
    _home_with_october_invoice()

    app.run()

    assert not app.exception
    bodies = [h.proto.body for h in app.tabs[0].get("html")]
    assert not [b for b in bodies if "Brakuje Faktury" in b]
    assert any("Faktury są aktualne" in b for b in bodies)


def test_invoice_saved_to_import_folder_is_imported_when_page_opens(
    app: AppTest, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Bez syntetycznego PDF-a: plik w folderze to zrzut wierszy, czytany zamiast PDF-a.
    monkeypatch.setattr(
        "pv_app.app.batch_import.import_file",
        lambda content, name: import_document(RawDocument.loads(content.read()), name),
    )
    repo = SqliteRepository(database_path())
    repo.add_metering_point(HOME)
    repo.close()
    folder = import_folder_dir()
    folder.mkdir()
    invoice = folder / "faktura.pdf"
    invoice.write_bytes((FIXTURES / "new_layout_net_metering_monthly.json").read_bytes())
    os.utime(invoice, (time.time() - 60,) * 2)

    app.run()

    assert not app.exception
    assert [s.value for s in app.success] == ["Z Folderu do importu: zaimportowano 1 plik."]
    assert list(app.tabs[2].dataframe[0].value["Okres"]) == ["01.10.2026 – 31.10.2026"]
    assert [p.name for p in folder.iterdir() if p.is_file()] == []
    assert {"Otwórz folder do importu", "Sprawdź folder"} <= {b.label for b in app.sidebar.button}


def test_welcome_screen_creates_empty_import_folder(app: AppTest) -> None:
    app.run()

    assert not app.exception
    assert (import_folder_dir() / "Odrzucone").is_dir()
    assert [b.label for b in app.button] == ["Dodaj punkt poboru"]


def test_check_folder_button_says_when_there_are_no_new_files(app: AppTest) -> None:
    repo = SqliteRepository(database_path())
    repo.add_metering_point(HOME)
    repo.close()
    app.run()

    next(b for b in app.sidebar.button if b.label == "Sprawdź folder").click().run()

    assert not app.exception
    assert app.info[0].value == "W Folderze do importu nie ma nowych plików."


def test_elicznik_export_waiting_in_import_folder_is_imported_on_import_page(
    app: AppTest,
) -> None:
    # Dwa PPE bez danych z eLicznika: aplikacja nie wie, czyj to eksport.
    flat = replace(HOME, ppe_number="590000000000000002", name="Mieszkanie", slug="mieszkanie")
    repo = SqliteRepository(database_path())
    repo.add_metering_point(HOME)
    repo.add_metering_point(flat)
    repo.close()
    folder = import_folder_dir()
    folder.mkdir()
    export = folder / "Dane.csv"
    export.write_bytes((FIXTURES / "elicznik_hourly.csv").read_bytes())
    os.utime(export, (time.time() - 60,) * 2)

    app.run()

    assert not app.exception
    assert export.exists()
    assert "Eksport eLicznika" in app.warning[0].value
    next(b for b in app.sidebar.button if b.label == "Sprawdź folder").click().run()
    assert "poza plikami, o które aplikacja pyta" in app.info[0].value
    next(b for b in app.button if b.label == "Wybierz punkt poboru").click().run()

    assert app.title[0].value == "Wgraj pliki"
    assert app.subheader[0].value == "Czeka w Folderze do importu"
    (choice,) = app.selectbox
    assert choice.label == "Punkt poboru dla Dane.csv"
    assert choice.options == ["Dom", "Mieszkanie"]
    choice.set_value(flat.ppe_number).run()
    next(b for b in app.button if b.label == "Importuj").click().run()

    assert not app.exception
    assert not export.exists()
    assert not [s for s in app.subheader if s.value == "Czeka w Folderze do importu"]
    assert [s.value for s in app.success] == [
        "**Dane.csv**: Eksport eLicznika 24.10.2026–25.10.2026 do punktu poboru Mieszkanie "
        "(nowe godziny: 49)"
    ]
    assert not app.warning
    repo = SqliteRepository(database_path())
    assert len(repo.list_hourly_readings(flat.ppe_number)) == 49
    repo.close()


def _invoice_of_new_metering_point_in_import_folder(monkeypatch: pytest.MonkeyPatch) -> Path:
    """Faktura PPE, którego nie ma w aplikacji, zapisana do Folderu do importu."""
    monkeypatch.setattr(
        "pv_app.app.batch_import.import_file",
        lambda content, name: import_document(RawDocument.loads(content.read()), name),
    )
    folder = import_folder_dir()
    folder.mkdir()
    invoice = folder / "nowy.pdf"
    invoice.write_bytes((FIXTURES / "new_layout_standard_half_year.json").read_bytes())
    os.utime(invoice, (time.time() - 60,) * 2)
    return invoice


def _new_metering_point_offer(app: AppTest) -> str:
    return next(i.value for i in app.info if "nowego punktu poboru" in i.value)


def test_invoice_of_new_metering_point_in_import_folder_leads_to_wizard(
    app: AppTest, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = SqliteRepository(database_path())
    repo.add_metering_point(HOME)
    repo.close()
    invoice = _invoice_of_new_metering_point_in_import_folder(monkeypatch)

    app.run()

    assert not app.exception
    assert invoice.exists()
    offer = _new_metering_point_offer(app)
    assert offer.startswith("W Folderze do importu jest Faktura z nowego punktu poboru (")
    assert offer.endswith("). Dodać go?")
    next(b for b in app.button if b.label == "Dodaj ten punkt poboru").click().run()

    assert app.title[0].value == "Dodaj punkt poboru"
    assert app.subheader[0].value == "Czy to ten punkt poboru?"
    app.text_input[0].set_value("Mieszkanie")
    next(b for b in app.button if b.label == "Zapisz punkt poboru").click().run()

    assert not app.exception
    assert app.title[0].value.endswith("Mieszkanie")
    assert app.success[0].value.startswith("Dodano punkt poboru Mieszkanie.")
    assert not [i for i in app.info if "nowego punktu poboru" in i.value]
    assert [p.name for p in import_folder_dir().iterdir() if p.is_file()] == []
    repo = SqliteRepository(database_path())
    assert [p.name for p in repo.list_metering_points()] == ["Dom", "Mieszkanie"]
    repo.close()


def test_cancelled_wizard_leaves_invoice_in_import_folder_and_asks_again(
    app: AppTest, monkeypatch: pytest.MonkeyPatch
) -> None:
    invoice = _invoice_of_new_metering_point_in_import_folder(monkeypatch)

    app.run()

    assert not app.exception
    assert app.title[0].value == "Witaj!"
    assert _new_metering_point_offer(app)
    next(b for b in app.button if b.label == "Dodaj ten punkt poboru").click().run()
    assert app.subheader[0].value == "Czy to ten punkt poboru?"
    next(b for b in app.button if b.label == "Anuluj").click().run()

    assert not app.exception
    assert app.title[0].value == "Witaj!"
    assert _new_metering_point_offer(app)
    assert invoice.exists()


def test_data_page_lists_recent_imports_from_import_folder(
    app: AppTest, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        "pv_app.app.batch_import.import_file",
        lambda content, name: import_document(RawDocument.loads(content.read()), name),
    )
    repo = SqliteRepository(database_path())
    repo.add_metering_point(HOME)
    repo.close()
    folder = import_folder_dir()
    folder.mkdir()
    monthly = (FIXTURES / "new_layout_net_metering_monthly.json").read_text(encoding="utf-8")
    for name, text in (
        ("faktura.pdf", monthly),
        ("zepsuta.pdf", monthly.replace("Razem (3-4) 0,00", "Razem (3-4) 5,00")),
    ):
        (folder / name).write_text(text, encoding="utf-8")
        os.utime(folder / name, (time.time() - 60,) * 2)
    app.run()

    next(b for b in app.sidebar.button if b.label == "Dane").click().run()

    assert not app.exception
    assert "Ostatnie importy z folderu" in [h.value for h in app.subheader]
    table = app.dataframe[-1].value
    assert list(table["Plik"]) == ["zepsuta.pdf", "faktura.pdf"]
    assert list(table["Wynik"]) == ["❌ odrzucony", "✅ zaimportowany"]
    assert list(table["Punkt poboru"]) == ["", "🏠 Dom"]
    assert table["Dokument"].iloc[1] == "Faktura rozliczeniowa T/K1/BN000001/0004/26"
    assert table["Szczegóły"].iloc[0].endswith("Plik leży w podfolderze Odrzucone.")
