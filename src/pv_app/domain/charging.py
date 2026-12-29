"""Ładowanie auta w PPE: wpis z formularza zakładki Auto, jego walidacja i ostrzeżenia."""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal

from pv_app.domain.formatting import km

_WATT_HOUR = Decimal("0.001")


@dataclass(frozen=True)
class TimeAndPower:
    """Czas i moc Ładowania, z których policzono Energię ładowania (szacunek)."""

    minutes: int
    power_kw: Decimal

    @property
    def energy_kwh(self) -> Decimal:
        return (self.minutes * self.power_kw / 60).quantize(_WATT_HOUR)


@dataclass(frozen=True)
class ChargingSession:
    """Ładowanie: jedna sesja ładowania auta z gniazdka w PPE."""

    id: str
    """Stały identyfikator wpisu, ten sam po poprawkach."""
    ppe_number: str
    day: date
    """Dzień rozpoczęcia; Ładowanie przez północ należy do niego w całości."""
    energy_kwh: Decimal
    """Energia ładowania."""
    changed_at: datetime
    """Chwila ostatniej zmiany wpisu, w UTC."""
    estimated_from: TimeAndPower | None = None
    """Czas i moc, gdy nie było odczytu; ``None``: kWh z licznika przy gniazdku."""
    odometer_km: int | None = None
    """Stan licznika auta."""
    note: str = ""

    @property
    def is_estimate(self) -> bool:
        return self.estimated_from is not None


def charging_errors(session: ChargingSession, today: date) -> list[str]:
    """Dlaczego Ładowania nie można zapisać; pusta lista, gdy jest poprawne."""
    errors = []
    if session.day > today:
        errors.append("Data Ładowania nie może być z przyszłości.")
    source = session.estimated_from
    if source is not None and source.minutes <= 0:
        errors.append("Czas musi być większy od zera.")
    if source is not None and source.power_kw <= 0:
        errors.append("Moc musi być większa od zera.")
    if session.energy_kwh <= 0 and not errors:
        errors.append("Energia ładowania musi być większa od zera.")
    return errors


def odometer_warning(session: ChargingSession, others: Iterable[ChargingSession]) -> str | None:
    """Ostrzeżenie, gdy stan licznika auta jest mniejszy niż we wcześniejszym Ładowaniu."""
    if session.odometer_km is None:
        return None
    earlier = [
        (other.odometer_km, other.day)
        for other in others
        if other.id != session.id and other.day < session.day and other.odometer_km is not None
    ]
    if not earlier:
        return None
    highest, day = max(earlier)
    if session.odometer_km >= highest:
        return None
    return (
        f"Stan licznika auta {km(session.odometer_km)} jest mniejszy niż {km(highest)} "
        f"we wcześniejszym Ładowaniu z {day:%d.%m.%Y}. Sprawdź oba wpisy."
    )


def last_power_kw(sessions: Iterable[ChargingSession]) -> Decimal | None:
    """Moc z ostatnio zapisanego Ładowania podanego jako czas i moc."""
    estimates = [
        (s.changed_at, s.estimated_from.power_kw) for s in sessions if s.estimated_from is not None
    ]
    return max(estimates)[1] if estimates else None
