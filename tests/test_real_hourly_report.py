"""Lokalny test na prawdziwych Raportach wartości godzinowych (xlsx) z ``References/``.

Na GitHubie katalogu nie ma (ADR 0004), więc test jest pomijany. Asercje nie wypisują
ilości ani numerów, żeby nie trafiły do logów.
"""

import functools
from decimal import Decimal
from pathlib import Path

import pytest

from pv_app.domain.daily_total import combine_daily_totals
from pv_app.domain.hourly_profile import HourlyValuesReport, hours_in_day
from pv_app.domain.invoice import Invoice
from pv_app.ingest import import_file

REFERENCES = Path(__file__).resolve().parent.parent / "References"
REPORTS = sorted(REFERENCES.rglob("*.xlsx")) if REFERENCES.is_dir() else []
TOLERANCE = Decimal("0.01")
"""Godziny Profilu godzinowego a Faktura: Tauron rozlicza z odczytów licznika, więc suma
godzin może się nieznacznie różnić."""

pytestmark = [
    pytest.mark.real_pdfs,
    pytest.mark.skipif(not REPORTS, reason="brak Raportów wartości godzinowych w References/"),
]


@functools.cache
def _report(path: Path) -> HourlyValuesReport:
    result = import_file(path)
    assert result.rejection is None, "raport odrzucony"
    assert result.hourly_report is not None
    return result.hourly_report


@functools.cache
def _invoices(directory: Path) -> tuple[Invoice, ...]:
    """Faktury z katalogu raportu (Faktury innych PPE leżą w innych katalogach)."""
    by_number = {}
    for path in sorted(directory.rglob("*.pdf")):
        invoice = import_file(path).invoice
        if invoice is not None:
            by_number[invoice.number] = invoice
    return tuple(by_number.values())


def _close(hourly: Decimal, invoice: Decimal) -> bool:
    return abs(hourly - invoice) <= TOLERANCE * max(invoice, Decimal(1))


@pytest.mark.parametrize("path", REPORTS, ids=lambda p: p.parent.name)
def test_balanced_hours_add_up_to_invoices_of_covered_periods(path: Path) -> None:
    report = _report(path)
    covered = [
        i
        for i in _invoices(path.parent)
        if i.header.ppe_number == report.ppe_number
        and report.first_day <= i.header.billing_period.start
        and i.header.billing_period.end <= report.last_day
    ]
    assert covered, "żadna Faktura nie leży w całości w okresie raportu"
    for invoice in covered:
        period = invoice.header.billing_period
        hours = [r for r in report.readings if period.start <= r.day <= period.end]
        imported = sum((r.imported_kwh for r in hours), Decimal())
        exported = sum((r.exported_kwh for r in hours), Decimal())
        imported_ok = _close(imported, invoice.imported_kwh)
        exported_ok = _close(exported, invoice.exported_kwh or Decimal())
        assert imported_ok, f"Energia pobrana różni się od Faktury za okres od {period.start}"
        assert exported_ok, f"Energia oddana różni się od Faktury za okres od {period.start}"


EXPORTS = sorted(REFERENCES.rglob("*.csv")) if REFERENCES.is_dir() else []


def _values(report: HourlyValuesReport) -> dict[tuple[object, bool], tuple[Decimal, ...]]:
    return {
        (r.hour_end, r.extra_hour): (
            r.unbalanced_imported_kwh,
            r.unbalanced_exported_kwh,
            r.imported_kwh,
            r.exported_kwh,
        )
        for r in report.readings
    }


@pytest.mark.skipif(not EXPORTS, reason="brak Eksportów eLicznika w References/")
@pytest.mark.parametrize("path", EXPORTS, ids=lambda p: p.stem)
def test_hourly_elicznik_export_matches_hourly_values_report(path: Path) -> None:
    result = import_file(path)
    if result.hourly_report is None:
        pytest.skip("dzienny Eksport eLicznika: test niżej")
    hourly = result.hourly_report
    days = {r.day for r in hourly.readings}
    full = [d for d in days if sum(r.day == d for r in hourly.readings) == hours_in_day(d)]
    assert len(full) == len(days) == (hourly.last_day - hourly.first_day).days + 1, (
        "eksport nie ma pełnych dób całego okresu"
    )
    export = _values(hourly)
    reports = [_report(p) for p in REPORTS if path.is_relative_to(p.parent)]
    assert reports, "brak Raportu wartości godzinowych w katalogu nad eksportem"
    from_reports: dict[tuple[object, bool], tuple[Decimal, ...]] = {}
    for report in reports:
        from_reports.update(_values(report))
    assert export.keys() <= from_reports.keys(), "eksport ma godziny spoza Raportu"
    differing = [hour for hour, values in export.items() if from_reports[hour] != values]
    assert not differing, f"godziny z innymi wartościami: {len(differing)}"


WH = Decimal("0.001")


@pytest.mark.skipif(not EXPORTS, reason="brak Eksportów eLicznika w References/")
@pytest.mark.parametrize("path", EXPORTS, ids=lambda p: p.stem)
def test_daily_elicznik_export_matches_full_days_of_hourly_values_report(path: Path) -> None:
    result = import_file(path)
    if result.daily_export is None:
        pytest.skip("godzinowy Eksport eLicznika: test wyżej")
    export = result.daily_export
    assert len(export.totals) == (export.last_day - export.first_day).days + 1, (
        "eksport nie ma wszystkich dni okresu"
    )
    reports = [_report(p) for p in REPORTS if path.is_relative_to(p.parent)]
    assert reports, "brak Raportu wartości godzinowych w katalogu nad eksportem"
    by_hour = {}
    for report in reports:
        by_hour.update({(r.hour_end, r.extra_hour): r for r in report.readings})
    from_hours = {
        t.day: t
        for t in combine_daily_totals(by_hour.values(), [])
        if export.first_day <= t.day <= export.last_day
    }
    assert from_hours.keys() == {t.day for t in export.totals}, "Raport nie ma pełnych dób okresu"
    differing = [
        t.day
        for t in export.totals
        if any(
            abs(getattr(t, field) - getattr(from_hours[t.day], field)) > WH
            for field in (
                "imported_kwh",
                "exported_kwh",
                "unbalanced_imported_kwh",
                "unbalanced_exported_kwh",
            )
        )
    ]
    assert not differing, f"dni różniące się o więcej niż 1 Wh: {len(differing)}"
