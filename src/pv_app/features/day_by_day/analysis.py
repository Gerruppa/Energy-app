"""Dzień po dniu: dane z eLicznika PPE w Okresie widoku.

Dzień ma Sumę dzienną (z pełnej doby Profilu godzinowego albo z dziennego Eksportu eLicznika)
i godziny, gdy Profil godzinowy je ma; dzień z samą Sumą dzienną nie ma godzin.

Wszystkie ilości po Zbilansowaniu godzinowym, czyli te same, które rozlicza Faktura; ilości przed
zbilansowaniem nie są pokazywane. Godzina jest oznaczona końcem: ``0:00`` zamyka poprzedni dzień.
"""

from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal

from pv_app.domain.daily_total import DailyTotal
from pv_app.domain.hourly_profile import HourlyReading, hours_in_day
from pv_app.domain.invoice import DateRange
from pv_app.features.base import Filters, elicznik_extent
from pv_app.storage.repository import Repository


def hour_range(start_hour: int) -> str:
    """Godzina doby jako przedział: ``23`` → ``23:00–24:00``."""
    return f"{start_hour}:00–{start_hour + 1}:00"


@dataclass(frozen=True)
class Hour:
    """Jedna godzina dnia z Profilu godzinowego."""

    hour_end: datetime
    extra_hour: bool
    """Druga godzina ``2:00–3:00`` w dniu zmiany czasu na zimowy."""
    imported_kwh: Decimal
    exported_kwh: Decimal

    @property
    def start_hour(self) -> int:
        """Godzina doby, w której się zaczyna (0–23): ``1:00`` → 0, ``0:00`` → 23."""
        return (self.hour_end - timedelta(hours=1)).hour

    @property
    def label(self) -> str:
        """``13:00–14:00``; druga godzina przy zmianie czasu z dopiskiem."""
        text = hour_range(self.start_hour)
        return f"{text} (druga, zmiana czasu)" if self.extra_hour else text


@dataclass(frozen=True)
class Day:
    """Dzień w Okresie widoku: jego Suma dzienna, a bez niej suma godzin, które są."""

    day: date
    hours: tuple[Hour, ...]
    """Godziny dnia od najwcześniejszej; pusta krotka, gdy Profil nie ma żadnej godziny dnia
    (także dzień z samą Sumą dzienną)."""
    total: DailyTotal | None = None
    """Suma dzienna dnia; ``None`` dla dnia bez żadnych danych i z niepełną dobą bez Sumy."""

    @property
    def imported_kwh(self) -> Decimal:
        if self.total is not None:
            return self.total.imported_kwh
        return sum((h.imported_kwh for h in self.hours), Decimal(0))

    @property
    def exported_kwh(self) -> Decimal:
        if self.total is not None:
            return self.total.exported_kwh
        return sum((h.exported_kwh for h in self.hours), Decimal(0))

    @property
    def hour_count(self) -> int:
        return len(self.hours)

    @property
    def expected_hours(self) -> int:
        """23 albo 25 w dniach zmiany czasu, inaczej 24."""
        return hours_in_day(self.day)

    @property
    def has_daily_total(self) -> bool:
        """Dzień ma Sumę dzienną: pełną dobę Profilu godzinowego albo Sumę z dziennego eksportu.
        Inny dzień jest kreskowany."""
        return self.total is not None

    @property
    def complete_hours(self) -> bool:
        """Profil godzinowy ma wszystkie godziny tego dnia."""
        return self.hour_count == self.expected_hours

    @property
    def has_data(self) -> bool:
        return self.total is not None or bool(self.hours)


@dataclass(frozen=True)
class TypicalHour:
    """Godzina Typowej doby: średnia z tej godziny we wszystkich dniach Okresu widoku."""

    start_hour: int
    """0–23: godzina ``start_hour:00–start_hour+1:00``."""
    imported_kwh: Decimal
    exported_kwh: Decimal


@dataclass(frozen=True)
class DayByDay:
    days: tuple[Day, ...]
    """Dni Okresu widoku, które dane z eLicznika obejmują (od ich pierwszego do ostatniego dnia
    w tym okresie), od najstarszego; dzień bez żadnych danych też ma wpis. Pusta, gdy dane nie
    sięgają Okresu widoku."""
    typical_day: tuple[TypicalHour, ...]
    """Typowa doba: 24 godziny, tylko z dni z godzinami; pusta bez nich."""

    @property
    def default_day(self) -> date | None:
        """Dzień pokazany na start: ostatni w Okresie widoku z jakimikolwiek danymi."""
        return next((d.day for d in reversed(self.days) if d.has_data), None)

    @property
    def surplus_hours(self) -> tuple[tuple[int, int], ...]:
        """Kiedy panele dają nadwyżkę: ciągłe przedziały godzin Typowej doby, w których oddane
        przewyższa pobrane, jako (początek, koniec), np. ``((10, 12), (14, 15))``; pusta, gdy
        żadna godzina."""
        ranges: list[tuple[int, int]] = []
        for hour in self.typical_day:
            if hour.exported_kwh <= hour.imported_kwh:
                continue
            if ranges and ranges[-1][1] == hour.start_hour:
                ranges[-1] = (ranges[-1][0], hour.start_hour + 1)
            else:
                ranges.append((hour.start_hour, hour.start_hour + 1))
        return tuple(ranges)

    def find(self, day: date) -> Day | None:
        return next((d for d in self.days if d.day == day), None)


def _hour(reading: HourlyReading) -> Hour:
    return Hour(reading.hour_end, reading.extra_hour, reading.imported_kwh, reading.exported_kwh)


def _typical_day(days: list[Day]) -> tuple[TypicalHour, ...]:
    """Średnia każdej godziny doby z godzin, które są w Profilu: dodatkowa godzina przy zmianie
    czasu to jeszcze jedna próbka, brakująca godzina nie zaniża średniej."""
    slots: dict[int, list[Hour]] = defaultdict(list)
    for day in days:
        for hour in day.hours:
            slots[hour.start_hour].append(hour)
    if not slots:
        return ()

    def mean(values: list[Decimal]) -> Decimal:
        return sum(values, Decimal(0)) / len(values) if values else Decimal(0)

    return tuple(
        TypicalHour(
            slot,
            mean([h.imported_kwh for h in slots[slot]]),
            mean([h.exported_kwh for h in slots[slot]]),
        )
        for slot in range(24)
    )


def day_by_day(repository: Repository, filters: Filters) -> DayByDay | None:
    """Dane z eLicznika PPE w Okresie widoku; ``None``, gdy PPE nie ma ani Profilu godzinowego,
    ani Sum dziennych."""
    extent = elicznik_extent(repository, filters.ppe_number)
    if extent is None:
        return None
    first, last = extent.start, extent.end
    dates = filters.view_period.dates
    if dates is not None:
        first, last = max(first, dates.start), min(last, dates.end)
    if first > last:
        return DayByDay((), ())
    totals = {
        t.day: t for t in repository.list_daily_totals(filters.ppe_number, DateRange(first, last))
    }
    by_day: dict[date, list[Hour]] = defaultdict(list)
    for reading in repository.list_hourly_readings(filters.ppe_number):
        if first <= reading.day <= last:
            by_day[reading.day].append(_hour(reading))
    days = [
        Day(
            day,
            tuple(sorted(by_day.get(day, []), key=lambda h: (h.hour_end, h.extra_hour))),
            totals.get(day),
        )
        for day in (first + timedelta(days=n) for n in range((last - first).days + 1))
    ]
    return DayByDay(tuple(days), _typical_day(days))
