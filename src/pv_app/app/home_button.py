"""Przycisk powrotu do widoku głównego na górze każdego widoku, który go zastępuje: importu,
kreatora, „Danych”, „Ustawień”, Faktury i Podsumowania roku. Widok główny to Przegląd
wybranego PPE, a przed dodaniem pierwszego PPE ekran powitalny."""

import streamlit as st

from pv_app.app.data_page import close_data_page
from pv_app.app.import_page import leave_import_page
from pv_app.app.settings_page import close_settings_page
from pv_app.app.wizard_page import close_wizard
from pv_app.features.navigation import open_main_view
from pv_app.features.print_style import HOME_BUTTON_KEY


def _go_home() -> None:
    """Zamyka otwarte strony i kreator; Okres widoku zostaje. Gdy Faktury z importu czekają na
    nowy PPE, otwiera stronę importu z pytaniem, czy na pewno wyjść."""
    close_wizard()
    if not leave_import_page():
        return
    close_data_page()
    close_settings_page()
    open_main_view()


def render_home_button() -> None:
    with st.container(key=HOME_BUTTON_KEY):
        st.button(
            "Wróć do widoku głównego", icon=":material/home:", on_click=_go_home, key="go_home"
        )
