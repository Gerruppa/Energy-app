"""Sumy dzienne: Energia pobrana i oddana w PPE za jeden dzień.

Dwa źródła: dzienny Eksport eLicznika (CSV) i pełna doba Profilu godzinowego. Dla dnia
z pełną dobą liczy się suma jego godzin; Suma dzienna z eksportu tylko dla innych dni.
"""

from collections.abc import Iterable
from dataclasses import dataclass, replace
from datetime import date
from decimal import Decimal

from pv_app.domain.hourly_profile import HourlyReading, hours_in_day


@dataclass(frozen=True)
class DailyTotal:
    """Suma dzienna jednego PPE."""

    ppe_number: str
    day: date
    imported_kwh: Decimal
    """Energia pobrana po zbilansowaniu godzinowym."""
    exported_kwh: Decimal
    """Energia oddana po zbilansowaniu godzinowym."""
    unbalanced_imported_kwh: Decimal
    """Energia pobrana przed zbilansowaniem godzinowym."""
    unbalanced_exported_kwh: Decimal
    """Energia oddana przed zbilansowaniem godzinowym."""
    has_hours: bool = False
    """Suma z pełnej doby Profilu godzinowego (dzień ma godziny); ``False``: z dziennego
    Eksportu eLicznika."""

    @property
    def key(self) -> tuple[str, date]:
        """Tożsamość Sumy dziennej: ten sam klucz w nowszym pliku zastępuje wartości."""
        return (self.ppe_number, self.day)


@dataclass(frozen=True)
class DailyExport:
    """Sumy dzienne z jednego dziennego Eksportu eLicznika; plik nie podaje numeru PPE."""

    ppe_number: str | None
    """``None`` do wyboru PPE przez użytkownika (``for_metering_point``); do tego czasu Sumy
    mają ``UNASSIGNED_PPE``."""
    totals: tuple[DailyTotal, ...]
    """Dni od najstarszego; co najmniej jeden."""

    @property
    def first_day(self) -> date:
        return self.totals[0].day

    @property
    def last_day(self) -> date:
        return self.totals[-1].day

    @property
    def label(self) -> str:
        """Opis do podsumowania importu i rejestru wgranych plików."""
        return f"{self.first_day:%d.%m.%Y}–{self.last_day:%d.%m.%Y}"

    def for_metering_point(self, ppe_number: str) -> "DailyExport":
        """Te same Sumy dzienne przypisane do PPE wybranego przez użytkownika."""
        return DailyExport(
            ppe_number=ppe_number,
            totals=tuple(replace(t, ppe_number=ppe_number) for t in self.totals),
        )


def combine_daily_totals(
    readings: Iterable[HourlyReading], from_exports: Iterable[DailyTotal]
) -> list[DailyTotal]:
    """Sumy dzienne z obu źródeł od najstarszego dnia: dzień z pełną dobą Profilu godzinowego
    (``hours_in_day`` godzin) — suma godzin; inny dzień — Suma dzienna z eksportu, jeśli jest.
    Dzień z niepełną dobą bez Sumy z eksportu nie ma Sumy dziennej."""
    by_day: dict[tuple[str, date], list[HourlyReading]] = {}
    for reading in readings:
        by_day.setdefault((reading.ppe_number, reading.day), []).append(reading)
    totals = {t.key: t for t in from_exports}
    for (ppe_number, day), hours in by_day.items():
        if len(hours) == hours_in_day(day):
            totals[(ppe_number, day)] = DailyTotal(
                ppe_number=ppe_number,
                day=day,
                imported_kwh=sum((h.imported_kwh for h in hours), Decimal()),
                exported_kwh=sum((h.exported_kwh for h in hours), Decimal()),
                unbalanced_imported_kwh=sum((h.unbalanced_imported_kwh for h in hours), Decimal()),
                unbalanced_exported_kwh=sum((h.unbalanced_exported_kwh for h in hours), Decimal()),
                has_hours=True,
            )
    return sorted(totals.values(), key=lambda t: (t.day, t.ppe_number))
