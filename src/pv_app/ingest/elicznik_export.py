"""Eksport eLicznika (CSV z serwisu eLicznik Taurona): wiersze → Profil godzinowy (eksport
godzinowy) albo Sumy dzienne (eksport dzienny).

Godzinowy: nagłówek ``Data; Strefa; Wartość ;Rodzaj;Status;``, dzienny: ``Data; Wartość
;Rodzaj;`` z datą ``RRRR-MM-DD``. W obu każda seria (kolumna „Rodzaj”) to osobny blok
wierszy. Godzina jest oznaczona końcem (``1:00``…
``24:00``; ``24:00`` zamyka dzień), a przy zmianie czasu na zimowy ``3:00`` występuje dwa
razy: drugi raz to dodatkowa godzina. Plik nie podaje numeru PPE. Kolumny wybiera nagłówek,
nie ich kolejność.
"""

import re
from collections.abc import Sequence
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation

from pv_app.domain.daily_total import DailyExport, DailyTotal
from pv_app.domain.hourly_profile import (
    UNASSIGNED_PPE,
    HourlyReading,
    HourlyValuesReport,
    day_of_hour,
    hours_in_day,
)
from pv_app.ingest.parse_error import ParseError
from pv_app.ingest.polish_format import parse_number
from pv_app.ingest.raw import CsvRow

TITLE = "Eksport eLicznika"

_HOURLY_HEADER = ("Data", "Strefa", "Wartość", "Rodzaj", "Status")
_DAILY_HEADER = ("Data", "Wartość", "Rodzaj")
_SERIES = {
    "pobór [kWh]": "ECP",
    "oddanie [kWh]": "ECO",
    "pobrana po zbilansowaniu [kWh]": "ECBP",
    "oddana po zbilansowaniu [kWh]": "ECBO",
}
"""Seria z kolumny „Rodzaj” → oznaczenie z Raportu wartości godzinowych."""
_TIME = re.compile(r"(\d{4})-(\d{2})-(\d{2}) (\d{1,2}):00")
_DAY = re.compile(r"(\d{4})-(\d{2})-(\d{2})")

_Hour = tuple[datetime, bool]
"""Koniec godziny i flaga dodatkowej godziny."""


def is_hourly_export(rows: Sequence[CsvRow]) -> bool:
    return bool(rows) and _cells(rows[0])[: len(_HOURLY_HEADER)] == _HOURLY_HEADER


def is_daily_export(rows: Sequence[CsvRow]) -> bool:
    return bool(rows) and _cells(rows[0])[: len(_DAILY_HEADER)] == _DAILY_HEADER


def parse_daily_export(rows: Sequence[CsvRow]) -> tuple[DailyExport, list[str]]:
    if not is_daily_export(rows):
        raise ParseError(f"To nie jest dzienny {TITLE}: brak nagłówka „Data; Wartość ;Rodzaj”.")
    header = _cells(rows[0])
    day_column, value_column, series_column = (
        header.index(name) for name in ("Data", "Wartość", "Rodzaj")
    )
    values: dict[date, dict[str, Decimal]] = {}
    unknown_series = 0
    for row in rows[1:]:
        cells = _cells(row)
        if len(cells) <= max(day_column, value_column, series_column):
            continue
        series = _SERIES.get(cells[series_column])
        if series is None:
            unknown_series += 1
            continue
        day = values.setdefault(_day(cells[day_column]), {})
        if series in day:
            raise ParseError(f"{TITLE}: dzień {cells[day_column]} powtórzony.")
        day[series] = _kwh(cells[value_column])
    totals = [
        DailyTotal(
            ppe_number=UNASSIGNED_PPE,
            day=day,
            imported_kwh=series["ECBP"],
            exported_kwh=series["ECBO"],
            unbalanced_imported_kwh=series["ECP"],
            unbalanced_exported_kwh=series["ECO"],
        )
        for day, series in sorted(values.items())
        if len(series) == len(_SERIES)
    ]
    if not totals:
        raise ParseError(f"{TITLE} nie zawiera żadnego dnia ze wszystkimi 4 seriami.")
    warnings = []
    if skipped := len(values) - len(totals):
        warnings.append(f"Pominięto dni bez którejś z 4 serii: {skipped}.")
    if unknown_series:
        warnings.append(f"Pominięto wiersze nieznanej serii (kolumna „Rodzaj”): {unknown_series}.")
    return DailyExport(ppe_number=None, totals=tuple(totals)), warnings


def parse_hourly_export(rows: Sequence[CsvRow]) -> tuple[HourlyValuesReport, list[str]]:
    if not is_hourly_export(rows):
        raise ParseError(f"To nie jest godzinowy {TITLE}: brak nagłówka „Data; Strefa; Wartość”.")
    header = _cells(rows[0])
    time_column, value_column, series_column = (
        header.index(name) for name in ("Data", "Wartość", "Rodzaj")
    )
    values: dict[_Hour, dict[str, Decimal]] = {}
    unknown_series = 0
    for row in rows[1:]:
        cells = _cells(row)
        if len(cells) <= max(time_column, value_column, series_column):
            continue
        series = _SERIES.get(cells[series_column])
        if series is None:
            unknown_series += 1
            continue
        hour_end = _hour_end(cells[time_column])
        # Ta sama godzina drugi raz w serii: dodatkowa godzina, ale tylko 3:00 przy zmianie
        # czasu na zimowy; inna powtórka to błąd pliku.
        extra_hour = series in values.get((hour_end, False), {})
        hour = values.setdefault((hour_end, extra_hour), {})
        if series in hour or (extra_hour and not _is_extra_hour(hour_end)):
            raise ParseError(f"{TITLE}: godzina {cells[time_column]} powtórzona.")
        hour[series] = _kwh(cells[value_column])
    readings = [
        HourlyReading(
            ppe_number=UNASSIGNED_PPE,
            hour_end=hour_end,
            extra_hour=extra_hour,
            imported_kwh=series["ECBP"],
            exported_kwh=series["ECBO"],
            unbalanced_imported_kwh=series["ECP"],
            unbalanced_exported_kwh=series["ECO"],
        )
        for (hour_end, extra_hour), series in values.items()
        if len(series) == len(_SERIES)
    ]
    if not readings:
        raise ParseError(f"{TITLE} nie zawiera żadnej godziny ze wszystkimi 4 seriami.")
    warnings = []
    if skipped := len(values) - len(readings):
        warnings.append(f"Pominięto godziny bez którejś z 4 serii: {skipped}.")
    if unknown_series:
        warnings.append(f"Pominięto wiersze nieznanej serii (kolumna „Rodzaj”): {unknown_series}.")
    readings.sort(key=lambda r: (r.hour_end, r.extra_hour))
    return HourlyValuesReport(ppe_number=None, readings=tuple(readings)), warnings


def _cells(row: CsvRow) -> tuple[str, ...]:
    return tuple(cell.strip() for cell in row)


def _hour_end(text: str) -> datetime:
    match = _TIME.fullmatch(text)
    if match is None or not 1 <= int(match.group(4)) <= 24:
        raise ParseError(f"{TITLE}: nieczytelna godzina {text!r}.")
    year, month, day, hour = (int(part) for part in match.groups())
    return datetime(year, month, day) + timedelta(hours=hour)


def _day(text: str) -> date:
    match = _DAY.fullmatch(text)
    if match is None:
        raise ParseError(f"{TITLE}: nieczytelny dzień {text!r}.")
    try:
        return date(*(int(part) for part in match.groups()))
    except ValueError:
        raise ParseError(f"{TITLE}: nieczytelny dzień {text!r}.") from None


def _is_extra_hour(hour_end: datetime) -> bool:
    """Godzina, która może wystąpić drugi raz: ``3:00`` w dniu zmiany czasu na zimowy."""
    return hour_end.hour == 3 and hours_in_day(day_of_hour(hour_end)) == 25


def _kwh(text: str) -> Decimal:
    try:
        return parse_number(text)
    except InvalidOperation:
        raise ParseError(f"{TITLE}: nieczytelna ilość energii {text!r}.") from None
