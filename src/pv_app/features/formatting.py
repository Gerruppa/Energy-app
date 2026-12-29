"""Liczby i daty na ekranie, po polsku."""

from datetime import date

from pv_app.domain.formatting import decimal_pl, km, kwh, zl
from pv_app.domain.invoice import DateRange, SettlementBasis, Source
from pv_app.domain.view_period import calendar_month, month_label

__all__ = [
    "BASIS_BADGES",
    "day",
    "days",
    "decimal_pl",
    "duration",
    "during",
    "for_period",
    "in_month",
    "in_month_name",
    "km",
    "kwh",
    "period",
    "source",
    "zl",
]

BASIS_BADGES = {
    SettlementBasis.ACTUAL_READING: "🟢 odczyt rzeczywisty",
    SettlementBasis.ESTIMATED_READING: "🟡 odczyt szacunkowy",
    SettlementBasis.FORECAST: "⚪ Prognoza",
}


def day(value: date) -> str:
    return value.strftime("%d.%m.%Y")


def days(count: int) -> str:
    """„1 dzień”, „5 dni”."""
    return "1 dzień" if count == 1 else f"{count} dni"


def duration(minutes: int) -> str:
    """„4 h 30 min”, „5 h”, „20 min”."""
    hours, rest = divmod(minutes, 60)
    return " ".join([f"{hours} h"] * bool(hours) + [f"{rest} min"] * bool(rest or not hours))


def period(value: DateRange) -> str:
    return f"{day(value.start)} – {day(value.end)}"


def source(value: Source) -> str:
    return f"Faktura {value.invoice_number}, str. {value.page}"


_IN_MONTHS = (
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


def in_month(index: int) -> str:
    """„w październiku 2026” dla ``month_index``."""
    return f"{in_month_name(index)} {index // 12}"


def in_month_name(index: int) -> str:
    """„w październiku” dla ``month_index``, bez roku."""
    return _IN_MONTHS[index % 12]


def for_period(value: DateRange) -> str:
    """„za październik 2026” dla miesiąca kalendarzowego, inaczej „za 01.03.2026 – 31.08.2026”."""
    month = calendar_month(value)
    return f"za {month_label(month)}" if month is not None else f"za {period(value)}"


def during(value: DateRange) -> str:
    """„w październiku 2026” dla miesiąca kalendarzowego, inaczej „w okresie 01.03.2026 – …”."""
    month = calendar_month(value)
    return in_month(month) if month is not None else f"w okresie {period(value)}"
