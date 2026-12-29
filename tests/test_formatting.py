"""Odmiana w zdaniach: przyimek przed miesiącem („we wrześniu”), „1 dzień” i „5 dni”."""

from datetime import date

import pytest

from pv_app.domain.invoice import DateRange
from pv_app.domain.view_period import month_index
from pv_app.features import formatting as fmt

YEAR = 2026

IN_MONTHS = (
    "w styczniu",
    "w lutym",
    "w marcu",
    "w kwietniu",
    "w maju",
    "w czerwcu",
    "w lipcu",
    "w sierpniu",
    "we wrześniu",
    "w październiku",
    "w listopadzie",
    "w grudniu",
)


@pytest.mark.parametrize(("offset", "expected"), list(enumerate(IN_MONTHS)))
def test_month_in_a_sentence_has_the_right_preposition(offset: int, expected: str) -> None:
    index = month_index(date(YEAR, offset + 1, 1))

    assert fmt.in_month_name(index) == expected
    assert fmt.in_month(index) == f"{expected} {YEAR}"


def test_calendar_month_period_uses_the_same_preposition() -> None:
    september = DateRange(date(YEAR, 9, 1), date(YEAR, 9, 30))

    assert fmt.during(september) == f"we wrześniu {YEAR}"


def test_day_count_is_inflected() -> None:
    assert [fmt.days(n) for n in (1, 2, 22)] == ["1 dzień", "2 dni", "22 dni"]
