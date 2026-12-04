"""Podsumowanie roku: liczby roku na Repository w pamięci (wymyślone liczby)."""

from dataclasses import replace
from datetime import date
from decimal import Decimal

from factories import invoice_for, store_invoice
from pv_app.domain.invoice import DateRange, Invoice, ReadingType
from pv_app.domain.view_period import ViewPeriod, ViewPeriodKind
from pv_app.features.base import Filters
from pv_app.features.costs.analysis import cost_summary
from pv_app.features.monthly import year_over_year
from pv_app.features.year_summary.analysis import year_summary
from pv_app.storage.in_memory import InMemoryRepository

HOME = "590000000000000001"
TODAY = date(2027, 2, 10)


def repository_with(*invoices: Invoice) -> InMemoryRepository:
    repository = InMemoryRepository()
    for invoice in invoices:
        repository.add_invoice(invoice)
    return repository


def month(year: int, number: int) -> DateRange:
    start = date(year, number, 1)
    end = date(year + number // 12, number % 12 + 1, 1)
    return DateRange(start, date.fromordinal(end.toordinal() - 1))


def test_metering_point_without_invoices_in_the_year_has_no_summary() -> None:
    repository = repository_with(invoice_for(month(2025, 10), "100", "50"))

    assert year_summary(repository, HOME, 2026, TODAY) is None


def monthly_invoices(year: int, imported: str, exported: str, cost: str) -> list[Invoice]:
    return [
        invoice_for(month(year, m), imported, exported, variable_gross=cost) for m in range(1, 13)
    ]


def test_year_of_monthly_invoices_sums_the_invoices_without_approximation() -> None:
    repository = repository_with(*monthly_invoices(2026, "100", "50", "40.00"))

    summary = year_summary(repository, HOME, 2026, TODAY)

    assert summary is not None
    assert summary.year == 2026
    totals = summary.current
    assert totals.imported_kwh == Decimal("1200")
    assert totals.exported_kwh == Decimal("600")
    assert totals.period_cost == Decimal("480.00")
    assert totals.cost_per_month == Decimal("40.00")
    assert totals.average_price == Decimal("0.4")
    assert summary.approximate_parts == ()
    # Pierwszy rok PPE: nie ma z czym porównać.
    assert summary.year_earlier is None


def test_energy_taken_from_the_energy_store_is_summed_for_the_year() -> None:
    repository = repository_with(
        store_invoice(month(2026, 1), start="0", credited="40", end="10", imported="100"),
        store_invoice(month(2026, 2), start="10", credited="40", end="20", imported="90"),
    )

    summary = year_summary(repository, HOME, 2026, TODAY)

    assert summary is not None
    # Opust: na start + przybyło − na koniec, 30 kWh w każdym miesiącu.
    assert summary.current.discount_kwh == Decimal("60")
    assert summary.current.imported_kwh == Decimal("190")


def test_metering_point_without_net_metering_has_no_exported_energy_nor_discount() -> None:
    repository = repository_with(invoice_for(month(2026, 3), "100", variable_gross="30.00"))

    summary = year_summary(repository, HOME, 2026, TODAY)

    assert summary is not None
    assert summary.current.exported_kwh is None
    assert summary.current.discount_kwh is None


def test_invoice_across_the_year_boundary_counts_through_monthly_split_marked_approximate() -> None:
    # 1.11.2025 – 28.02.2026: 61 dni w 2025 i 59 dni w 2026.
    winter = invoice_for(
        DateRange(date(2025, 11, 1), date(2026, 2, 28)), "1200", "120", variable_gross="240.00"
    )
    rest = [invoice_for(month(2026, m), "100", "50", variable_gross="40.00") for m in range(3, 13)]
    repository = repository_with(winter, *rest)

    summary = year_summary(repository, HOME, 2026, TODAY)

    assert summary is not None
    assert [(r.number, r.period) for r in summary.approximate_parts] == [
        (winter.number, winter.header.billing_period)
    ]
    assert summary.current.imported_kwh == Decimal("590") + Decimal("1000")
    assert summary.current.period_cost == Decimal("118.00") + Decimal("400.00")


def test_year_numbers_equal_overview_and_costs_for_the_year_view_period() -> None:
    winter = invoice_for(
        DateRange(date(2024, 11, 1), date(2025, 2, 28)), "1200", "120", variable_gross="240.00"
    )
    repository = repository_with(
        winter,
        *[invoice_for(month(2025, m), "110", "40", variable_gross="45.00") for m in range(3, 13)],
        *[invoice_for(month(2026, m), "100", "50", variable_gross="40.00") for m in range(1, 13)],
    )
    filters = Filters(HOME, ViewPeriod(ViewPeriodKind.YEAR, 2026 * 12))

    summary = year_summary(repository, HOME, 2026, TODAY)
    overview = year_over_year(repository, filters)
    costs = cost_summary(repository, filters)

    assert summary is not None and overview is not None and costs is not None
    assert summary.current == overview.current == costs.current
    assert summary.year_earlier == overview.year_earlier == costs.year_earlier
    assert summary.year_earlier is not None
    assert summary.year_earlier.imported_kwh == Decimal("590") + Decimal("1100")


def test_unfinished_year_describes_missing_data_and_compares_only_the_same_months() -> None:
    repository = repository_with(
        *monthly_invoices(2025, "120", "40", "50.00"),
        *[invoice_for(month(2026, m), "100", "50", variable_gross="40.00") for m in range(1, 8)],
    )

    summary = year_summary(repository, HOME, 2026, date(2026, 8, 20))

    assert summary is not None
    assert summary.current.imported_kwh == Decimal("700")
    assert summary.year_earlier is not None
    assert summary.year_earlier.imported_kwh == Decimal("840")
    assert summary.year_earlier.months == tuple(m - 12 for m in summary.current.months)
    gaps = summary.data_gaps
    assert gaps.data_until == date(2026, 7, 31)
    assert gaps.months_without_invoice == ()
    assert summary.data_gaps_sentence == (
        "Dane z Faktur do 31.07.2026: liczby obejmują 7 miesięcy (styczeń–lipiec). "
        "Wszystkie Faktury na odczycie rzeczywistym, bez Luk."
    )


def test_complete_year_says_so() -> None:
    repository = repository_with(*monthly_invoices(2026, "100", "50", "40.00"))

    summary = year_summary(repository, HOME, 2026, TODAY)

    assert summary is not None
    assert summary.data_gaps_sentence == (
        "Dane z Faktur za cały rok. Wszystkie Faktury na odczycie rzeczywistym, bez Luk."
    )


def estimated(invoice: Invoice) -> Invoice:
    return replace(
        invoice,
        readings=tuple(replace(r, reading_type=ReadingType.ESTIMATED) for r in invoice.readings),
    )


def test_gap_and_estimated_reading_are_described_in_the_missing_data_sentence() -> None:
    invoices = monthly_invoices(2026, "100", "50", "40.00")
    # Bez Faktury za luty (Luka) i od połowy marca; marzec i kwiecień na odczycie szacunkowym.
    march = invoice_for(DateRange(date(2026, 3, 16), date(2026, 3, 31)), "50", "25")
    repository = repository_with(invoices[0], march, estimated(invoices[3]), *invoices[4:])

    summary = year_summary(repository, HOME, 2026, TODAY)

    assert summary is not None
    gaps = summary.data_gaps
    assert gaps.gaps == (DateRange(date(2026, 2, 1), date(2026, 3, 15)),)
    assert gaps.months_without_invoice == (2026 * 12 + 1,)
    assert gaps.estimated_months == (2026 * 12 + 3,)
    assert summary.data_gaps_sentence == (
        "Liczby obejmują 10 miesięcy (styczeń, kwiecień–grudzień). "
        "Brak Faktury za: luty. "
        "Na odczycie szacunkowym 🟡: 1 miesiąc (kwiecień). "
        "Luka (dni bez Faktury): 01.02.2026 – 15.03.2026."
    )


def test_first_year_of_metering_point_has_no_year_earlier_and_names_months_before_it() -> None:
    repository = repository_with(
        *[invoice_for(month(2026, m), "100", "50", variable_gross="40.00") for m in range(3, 13)]
    )

    summary = year_summary(repository, HOME, 2026, TODAY)

    assert summary is not None
    assert summary.year_earlier is None
    assert summary.data_gaps.months_without_invoice == (2026 * 12, 2026 * 12 + 1)
    assert summary.data_gaps_sentence.startswith(
        "Liczby obejmują 10 miesięcy (marzec–grudzień). Brak Faktury za: styczeń–luty."
    )
