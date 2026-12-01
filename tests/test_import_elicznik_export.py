"""Godzinowy Eksport eLicznika (CSV) → Profil godzinowy bez numeru PPE.

Fixture ``elicznik_hourly.csv`` ma układ pliku z eLicznika i wymyślone liczby: 24.10.2026
(24 godziny) i 25.10.2026 (zmiana czasu na zimowy, 25 godzin, podwójna ``3:00``). Wartość
w każdej serii to numer serii (1 pobór, 2 oddanie, 3 pobrana po zbilansowaniu, 4 oddana po
zbilansowaniu) plus indeks godziny w pliku / 1000.
"""

from datetime import datetime
from decimal import Decimal
from pathlib import Path

from pv_app.ingest import import_csv, import_file

FIXTURE = Path(__file__).parent / "fixtures" / "elicznik_hourly.csv"
HEADER = ("Data", " Strefa", " Wartość ", "Rodzaj", "Status", "")


def test_reads_hours_and_four_series_from_hourly_export() -> None:
    result = import_file(FIXTURE)

    assert result.rejection is None
    report = result.hourly_report
    assert report is not None
    assert report.ppe_number is None
    assert len(report.readings) == 49
    first = report.readings[0]
    assert first.hour_end == datetime(2026, 10, 24, 1)
    assert (
        first.unbalanced_imported_kwh,
        first.unbalanced_exported_kwh,
        first.imported_kwh,
        first.exported_kwh,
    ) == (Decimal("1.000"), Decimal("2.000"), Decimal("3.000"), Decimal("4.000"))
    assert report.label == "24.10.2026–25.10.2026"


def test_hour_24_closes_the_day() -> None:
    report = import_file(FIXTURE).hourly_report
    assert report is not None

    end_of_first_day = report.readings[23]
    assert end_of_first_day.hour_end == datetime(2026, 10, 25, 0)
    assert end_of_first_day.day == datetime(2026, 10, 24).date()
    assert end_of_first_day.imported_kwh == Decimal("3.023")


def test_second_3_oclock_on_change_to_winter_time_is_the_extra_hour() -> None:
    report = import_file(FIXTURE).hourly_report
    assert report is not None

    three = [r for r in report.readings if r.hour_end == datetime(2026, 10, 25, 3)]
    assert [(r.extra_hour, r.exported_kwh) for r in three] == [
        (False, Decimal("4.026")),
        (True, Decimal("4.027")),
    ]
    assert len([r for r in report.readings if r.day == datetime(2026, 10, 25).date()]) == 25


def test_hour_missing_one_of_the_series_is_skipped_with_warning() -> None:
    rows = [
        HEADER,
        ("2026-10-24 1:00", "T1", "0,100", "pobór [kWh]", " licznik", " "),
        ("2026-10-24 2:00", "T1", "0,200", "pobór [kWh]", " licznik", " "),
        ("2026-10-24 1:00", "T1", "0,300", "oddanie [kWh]", " licznik", " "),
        ("2026-10-24 2:00", "T1", "0,400", "oddanie [kWh]", " licznik", " "),
        ("2026-10-24 1:00", "T1", "0,000", "pobrana po zbilansowaniu [kWh]", " licznik", " "),
        ("2026-10-24 2:00", "T1", "0,000", "pobrana po zbilansowaniu [kWh]", " licznik", " "),
        ("2026-10-24 1:00", "T1", "0,200", "oddana po zbilansowaniu [kWh]", " licznik", " "),
    ]

    result = import_csv(rows, "Dane.csv")

    assert result.hourly_report is not None
    assert [r.hour_end for r in result.hourly_report.readings] == [datetime(2026, 10, 24, 1)]
    assert result.warnings == ("Pominięto godziny bez którejś z 4 serii: 1.",)


def test_daily_or_unknown_csv_is_rejected() -> None:
    rows = [("Data", " Wartość ", "Rodzaj", ""), ("2026-01-01", "0,100", "pobór [kWh]", "")]

    result = import_csv(rows, "Dane.csv")

    assert result.hourly_report is None
    assert result.rejection is not None
    assert "godzinowy Eksport eLicznika" in result.rejection


def test_hour_repeated_outside_change_to_winter_time_is_rejected() -> None:
    rows = [HEADER] + [
        ("2026-10-24 5:00", "T1", "0,100", series, " licznik", " ")
        for series in ("pobór [kWh]", "pobór [kWh]")
    ]

    result = import_csv(rows, "Dane.csv")

    assert result.hourly_report is None
    assert result.rejection == "Eksport eLicznika: godzina 2026-10-24 5:00 powtórzona."
