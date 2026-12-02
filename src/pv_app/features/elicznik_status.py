"""Zaległe dane z eLicznika: czy trzeba pobrać nowy Eksport eLicznika.

Wspólne dla Przeglądu i zakładki Dzień po dniu (jak ``store_expiry.py``). Dane z eLicznika
wchodzą wsadowo, z plików pobieranych ręcznie (eksport CSV godzinowy albo dzienny, Raport
wartości godzinowych), więc po kilku tygodniach bez nowego pliku przypominamy o nim, tak jak
o Brakującej Fakturze. Liczy się ostatni dzień z Sumą dzienną, więc sam dzienny eksport
wyłącza przypomnienie.
"""

from dataclasses import dataclass
from datetime import date

from pv_app.domain.invoice import DateRange
from pv_app.features import formatting as fmt
from pv_app.features.base import elicznik_extent
from pv_app.storage.repository import Repository

ELICZNIK_OVERDUE_DAYS = 14
"""Dane z eLicznika są zaległe, gdy ich ostatni dzień z Sumą dzienną jest starszy niż tyle dni."""


@dataclass(frozen=True)
class ElicznikStatus:
    """Koniec danych z eLicznika PPE na dany dzień."""

    last_day: date | None
    """Ostatni dzień z Sumą dzienną (pełna doba Profilu godzinowego — 23, 24 albo 25 godzin —
    albo Suma z dziennego Eksportu eLicznika); ``None``, gdy żaden dzień jej nie ma."""
    days_behind: int | None
    """Ile dni minęło od ``last_day`` do dziś; ``None`` bez dnia z Sumą dzienną."""

    @property
    def overdue(self) -> bool:
        """Zaległe dane z eLicznika: czas pobrać nowy Eksport eLicznika."""
        return self.days_behind is None or self.days_behind > ELICZNIK_OVERDUE_DAYS

    def reminds_in(self, dates: DateRange | None) -> bool:
        """Przypomnienie w Okresie widoku (Dzień po dniu): dane zaległe, a okres sięga za ich
        koniec; ``dates`` ``None`` to cały okres."""
        if not self.overdue:
            return False
        end = self.last_day
        return dates is None or end is None or dates.end > end


def elicznik_status(repository: Repository, ppe_number: str, today: date) -> ElicznikStatus | None:
    """Status danych z eLicznika PPE na ``today``; ``None`` bez Profilu godzinowego i Sum
    dziennych."""
    extent = elicznik_extent(repository, ppe_number)
    if extent is None:
        return None
    totals = repository.list_daily_totals(ppe_number, extent)
    last = totals[-1].day if totals else None
    return ElicznikStatus(last, (today - last).days if last is not None else None)


def reminder_text(status: ElicznikStatus) -> str:
    """Zdanie przypomnienia o nowym Eksporcie eLicznika (zwykły tekst)."""
    end = status.last_day
    where = (
        f"Dane z eLicznika kończą się {fmt.day(end)}."
        if end is not None
        else "Dane z eLicznika nie mają żadnej pełnej doby."
    )
    return f"{where} Pobierz nowy eksport z eLicznika i wgraj go na stronie „Wgraj pliki”."
