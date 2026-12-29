"""Ładowania w Repository: każdy adapter zachowuje się tak samo."""

import sqlite3
from collections.abc import Iterator
from dataclasses import replace
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path

import pytest

from pv_app.domain.charging import ChargingSession, TimeAndPower
from pv_app.domain.metering_point import MeteringPoint, SiteIcon
from pv_app.storage.in_memory import InMemoryRepository
from pv_app.storage.repository import Repository
from pv_app.storage.sqlite import SqliteRepository

HOME = MeteringPoint(
    ppe_number="590000000000000001",
    name="Dom",
    slug="dom",
    icon=SiteIcon.HOUSE,
    charges_car=True,
    address="UL. PRZYKŁADOWA 1, 00-001 TESTOWO",
    net_metering=True,
)
OTHER_PPE = "590000000000000002"

METERED = ChargingSession(
    id="a1",
    ppe_number=HOME.ppe_number,
    day=date(2026, 11, 10),
    energy_kwh=Decimal("8.45"),
    changed_at=datetime(2026, 11, 11, 7, 30, 5, 123456, tzinfo=UTC),
    odometer_km=12345,
    note="po trasie",
)
ESTIMATED = ChargingSession(
    id="b2",
    ppe_number=HOME.ppe_number,
    day=date(2026, 11, 3),
    energy_kwh=Decimal("10.350"),
    changed_at=datetime(2026, 11, 3, 20, 0, tzinfo=UTC),
    estimated_from=TimeAndPower(minutes=270, power_kw=Decimal("2.30")),
)


@pytest.fixture(params=["in_memory", "sqlite"])
def repository(request: pytest.FixtureRequest, tmp_path: Path) -> Iterator[Repository]:
    if request.param == "in_memory":
        yield InMemoryRepository()
    else:
        repo = SqliteRepository(tmp_path / "pv.sqlite3")
        yield repo
        repo.close()


def test_charging_sessions_come_back_whole_per_metering_point_from_the_oldest_day(
    repository: Repository,
) -> None:
    elsewhere = replace(METERED, id="c3", ppe_number=OTHER_PPE)
    for session in (METERED, ESTIMATED, elsewhere):
        repository.add_charging_session(session)

    assert repository.list_charging_sessions(HOME.ppe_number) == [ESTIMATED, METERED]
    assert repository.list_charging_sessions(OTHER_PPE) == [elsewhere]


def test_sessions_of_one_day_keep_the_order_they_were_added_also_after_a_change(
    repository: Repository,
) -> None:
    second = replace(METERED, id="0")
    repository.add_charging_session(METERED)
    repository.add_charging_session(second)

    changed = replace(METERED, energy_kwh=Decimal("9"))
    repository.update_charging_session(changed)

    assert repository.list_charging_sessions(HOME.ppe_number) == [changed, second]


def test_changed_session_replaces_the_one_with_the_same_id(repository: Repository) -> None:
    repository.add_charging_session(METERED)
    repository.add_charging_session(ESTIMATED)
    changed = replace(
        ESTIMATED,
        day=date(2026, 11, 20),
        energy_kwh=Decimal("7.1"),
        estimated_from=None,
        odometer_km=12400,
        note="odczyt z licznika",
        changed_at=datetime(2026, 11, 21, 8, 0, tzinfo=UTC),
    )

    repository.update_charging_session(changed)

    assert repository.list_charging_sessions(HOME.ppe_number) == [METERED, changed]


def test_deleted_session_is_gone_and_the_others_stay(repository: Repository) -> None:
    repository.add_charging_session(METERED)
    repository.add_charging_session(ESTIMATED)

    repository.delete_charging_session(METERED.id)

    assert repository.list_charging_sessions(HOME.ppe_number) == [ESTIMATED]


def test_clearing_documents_keeps_charging_sessions(repository: Repository) -> None:
    repository.add_charging_session(METERED)

    repository.clear_documents()

    assert repository.list_charging_sessions(HOME.ppe_number) == [METERED]


def test_deleted_metering_point_takes_its_charging_sessions(repository: Repository) -> None:
    elsewhere = replace(METERED, id="c3", ppe_number=OTHER_PPE)
    repository.add_metering_point(HOME)
    repository.add_charging_session(METERED)
    repository.add_charging_session(elsewhere)

    repository.delete_metering_point(HOME.ppe_number)

    assert repository.list_charging_sessions(HOME.ppe_number) == []
    assert repository.list_charging_sessions(OTHER_PPE) == [elsewhere]


def test_database_from_before_charging_sessions_gets_them_and_keeps_its_data(
    tmp_path: Path,
) -> None:
    path = tmp_path / "old.sqlite3"
    repo = SqliteRepository(path)
    repo.add_metering_point(HOME)
    repo.close()
    old = sqlite3.connect(path)
    with old:
        old.execute("DROP TABLE charging_session")
        old.execute("PRAGMA user_version = 8")
    old.close()

    repo = SqliteRepository(path)
    repo.add_charging_session(METERED)
    repo.close()

    repo = SqliteRepository(path)
    assert repo.list_metering_points() == [HOME]
    assert repo.list_charging_sessions(HOME.ppe_number) == [METERED]
    repo.close()
