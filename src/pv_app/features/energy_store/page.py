from decimal import Decimal
from functools import partial

import streamlit as st

from pv_app.domain.energy_store import (
    EXPIRING_SOON_MONTHS,
    MovementKind,
    Portion,
    StoreMovement,
    StoreState,
)
from pv_app.domain.invoice_checks import ENERGY_BALANCE_TOLERANCE_KWH
from pv_app.domain.metering_point import MeteringPoint
from pv_app.features import formatting as fmt
from pv_app.features.base import FeatureContext
from pv_app.features.clickable_rows import ROW_CLICK, take_clicked_row
from pv_app.features.energy_store.analysis import EnergyStoreView, energy_store_view
from pv_app.features.energy_store.chart import portions_figure, store_figure
from pv_app.features.navigation import open_invoice
from pv_app.features.store_expiry import (
    ExpiryOutlook,
    lost_kwh,
    lost_portions,
    outlook_help,
    outlook_line,
    validity,
)
from pv_app.features.terms import ESTIMATE_HELP, seller_share_help, store_help
from pv_app.features.visibility import shows_energy_store
from pv_app.storage.repository import Repository

MOVEMENTS_KEY = "store_movements"
ROUNDING_HELP = (
    "Zaokrąglenie Taurona: stan na koniec z Faktury różni się czasem o 1–2 kWh od bilansu "
    "wiersza, bo Tauron rozlicza Magazyn energii godzina po godzinie i zaokrągla. Tak samo "
    f"spadek do {fmt.kwh(ENERGY_BALANCE_TOLERANCE_KWH)} między Fakturami nie jest Wygaśnięciem."
)


class EnergyStoreFeature:
    id = "magazyn"
    title = "Magazyn energii"
    order = 20

    def is_available(self, repository: Repository, metering_point: MeteringPoint) -> bool:
        return shows_energy_store(repository, metering_point)

    def render(self, context: FeatureContext) -> None:
        view = energy_store_view(context.repository, context.filters)
        if view is None:
            st.info("Brak Faktur z Rozliczeniem OZE dla tego punktu poboru.")
            return
        if view.state is None:
            st.info("Żadna Faktura nie kończy się przed końcem wybranego okresu.")
        else:
            _render_state(view, view.state)
        st.subheader("Magazyn energii w czasie", help=ESTIMATE_HELP)
        st.plotly_chart(store_figure(view), config={"displayModeBar": False})
        st.caption(
            "Stan znamy tylko z Faktur: na początku i na koniec każdego okresu. Kropkowana linia "
            "między nimi oznacza, że przebieg w trakcie okresu jest nieznany. Słupki pokazują, "
            "do kiedy ważna jest każda porcja o znanym terminie. Czerwone to porcje ważne najwyżej "
            f"{EXPIRING_SOON_MONTHS} miesiące od dnia stanu, których nie zdążycie odebrać w "
            "całości; dla późniejszych jeszcze tego nie szacujemy."
        )
        _render_movements(view, context.view_period.label)


def _render_state(view: EnergyStoreView, state: StoreState) -> None:
    coefficient = state.movement.discount_coefficient
    balance, expiring, seller = st.columns(3)
    balance.metric("Magazyn energii", fmt.kwh(state.balance_kwh), help=store_help(coefficient))
    balance.caption(f"Stan na {fmt.day(state.as_of)}, {fmt.source(state.source)}")
    expiring.metric(
        f"Wygaśnie do {fmt.day(state.expiring_until)}",
        fmt.kwh(lost_kwh(view.outlook)),
        help="Ile kWh wygaśnie, zanim zdążycie je odebrać. " + ESTIMATE_HELP,
    )
    expiring.caption(expiring_caption(state))
    seller.metric(
        "Udział Sprzedawcy",
        fmt.kwh(view.seller_share_kwh),
        help=seller_share_help(coefficient),
    )
    seller.caption("z Faktur w tabeli niżej (część Energii oddanej)")
    if state.portions:
        st.plotly_chart(
            portions_figure(state, lost_portions(view.outlook)), config={"displayModeBar": False}
        )
        st.caption(
            " · ".join(_portion_text(p, view.outlook) for p in state.portions) + " (szacunek)"
        )
        for item in view.outlook:
            st.caption(f"{outlook_line(item)} (szacunek)", help=outlook_help(item))
    with st.expander("Co to jest Magazyn energii?"):
        st.write(f"{store_help(coefficient)} {ESTIMATE_HELP}")


def expiring_caption(state: StoreState) -> str:
    """Podpis kafelka „Wygaśnie do …”: ile kWh ma termin do tego dnia, a ile termin nieznany."""
    if state.expiring:
        text = f"szacunek; porcje ważne najdalej do tego dnia: {fmt.kwh(state.expiring_kwh)}"
    else:
        text = "szacunek; żadna porcja o znanym terminie nie traci do tego dnia ważności"
    undated = sum((p.remaining_kwh for p in state.portions if p.expires_on is None), Decimal(0))
    if undated > 0:
        text += f"; termin {fmt.kwh(undated)} sprzed pierwszej Faktury jest nieznany"
    return text


def _portion_text(portion: Portion, outlook: tuple[ExpiryOutlook, ...]) -> str:
    amount = fmt.kwh(portion.remaining_kwh)
    if portion.expires_on is None:
        return f"{amount} sprzed pierwszej Faktury"
    return f"{amount} {validity(portion, outlook)} {fmt.day(portion.expires_on)}"


def _render_movements(view: EnergyStoreView, period_label: str) -> None:
    st.subheader(
        "Ruch w Magazynie energii, Faktura po Fakturze",
        help="W każdym wierszu: na początku + przybyło − w tym z Magazynu − wygasło = na koniec, "
        f"z dokładnością do zaokrąglenia Taurona. {ROUNDING_HELP} Wygaśnięcie widać jako "
        "spadek stanu na początku Faktury poniżej stanu na koniec poprzedniej Faktury (większy niż "
        f"{fmt.kwh(ENERGY_BALANCE_TOLERANCE_KWH)}); Faktura "
        "nie podaje go wprost.",
    )
    if not view.movements:
        st.info(f"Brak Faktur za {period_label}.")
        return
    rounding = any(m.rounding_kwh for m in view.movements)
    st.dataframe(
        [_movement_entry(m, rounding) for m in view.movements],
        hide_index=True,
        key=MOVEMENTS_KEY,
        on_select=partial(_open_selected, [m.invoice_number for m in view.movements]),
        selection_mode=ROW_CLICK,
    )
    st.caption(
        "Kliknij wiersz, żeby otworzyć Fakturę po ludzku. Stany na początku i na koniec są "
        "z Faktur. „W tym z Magazynu” to część prądu pobranego z sieci pokryta z Magazynu "
        "energii (na Fakturze: Opust): pobrane z sieci minus kWh, za które Faktura liczy "
        "cenę energii. Wygasło: stan na koniec poprzedniej Faktury minus stan na początku "
        "następnej." + (f" {ROUNDING_HELP}" if rounding else "")
    )


def _movement_entry(movement: StoreMovement, rounding: bool) -> dict[str, object]:
    """Wiersz tabeli; z ``rounding`` także kolumna zaokrąglenia Taurona."""

    def change(sign: str, value: Decimal) -> str:
        return f"{sign}{fmt.kwh(value)}" if value else "—"

    if movement.kind is MovementKind.EXPIRY:
        label = f"Wygaśnięcie przed {fmt.day(movement.period.start)}"
        source = f"{fmt.source(movement.start_source)} → {fmt.source(movement.end_source)}"
    else:
        label = fmt.period(movement.period)
        source = fmt.source(movement.end_source)
    coefficient = fmt.decimal_pl(movement.discount_coefficient)
    entry: dict[str, object] = {
        "Okres": label,
        "Na początku": fmt.kwh(movement.start_kwh),
        f"+ przybyło (×{coefficient})": change("+", movement.credited_kwh),
        "Pobrane z sieci": change("", movement.imported_kwh),
        "− w tym z Magazynu": change("−", movement.discount_kwh),
        "− wygasło": change("−", movement.expired_kwh),
        "Na koniec": fmt.kwh(movement.end_kwh),
    }
    if rounding:
        entry["Zaokrąglenie Taurona"] = change(
            "+" if movement.rounding_kwh > 0 else "", movement.rounding_kwh
        )
    entry["Udział Sprzedawcy"] = change("", movement.seller_share_kwh)
    entry["Źródło"] = source
    return entry


def _open_selected(numbers: list[str]) -> None:
    """Otwiera Fakturę z klikniętego wiersza."""
    row = take_clicked_row(MOVEMENTS_KEY)
    if row is not None:
        open_invoice(numbers[row])
