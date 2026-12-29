"""Podsumowanie roku: liczby roku na Repository w pamięci (wymyślone liczby)."""

from dataclasses import replace
from datetime import date
from decimal import Decimal

from factories import correcting, forecast, invoice_for, store_invoice
from pv_app.domain.cost_groups import CostGroup
from pv_app.domain.debit_note import DebitNote, DebitNoteItem
from pv_app.domain.invoice import DateRange, Invoice, ReadingType, SettlementBasis, Source
from pv_app.domain.view_period import ViewPeriod, ViewPeriodKind
from pv_app.features.base import Filters
from pv_app.features.costs.analysis import cost_summary
from pv_app.features.energy_store.analysis import energy_store_view
from pv_app.features.monthly import year_over_year
from pv_app.features.overview.analysis import store_tile
from pv_app.features.overview.tiles import overpayment_signal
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
    march = summary.months[2].totals
    assert march is not None and march.exported_kwh is None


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


def test_year_has_twelve_months_with_values_approximation_and_estimated_reading() -> None:
    # 1.11.2025 – 28.02.2026 (styczeń i luty z rozkładu), marzec na odczycie szacunkowym,
    # bez Faktury od listopada.
    winter = invoice_for(
        DateRange(date(2025, 11, 1), date(2026, 2, 28)), "1200", "120", variable_gross="240.00"
    )
    march = estimated(invoice_for(month(2026, 3), "100", "50", variable_gross="40.00"))
    rest = [invoice_for(month(2026, m), "90", "60", variable_gross="35.00") for m in range(4, 11)]
    repository = repository_with(winter, march, *rest)

    summary = year_summary(repository, HOME, 2026, TODAY)

    assert summary is not None
    months = summary.months
    assert [m.month for m in months] == [2026 * 12 + i for i in range(12)]
    january, february, march_row, april = months[:4]
    assert january.totals is not None and february.totals is not None
    # 31 + 28 z 120 dni: 310 + 280 kWh.
    assert january.totals.imported_kwh == Decimal("310")
    assert [(r.number, r.period) for r in january.approximate_parts] == [
        (winter.number, winter.header.billing_period)
    ]
    assert not january.estimated
    assert march_row.totals is not None
    assert march_row.totals.imported_kwh == Decimal("100")
    assert march_row.approximate_parts == ()
    assert march_row.estimated
    assert april.totals is not None and april.totals.exported_kwh == Decimal("60")
    assert months[10].totals is None and months[11].totals is None


def test_month_rows_add_up_to_the_year_totals_of_the_tiles() -> None:
    winter = invoice_for(
        DateRange(date(2025, 11, 1), date(2026, 2, 28)), "1200", "120", variable_gross="240.00"
    )
    rest = [invoice_for(month(2026, m), "100", "50", variable_gross="40.00") for m in range(3, 13)]
    repository = repository_with(winter, *rest)

    summary = year_summary(repository, HOME, 2026, TODAY)

    assert summary is not None
    rows = [m.totals for m in summary.months if m.totals is not None]
    assert sum(r.imported_kwh for r in rows) == summary.current.imported_kwh
    assert sum(r.exported_kwh or 0 for r in rows) == summary.current.exported_kwh
    assert sum(r.period_cost for r in rows) == summary.current.period_cost
    assert summary.current.imported_kwh == Decimal("1590")


def note(number: str, sale_date: date) -> DebitNote:
    return DebitNote(
        number=number,
        corrected_note_number=None,
        issue_date=sale_date,
        sale_date=sale_date,
        ppe_number=HOME,
        items=(DebitNoteItem("Obniżka kwoty należności", Decimal("5.00"), Decimal("5.00")),),
        amount_due=Decimal("-5.00"),
        due_date=None,
        source=Source(number, 1),
    )


def test_sources_list_invoices_and_debit_notes_of_the_year_with_correction_distinguished() -> None:
    winter = invoice_for(
        DateRange(date(2025, 11, 1), date(2026, 2, 28)), "1200", "120", number="F/ZIMA"
    )
    march = estimated(invoice_for(month(2026, 3), "100", "50", number="F/03"))
    march_fixed = correcting(march, "K/03")
    older = invoice_for(month(2025, 10), "100", "50", number="F/2025-10")
    repository = repository_with(older, winter, march, march_fixed)
    repository.add_debit_note(note("N/03", date(2026, 3, 20)))
    repository.add_debit_note(note("N/2025", date(2025, 10, 20)))
    # Nota do Faktury za zimę, ze sprzedażą jeszcze w 2025: ta Faktura składa też rok 2026.
    repository.add_debit_note(note("N/ZIMA", date(2025, 12, 5)))

    summary = year_summary(repository, HOME, 2026, TODAY)

    assert summary is not None
    rows = {
        s.number: (s.period, s.basis, s.corrects, s.superseded_by) for s in summary.invoice_sources
    }
    assert rows == {
        "F/ZIMA": (winter.header.billing_period, SettlementBasis.ACTUAL_READING, None, None),
        "F/03": (month(2026, 3), SettlementBasis.ESTIMATED_READING, None, "K/03"),
        "K/03": (month(2026, 3), SettlementBasis.ACTUAL_READING, "F/03", None),
    }
    assert [(n.number, n.invoice_number) for n in summary.debit_notes] == [
        ("N/ZIMA", "F/ZIMA"),
        ("N/03", "K/03"),
    ]
    # Faktura zastąpiona nie wchodzi do liczb: marzec raz, z korekty.
    assert summary.months[2].totals is not None
    assert summary.months[2].totals.invoices[0].number == "K/03"


def test_charts_show_the_twelve_months_of_the_year_with_the_year_earlier() -> None:
    repository = repository_with(
        *monthly_invoices(2025, "120", "40", "50.00"),
        *monthly_invoices(2026, "100", "50", "40.00"),
    )

    summary = year_summary(repository, HOME, 2026, TODAY)

    assert summary is not None
    chart = summary.chart
    assert chart.months == tuple(2026 * 12 + i for i in range(12))
    assert len(chart.blocks) == 12
    assert len(chart.year_earlier) == 12
    assert chart.blocks[0].imported_per_month == Decimal("100")
    assert chart.year_earlier[0].imported_per_month == Decimal("120")


def store_months(year: int, moves: list[tuple[str, str, str]]) -> list[Invoice]:
    """Miesięczne Faktury z Magazynem energii od stycznia ``year``: (na start, przybyło, na
    koniec) w kolejnych miesiącach."""
    invoices = []
    for index, (start, credited, end) in enumerate(moves):
        year_of, number = divmod(index, 12)
        invoices.append(
            store_invoice(
                month(year + year_of, number + 1),
                start,
                credited,
                end,
                number=f"F/{index + 1}",
            )
        )
    return invoices


def expiring_store() -> InMemoryRepository:
    # Styczeń 2025: porcja 40 kWh, nieodbierana (Opust zero), wygasa 31.01.2026; w lutym
    # 2026 stan na start spada do zera (Wygaśnięcie). W czerwcu 2026 przybywa 30 kWh, z czego
    # 10 kWh dom odbiera jako Opust.
    moves = [("0", "40", "40")] + [("40", "0", "40")] * 12
    moves += [("0", "0", "0")] * 4 + [("0", "30", "20")] + [("20", "0", "20")] * 6
    return repository_with(*store_months(2025, moves))


def test_energy_store_year_balance_closes_with_an_expiry() -> None:
    summary = year_summary(expiring_store(), HOME, 2026, TODAY)

    assert summary is not None
    store = summary.energy_store
    assert store is not None
    assert (store.start_kwh, store.start_as_of) == (Decimal("40"), date(2025, 12, 31))
    assert (store.end_kwh, store.end_as_of) == (Decimal("20"), date(2026, 12, 31))
    assert store.credited_kwh == Decimal("30")
    assert store.discount_kwh == Decimal("10")
    assert store.expired_kwh == Decimal("40")
    assert store.seller_share_kwh == Decimal("7.5")
    assert (
        store.start_kwh + store.credited_kwh - store.discount_kwh - store.expired_kwh
        == store.end_kwh
    )


def test_energy_store_year_balance_closes_without_expiry_in_the_first_year() -> None:
    # Pierwsza Faktura zaczyna się z 15 kWh na start (z czasów przed danymi).
    moves = [("15", "0", "5"), ("5", "0", "0"), ("0", "50", "50"), ("50", "20", "60")]
    summary = year_summary(repository_with(*store_months(2026, moves)), HOME, 2026, TODAY)

    assert summary is not None
    store = summary.energy_store
    assert store is not None
    assert (store.start_kwh, store.start_as_of) == (Decimal("15"), date(2025, 12, 31))
    assert (store.end_kwh, store.end_as_of) == (Decimal("60"), date(2026, 4, 30))
    assert (store.credited_kwh, store.discount_kwh) == (Decimal("70"), Decimal("25"))
    assert store.expired_kwh == Decimal("0")
    assert store.rounding_kwh == Decimal("0")
    assert store.expired_sentence == "W ciągu roku nic nie wygasło."


def test_metering_point_without_net_metering_has_no_energy_store_section() -> None:
    repository = repository_with(invoice_for(month(2026, 3), "100", variable_gross="30.00"))

    summary = year_summary(repository, HOME, 2026, TODAY)

    assert summary is not None
    assert summary.energy_store is None


def test_expiry_in_days_of_import_matches_the_energy_store_tab_on_the_same_state_day() -> None:
    repository = expiring_store()
    summary = year_summary(repository, HOME, 2026, TODAY)
    # Zakładka Magazyn energii w dniu stanu przed Wygaśnięciem (31.01.2026): cała porcja
    # 40 kWh wygasa, bo nie ma już kiedy jej odebrać.
    tab = energy_store_view(
        repository, Filters(HOME, ViewPeriod.containing(ViewPeriodKind.MONTH, date(2026, 1, 31)))
    )

    assert summary is not None and summary.energy_store is not None and tab is not None
    [outlook] = [o for o in tab.outlook if o.portion.remaining_kwh]
    [expiry] = summary.energy_store.expiries
    assert outlook.lost_kwh == expiry.kwh == Decimal("40")
    assert expiry.day == date(2026, 2, 1)
    assert expiry.month == outlook.month
    assert expiry.days == outlook.lost_days
    # Styczeń 2025: 100 kWh przez 31 dni, więc 40 kWh to ok. 12 dni poboru w styczniu.
    assert expiry.days is not None and round(expiry.days) == 12
    assert summary.energy_store.expired_days == expiry.days
    assert summary.energy_store.expired_sentence == (
        "Wygasło w ciągu roku: 40 kWh, mniej więcej tyle, ile dom pobiera z sieci przez 12 dni "
        "w styczniu."
    )


def test_outlook_for_the_next_three_months_is_an_estimate_from_the_end_of_the_year_data() -> None:
    # Styczeń 2026: przybywa 200 kWh, Opustu brak; porcja wygasa 31.01.2027. W styczniu 2026
    # dom pobrał 100 kWh, więc do Wygaśnięcia odbierze ok. 100 kWh, a ok. 100 kWh wygaśnie.
    moves = [("0", "0", "0")] * 12 + [("0", "200", "200")] + [("200", "0", "200")] * 11
    repository = repository_with(*store_months(2025, moves))

    summary = year_summary(repository, HOME, 2026, TODAY)

    assert summary is not None and summary.energy_store is not None
    store = summary.energy_store
    assert store.outlook_until == date(2027, 3, 31)
    assert store.outlook_lost_kwh == Decimal("100")
    assert store.outlook_sentence == (
        "Szacunek od stanu na 31.12.2026: do 31.03.2027 wygaśnie ok. 100 kWh, mniej więcej "
        "tyle, ile dom pobiera z sieci przez 31 dni w styczniu."
    )


def test_outlook_from_an_unfinished_year_starts_at_the_last_invoice_of_the_year() -> None:
    moves = [("0", "50", "50"), ("50", "0", "40"), ("40", "0", "30")]
    repository = repository_with(*store_months(2026, moves))

    summary = year_summary(repository, HOME, 2026, date(2026, 5, 10))

    assert summary is not None and summary.energy_store is not None
    store = summary.energy_store
    assert store.outlook_until == date(2026, 6, 30)
    assert store.outlook_lost_kwh == Decimal("0")
    assert store.outlook_sentence == (
        "Szacunek od stanu na 31.03.2026: do 30.06.2026 nic nie wygaśnie."
    )


def test_month_end_states_equal_the_overview_tile_for_the_month_view_period() -> None:
    # Faktura za maj–lipiec: stan znany tylko na jej koniec; maj i czerwiec pokazują stan
    # z kwietnia, tak jak kafelek w Przeglądzie.
    repository = expiring_store()
    for invoice in repository.list_invoices(HOME):
        if invoice.header.billing_period.start in (date(2026, 5, 1), date(2026, 6, 1)):
            repository.delete_invoice(invoice.number)
    july = next(
        i for i in repository.list_invoices(HOME) if i.header.billing_period == month(2026, 7)
    )
    repository.delete_invoice(july.number)
    repository.add_invoice(
        store_invoice(
            DateRange(date(2026, 5, 1), date(2026, 7, 31)), "0", "30", "20", number="F/5-7"
        )
    )

    summary = year_summary(repository, HOME, 2026, TODAY)

    assert summary is not None and summary.energy_store is not None
    month_ends = summary.energy_store.month_ends
    assert [m.month for m in month_ends] == [2026 * 12 + i for i in range(12)]
    for month_end in month_ends:
        last = month(2026, month_end.month % 12 + 1).end
        tile = store_tile(
            repository, Filters(HOME, ViewPeriod.containing(ViewPeriodKind.MONTH, last))
        )
        assert tile is not None
        assert (month_end.balance_kwh, month_end.as_of) == (
            tile.state.balance_kwh,
            tile.state.as_of,
        )
    assert month_ends[4].as_of == date(2026, 4, 30)


def test_months_after_the_end_of_the_year_data_have_no_store_state() -> None:
    moves = [("0", "50", "50"), ("50", "0", "40"), ("40", "0", "30")]
    repository = repository_with(*store_months(2026, moves))

    summary = year_summary(repository, HOME, 2026, date(2026, 5, 10))

    assert summary is not None and summary.energy_store is not None
    balances = [m.balance_kwh for m in summary.energy_store.month_ends]
    assert balances == [Decimal("50"), Decimal("40"), Decimal("30")] + [None] * 9


def test_energy_store_year_after_a_gap_starts_from_the_first_invoice_of_the_year() -> None:
    # Ostatnia Faktura przed rokiem kończy się 30.11.2024 (900 kWh); po Luce Faktura za
    # październik 2026 zaczyna się z 1 000 kWh.
    repository = repository_with(
        store_invoice(DateRange(date(2023, 12, 1), date(2024, 11, 30)), "0", "900", "900"),
        store_invoice(month(2026, 10), "1000", "240", "1090"),
    )

    summary = year_summary(repository, HOME, 2026, TODAY)

    assert summary is not None and summary.energy_store is not None
    store = summary.energy_store
    assert (store.start_kwh, store.start_as_of) == (Decimal("1000"), date(2026, 9, 30))
    assert store.rounding_kwh == Decimal("0")


def test_expiry_inside_a_longer_invoice_is_counted_in_days_of_the_portion_expiry_month() -> None:
    # Porcja z listopada 2025 (40 kWh) wygasa 30.11.2026, w trakcie Faktury za październik–
    # grudzień 2026; spadek widać na starcie Faktury za styczeń 2027. Zakładka w dniu stanu
    # 31.12.2026 liczy ją w dniach poboru listopada, tak samo Podsumowanie roku 2027.
    moves = [("0", "0", "0")] * 10 + [("0", "40", "40")] + [("40", "0", "40")] * 10
    invoices = store_months(2025, moves)
    repository = repository_with(
        *invoices,
        store_invoice(DateRange(date(2026, 10, 1), date(2026, 12, 31)), "40", "0", "40"),
        store_invoice(month(2027, 1), "0", "0", "0"),
    )
    tab = energy_store_view(
        repository, Filters(HOME, ViewPeriod.containing(ViewPeriodKind.MONTH, date(2026, 12, 31)))
    )

    summary = year_summary(repository, HOME, 2027, date(2027, 3, 1))

    assert summary is not None and summary.energy_store is not None and tab is not None
    [outlook] = [o for o in tab.outlook if o.portion.remaining_kwh]
    [expiry] = summary.energy_store.expiries
    assert outlook.overdue
    assert expiry.month == outlook.month == 2026 * 12 + 10
    assert expiry.days == outlook.lost_days


def settled(invoice: Invoice, balance: str, issued: date | None = None) -> Invoice:
    """Faktura z Saldem ``balance``, wystawiona 5 dni po końcu okresu (albo ``issued``)."""
    issue_date = issued or date.fromordinal(invoice.header.billing_period.end.toordinal() + 5)
    return replace(
        invoice,
        header=replace(invoice.header, issue_date=issue_date, billing_frequency_months=1),
        summary=replace(invoice.summary, account_balance=Decimal(balance)),
    )


def test_balance_at_the_end_of_the_year_includes_a_debit_note_issued_after_the_last_invoice() -> (
    None
):
    invoices = monthly_invoices(2026, "100", "50", "40.00")
    invoices[-1] = settled(invoices[-1], "120.00")
    repository = repository_with(*invoices)
    refund = replace(note("N/1", date(2027, 1, 20)), amount_due=Decimal("-30.00"))
    repository.add_debit_note(refund)

    summary = year_summary(repository, HOME, 2026, TODAY)

    assert summary is not None
    assert summary.balance is not None
    assert summary.balance.amount == Decimal("150.00")
    assert summary.balance_sentence == (
        f"Saldo na koniec roku: nadpłata 150,00 zł według Faktury nr {invoices[-1].number}"
        " z Notą obciążeniową N/1."
    )


def test_underpayment_at_the_end_of_the_year_names_the_invoice() -> None:
    invoices = monthly_invoices(2026, "100", "50", "40.00")
    invoices[-1] = settled(invoices[-1], "-35.50")

    summary = year_summary(repository_with(*invoices), HOME, 2026, TODAY)

    assert summary is not None
    assert summary.balance_sentence == (
        f"Saldo na koniec roku: niedopłata 35,50 zł według Faktury nr {invoices[-1].number}."
    )


def test_balance_without_account_balance_on_the_invoice_gives_only_its_amount_due() -> None:
    invoices = monthly_invoices(2026, "100", "50", "40.00")
    last = settled(invoices[-1], "0")
    invoices[-1] = replace(
        last, summary=replace(last.summary, account_balance=None, amount_due=Decimal("-66.67"))
    )

    summary = year_summary(repository_with(*invoices), HOME, 2026, TODAY)

    assert summary is not None
    assert summary.balance_sentence == (
        f"Saldo na koniec roku: Faktura nr {invoices[-1].number} go nie podaje, tylko kwotę "
        "do zwrotu: 66,67 zł."
    )


def rising_overpayment() -> list[Invoice]:
    """2026 z miesięcznych Faktur; nadpłata rośnie na 4 ostatnich, a ostatnia ma harmonogram
    Prognoz z wpłatami w 2027."""
    balances = ["0.00"] * 8 + ["100.00", "200.00", "300.00", "400.00"]
    year = monthly_invoices(2026, "100", "50", "40.00")
    invoices = [settled(i, amount) for i, amount in zip(year, balances, strict=True)]
    invoices[-1] = replace(
        invoices[-1],
        forecasts=(
            forecast("P/1", month(2027, 1), date(2027, 1, 15), "100.00"),
            forecast("P/2", month(2027, 2), date(2027, 3, 15), "100.00"),
        ),
    )
    return invoices


def test_rising_overpayment_is_shown_when_the_overview_signal_shows_on_the_same_day() -> None:
    repository = repository_with(*rising_overpayment())
    year = Filters(ppe_number=HOME, view_period=ViewPeriod.of_year(2026))

    summary = year_summary(repository, HOME, 2026, TODAY)

    assert summary is not None
    assert summary.overpayment == overpayment_signal(repository, year, TODAY)
    assert summary.overpayment is not None
    assert "Nadpłata rosła na 3 ostatnich Fakturach" in summary.balance_sentence
    assert "zwrot nadpłaty albo o obniżenie Prognoz" in summary.balance_sentence


def test_rising_overpayment_is_not_shown_without_the_overview_signal() -> None:
    # Po terminie ostatniej Prognozy harmonogram nie przewiduje dalszych wpłat.
    later = date(2027, 4, 1)
    repository = repository_with(*rising_overpayment())

    summary = year_summary(repository, HOME, 2026, later)

    assert summary is not None
    year = Filters(ppe_number=HOME, view_period=ViewPeriod.of_year(2026))
    assert overpayment_signal(repository, year, later) is None
    assert summary.overpayment is None
    assert "rosła" not in summary.balance_sentence


def test_cost_groups_add_up_to_the_year_cost_with_discounts_as_on_the_costs_tab() -> None:
    invoices = [
        invoice_for(month(2026, m), "100", "50", variable_gross="30.00", fixed_gross="10.00")
        for m in range(1, 13)
    ]
    repository = repository_with(*invoices)
    repository.add_debit_note(replace(note("N/1", date(2026, 6, 20)), amount_due=Decimal("-6.00")))
    year = Filters(ppe_number=HOME, view_period=ViewPeriod.of_year(2026))

    summary = year_summary(repository, HOME, 2026, TODAY)
    costs = cost_summary(repository, year)

    assert summary is not None and costs is not None
    groups = summary.cost_groups
    assert [g.group for g in groups] == [
        CostGroup.ENERGY,
        CostGroup.VARIABLE_DISTRIBUTION,
        CostGroup.PER_KWH_FEES,
        CostGroup.CAPACITY,
        CostGroup.FIXED_FEES,
    ]
    assert {g.group: g.gross for g in groups} == dict(costs.current.cost_groups)
    assert sum((g.gross for g in groups), Decimal(0)) + summary.current.discounts == (
        summary.current.period_cost
    )
    distribution = groups[1]
    assert distribution.gross == Decimal("360.00")
    assert distribution.share == distribution.gross / summary.current.period_cost * 100
    assert distribution.year_earlier is None


def test_cost_groups_have_the_year_earlier_for_the_same_months() -> None:
    repository = repository_with(
        *monthly_invoices(2025, "100", "50", "20.00"), *monthly_invoices(2026, "100", "50", "40.00")
    )

    summary = year_summary(repository, HOME, 2026, TODAY)

    assert summary is not None
    distribution = summary.cost_groups[1]
    assert (distribution.gross, distribution.year_earlier) == (Decimal("480.00"), Decimal("240.00"))
    assert summary.cost_groups[0].year_earlier == Decimal("0")


EVALUATIONS = ("dobrze", "źle", "niestety", "świetn", "lepiej", "gorzej", "warto", "!")


def assert_facts_only(sentences: tuple[str, ...]) -> None:
    assert 2 <= len(sentences) <= 3
    for sentence in sentences:
        assert not any(word in sentence.lower() for word in EVALUATIONS), sentence


def test_lead_sentences_for_less_import_than_the_year_earlier_and_no_expiry() -> None:
    repository = repository_with(
        *[
            store_invoice(month(2025, m), "0", "0", "0", imported="100", discount="0")
            for m in range(1, 13)
        ],
        *[
            store_invoice(month(2026, m), "0", "20", "0", imported="90", discount="20")
            for m in range(1, 13)
        ],
    )

    summary = year_summary(repository, HOME, 2026, TODAY)

    assert summary is not None
    assert summary.lead_sentences == (
        "Pobraliście z sieci 1 080 kWh, o 10% (120 kWh) mniej niż rok wcześniej.",
        "Magazyn energii pokrył 22% prądu pobranego z sieci (240 kWh).",
        "Z Magazynu energii nic nie wygasło w ciągu roku.",
    )
    assert_facts_only(summary.lead_sentences)


def test_lead_sentence_for_an_expiry_in_the_year() -> None:
    summary = year_summary(expiring_store(), HOME, 2026, TODAY)

    assert summary is not None
    assert summary.lead_sentences[2] == "Z Magazynu energii wygasło w ciągu roku 40 kWh."
    assert_facts_only(summary.lead_sentences)


def test_lead_sentence_for_import_more_than_the_year_earlier() -> None:
    repository = repository_with(
        *monthly_invoices(2025, "100", "50", "40.00"), *monthly_invoices(2026, "125", "50", "40.00")
    )

    summary = year_summary(repository, HOME, 2026, TODAY)

    assert summary is not None
    assert summary.lead_sentences[0] == (
        "Pobraliście z sieci 1 500 kWh, o 25% (300 kWh) więcej niż rok wcześniej."
    )
    assert_facts_only(summary.lead_sentences)


def test_lead_sentence_for_almost_the_same_import_and_only_the_same_months() -> None:
    repository = repository_with(
        *monthly_invoices(2025, "1000", "50", "40.00"),
        *[invoice_for(month(2026, m), "1004", "50") for m in range(1, 4)],
    )

    summary = year_summary(repository, HOME, 2026, date(2026, 5, 1))

    assert summary is not None
    assert summary.lead_sentences[0] == (
        "Pobraliście z sieci 3 012 kWh, prawie tyle samo co rok wcześniej w tych samych "
        "miesiącach (różnica poniżej 1%)."
    )
    assert_facts_only(summary.lead_sentences)


def test_lead_sentences_without_net_metering_have_no_energy_store() -> None:
    repository = repository_with(
        *[invoice_for(month(2025, m), "100", variable_gross="40.00") for m in range(1, 13)],
        *[invoice_for(month(2026, m), "80", variable_gross="50.00") for m in range(1, 13)],
    )

    summary = year_summary(repository, HOME, 2026, TODAY)

    assert summary is not None
    assert summary.lead_sentences == (
        "Pobraliście z sieci 960 kWh, o 20% (240 kWh) mniej niż rok wcześniej.",
        "Koszt roku: 600,00 zł, o 25% (120,00 zł) więcej niż rok wcześniej.",
    )
    assert_facts_only(summary.lead_sentences)


def test_lead_sentences_in_the_first_year_say_there_is_nothing_to_compare() -> None:
    repository = repository_with(*monthly_invoices(2026, "100", "50", "40.00"))

    summary = year_summary(repository, HOME, 2026, TODAY)

    assert summary is not None
    assert summary.lead_sentences[0] == (
        "Pobraliście z sieci 1 200 kWh; brak danych z poprzedniego roku do porównania."
    )
    assert_facts_only(summary.lead_sentences)
