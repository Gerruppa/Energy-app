from datetime import date

from pv_app.domain.invoice import DateRange


def test_each_day_runs_from_start_to_end_inclusive() -> None:
    days = DateRange(date(2026, 2, 27), date(2026, 3, 2)).each_day()

    assert days == [date(2026, 2, 27), date(2026, 2, 28), date(2026, 3, 1), date(2026, 3, 2)]


def test_each_day_of_a_one_day_range_is_that_day() -> None:
    assert DateRange(date(2026, 10, 25), date(2026, 10, 25)).each_day() == [date(2026, 10, 25)]
