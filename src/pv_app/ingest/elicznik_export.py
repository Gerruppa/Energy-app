"""Godzinowy Eksport eLicznika (CSV z serwisu eLicznik Taurona): wiersze → Profil godzinowy.

Układ pliku: nagłówek ``Data; Strefa; Wartość ;Rodzaj;Status;``, potem każda seria
(kolumna „Rodzaj”) jako osobny blok wierszy. Godzina jest oznaczona końcem (``1:00``…
``24:00``; ``24:00`` zamyka dzień), a przy zmianie czasu na zimowy ``3:00`` występuje dwa
razy: drugi raz to dodatkowa godzina. Plik nie podaje numeru PPE. Kolumny wybiera nagłówek,
nie ich kolejność.
"""

import re
from collections.abc import Sequence
from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation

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
_SERIES = {
    "pobór [kWh]": "ECP",
    "oddanie [kWh]": "ECO",
    "pobrana po zbilansowaniu [kWh]": "ECBP",
    "oddana po zbilansowaniu [kWh]": "ECBO",
}
"""Seria z kolumny „Rodzaj” → oznaczenie z Raportu wartości godzinowych."""
_TIME = re.compile(r"(\d{4})-(\d{2})-(\d{2}) (\d{1,2}):00")

_Hour = tuple[datetime, bool]
"""Koniec godziny i flaga dodatkowej godziny."""


def is_hourly_export(rows: Sequence[CsvRow]) -> bool:
    return bool(rows) and _cells(rows[0])[: len(_HOURLY_HEADER)] == _HOURLY_HEADER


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


def _is_extra_hour(hour_end: datetime) -> bool:
    """Godzina, która może wystąpić drugi raz: ``3:00`` w dniu zmiany czasu na zimowy."""
    return hour_end.hour == 3 and hours_in_day(day_of_hour(hour_end)) == 25


def _kwh(text: str) -> Decimal:
    try:
        return parse_number(text)
    except InvalidOperation:
        raise ParseError(f"{TITLE}: nieczytelna ilość energii {text!r}.") from None
