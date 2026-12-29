"""Podsumowanie roku: liczby jednego PPE za rok kalendarzowy.

Czysta analiza na ``Repository``; „dziś” podaje wywołujący. Składa istniejące moduły
(``History`` z Rozkładem na miesiące, oś czasu Faktur, Saldo i sygnał Rosnącej nadpłaty
z Przeglądu) bez własnej logiki liczącej, więc liczby są te same co w Przeglądzie i Kosztach
dla Okresu widoku „Rok”.
"""

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal

from pv_app.domain.cost_groups import CostGroup
from pv_app.domain.energy_store import EnergyStore, MovementKind, StoreMovement
from pv_app.domain.invoice import DateRange, SettlementBasis
from pv_app.domain.view_period import (
    MONTH_NAMES,
    ViewPeriod,
    last_day,
    month_index,
)
from pv_app.features import formatting as fmt
from pv_app.features.base import Filters
from pv_app.features.invoice_timeline.analysis import (
    InvoiceTimeline,
    TimelineNote,
    TimelinePeriod,
    invoice_timeline,
)
from pv_app.features.monthly import (
    History,
    InvoiceRef,
    MonthlyChart,
    PeriodTotals,
    build_chart,
    months_of,
)
from pv_app.features.overview.tiles import (
    Balance,
    OverpaymentSignal,
    balance,
    overpayment_signal,
    with_debit_notes,
)
from pv_app.features.store_expiry import (
    ExpiryOutlook,
    daily_imported,
    days_text,
    expiry_outlook,
)
from pv_app.storage.repository import Repository


@dataclass(frozen=True)
class DataGaps:
    """Na ile liczby roku są pełne."""

    data_until: date
    """Ostatni dzień roku objęty Fakturą."""
    months_without_invoice: tuple[int, ...]
    """Miesiące roku (``month_index``), które minęły przed „dziś”, a których żaden dzień nie
    ma Faktury."""
    estimated_months: tuple[int, ...]
    """Miesiące roku rozliczone choć jednym dniem na odczycie szacunkowym 🟡 (także przez
    Fakturę zastąpioną korektą, jak na osi czasu Faktur)."""
    gaps: tuple[DateRange, ...]
    """Luki w roku (przycięte do roku)."""


@dataclass(frozen=True)
class SummaryMonth:
    """Wiersz tabeli 12 miesięcy."""

    month: int
    """``month_index`` miesiąca."""
    totals: PeriodTotals | None
    """Sumy miesiąca z Rozkładu na miesiące; ``None``, gdy Faktury nie obejmują go w całości
    (wtedy nie wchodzi też do sum roku)."""
    estimated: bool
    """Choć jeden dzień miesiąca rozliczony na odczycie szacunkowym 🟡."""

    @property
    def approximate_parts(self) -> tuple[InvoiceRef, ...]:
        """Faktury za dłuższy okres, z których miesiąc bierze tylko część (≈)."""
        if self.totals is None:
            return ()
        return tuple(ref for ref in self.totals.invoices if ref.part_of_longer)


@dataclass(frozen=True)
class StoreExpiry:
    """Wygaśnięcie w roku w kWh i w dniach Energii pobranej."""

    kwh: Decimal
    day: date
    """Start Faktury, której stan na start spadł."""
    month: int
    """``month_index`` miesiąca Wygaśnięcia najwcześniej wygasającej porcji w dniu stanu przed
    spadkiem (koniec poprzedniej Faktury); w nim przeliczamy na dni, jak zakładka Magazyn
    energii w tym dniu stanu."""
    days: Decimal | None
    """Ile dni Energii pobranej w ``month`` (szacunek, jak w zakładce); ``None`` przy
    zerowej Energii pobranej."""


@dataclass(frozen=True)
class StoreMonthEnd:
    """Stan Magazynu energii na koniec miesiąca, jak kafelek w Przeglądzie dla Okresu widoku
    „Miesiąc”: z ostatniej Faktury zakończonej do końca miesiąca."""

    month: int
    balance_kwh: Decimal | None
    """``None``: miesiąc kończy się po ostatniej Fakturze w danych albo przed pierwszą."""
    as_of: date | None
    """Koniec Faktury, z której jest stan."""


@dataclass(frozen=True)
class StoreYear:
    """Bilans roku Magazynu energii z Faktur: na start + przybyło − Opust − wygasło = na
    koniec, z dokładnością do zaokrągleń Taurona (``rounding_kwh``)."""

    start_kwh: Decimal
    start_as_of: date
    """Dzień przed pierwszym ruchem w bilansie: koniec ostatniej Faktury przed rokiem albo,
    po Luce albo bez wcześniejszej Faktury, dzień przed startem pierwszej Faktury roku."""
    credited_kwh: Decimal
    """Przybyło: Energia oddana × Współczynnik opustu."""
    discount_kwh: Decimal
    """Odebrane jako Opust."""
    expired_kwh: Decimal
    end_kwh: Decimal
    end_as_of: date
    """Koniec ostatniej Faktury w roku."""
    seller_share_kwh: Decimal
    """Udział Sprzedawcy z Faktur w bilansie."""
    expiries: tuple[StoreExpiry, ...]
    """Wygaśnięcia w bilansie, od najstarszego."""
    outlook: tuple[ExpiryOutlook, ...]
    """Porcje wygasające w ``EXPIRING_SOON_MONTHS`` miesiące od stanu na koniec (szacunek,
    jak kafelek Magazynu energii w Przeglądzie dla Okresu widoku „Rok”)."""
    outlook_until: date
    month_ends: tuple[StoreMonthEnd, ...]
    """12 miesięcy roku od stycznia (wykres stanu)."""

    @property
    def expired_sentence(self) -> str:
        """Wygaśnięcia w roku w kWh i w dniach Energii pobranej, jak w zakładce."""
        if not self.expiries:
            return "W ciągu roku nic nie wygasło."
        return f"Wygasło w ciągu roku: {fmt.kwh(self.expired_kwh)}" + _in_days(
            [e.days for e in self.expiries], {e.month for e in self.expiries}
        )

    @property
    def outlook_lost_kwh(self) -> Decimal:
        return sum((o.lost_kwh for o in self.outlook if not o.used), Decimal(0))

    @property
    def outlook_sentence(self) -> str:
        """Co wygaśnie w 3 miesiące od końca danych roku, oznaczone jako szacunek."""
        start = f"Szacunek od stanu na {fmt.day(self.end_as_of)}: do {fmt.day(self.outlook_until)}"
        lost = [o for o in self.outlook if not o.used]
        if not lost:
            return f"{start} nic nie wygaśnie."
        return f"{start} wygaśnie ok. {fmt.kwh(self.outlook_lost_kwh)}" + _in_days(
            [o.lost_days for o in lost], {o.month for o in lost}
        )

    @property
    def expired_days(self) -> Decimal | None:
        """Wygaśnięcia roku w dniach Energii pobranej; ``None``, gdy którejś nie da się
        przeliczyć albo nie było Wygaśnięcia."""
        return _total_days([e.days for e in self.expiries])

    @property
    def rounding_kwh(self) -> Decimal:
        return self.end_kwh - (
            self.start_kwh + self.credited_kwh - self.discount_kwh - self.expired_kwh
        )


@dataclass(frozen=True)
class CostGroupRow:
    """Grupa kosztów za rok, jak w zakładce Koszty dla Okresu widoku „Rok”."""

    group: CostGroup
    gross: Decimal
    share: Decimal | None
    """Procent Kosztu roku; ``None`` przy zerowym Koszcie roku."""
    year_earlier: Decimal | None
    """Te same miesiące rok wcześniej; ``None`` bez danych za rok wcześniej."""


@dataclass(frozen=True)
class YearSummary:
    year: int
    current: PeriodTotals
    """Sumy miesięcy roku objętych Fakturami w całości (jak Okres widoku „Rok”)."""
    year_earlier: PeriodTotals | None
    """Te same miesiące rok wcześniej; ``None``, gdy Faktury nie obejmują któregoś z nich."""
    data_gaps: DataGaps
    months: tuple[SummaryMonth, ...]
    """12 miesięcy roku od stycznia."""
    chart: MonthlyChart
    """Wykresy energii i kosztu: 12 miesięcy roku z konturem roku wcześniej, jak na ekranie."""
    invoice_sources: tuple[TimelinePeriod, ...]
    """Faktury, których Okres rozliczeniowy dotyka roku, także zastąpione i korygujące."""
    debit_notes: tuple[TimelineNote, ...]
    """Noty obciążeniowe do Faktur z ``invoice_sources``; Nota bez takiej Faktury (zastąpiona
    albo bez Faktury za swój okres), gdy jej data sprzedaży leży w roku."""
    energy_store: StoreYear | None
    """Magazyn energii w roku; ``None`` bez net-meteringu albo bez Faktury z Rozliczeniem OZE
    zakończonej do końca roku."""
    balance: Balance | None
    """Saldo na koniec roku, jak kafelek Salda w Przeglądzie dla Okresu widoku „Rok” (z Notami
    obciążeniowymi wystawionymi po ostatniej Fakturze roku); ``None`` bez Faktury zakończonej
    do końca roku."""
    overpayment: OverpaymentSignal | None
    """Rosnąca nadpłata, gdy Przegląd pokazuje ją dla tego roku w tym samym dniu."""

    @property
    def cost_groups(self) -> tuple[CostGroupRow, ...]:
        """Pięć Grup kosztów (i Pozycje nierozpoznane, gdy są) w kolejności z ``GLOSSARY.md``.
        Razem z Bonifikatami (``current.discounts``) dają Koszt roku."""
        current, earlier = self.current.cost_groups, self.year_earlier
        cost = self.current.period_cost
        return tuple(
            CostGroupRow(
                group=group,
                gross=current.get(group, Decimal(0)),
                share=current.get(group, Decimal(0)) / cost * 100 if cost else None,
                year_earlier=(
                    earlier.cost_groups.get(group, Decimal(0)) if earlier is not None else None
                ),
            )
            for group in CostGroup
            if group is not CostGroup.UNRECOGNIZED
            or group in current
            or (earlier is not None and group in earlier.cost_groups)
        )

    @property
    def balance_sentence(self) -> str:
        """Saldo na koniec roku jednym zdaniem i Rosnąca nadpłata, gdy występuje."""
        result = self.balance
        if result is None:
            return "Saldo na koniec roku: brak Faktury za okres zakończony do końca roku."
        invoice = f"Faktury nr {result.invoice_number}"
        notes = f" {with_debit_notes(result)}" if result.debit_notes else ""
        amount = fmt.zl(abs(result.amount))
        if not result.from_account:
            what = "do zwrotu" if result.overpaid else "do zapłaty"
            return (
                f"Saldo na koniec roku: Faktura nr {result.invoice_number} go nie podaje, "
                f"tylko kwotę {what}: {amount}."
            )
        if result.amount == 0:
            sentence = f"Saldo na koniec roku: rozliczone na zero według {invoice}{notes}."
        else:
            what = "nadpłata" if result.overpaid else "niedopłata"
            sentence = f"Saldo na koniec roku: {what} {amount} według {invoice}{notes}."
        signal = self.overpayment
        if signal is None:
            return sentence
        return (
            f"{sentence} Nadpłata rosła na {len(signal.invoices)} ostatnich Fakturach "
            f"({', '.join(signal.invoices)}), a harmonogram Prognoz przewiduje dalsze wpłaty. "
            "Możecie poprosić Tauron o zwrot nadpłaty albo o obniżenie Prognoz."
        )

    @property
    def lead_sentences(self) -> tuple[str, ...]:
        """2–3 zdania o faktach na start, bez ocen: Energia pobrana a rok wcześniej, udział
        Magazynu energii w poborze i Wygaśnięcie w roku; bez net-meteringu zamiast dwóch
        ostatnich Koszt roku a rok wcześniej."""
        current, earlier = self.current, self.year_earlier
        mark = "≈ " if current.approximate else ""
        earlier_mark = "≈ " if earlier is not None and earlier.approximate else ""
        sentences = [
            _change_sentence(
                "Pobraliście z sieci",
                current.imported_kwh,
                earlier.imported_kwh if earlier is not None else None,
                fmt.kwh,
                mark,
                earlier_mark,
                len(current.months) == 12,
            )
        ]
        discount = current.discount_kwh
        if discount is None:
            sentences.append(
                _change_sentence(
                    "Koszt roku:",
                    current.period_cost,
                    earlier.period_cost if earlier is not None else None,
                    fmt.zl,
                    mark,
                    earlier_mark,
                    len(current.months) == 12,
                )
            )
            return tuple(sentences)
        if current.imported_kwh:
            share = _whole_percent(discount / current.imported_kwh * 100)
            sentences.append(
                f"Magazyn energii pokrył {share}% prądu pobranego z sieci "
                f"({mark}{fmt.kwh(discount)})."
            )
        store = self.energy_store
        if store is not None:
            sentences.append(
                f"Z Magazynu energii wygasło w ciągu roku {fmt.kwh(store.expired_kwh)}."
                if store.expired_kwh
                else "Z Magazynu energii nic nie wygasło w ciągu roku."
            )
        return tuple(sentences)

    @property
    def approximate_parts(self) -> tuple[InvoiceRef, ...]:
        """Faktury za dłuższy okres, z których rok bierze tylko część (≈)."""
        return tuple(ref for ref in self.current.invoices if ref.part_of_longer)

    @property
    def data_gaps_sentence(self) -> str:
        """Zdanie o brakach w danych na górze wydruku."""
        gaps = self.data_gaps
        months = self.current.months
        covered = f"{_months_count(len(months))} ({_month_ranges(months)})"
        if len(months) == 12:
            sentences = ["Dane z Faktur za cały rok."]
        elif gaps.data_until < date(self.year, 12, 31):
            sentences = [f"Dane z Faktur do {fmt.day(gaps.data_until)}: liczby obejmują {covered}."]
        else:
            sentences = [f"Liczby obejmują {covered}."]
        if gaps.months_without_invoice:
            sentences.append(f"Brak Faktury za: {_month_ranges(gaps.months_without_invoice)}.")
        estimated = (
            f"Na odczycie szacunkowym 🟡: {_months_count(len(gaps.estimated_months))} "
            f"({_month_ranges(gaps.estimated_months)})."
            if gaps.estimated_months
            else None
        )
        gaps_text = (
            "Luka (dni bez Faktury): " + ", ".join(fmt.period(g) for g in gaps.gaps) + "."
            if gaps.gaps
            else None
        )
        if estimated is None and gaps_text is None:
            sentences.append("Wszystkie Faktury na odczycie rzeczywistym, bez Luk.")
        else:
            sentences.append(estimated or "Wszystkie Faktury na odczycie rzeczywistym.")
            sentences.append(gaps_text or "Bez Luk.")
        return " ".join(sentences)


def _whole_percent(value: Decimal) -> str:
    return fmt.decimal_pl(value.quantize(Decimal(1), ROUND_HALF_UP))


def _change_sentence(
    start: str,
    current: Decimal,
    earlier: Decimal | None,
    show: Callable[[Decimal], str],
    mark: str,
    earlier_mark: str,
    whole_year: bool,
) -> str:
    """„Pobraliście z sieci 1 080 kWh, o 10% (120 kWh) mniej niż rok wcześniej.” Różnica jest
    przybliżona (≈), gdy którakolwiek z wartości jest."""
    value = f"{start} {mark}{show(current)}"
    if earlier is None:
        return f"{value}; brak danych z poprzedniego roku do porównania."
    year_earlier = "rok wcześniej" + ("" if whole_year else " w tych samych miesiącach")
    if earlier == 0:
        return f"{value}, a {year_earlier} {earlier_mark}{show(earlier)}."
    change = (current - earlier) / earlier * 100
    if change.copy_abs() < 1:
        return f"{value}, prawie tyle samo co {year_earlier} (różnica poniżej 1%)."
    direction = "więcej" if change > 0 else "mniej"
    difference = f"{mark or earlier_mark}{show((current - earlier).copy_abs())}"
    return (
        f"{value}, o {_whole_percent(change.copy_abs())}% ({difference}) {direction} niż "
        f"{year_earlier}."
    )


def _total_days(days: list[Decimal | None]) -> Decimal | None:
    """Suma dni; ``None``, gdy listy nie ma albo którejś wartości nie da się przeliczyć."""
    if not days or None in days:
        return None
    return sum((d for d in days if d is not None), Decimal(0))


def _in_days(days: list[Decimal | None], months: set[int]) -> str:
    """Koniec zdania o Wygaśnięciu: „, mniej więcej tyle, ile dom pobiera z sieci przez 12 dni
    w styczniu.” (miesiąc tylko, gdy jeden); sama kropka, gdy dni nie da się policzyć."""
    total = _total_days(days)
    if total is None:
        return "."
    in_month = f" {fmt.in_month_name(next(iter(months)))}" if len(months) == 1 else ""
    return f", mniej więcej tyle, ile dom pobiera z sieci przez {days_text(total)}{in_month}."


def _months_count(count: int) -> str:
    if count == 1:
        return "1 miesiąc"
    if count % 10 in (2, 3, 4) and count % 100 not in (12, 13, 14):
        return f"{count} miesiące"
    return f"{count} miesięcy"


def _month_ranges(months: Iterable[int]) -> str:
    """Miesiące bez roku, kolejne jako zakres: „styczeń–marzec, maj”."""
    runs: list[list[int]] = []
    for month in sorted(months):
        if runs and runs[-1][-1] == month - 1:
            runs[-1].append(month)
        else:
            runs.append([month])
    return ", ".join(
        MONTH_NAMES[run[0] % 12]
        if len(run) == 1
        else f"{MONTH_NAMES[run[0] % 12]}–{MONTH_NAMES[run[-1] % 12]}"
        for run in runs
    )


def _data_gaps(
    timeline: InvoiceTimeline, history: History, year: DateRange, today: date
) -> DataGaps:
    months = months_of(year)
    with_invoice = {share.month for share in history.shares}
    estimated = {
        m
        for p in timeline.periods
        if p.basis is SettlementBasis.ESTIMATED_READING
        for m in months_of(p.period)
    }
    reached = max(
        i.header.billing_period.end
        for i in history.invoices
        if i.header.billing_period.start <= year.end
    )
    return DataGaps(
        data_until=min(reached, year.end),
        months_without_invoice=tuple(
            m for m in months if last_day(m) < today and m not in with_invoice
        ),
        estimated_months=tuple(m for m in months if m in estimated),
        gaps=tuple(
            DateRange(max(g.start, year.start), min(g.end, year.end))
            for g in timeline.gaps
            if g.overlaps(year)
        ),
    )


def _expiry(
    repository: Repository, ppe_number: str, store: EnergyStore, movement: StoreMovement
) -> StoreExpiry:
    as_of = movement.period.start - timedelta(1)
    # Jak zakładka w dniu stanu przed spadkiem: miesiąc Wygaśnięcia najwcześniej wygasającej
    # porcji (przy Fakturze za kilka miesięcy wcześniejszy niż dzień stanu).
    state = store.state_on(as_of)
    expired_on = [
        p.expires_on
        for p in (state.portions if state is not None else ())
        if p.expires_on is not None and p.expires_on <= as_of and p.remaining_kwh
    ]
    month = month_index(min(expired_on, default=as_of))
    daily = daily_imported(repository, ppe_number, as_of, month).kwh
    return StoreExpiry(
        kwh=movement.expired_kwh,
        day=movement.period.start,
        month=month,
        days=movement.expired_kwh / daily if daily else None,
    )


def _store_year(
    repository: Repository, ppe_number: str, store: EnergyStore, year: int
) -> StoreYear | None:
    end = store.state_on(date(year, 12, 31))
    if end is None:
        return None
    latest = store.state_on(date.max)
    assert latest is not None
    movements = store.movements
    start = store.state_on(date(year - 1, 12, 31))
    first = movements.index(start.movement) + 1 if start is not None else 0
    in_year: tuple[StoreMovement, ...] = movements[first : movements.index(end.movement) + 1]
    if in_year:
        # Stan na start pierwszego ruchu roku: po Luce między Fakturami to inny stan niż na
        # koniec ostatniej Faktury przed rokiem, a bez Luki ten sam (z dokładnością do
        # zaokrąglenia Taurona).
        start_kwh = in_year[0].start_kwh
        start_as_of = in_year[0].period.start - timedelta(1)
    else:
        start_kwh, start_as_of = end.balance_kwh, end.as_of

    def total(kwh: Callable[[StoreMovement], Decimal]) -> Decimal:
        return sum((kwh(m) for m in in_year), Decimal(0))

    return StoreYear(
        start_kwh=start_kwh,
        start_as_of=start_as_of,
        credited_kwh=total(lambda m: m.credited_kwh),
        discount_kwh=total(lambda m: m.discount_kwh),
        expired_kwh=total(lambda m: m.expired_kwh),
        end_kwh=end.balance_kwh,
        end_as_of=end.as_of,
        seller_share_kwh=total(lambda m: m.seller_share_kwh),
        expiries=tuple(
            _expiry(repository, ppe_number, store, m)
            for m in in_year
            if m.kind is MovementKind.EXPIRY
        ),
        outlook=expiry_outlook(repository, ppe_number, end),
        outlook_until=end.expiring_until,
        month_ends=tuple(
            _month_end(store, m, latest.as_of)
            for m in months_of(DateRange(date(year, 1, 1), date(year, 12, 31)))
        ),
    )


def _month_end(store: EnergyStore, month: int, data_end: date) -> StoreMonthEnd:
    state = store.state_on(last_day(month))
    if state is None or last_day(month) > data_end:
        return StoreMonthEnd(month, None, None)
    return StoreMonthEnd(month, state.balance_kwh, state.as_of)


def year_summary(
    repository: Repository, ppe_number: str, year: int, today: date
) -> YearSummary | None:
    """Podsumowanie roku PPE; ``None``, gdy Faktury nie obejmują w całości żadnego miesiąca
    roku (np. PPE bez Faktur w tym roku)."""
    dates = ViewPeriod.of_year(year).dates
    assert dates is not None
    history = History(repository, ppe_number)
    comparison = history.compare(months_of(dates))
    if comparison is None:
        return None
    current, earlier, _missing = comparison
    timeline = invoice_timeline(repository, ppe_number, today)
    assert timeline is not None
    data_gaps = _data_gaps(timeline, history, dates, today)
    year_months = months_of(dates)
    sources = tuple(p for p in timeline.periods if p.period.overlaps(dates))
    source_numbers = {p.number for p in sources}
    store = EnergyStore.from_invoices(repository.list_invoices(ppe_number))
    year_view = Filters(ppe_number=ppe_number, view_period=ViewPeriod.of_year(year))
    return YearSummary(
        year=year,
        current=current,
        year_earlier=earlier,
        data_gaps=data_gaps,
        months=tuple(
            SummaryMonth(
                month=m,
                totals=history.totals([m]) if history.covered(m) else None,
                estimated=m in data_gaps.estimated_months,
            )
            for m in year_months
        ),
        chart=build_chart(history, year_months, year_months, with_year_earlier=True),
        invoice_sources=sources,
        debit_notes=tuple(
            n
            for n in timeline.debit_notes
            if n.invoice_number in source_numbers
            or (n.invoice_number is None and dates.start <= n.sale_date <= dates.end)
        ),
        energy_store=_store_year(repository, ppe_number, store, year),
        balance=balance(repository, year_view),
        overpayment=overpayment_signal(repository, year_view, today),
    )
