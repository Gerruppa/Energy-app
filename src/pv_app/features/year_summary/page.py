"""Podsumowanie roku do druku (Ctrl+P w przeglądarce).

Strona nie jest zakładką: powłoka pokazuje ją zamiast zakładek, gdy adres ma
``&podsumowanie=RRRR`` (``features/navigation.py``), tak jak widok Faktury. Styl druku chowa
nawigację, pasek boczny i przyciski.
"""

import re
from collections.abc import Callable
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

import plotly.graph_objects as go
import streamlit as st

from pv_app.domain.invoice_checks import ENERGY_BALANCE_TOLERANCE_KWH
from pv_app.domain.view_period import MONTH_NAMES, ViewPeriod, first_day
from pv_app.features import formatting as fmt
from pv_app.features.base import FeatureContext
from pv_app.features.invoice_timeline.analysis import TimelineNote, TimelinePeriod
from pv_app.features.monthly import InvoiceRef, PeriodTotals
from pv_app.features.monthly_figure import cost_figure, energy_figure
from pv_app.features.navigation import close_year_summary
from pv_app.features.print_style import print_style
from pv_app.features.terms import group_line
from pv_app.features.year_summary.analysis import (
    DataGaps,
    StoreYear,
    SummaryMonth,
    YearSummary,
    year_summary,
)

SECOND_PAGE = "summary-page-2"
CHART_ROW = "summary-chart-row"
PRINT_STYLE = print_style(
    "summary-nav",
    extra=f"  .st-key-{SECOND_PAGE} {{ break-before: page; }}\n"
    "  .stApp .stPlotlyChart { break-inside: avoid; }\n"
    # Koszt i Magazyn energii obok siebie także na papierze (Streamlit zawija kolumny).
    f'  .st-key-{CHART_ROW} [data-testid="stHorizontalBlock"] {{ display: flex !important; }}\n'
    f'  .st-key-{CHART_ROW} [data-testid="stColumn"] {{ min-width: 0 !important; }}\n',
)
CHART_HEIGHT = 250
PRINT_INK = "#222"
SUPERSCRIPT = str.maketrans("0123456789", "⁰¹²³⁴⁵⁶⁷⁸⁹")

TERMS = {
    "imported": (
        "Prąd wzięty z sieci w ciągu roku, zmierzony licznikiem i rozliczony na Fakturach."
    ),
    "imported_from_store": " Część z niego pokrył Magazyn energii (Opust).",
    "exported": (
        "Prąd z paneli, którego dom w danej chwili nie zużył i który popłynął do sieci. "
        "To nie cała produkcja paneli, bo część zużywacie od razu."
    ),
    "year_cost": (
        "Suma Kosztów okresu z Faktur za rok: Wynik rozliczenia brutto minus Bonifikaty, także "
        "z Not obciążeniowych. Bez Prognoz i nadpłat."
    ),
    "average_price": "Koszt roku podzielony przez Energię pobraną w tym roku.",
}
STORE_FILL = "#f6d58e"
"""Jasny bursztyn (kolor Magazynu energii) z czarnym obrysem: czytelny w czerni i bieli."""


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
    st.markdown(" ".join(summary.lead_sentences))
    _render_tiles(summary)
    if summary.energy_store is not None:
        _render_store(summary.energy_store)
    st.markdown(summary.balance_sentence)
    _render_cost_groups(summary, point.net_metering)
    with st.container(key=SECOND_PAGE):
        _render_charts(summary, point.net_metering)
        _render_month_table(summary, point.net_metering)
        _render_sources(summary)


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
            return "brak danych z poprzedniego roku"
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
            TERMS["imported"]
            + (TERMS["imported_from_store"] if current.discount_kwh is not None else ""),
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


def _minus(kwh: Decimal) -> str:
    """„−10 kWh”, a zero bez znaku."""
    shown = fmt.kwh(kwh)
    return shown if shown == fmt.kwh(Decimal(0)) else f"−{shown}"


def _render_store(store: StoreYear) -> None:
    """Bilans roku Magazynu energii, Udział Sprzedawcy, Wygaśnięcia i zapowiedź (szacunek)."""
    st.subheader("Magazyn energii w roku")
    rounding = (
        f" (stan z Faktury różni się od tego wyliczenia o {fmt.kwh(store.rounding_kwh, 1)}: "
        "zaokrąglenia Taurona albo Luka między Fakturami)"
        if store.rounding_kwh.copy_abs() > ENERGY_BALANCE_TOLERANCE_KWH
        else ""
    )
    st.markdown(
        f"Stan na początku ({fmt.day(store.start_as_of)}) **{fmt.kwh(store.start_kwh)}** → "
        f"przybyło (oddane × Współczynnik opustu) **+{fmt.kwh(store.credited_kwh)}** → "
        f"pokryło prąd pobrany z sieci **{_minus(store.discount_kwh)}** → "
        f"wygasło **{_minus(store.expired_kwh)}** → "
        f"stan na koniec ({fmt.day(store.end_as_of)}) **{fmt.kwh(store.end_kwh)}**{rounding}."
    )
    st.markdown(
        f"Udział Sprzedawcy: {fmt.kwh(store.seller_share_kwh)} oddanej energii nie trafiło do "
        f"Magazynu energii. {store.expired_sentence} {store.outlook_sentence}"
    )


def _percent(share: Decimal | None) -> str:
    if share is None:
        return "—"
    # Groszowe Bonifikaty dają „0%”, nie „-0%”.
    return f"{fmt.decimal_pl(share.quantize(Decimal(1), ROUND_HALF_UP) + 0)}%"


def _render_cost_groups(summary: YearSummary, net_metering: bool) -> None:
    """Grupy kosztów za rok z udziałem w Koszcie roku i rokiem wcześniej, jak zakładka Koszty
    (Bonifikaty osobnym wierszem, bez Akcyzy)."""
    current, earlier = summary.current, summary.year_earlier
    mark = "≈ " if current.approximate else ""
    earlier_mark = "≈ " if earlier is not None and earlier.approximate else ""
    same = "" if len(current.months) == 12 else " (te same miesiące)"

    def year_earlier_cell(value: Decimal | None) -> str:
        return _no_break(earlier_mark + fmt.zl(value)) if value is not None else "brak danych"

    lines = [
        f"| Grupa | Za rok | % Kosztu roku | Rok wcześniej{same} | Co to jest |",
        "|---|--:|--:|--:|---|",
    ]
    lines += [
        f"| {row.group.value} | {_no_break(mark + fmt.zl(row.gross))} | "
        f"{_percent(row.share)} | {year_earlier_cell(row.year_earlier)} | "
        f"{group_line(row.group, net_metering)} |"
        for row in summary.cost_groups
    ]
    cost = current.period_cost
    discounts_share = current.discounts / cost * 100 if cost else None
    if current.discounts or (earlier is not None and earlier.discounts):
        lines.append(
            f"| Bonifikaty | {_no_break(mark + fmt.zl(current.discounts))} | "
            f"{_percent(discounts_share)} | "
            f"{year_earlier_cell(earlier.discounts if earlier is not None else None)} | "
            "Obniżki z Faktur i Not obciążeniowych, z groszowymi zaokrągleniami VAT. |"
        )
    lines.append(
        f"| **Koszt roku** | **{_no_break(mark + fmt.zl(current.period_cost))}** | 100% | "
        f"{year_earlier_cell(earlier.period_cost if earlier is not None else None)} |  |"
    )
    st.subheader("Za co płacicie")
    st.markdown("\n".join(lines))


def _no_break(text: str) -> str:
    """Kwota w jednym wierszu (twarda spacja w ``1 234,56 zł``)."""
    return text.replace(" ", " ")


def _for_print(figure: go.Figure) -> go.Figure:
    """Wykres do druku: niski, bez interakcji, słupki z obrysem, żeby jasne wypełnienie było
    widać na białym papierze. Pobrane i oddane różnią się kierunkiem i jasnością wypełnienia,
    rok wcześniej to przerywany kontur, więc wykres czyta się w czerni i bieli."""
    figure.update_traces(
        marker_line_color=PRINT_INK, marker_line_width=0.6, selector={"type": "bar"}
    )
    # Kolory tła i tekstu wprost: motyw Streamlita w druku daje legendę na ciemnym tle.
    figure.update_layout(
        height=CHART_HEIGHT,
        margin={"l": 10, "r": 10, "t": 24, "b": 6},
        font={"size": 10, "color": PRINT_INK},
        paper_bgcolor="white",
        plot_bgcolor="white",
        legend={
            "orientation": "h",
            "y": 1.16,
            "x": 0,
            "font": {"size": 10, "color": PRINT_INK},
            "bgcolor": "white",
        },
        hovermode=False,
    )
    axis = {"gridcolor": "#d0d0d0", "tickfont": {"color": PRINT_INK}, "title_font_color": PRINT_INK}
    figure.update_xaxes(**axis)
    figure.update_yaxes(**axis)
    figure.update_annotations(font_size=9, font_color=PRINT_INK)
    return figure


def _render_charts(summary: YearSummary, net_metering: bool) -> None:
    chart = summary.chart
    st.subheader(
        "Energia miesiąc po miesiącu: oddana w górę, pobrana w dół"
        if net_metering
        else "Energia pobrana z sieci miesięcznie"
    )
    st.plotly_chart(
        _for_print(energy_figure(chart, net_metering, compare=True)),
        config={"staticPlot": True},
        key="summary_energy_chart",
    )
    # Przy net-meteringu koszt i Magazyn energii obok siebie, żeby strona 2 zmieściła się
    # na jednej kartce A4.
    store = summary.energy_store
    row = st.container(key=CHART_ROW)
    cost_column, store_column = row.columns(2) if store is not None else (row, None)
    with cost_column:
        st.subheader("Koszt miesięcznie")
        st.plotly_chart(
            _for_print(cost_figure(chart, compare=True)),
            config={"staticPlot": True},
            key="summary_cost_chart",
        )
    if store_column is not None:
        assert store is not None
        with store_column:
            st.subheader("Magazyn energii na koniec miesiąca")
            st.plotly_chart(
                _for_print(_store_figure(store)),
                config={"staticPlot": True},
                key="summary_store_chart",
            )
    st.caption(
        "Miesiąc z własną Fakturą to słupek; Faktura za kilka miesięcy to płaski blok na "
        "wysokości średniej miesięcznej (Faktura podaje tylko sumę). Przerywany kontur: Faktury "
        "za ten sam okres rok wcześniej. „?” — miesiąc bez Faktury."
    )


def _store_figure(store: StoreYear) -> go.Figure:
    """Stan Magazynu energii z ostatniej Faktury zakończonej do końca miesiąca, jak kafelek
    w Przeglądzie; liczba nad słupkiem zastępuje kolor w druku."""
    # Wszystkie 12 miesięcy na osi; miesiąc po ostatniej Fakturze zostaje pusty.
    months = store.month_ends
    figure = go.Figure(
        go.Bar(
            x=[MONTH_NAMES[m.month % 12][:3] for m in months],
            y=[float(m.balance_kwh) if m.balance_kwh is not None else None for m in months],
            marker_color=STORE_FILL,
            text=[
                fmt.kwh(m.balance_kwh).removesuffix(" kWh") if m.balance_kwh is not None else ""
                for m in months
            ],
            textfont={"size": 8},
            textposition="outside",
            cliponaxis=False,
            name="Stan na koniec miesiąca",
        )
    )
    figure.update_yaxes(title_text="kWh", rangemode="tozero")
    figure.update_layout(showlegend=False)
    return figure


def _cells(totals: PeriodTotals, mark: str, with_discount: bool, with_exported: bool) -> list[str]:
    cells = [mark + fmt.kwh(totals.imported_kwh)]
    if with_discount:
        discount = totals.discount_kwh
        cells.append(mark + fmt.kwh(discount) if discount is not None else "—")
    if with_exported:
        exported = totals.exported_kwh
        cells.append(mark + fmt.kwh(exported) if exported is not None else "—")
    cells.append(mark + fmt.zl(totals.period_cost))
    return cells


def _footnote(number: int) -> str:
    return "≈" + str(number).translate(SUPERSCRIPT)


def _month_notes(row: SummaryMonth, footnotes: dict[str, int], gaps: DataGaps) -> str:
    notes = [_footnote(footnotes[ref.number]) for ref in row.approximate_parts]
    if row.estimated:
        notes.append("🟡 odczyt szacunkowy")
    if row.month in gaps.months_without_invoice:
        notes.append("brak Faktury")
    elif row.totals is None and first_day(row.month) <= gaps.data_until:
        notes.append("Faktury nie obejmują całego miesiąca")
    return ", ".join(notes)


def _render_month_table(summary: YearSummary, net_metering: bool) -> None:
    """Kolumny oddanych i Magazynu energii tylko przy net-meteringu, jak na wykresie energii."""
    current, earlier = summary.current, summary.year_earlier
    with_discount = net_metering
    with_exported = net_metering
    header = ["Miesiąc", "Pobrane z sieci"]
    if with_discount:
        header.append("w tym z Magazynu energii")
    if with_exported:
        header.append("Oddane do sieci")
    header += ["Koszt", "Uwagi"]
    footnotes: dict[str, int] = {}
    refs: list[InvoiceRef] = []
    for row in summary.months:
        for ref in row.approximate_parts:
            if ref.number not in footnotes:
                footnotes[ref.number] = len(footnotes) + 1
                refs.append(ref)
    blank = ["—"] * (len(header) - 2)
    lines = ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
    for row in summary.months:
        name = MONTH_NAMES[row.month % 12]
        totals = row.totals
        cells = (
            _cells(totals, "≈ " if row.approximate_parts else "", with_discount, with_exported)
            if totals is not None
            else blank
        )
        notes = _month_notes(row, footnotes, summary.data_gaps)
        lines.append(f"| {name} | " + " | ".join(cells) + f" | {notes} |")
    mark = "≈ " if current.approximate else ""
    total_name = "Razem" if len(current.months) == 12 else f"Razem ({len(current.months)} mies.)"
    lines.append(
        f"| **{total_name}** | "
        + " | ".join(f"**{c}**" for c in _cells(current, mark, with_discount, with_exported))
        + " |  |"
    )
    if earlier is None:
        lines.append(
            "| Rok wcześniej | brak danych z poprzedniego roku |" + " |" * (len(header) - 2)
        )
    else:
        earlier_mark = "≈ " if earlier.approximate else ""
        same = "" if len(current.months) == 12 else " (te same miesiące)"
        lines.append(
            f"| Rok wcześniej{same} | "
            + " | ".join(_cells(earlier, earlier_mark, with_discount, with_exported))
            + " |  |"
        )
    st.subheader("Miesiąc po miesiącu")
    # Tabela Markdown, nie st.table: kolumny dopasowują się do treści (jak w widoku Faktury).
    st.markdown("\n".join(lines))
    if refs:
        st.caption(
            " ".join(
                f"{_footnote(footnotes[ref.number])} część Faktury nr {ref.number} za okres "
                f"{fmt.period(ref.period)}."
                for ref in refs
            )
        )


def _invoice_source(source: TimelinePeriod) -> str:
    kind = (
        f"Faktura korygująca nr {source.number} do Faktury nr {source.corrects}"
        if source.corrects is not None
        else f"Faktura nr {source.number}"
    )
    replaced = (
        f", zastąpiona Fakturą korygującą nr {source.superseded_by} (nieliczona)"
        if source.superseded_by is not None
        else ""
    )
    return f"{kind}: {fmt.period(source.period)}, {source.basis.value}{replaced}"


def _note_source(note: TimelineNote) -> str:
    target = (
        f", pomniejsza Fakturę nr {note.invoice_number}" if note.invoice_number is not None else ""
    )
    return f"Nota obciążeniowa nr {note.number}: sprzedaż {fmt.day(note.sale_date)}{target}"


def _render_sources(summary: YearSummary) -> None:
    items = [_invoice_source(s) for s in summary.invoice_sources] + [
        _note_source(n) for n in summary.debit_notes
    ]
    st.caption("Faktury i Noty obciążeniowe użyte w podsumowaniu: " + "; ".join(items) + ".")
