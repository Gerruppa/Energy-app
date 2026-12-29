"""Ładowanie: energia z czasu i mocy, walidacja wpisu, stan licznika auta."""

from dataclasses import replace
from datetime import UTC, date, datetime
from decimal import Decimal

import pytest

from pv_app.domain.charging import (
    ChargingSession,
    TimeAndPower,
    charging_errors,
    last_power_kw,
    odometer_warning,
)

TODAY = date(2026, 11, 20)
SESSION = ChargingSession(
    id="a1",
    ppe_number="590000000000000001",
    day=date(2026, 11, 10),
    energy_kwh=Decimal("8.4"),
    changed_at=datetime(2026, 11, 10, 20, 0, tzinfo=UTC),
)


def test_energy_from_time_and_power_is_rounded_to_a_watt_hour() -> None:
    assert TimeAndPower(270, Decimal("2.3")).energy_kwh == Decimal("10.350")
    assert TimeAndPower(20, Decimal("2.3")).energy_kwh == Decimal("0.767")


def test_correct_session_also_from_today_has_no_errors() -> None:
    assert charging_errors(SESSION, TODAY) == []
    assert charging_errors(replace(SESSION, day=TODAY), TODAY) == []


@pytest.mark.parametrize(
    ("changes", "error"),
    [
        ({"energy_kwh": Decimal(0)}, "Energia ładowania musi być większa od zera."),
        ({"day": date(2026, 11, 21)}, "Data Ładowania nie może być z przyszłości."),
        ({"estimated_from": TimeAndPower(0, Decimal(2))}, "Czas musi być większy od zera."),
        ({"estimated_from": TimeAndPower(60, Decimal(0))}, "Moc musi być większa od zera."),
    ],
)
def test_wrong_session_is_rejected_with_a_reason(changes: dict[str, object], error: str) -> None:
    assert charging_errors(replace(SESSION, **changes), TODAY) == [error]  # type: ignore[arg-type]


def test_estimate_without_time_and_power_names_both_and_not_the_energy() -> None:
    empty = TimeAndPower(0, Decimal(0))
    session = replace(SESSION, energy_kwh=empty.energy_kwh, estimated_from=empty)

    assert charging_errors(session, TODAY) == [
        "Czas musi być większy od zera.",
        "Moc musi być większa od zera.",
    ]


def test_odometer_lower_than_in_an_earlier_session_gives_a_warning() -> None:
    earlier = replace(SESSION, id="b2", day=date(2026, 11, 1), odometer_km=12000)
    highest = replace(SESSION, id="c3", day=date(2026, 11, 5), odometer_km=12500)
    later = replace(SESSION, id="d4", day=date(2026, 11, 15), odometer_km=99000)
    others = [earlier, highest, later]

    warning = odometer_warning(replace(SESSION, odometer_km=12400), others)

    assert warning is not None
    assert "12 400 km" in warning
    assert "12 500 km" in warning
    assert "05.11.2026" in warning
    assert odometer_warning(replace(SESSION, odometer_km=12500), others) is None
    assert odometer_warning(SESSION, others) is None
    assert odometer_warning(replace(SESSION, odometer_km=1), []) is None


def test_session_is_not_compared_with_its_own_previous_version() -> None:
    before = replace(SESSION, day=date(2026, 11, 1), odometer_km=12500)

    assert odometer_warning(replace(SESSION, odometer_km=12400), [before]) is None


def test_last_power_comes_from_the_most_recently_entered_estimate() -> None:
    older_entry = replace(
        SESSION, id="b2", day=TODAY, estimated_from=TimeAndPower(60, Decimal("7.4"))
    )
    newer_entry = replace(
        SESSION,
        id="c3",
        day=date(2026, 11, 1),
        changed_at=datetime(2026, 11, 12, 9, 0, tzinfo=UTC),
        estimated_from=TimeAndPower(60, Decimal("2.3")),
    )
    metered = replace(SESSION, changed_at=datetime(2026, 11, 13, 9, 0, tzinfo=UTC))

    assert last_power_kw([older_entry, newer_entry, metered]) == Decimal("2.3")
    assert last_power_kw([metered]) is None
