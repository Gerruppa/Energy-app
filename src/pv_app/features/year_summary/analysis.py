"""Podsumowanie roku: liczby jednego PPE za rok kalendarzowy.

Czysta analiza na ``Repository``; „dziś” podaje wywołujący. Składa istniejące moduły
(``History`` z Rozkładem na miesiące, oś czasu Faktur) bez własnej logiki liczącej, więc
liczby są te same co w Przeglądzie i Kosztach dla Okresu widoku „Rok”.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date

from pv_app.domain.invoice import DateRange, SettlementBasis
from pv_app.domain.view_period import (
    MONTH_NAMES,
    ViewPeriod,
    last_day,
)
from pv_app.features import formatting as fmt
from pv_app.features.invoice_timeline.analysis import invoice_timeline
from pv_app.features.monthly import History, InvoiceRef, PeriodTotals, months_of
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
class YearSummary:
    year: int
    current: PeriodTotals
    """Sumy miesięcy roku objętych Fakturami w całości (jak Okres widoku „Rok”)."""
    year_earlier: PeriodTotals | None
    """Te same miesiące rok wcześniej; ``None``, gdy Faktury nie obejmują któregoś z nich."""
    data_gaps: DataGaps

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
    repository: Repository, ppe_number: str, history: History, year: DateRange, today: date
) -> DataGaps:
    timeline = invoice_timeline(repository, ppe_number, today)
    assert timeline is not None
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
    return YearSummary(
        year=year,
        current=current,
        year_earlier=earlier,
        data_gaps=_data_gaps(repository, ppe_number, history, dates, today),
    )
