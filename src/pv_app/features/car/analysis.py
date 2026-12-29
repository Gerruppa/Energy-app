"""Ładowania PPE w Okresie widoku."""

from pv_app.domain.charging import ChargingSession
from pv_app.features.base import Filters
from pv_app.storage.repository import Repository


def charging_log(repository: Repository, filters: Filters) -> list[ChargingSession]:
    """Ładowania rozpoczęte w Okresie widoku, od najnowszego."""
    sessions = repository.list_charging_sessions(filters.ppe_number)
    return [s for s in reversed(sessions) if filters.view_period.includes(s.day)]
