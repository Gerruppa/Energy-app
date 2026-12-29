"""Zakładka Auto w powłoce: dodanie, poprawienie i usunięcie Ładowania oraz lista."""

from dataclasses import replace
from datetime import UTC, date
from decimal import Decimal

import pytest
from streamlit.testing.v1 import AppTest

from factories import invoice_for
from pv_app.app.settings import database_path
from pv_app.domain.charging import ChargingSession, TimeAndPower
from pv_app.domain.invoice import DateRange
from pv_app.domain.view_period import ViewPeriod
from pv_app.features.base import Filters, view_extent
from pv_app.features.car.analysis import charging_log
from pv_app.features.car.page import FORM
from pv_app.storage.in_memory import InMemoryRepository
from pv_app.storage.sqlite import SqliteRepository
from test_charging_repository import ESTIMATED, HOME, METERED


def _save(*sessions: ChargingSession) -> None:
    repo = SqliteRepository(database_path())
    repo.add_metering_point(HOME)
    for session in sessions:
        repo.add_charging_session(session)
    repo.close()


def _sessions() -> list[ChargingSession]:
    repo = SqliteRepository(database_path())
    sessions = repo.list_charging_sessions(HOME.ppe_number)
    repo.close()
    return sessions


def _open(app: AppTest) -> None:
    app.query_params["zakladka"] = "auto"
    app.run()


def _click(app: AppTest, label: str) -> None:
    next(b for b in app.button if b.label == label).click().run()
    assert not app.exception


def _edit(app: AppTest, session: ChargingSession) -> None:
    """Jak kliknięcie wiersza listy (AppTest nie umie kliknąć w tabelę)."""
    app.session_state[FORM] = (session.ppe_number, session.id)
    app.run()


def _table(app: AppTest) -> dict[str, list[str]]:
    table = app.tabs[-1].dataframe[0].value
    return {str(column): list(table[column]) for column in table.columns}


def test_session_with_meter_reading_is_added_and_listed(app: AppTest) -> None:
    _save()
    _open(app)
    assert app.tabs[-1].label == "Auto"

    _click(app, "Dodaj Ładowanie")
    assert app.date_input[0].value == date(2026, 11, 20)
    app.number_input(key="charging_energy_dom_new").set_value(8.45)
    app.number_input(key="charging_odometer_dom_new").set_value(12345)
    app.text_input(key="charging_note_dom_new").set_value(" po trasie ")
    _click(app, "Zapisz")

    [saved] = _sessions()
    assert saved.day == date(2026, 11, 20)
    assert saved.energy_kwh == Decimal("8.45")
    assert saved.estimated_from is None
    assert (saved.odometer_km, saved.note) == (12345, "po trasie")
    assert saved.changed_at.tzinfo is UTC
    assert app.success[0].value == "Zapisano Ładowanie z 20.11.2026."
    assert _table(app) == {
        "Data": ["20.11.2026"],
        "Energia ładowania": ["8,45 kWh"],
        "Skąd kWh": ["licznik przy gniazdku"],
        "Stan licznika auta": ["12 345 km"],
        "Notatka": ["po trasie"],
    }


def test_session_with_time_and_power_is_marked_as_an_estimate(app: AppTest) -> None:
    _save()
    _open(app)
    _click(app, "Dodaj Ładowanie")

    app.radio(key="charging_method_dom_new").set_value("Czas i moc (szacunek)").run()
    app.number_input(key="charging_hours_dom_new").set_value(4)
    app.number_input(key="charging_minutes_dom_new").set_value(30)
    app.number_input(key="charging_power_dom_new").set_value(2.3)
    _click(app, "Zapisz")

    [saved] = _sessions()
    assert saved.energy_kwh == Decimal("10.35")
    assert saved.estimated_from == TimeAndPower(270, Decimal("2.3"))
    table = _table(app)
    assert table["Energia ładowania"] == ["≈ 10,35 kWh"]
    assert table["Skąd kWh"] == ["szacunek: 4 h 30 min × 2,3 kW"]


def test_form_starts_with_the_last_entered_power(app: AppTest) -> None:
    _save(METERED, ESTIMATED)
    _open(app)
    _click(app, "Dodaj Ładowanie")

    app.radio(key="charging_method_dom_new").set_value("Czas i moc (szacunek)").run()

    assert app.number_input(key="charging_power_dom_new").value == 2.3


def test_session_is_corrected_under_the_same_id(app: AppTest) -> None:
    _save(METERED, ESTIMATED)
    _open(app)
    _edit(app, ESTIMATED)
    assert app.date_input[0].value == ESTIMATED.day
    assert app.number_input(key="charging_hours_dom_b2").value == 4
    assert app.number_input(key="charging_minutes_dom_b2").value == 30

    app.number_input(key="charging_hours_dom_b2").set_value(2)
    app.date_input[0].set_value(date(2026, 11, 4))
    _click(app, "Zapisz")

    changed, untouched = _sessions()
    assert untouched == METERED
    assert changed.id == ESTIMATED.id
    assert changed.day == date(2026, 11, 4)
    assert changed.energy_kwh == Decimal("5.75")
    assert changed.changed_at > ESTIMATED.changed_at
    assert "Zapisz" not in [b.label for b in app.button]


def test_estimate_changed_to_a_meter_reading_needs_the_reading(app: AppTest) -> None:
    _save(ESTIMATED)
    _open(app)
    _edit(app, ESTIMATED)

    app.radio(key="charging_method_dom_b2").set_value("Licznik przy gniazdku").run()
    assert app.number_input(key="charging_energy_dom_b2").value is None
    _click(app, "Zapisz")

    assert [e.value for e in app.error] == ["Energia ładowania musi być większa od zera."]
    assert _sessions() == [ESTIMATED]


def test_session_is_deleted_only_after_confirmation(app: AppTest) -> None:
    _save(METERED, ESTIMATED)
    _open(app)
    _edit(app, METERED)

    _click(app, "Usuń Ładowanie…")
    assert len(_sessions()) == 2
    assert "Na pewno usunąć Ładowanie z 10.11.2026" in app.warning[0].value
    _click(app, "Tak, usuń")

    assert _sessions() == [ESTIMATED]
    assert app.success[0].value == "Usunięto Ładowanie z 10.11.2026."
    assert _table(app)["Data"] == ["03.11.2026"]


def test_wrong_values_are_rejected_and_the_form_stays_open(app: AppTest) -> None:
    _save()
    _open(app)
    _click(app, "Dodaj Ładowanie")

    _click(app, "Zapisz")
    assert [e.value for e in app.error] == ["Energia ładowania musi być większa od zera."]

    app.number_input(key="charging_energy_dom_new").set_value(5.0)
    app.date_input[0].set_value(date(2026, 11, 21))
    _click(app, "Zapisz")
    assert [e.value for e in app.error] == ["Data Ładowania nie może być z przyszłości."]

    app.date_input[0].set_value(None)
    _click(app, "Zapisz")
    assert [e.value for e in app.error] == ["Podaj datę Ładowania."]

    app.date_input[0].set_value(date(2026, 11, 20))
    app.radio(key="charging_method_dom_new").set_value("Czas i moc (szacunek)").run()
    _click(app, "Zapisz")
    assert [e.value for e in app.error] == [
        "Czas musi być większy od zera.",
        "Moc musi być większa od zera.",
    ]
    assert _sessions() == []


def test_lower_odometer_is_saved_with_a_warning(app: AppTest) -> None:
    _save(METERED)
    _open(app)
    _click(app, "Dodaj Ładowanie")

    app.number_input(key="charging_energy_dom_new").set_value(5.0)
    app.number_input(key="charging_odometer_dom_new").set_value(12000)
    _click(app, "Zapisz")

    assert len(_sessions()) == 2
    assert app.warning[0].value.startswith("Stan licznika auta 12 000 km jest mniejszy")


def test_session_saved_outside_the_view_period_can_be_shown(app: AppTest) -> None:
    _save()
    repo = SqliteRepository(database_path())
    repo.add_invoice(invoice_for(DateRange(date(2026, 10, 1), date(2026, 10, 31)), "100"))
    repo.close()
    _open(app)
    assert app.query_params["okres"] == "2026-10"
    _click(app, "Dodaj Ładowanie")
    app.number_input(key="charging_energy_dom_new").set_value(5.0)
    _click(app, "Zapisz")
    assert not app.tabs[-1].dataframe

    _click(app, "Pokaż listopad 2026")

    assert app.query_params["okres"] == "2026-11"
    assert _table(app)["Data"] == ["20.11.2026"]


def test_cancelled_form_saves_nothing(app: AppTest) -> None:
    _save()
    _open(app)
    _click(app, "Dodaj Ładowanie")
    app.number_input(key="charging_energy_dom_new").set_value(5.0)

    _click(app, "Anuluj")

    assert _sessions() == []
    assert "Dodaj Ładowanie" in [b.label for b in app.button]


def test_without_car_charging_there_is_no_tab_and_no_later_view_periods(app: AppTest) -> None:
    repo = SqliteRepository(database_path())
    repo.add_metering_point(replace(HOME, charges_car=False, net_metering=False))
    repo.add_invoice(invoice_for(DateRange(date(2026, 10, 1), date(2026, 10, 31)), "100"))
    repo.add_charging_session(METERED)
    repo.close()

    app.run()

    assert not app.exception
    assert [t.label for t in app.tabs] == ["Przegląd", "Koszty i Faktury"]
    assert app.button(key="view_period_next").disabled


def test_log_lists_sessions_of_the_view_period_from_the_newest() -> None:
    repository = InMemoryRepository()
    december = replace(METERED, id="c3", day=date(2026, 12, 1))
    for session in (december, ESTIMATED, METERED):
        repository.add_charging_session(session)

    def log(query: str) -> list[ChargingSession]:
        period = ViewPeriod.from_query(query)
        assert period is not None
        return charging_log(repository, Filters(HOME.ppe_number, period))

    assert log("2026-11") == [METERED, ESTIMATED]
    assert log("caly") == [december, METERED, ESTIMATED]
    assert log("2025") == []


@pytest.mark.parametrize(("charges_car", "end"), [(True, 10), (False, 3)])
def test_view_extent_reaches_charging_sessions_only_when_the_car_charges_here(
    charges_car: bool, end: int
) -> None:
    repository = InMemoryRepository()
    repository.add_invoice(invoice_for(DateRange(date(2026, 10, 1), date(2026, 11, 3)), "100"))
    repository.add_charging_session(METERED)

    assert view_extent(repository, replace(HOME, charges_car=charges_car)) == DateRange(
        date(2026, 10, 1), date(2026, 11, end)
    )
