"""Dzienny Eksport eLicznika (CSV) → Sumy dzienne bez numeru PPE.

Fixture ``elicznik_daily.csv`` ma układ pliku z eLicznika i wymyślone liczby: 1–3.01.2026.
Wartość serii *s* w dniu *d* to ``{s}{d},{s}0{d}`` (seria 1 pobór, 2 oddanie, 3 pobrana po
zbilansowaniu, 4 oddana po zbilansowaniu).
"""

from datetime import date
from decimal import Decimal
from pathlib import Path

from pv_app.ingest import import_csv, import_file

FIXTURE = Path(__file__).parent / "fixtures" / "elicznik_daily.csv"
HEADER = ("Data", " Wartość ", "Rodzaj", "")


def test_reads_daily_totals_with_four_series_from_daily_export() -> None:
    result = import_file(FIXTURE)

    assert result.rejection is None
    assert result.hourly_report is None
    export = result.daily_export
    assert export is not None
    assert export.ppe_number is None
    assert [t.day for t in export.totals] == [date(2026, 1, d) for d in (1, 2, 3)]
    second = export.totals[1]
    assert (
        second.unbalanced_imported_kwh,
        second.unbalanced_exported_kwh,
        second.imported_kwh,
        second.exported_kwh,
    ) == (Decimal("12.102"), Decimal("22.202"), Decimal("32.302"), Decimal("42.402"))
    assert not second.has_hours
    assert export.label == "01.01.2026–03.01.2026"


def test_day_missing_one_of_the_series_is_skipped_with_warning() -> None:
    rows = [HEADER]
    for series, value in (
        ("pobór [kWh]", "1,5"),
        ("oddanie [kWh]", "2,5"),
        ("pobrana po zbilansowaniu [kWh]", "0,5"),
        ("oddana po zbilansowaniu [kWh]", "1,5"),
    ):
        rows.append(("2026-01-01", value, series, ""))
    rows.append(("2026-01-02", "1,0", "pobór [kWh]", ""))

    result = import_csv(rows, "Dane.csv")

    assert result.daily_export is not None
    assert [t.day for t in result.daily_export.totals] == [date(2026, 1, 1)]
    assert result.warnings == ("Pominięto dni bez którejś z 4 serii: 1.",)


def test_day_repeated_in_a_series_is_rejected() -> None:
    rows = [HEADER] + [("2026-01-05", "0,100", "pobór [kWh]", "")] * 2

    result = import_csv(rows, "Dane.csv")

    assert result.daily_export is None
    assert result.rejection == "Eksport eLicznika: dzień 2026-01-05 powtórzony."


def test_unreadable_day_is_rejected() -> None:
    rows = [HEADER, ("2026-01-05 1:00", "0,100", "pobór [kWh]", "")]

    result = import_csv(rows, "Dane.csv")

    assert result.daily_export is None
    assert result.rejection == "Eksport eLicznika: nieczytelny dzień '2026-01-05 1:00'."


def test_unknown_csv_is_rejected() -> None:
    rows = [("Data", "Kwota"), ("2026-01-01", "0,100")]

    result = import_csv(rows, "Dane.csv")

    assert result.daily_export is None
    assert result.hourly_report is None
    assert result.rejection is not None
    assert "Eksport eLicznika" in result.rejection
