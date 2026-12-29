"""Przycisk „Wróć do widoku głównego” na górze widoków, które zastępują widok główny."""

from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from pv_app.app.import_page import IMPORT_SUMMARY, IMPORTING, NEW_METERING_POINT
from pv_app.app.settings import database_path
from pv_app.storage.sqlite import SqliteRepository
from test_batch_import import MONTHLY, read_fixture, upload
from test_metering_point_settings import HOME, _save, _waiting_for_flat

HOME_BUTTON = "Wróć do widoku głównego"


def _click(app: AppTest, label: str) -> None:
    next(b for b in app.button if b.label == label).click().run()


def _labels(app: AppTest) -> list[str]:
    return [b.label for b in app.main.button]


def _assert_main_view(app: AppTest) -> None:
    assert not app.exception
    assert "Dom" in app.title[0].value
    assert app.tabs
    assert HOME_BUTTON not in _labels(app)
    assert not {"faktura", "podsumowanie", "zakladka"} & set(app.query_params)


def test_main_view_has_no_home_button(app: AppTest) -> None:
    _save(HOME)

    app.run()

    _assert_main_view(app)


@pytest.mark.parametrize("page", ["Wgraj pliki", "Dane", "Ustawienia", "Dodaj punkt poboru"])
def test_home_button_leads_back_from_pages_of_the_sidebar(app: AppTest, page: str) -> None:
    _save(HOME)
    app.run()
    _click(app, page)
    assert app.title[0].value.startswith(page)
    assert _labels(app)[0] == HOME_BUTTON

    _click(app, HOME_BUTTON)

    _assert_main_view(app)


@pytest.mark.parametrize("known", [True, False])
def test_home_button_on_invoice_opens_overview_and_keeps_view_period(
    app: AppTest, known: bool
) -> None:
    invoice = read_fixture(upload(MONTHLY)).invoice
    assert invoice is not None
    _save(HOME)
    repo = SqliteRepository(database_path())
    repo.add_invoice(invoice)
    repo.close()
    app.query_params["okres"] = "2026"
    app.query_params["zakladka"] = "koszty"
    app.query_params["faktura"] = invoice.number if known else "T/NIE/MA"
    app.run()
    assert _labels(app)[0] == HOME_BUTTON

    _click(app, HOME_BUTTON)

    _assert_main_view(app)
    assert app.query_params["okres"] == "2026"


def test_home_button_leads_back_from_year_summary(app: AppTest) -> None:
    _save(HOME)
    app.query_params["podsumowanie"] = "2026"
    app.run()

    _click(app, HOME_BUTTON)

    _assert_main_view(app)


def test_home_button_leads_from_first_wizard_to_welcome_screen(app: AppTest) -> None:
    app.run()
    _click(app, "Dodaj punkt poboru")

    _click(app, HOME_BUTTON)

    assert not app.exception
    assert app.title[0].value == "Witaj!"


def test_home_button_in_naming_step_asks_before_dropping_waiting_invoices(
    app: AppTest, tmp_path: Path
) -> None:
    _save(HOME)
    summary = _waiting_for_flat(tmp_path)
    app.session_state[IMPORTING] = True
    app.session_state[IMPORT_SUMMARY] = summary
    app.session_state[NEW_METERING_POINT] = summary.new_metering_points[0]
    app.run()

    _click(app, HOME_BUTTON)

    assert app.title[0].value == "Wgraj pliki"
    assert "plików do ponownego wgrania: 1" in app.warning[0].value
    _click(app, "Wyjdź bez dodawania punktu poboru")
    _assert_main_view(app)
