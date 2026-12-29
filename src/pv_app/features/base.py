from dataclasses import dataclass
from datetime import date
from typing import Protocol

from pv_app.domain.invoice import DateRange
from pv_app.domain.metering_point import MeteringPoint
from pv_app.domain.view_period import ViewPeriod
from pv_app.features.visibility import shows_car
from pv_app.storage.repository import Repository


@dataclass(frozen=True)
class Filters:
    """Co oglądamy: jeden PPE w jednym Okresie widoku."""

    ppe_number: str
    view_period: ViewPeriod


@dataclass(frozen=True)
class FeatureContext:
    repository: Repository
    metering_point: MeteringPoint
    view_period: ViewPeriod
    today: date
    """„Dziś” aplikacji z ``app/settings.today()``; zakładki nie wołają ``date.today()``."""

    @property
    def filters(self) -> Filters:
        return Filters(self.metering_point.ppe_number, self.view_period)


class Feature(Protocol):
    """Zakładka dashboardu; rejestrowana w ``features/__init__.py``."""

    id: str
    """Stały identyfikator w adresie strony (``&zakladka=…``), po polsku bez znaków
    diakrytycznych; nie zmienia się razem z ``title``."""
    title: str
    order: int

    def is_available(self, repository: Repository, metering_point: MeteringPoint) -> bool:
        """Czy zakładka pojawia się dla PPE; reguły w ``features/visibility.py``."""
        ...

    def render(self, context: FeatureContext) -> None: ...


def invoice_extent(repository: Repository, ppe_number: str) -> DateRange | None:
    """Od początku pierwszego do końca ostatniego Okresu rozliczeniowego PPE; ``None`` bez Faktur.

    Granice przełącznika Okresu widoku (strzałki ◀ ▶) i podstawa widoku na start."""
    periods = [i.header.billing_period for i in repository.list_invoices(ppe_number)]
    if not periods:
        return None
    return DateRange(min(p.start for p in periods), max(p.end for p in periods))


def _span(ranges: tuple[DateRange | None, ...]) -> DateRange | None:
    """Od najwcześniejszego początku do najpóźniejszego końca zakresów; ``None`` bez żadnego."""
    present = [r for r in ranges if r is not None]
    if not present:
        return None
    return DateRange(min(r.start for r in present), max(r.end for r in present))


def elicznik_extent(repository: Repository, ppe_number: str) -> DateRange | None:
    """Od pierwszego do ostatniego dnia z danymi z eLicznika PPE: Profil godzinowy i Sumy
    dzienne z dziennego Eksportu eLicznika razem; ``None`` bez obu."""
    return _span(
        (repository.hourly_profile_days(ppe_number), repository.daily_export_days(ppe_number))
    )


def charging_extent(repository: Repository, ppe_number: str) -> DateRange | None:
    """Od pierwszego do ostatniego dnia z Ładowaniem w PPE; ``None`` bez Ładowań."""
    sessions = repository.list_charging_sessions(ppe_number)
    return DateRange(sessions[0].day, sessions[-1].day) if sessions else None


def view_extent(repository: Repository, metering_point: MeteringPoint) -> DateRange | None:
    """Zakres Faktur i danych z eLicznika PPE razem, a przy widocznej zakładce Auto także
    Ładowań; ``None`` bez żadnych.

    Granice przełącznika Okresu widoku (strzałki ◀ ▶): dni po ostatniej Fakturze są dostępne,
    gdy Profil godzinowy, Sumy dzienne albo Ładowania je obejmują. Widok na start dalej liczy się
    z ``invoice_extent``."""
    ppe_number = metering_point.ppe_number
    charging = shows_car(repository, metering_point)
    return _span(
        (
            invoice_extent(repository, ppe_number),
            elicznik_extent(repository, ppe_number),
            charging_extent(repository, ppe_number) if charging else None,
        )
    )
