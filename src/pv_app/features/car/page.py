"""Zakładka Auto: formularz Ładowania i lista Ładowań w Okresie widoku."""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal
from functools import partial
from uuid import uuid4

import streamlit as st

from pv_app.domain.charging import (
    ChargingSession,
    TimeAndPower,
    charging_errors,
    last_power_kw,
    odometer_warning,
)
from pv_app.domain.metering_point import MeteringPoint
from pv_app.domain.view_period import ViewPeriod, ViewPeriodKind
from pv_app.features import formatting as fmt
from pv_app.features.base import FeatureContext
from pv_app.features.car.analysis import charging_log
from pv_app.features.clickable_rows import ROW_CLICK, take_clicked_row
from pv_app.features.confirmation import confirmed
from pv_app.features.navigation import open_view_period
from pv_app.features.visibility import shows_car
from pv_app.storage.repository import Repository

FORM = "charging_form"
"""Klucz ``st.session_state``: otwarty formularz jako (numer PPE, identyfikator Ładowania albo
``None`` dla nowego)."""
_LIST_ROUND = "charging_list_round"
"""Klucz ``st.session_state``: ile razy kliknięto listę. Lista zostaje na ekranie pod formularzem,
więc tylko nowy klucz tabeli zdejmuje zaznaczenie i ten sam wiersz da się kliknąć ponownie."""
_PENDING_DELETE = "charging_pending_delete"
_NOTICE = "charging_notice"

_METER = "Licznik przy gniazdku"
_TIME_AND_POWER = "Czas i moc (szacunek)"


@dataclass(frozen=True)
class _Notice:
    """Komunikat po zapisie albo usunięciu, pokazany raz."""

    text: str
    saved_day: date | None = None
    warning: str | None = None


class CarFeature:
    id = "auto"
    title = "Auto"
    order = 50

    def is_available(self, repository: Repository, metering_point: MeteringPoint) -> bool:
        return shows_car(repository, metering_point)

    def render(self, context: FeatureContext) -> None:
        _render_notice(context)
        ppe_number = context.metering_point.ppe_number
        sessions = context.repository.list_charging_sessions(ppe_number)
        form_ppe, session_id = st.session_state.get(FORM, (None, None))
        edited = next((s for s in sessions if s.id == session_id), None)
        if form_ppe == ppe_number and (session_id is None or edited is not None):
            _render_form(context, sessions, edited)
        else:
            st.button(
                "Dodaj Ładowanie", type="primary", on_click=_open_form, args=(ppe_number, None)
            )
        _render_list(context)


def _open_form(ppe_number: str, session_id: str | None) -> None:
    _close_form()
    st.session_state[FORM] = (ppe_number, session_id)


def _close_form() -> None:
    for key in (FORM, _PENDING_DELETE):
        st.session_state.pop(key, None)


def _render_notice(context: FeatureContext) -> None:
    notice: _Notice | None = st.session_state.pop(_NOTICE, None)
    if notice is None:
        return
    st.success(notice.text)
    if notice.warning is not None:
        st.warning(notice.warning)
    day = notice.saved_day
    if day is None or context.view_period.includes(day):
        return
    month = ViewPeriod.containing(ViewPeriodKind.MONTH, day)
    st.info(
        f"Nie widać go na liście, bo wybrany Okres widoku to {context.view_period.label}, "
        f"a Ładowanie jest z {fmt.day(day)}."
    )
    st.button(f"Pokaż {month.label}", on_click=open_view_period, args=(month,))


def _render_form(
    context: FeatureContext, sessions: list[ChargingSession], edited: ChargingSession | None
) -> None:
    with st.container(border=True):
        st.subheader("Nowe Ładowanie" if edited is None else f"Ładowanie z {fmt.day(edited.day)}")
        entered = _render_fields(context, sessions, edited)
        save, cancel, delete = st.columns(3)
        if save.button("Zapisz", type="primary"):
            errors = (
                ["Podaj datę Ładowania."]
                if entered is None
                else charging_errors(entered, context.today)
            )
            for error in errors:
                st.error(error)
            if entered is not None and not errors:
                _save(context.repository, sessions, entered, is_new=edited is None)
        cancel.button("Anuluj", on_click=_close_form)
        if edited is None:
            return
        if delete.button("Usuń Ładowanie…"):
            st.session_state[_PENDING_DELETE] = edited.id
        if st.session_state.get(_PENDING_DELETE) == edited.id and confirmed(
            _PENDING_DELETE,
            f"Na pewno usunąć Ładowanie z {fmt.day(edited.day)} ({_energy(edited)})? "
            "Tego nie da się cofnąć.",
            "Tak, usuń",
        ):
            context.repository.delete_charging_session(edited.id)
            _close_form()
            st.session_state[_NOTICE] = _Notice(f"Usunięto Ładowanie z {fmt.day(edited.day)}.")
            st.rerun()


def _save(
    repository: Repository,
    sessions: list[ChargingSession],
    session: ChargingSession,
    *,
    is_new: bool,
) -> None:
    if is_new:
        repository.add_charging_session(session)
    else:
        repository.update_charging_session(session)
    _close_form()
    st.session_state[_NOTICE] = _Notice(
        f"Zapisano Ładowanie z {fmt.day(session.day)}.",
        saved_day=session.day,
        warning=odometer_warning(session, sessions),
    )
    st.rerun()


def _render_fields(
    context: FeatureContext, sessions: list[ChargingSession], edited: ChargingSession | None
) -> ChargingSession | None:
    """Pola formularza i Ładowanie z wpisanych wartości; ``None`` bez daty."""

    def key(field: str) -> str:
        entry = "new" if edited is None else edited.id
        return f"charging_{field}_{context.metering_point.slug}_{entry}"

    day = st.date_input(
        "Data rozpoczęcia",
        value=context.today if edited is None else edited.day,
        format="DD.MM.YYYY",
        help="Ładowanie przez północ zapisz pod dniem, w którym się zaczęło.",
        key=key("day"),
    )
    method = st.radio(
        "Skąd kWh",
        [_METER, _TIME_AND_POWER],
        index=1 if edited is not None and edited.is_estimate else 0,
        horizontal=True,
        help="Energia ładowania to kWh z gniazdka. Bez licznika przy gniazdku aplikacja policzy "
        "ją z czasu i mocy i oznaczy jako szacunek (≈).",
        key=key("method"),
    )
    source: TimeAndPower | None = None
    if method == _TIME_AND_POWER:
        source = _render_time_and_power(sessions, edited, key)
        energy = source.energy_kwh
        if energy > 0:
            st.caption(f"Energia ładowania: ≈ {_kwh(energy)} (szacunek: czas × moc)")
    else:
        energy = _hundredths(
            st.number_input(
                "Energia ładowania (kWh)",
                min_value=0.0,
                # kWh z czasu i mocy to nie odczyt, więc nie podpowiadamy ich jako odczytu.
                value=None if edited is None or edited.is_estimate else float(edited.energy_kwh),
                step=0.1,
                format="%.2f",
                key=key("energy"),
            )
        )
    odometer = st.number_input(
        "Stan licznika auta (km, nieobowiązkowo)",
        min_value=0,
        value=None if edited is None else edited.odometer_km,
        step=1,
        key=key("odometer"),
    )
    note = st.text_input(
        "Notatka (nieobowiązkowo)", value="" if edited is None else edited.note, key=key("note")
    )
    if day is None:
        return None
    return ChargingSession(
        id=uuid4().hex if edited is None else edited.id,
        ppe_number=context.metering_point.ppe_number,
        day=day,
        energy_kwh=energy,
        changed_at=datetime.now(UTC),
        estimated_from=source,
        odometer_km=odometer,
        note=note.strip(),
    )


def _render_time_and_power(
    sessions: list[ChargingSession], edited: ChargingSession | None, key: Callable[[str], str]
) -> TimeAndPower:
    before = edited.estimated_from if edited is not None else None
    hours_before, minutes_before = divmod(before.minutes, 60) if before else (None, None)
    power_before = before.power_kw if before else last_power_kw(sessions)
    hours_column, minutes_column, power_column = st.columns(3)
    hours = hours_column.number_input(
        "Godziny", min_value=0, value=hours_before, step=1, key=key("hours")
    )
    minutes = minutes_column.number_input(
        "Minuty", min_value=0, max_value=59, value=minutes_before, step=1, key=key("minutes")
    )
    power = power_column.number_input(
        "Moc (kW)",
        min_value=0.0,
        value=None if power_before is None else float(power_before),
        step=0.1,
        format="%.2f",
        help="Moc ładowania z gniazdka: z auta, ładowarki albo jej tabliczki.",
        key=key("power"),
    )
    return TimeAndPower((hours or 0) * 60 + (minutes or 0), _hundredths(power))


def _hundredths(value: float | None) -> Decimal:
    """Liczba z pola formularza jako ``Decimal``; puste pole to 0."""
    return Decimal(f"{value or 0:.2f}")


def _kwh(value: Decimal) -> str:
    return fmt.kwh(value, decimals=2)


def _energy(session: ChargingSession) -> str:
    return f"≈ {_kwh(session.energy_kwh)}" if session.is_estimate else _kwh(session.energy_kwh)


def _render_list(context: FeatureContext) -> None:
    st.subheader(f"Ładowania: {context.view_period.label}")
    sessions = charging_log(context.repository, context.filters)
    if not sessions:
        st.info("Brak Ładowań w tym Okresie widoku.")
        return
    list_key = f"charging_list_{st.session_state.get(_LIST_ROUND, 0)}"
    st.dataframe(
        [_entry(s) for s in sessions],
        hide_index=True,
        key=list_key,
        on_select=partial(_open_clicked, list_key, context.metering_point.ppe_number, sessions),
        selection_mode=ROW_CLICK,
    )
    st.caption(
        "Kliknij wiersz, żeby poprawić albo usunąć Ładowanie."
        + (" ≈ to szacunek z czasu i mocy." if any(s.is_estimate for s in sessions) else "")
    )


def _entry(session: ChargingSession) -> dict[str, str]:
    source = session.estimated_from
    return {
        "Data": fmt.day(session.day),
        "Energia ładowania": _energy(session),
        "Skąd kWh": "licznik przy gniazdku"
        if source is None
        else f"szacunek: {fmt.duration(source.minutes)} × {fmt.decimal_pl(source.power_kw)} kW",
        "Stan licznika auta": "" if session.odometer_km is None else fmt.km(session.odometer_km),
        "Notatka": session.note,
    }


def _open_clicked(list_key: str, ppe_number: str, sessions: list[ChargingSession]) -> None:
    row = take_clicked_row(list_key)
    if row is not None:
        st.session_state[_LIST_ROUND] = st.session_state.get(_LIST_ROUND, 0) + 1
        _open_form(ppe_number, sessions[row].id)
