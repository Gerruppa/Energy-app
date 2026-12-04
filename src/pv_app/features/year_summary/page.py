"""Podsumowanie roku do druku (Ctrl+P w przeglądarce).

Strona nie jest zakładką: powłoka pokazuje ją zamiast zakładek, gdy adres ma
``&podsumowanie=RRRR`` (``features/navigation.py``), tak jak widok Faktury. Styl druku chowa
nawigację, pasek boczny i przyciski.
"""

import re
from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal

import streamlit as st

from pv_app.domain.view_period import ViewPeriod
from pv_app.features import formatting as fmt
from pv_app.features.base import FeatureContext
from pv_app.features.monthly import PeriodTotals
from pv_app.features.navigation import close_year_summary
from pv_app.features.print_style import print_style
from pv_app.features.year_summary.analysis import YearSummary, year_summary

PRINT_STYLE = print_style("summary-nav")

TERMS = {
    "imported": (
        "Prąd wzięty z sieci w roku, zmierzony licznikiem i rozliczony na Fakturach. Część "
        "z niego pokrył Magazyn energii (Opust)."
    ),
    "exported": (
        "Prąd z paneli, którego dom w danej chwili nie zużył i który popłynął do sieci. "
        "To nie cała produkcja paneli, bo część zużywacie od razu."
    ),
    "year_cost": (
        "Suma Kosztów okresu z Faktur za rok: Wynik rozliczenia brutto minus Bonifikaty, także "
        "z Not obciążeniowych. Bez Prognoz i nadpłat."
    ),
    "average_price": "Koszt roku podzielony przez Energię pobraną w roku.",
}


def render_year_summary_page(context: FeatureContext, requested: str) -> None:
    st.html(PRINT_STYLE)
    point = context.metering_point
    if re.fullmatch(r"\d{4}", requested) is None:
        _unavailable(f"W adresie strony nie ma roku, tylko „{requested}”.")
        return
    year = int(requested)
    summary = year_summary(context.repository, point.ppe_number, year, context.today)
    if summary is None:
        _unavailable(f"{point.name}: brak Faktur za rok {year}.")
        return
    with st.container(key="summary-nav"):
        st.button(
            "Wróć",
            on_click=close_year_summary,
            args=(ViewPeriod.of_year(year),),
            help="Przegląd z tym rokiem",
        )
        st.caption("Wydruk: Ctrl+P w przeglądarce (drukarka albo „Zapisz jako PDF”).")
    st.title(f"Podsumowanie roku {year}")
    st.markdown(f"**{point.name}** · {point.address}")
    st.markdown(summary.data_gaps_sentence)
    _render_tiles(summary)


def _unavailable(message: str) -> None:
    """Zdanie zamiast strony i droga powrotu (Okres widoku zostaje jak był)."""
    st.warning(message)
    with st.container(key="summary-nav"):
        st.button("Wróć", on_click=close_year_summary)


@dataclass(frozen=True)
class _Tile:
    label: str
    value: str
    notes: list[str]
    help: str


def _change(current: Decimal | None, earlier: Decimal | None) -> str:
    if current is None or earlier is None or earlier == 0:
        return ""
    change = (current - earlier) / earlier * 100
    return f" ({'+' if change > 0 else ''}{fmt.decimal_pl(change.quantize(Decimal(1)))}%)"


def _price(price: Decimal) -> str:
    return f"{fmt.zl(price)}/kWh"


def _render_tiles(summary: YearSummary) -> None:
    current, earlier = summary.current, summary.year_earlier
    mark = "≈ " if current.approximate else ""
    earlier_mark = "≈ " if earlier is not None and earlier.approximate else ""
    same_months = "" if len(current.months) == 12 else " (te same miesiące)"

    def year_earlier(
        value: Callable[[PeriodTotals], Decimal | None], show: Callable[[Decimal], str]
    ) -> str:
        before = value(earlier) if earlier is not None else None
        if before is None:
            return "brak danych za rok wcześniej"
        return (
            f"Rok wcześniej{same_months}: {earlier_mark}{show(before)}"
            f"{_change(value(current), before)}."
        )

    imported_notes = []
    if current.discount_kwh is not None:
        imported_notes.append(f"w tym z Magazynu energii {mark}{fmt.kwh(current.discount_kwh)}")
    imported_notes.append(year_earlier(lambda t: t.imported_kwh, fmt.kwh))
    tiles = [
        _Tile(
            "Pobrane z sieci",
            mark + fmt.kwh(current.imported_kwh),
            imported_notes,
            TERMS["imported"],
        )
    ]
    if current.exported_kwh is not None:
        tiles.append(
            _Tile(
                "Oddane do sieci",
                mark + fmt.kwh(current.exported_kwh),
                [year_earlier(lambda t: t.exported_kwh, fmt.kwh)],
                TERMS["exported"],
            )
        )
    tiles.append(
        _Tile(
            "Koszt roku",
            mark + fmt.zl(current.period_cost),
            [
                f"średnio {mark}{fmt.zl(current.cost_per_month)} na miesiąc",
                year_earlier(lambda t: t.period_cost, fmt.zl),
            ],
            TERMS["year_cost"],
        )
    )
    price = current.average_price
    tiles.append(
        _Tile(
            "Cena średnia kWh",
            mark + _price(price) if price is not None else "—",
            [year_earlier(lambda t: t.average_price, _price)],
            TERMS["average_price"],
        )
    )
    for column, tile in zip(st.columns(len(tiles)), tiles, strict=True):
        column.metric(tile.label, tile.value, help=tile.help)
        column.caption("  \n".join(tile.notes))
    if summary.approximate_parts:
        st.caption(
            "≈ Część liczb pochodzi z Rozkładu na miesiące Faktur za okres dłuższy niż ten rok: "
            + "; ".join(
                f"część Faktury nr {ref.number} za okres {fmt.period(ref.period)}"
                for ref in summary.approximate_parts
            )
            + "."
        )
