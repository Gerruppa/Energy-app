"""Przejścia przez adres strony: PPE (``?ppe=…``), Okres widoku (``&okres=…``), zakładka
(``&zakladka=…``), otwarta Faktura (``&faktura=…``) i Podsumowanie roku (``&podsumowanie=…``),
oraz otwarcie strony importu.

Wspólne dla zakładek i powłoki, więc każda zakładka może otworzyć widok Faktury albo stronę
„Wgraj pliki” bez importowania innej zakładki ani powłoki.
"""

from urllib.parse import urlencode

import streamlit as st

from pv_app.domain.view_period import ViewPeriod

METERING_POINT_QUERY_KEY = "ppe"
VIEW_PERIOD_QUERY_KEY = "okres"
INVOICE_QUERY_KEY = "faktura"
TAB_QUERY_KEY = "zakladka"
YEAR_SUMMARY_QUERY_KEY = "podsumowanie"
IMPORTING = "importing"
"""Klucz ``st.session_state``: strona importu jest otwarta."""


DATA_PAGE = "data_page"
"""Klucz ``st.session_state``: strona „Dane” jest otwarta. Faktura otwarta z niej ją zasłania,
więc „Wróć” wraca do „Danych”."""


def open_view_period(period: ViewPeriod) -> None:
    st.query_params[VIEW_PERIOD_QUERY_KEY] = period.to_query()


def requested_tab() -> str | None:
    """Identyfikator zakładki z adresu strony (``Feature.id``); bez niego Przegląd."""
    return st.query_params.get(TAB_QUERY_KEY) or None


def open_tab(feature_id: str | None) -> None:
    """Ustawia zakładkę w adresie strony; ``None`` to Przegląd, bez klucza w adresie."""
    if feature_id is not None:
        st.query_params[TAB_QUERY_KEY] = feature_id
    elif TAB_QUERY_KEY in st.query_params:
        del st.query_params[TAB_QUERY_KEY]


def requested_invoice() -> str | None:
    """Numer Faktury otwartej w adresie strony."""
    return st.query_params.get(INVOICE_QUERY_KEY) or None


def invoice_href(number: str) -> str:
    """Adres widoku Faktury z bieżącym PPE i Okresem widoku, do linku w HTML (``?…``)."""
    return "?" + urlencode({**st.query_params.to_dict(), INVOICE_QUERY_KEY: number})


def open_invoice(number: str) -> None:
    st.query_params[INVOICE_QUERY_KEY] = number


def close_invoice(view_period: ViewPeriod | None = None) -> None:
    """Wraca do zakładki albo strony „Dane”, z której otwarto Fakturę; z ``view_period`` do
    Przeglądu w tym Okresie widoku („pokaż ten okres w Przeglądzie”)."""
    if INVOICE_QUERY_KEY in st.query_params:
        del st.query_params[INVOICE_QUERY_KEY]
    if view_period is not None:
        st.session_state.pop(DATA_PAGE, None)
        close_year_summary()
        open_view_period(view_period)
        open_tab(None)


def requested_year_summary() -> str | None:
    """Rok Podsumowania roku z adresu strony, tak jak go wpisano (może być nieprawidłowy)."""
    return st.query_params.get(YEAR_SUMMARY_QUERY_KEY) or None


def open_year_summary(year: int) -> None:
    st.query_params[YEAR_SUMMARY_QUERY_KEY] = str(year)


def close_year_summary(view_period: ViewPeriod | None = None) -> None:
    """Zamyka Podsumowanie roku; z ``view_period`` otwiera Przegląd w tym Okresie widoku."""
    if YEAR_SUMMARY_QUERY_KEY in st.query_params:
        del st.query_params[YEAR_SUMMARY_QUERY_KEY]
    if view_period is not None:
        open_view_period(view_period)
        open_tab(None)


def open_main_view() -> None:
    """Otwiera Przegląd oglądanego PPE: usuwa z adresu Fakturę, Podsumowanie roku i zakładkę,
    a Okres widoku zostawia."""
    close_invoice()
    close_year_summary()
    open_tab(None)


def forget_view(*, metering_point: bool = False) -> None:
    """Usuwa z adresu Okres widoku, zakładkę, otwartą Fakturę i Podsumowanie roku (dotyczą
    jednego PPE), z ``metering_point`` także sam PPE."""
    keys = [VIEW_PERIOD_QUERY_KEY, TAB_QUERY_KEY, INVOICE_QUERY_KEY, YEAR_SUMMARY_QUERY_KEY]
    if metering_point:
        keys.append(METERING_POINT_QUERY_KEY)
    for key in keys:
        if key in st.query_params:
            del st.query_params[key]


def open_import() -> None:
    """Otwiera stronę „Wgraj pliki” (np. z przycisku „Wgraj Fakturę” przy Brakującej Fakturze)."""
    st.session_state[IMPORTING] = True
