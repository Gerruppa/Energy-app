"""Dane z eLicznika a Faktury: sumy kWh z obu źródeł dla każdego Okresu rozliczeniowego.

ADR 0003: Faktura jest źródłem prawdy dla kwot, eLicznik dla rozkładu w czasie; gdy sumy się
różnią, pokazujemy różnicę zamiast ją wyrównywać. Sumy dzienne (z pełnej doby Profilu
godzinowego albo z dziennego Eksportu eLicznika) po Zbilansowaniu godzinowym, bo te ilości
rozlicza Faktura.
"""

from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from pv_app.domain.daily_total import DailyTotal
from pv_app.domain.invoice import DateRange, Invoice, SettlementBasis, Source
from pv_app.domain.period_cost import superseded_invoices
from pv_app.features.base import elicznik_extent
from pv_app.storage.repository import Repository

THRESHOLD_PERCENT = Decimal(2)
"""Różnica powyżej tylu procent (Energia pobrana albo oddana) oznacza okres „do sprawdzenia”."""


@dataclass(frozen=True)
class EnergyComparison:
    """Jedna ilość (Energia pobrana albo oddana) z Faktury i z Sum dziennych z eLicznika."""

    invoice_kwh: Decimal
    elicznik_kwh: Decimal

    @property
    def difference_kwh(self) -> Decimal:
        """eLicznik minus Faktura."""
        return self.elicznik_kwh - self.invoice_kwh

    @property
    def difference_percent(self) -> Decimal | None:
        """Różnica w procentach ilości z Faktury; ``None``, gdy Faktura podaje 0 kWh."""
        if self.invoice_kwh == 0:
            return None
        return self.difference_kwh / self.invoice_kwh * 100

    @property
    def exceeds_threshold(self) -> bool:
        """Różnica powyżej ``THRESHOLD_PERCENT``; przy 0 kWh na Fakturze każda różnica."""
        percent = self.difference_percent
        if percent is None:
            return self.difference_kwh != 0
        return abs(percent) > THRESHOLD_PERCENT


@dataclass(frozen=True)
class PeriodComparison:
    """Okres rozliczeniowy niezastąpionej Faktury obok Sum dziennych z eLicznika."""

    invoice_number: str
    period: DateRange
    basis: SettlementBasis
    energy_source: Source
    """Strona Faktury z Energią pobraną i oddaną."""
    missing_days: int
    """Dni Okresu rozliczeniowego bez Sumy dziennej: bez pełnej doby Profilu godzinowego (23,
    24 albo 25 godzin) i bez Sumy z dziennego Eksportu eLicznika."""
    imported: EnergyComparison | None
    """Energia pobrana; ``None``, gdy Sumy dzienne nie pokrywają okresu w całości."""
    exported: EnergyComparison | None
    """Energia oddana; ``None`` bez fotowoltaiki albo gdy Sumy dzienne nie pokrywają okresu
    w całości."""

    @property
    def to_check(self) -> bool:
        """Różnica powyżej progu w Energii pobranej albo oddanej."""
        return any(c is not None and c.exceeds_threshold for c in (self.imported, self.exported))


@dataclass(frozen=True)
class ProfileComparison:
    """Dane z eLicznika PPE obok jego Faktur."""

    periods: tuple[PeriodComparison, ...]
    """Okresy rozliczeniowe od pierwszego, który dane z eLicznika pokrywają choć jednym dniem, od
    najstarszego. Okres po końcu danych ma wiersz z samymi brakującymi dniami: przypomina
    o wgraniu nowego eksportu z eLicznika."""
    before_elicznik: int
    """Ile niezastąpionych Okresów rozliczeniowych kończy się przed pierwszym dniem danych
    z eLicznika (tylko policzone, bez wiersza: dla tych lat danych zwykle nie ma)."""


def _period_days(period: DateRange) -> list[date]:
    return [period.start + timedelta(days=n) for n in range(period.days)]


def _compare(invoice: Invoice, totals: dict[date, DailyTotal]) -> PeriodComparison:
    period = invoice.header.billing_period
    period_days = _period_days(period)
    covered = [totals[d] for d in period_days if d in totals]
    missing = len(period_days) - len(covered)
    imported = exported = None
    if missing == 0:
        imported = EnergyComparison(
            invoice.imported_kwh, sum((t.imported_kwh for t in covered), Decimal(0))
        )
        if invoice.exported_kwh is not None:
            exported = EnergyComparison(
                invoice.exported_kwh, sum((t.exported_kwh for t in covered), Decimal(0))
            )
    return PeriodComparison(
        invoice_number=invoice.number,
        period=period,
        basis=invoice.settlement_basis,
        energy_source=invoice.energy_source,
        missing_days=missing,
        imported=imported,
        exported=exported,
    )


def profile_comparison(repository: Repository, ppe_number: str) -> ProfileComparison | None:
    """Porównanie dla PPE; ``None``, gdy PPE nie ma ani Profilu godzinowego, ani Sum dziennych."""
    extent = elicznik_extent(repository, ppe_number)
    if extent is None:
        return None
    invoices = repository.list_invoices(ppe_number)
    superseded = superseded_invoices(invoices)
    counted = [i for i in invoices if i.number not in superseded]
    compared = [i for i in counted if i.header.billing_period.end >= extent.start]
    totals: dict[date, DailyTotal] = {}
    if compared:
        days = DateRange(
            min(i.header.billing_period.start for i in compared),
            max(i.header.billing_period.end for i in compared),
        )
        totals = {t.day: t for t in repository.list_daily_totals(ppe_number, days)}
    return ProfileComparison(
        tuple(_compare(i, totals) for i in compared),
        before_elicznik=len(counted) - len(compared),
    )
