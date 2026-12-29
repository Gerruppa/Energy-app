"""Tabela, w której kliknięcie w dowolne miejsce wiersza coś otwiera.

Streamlit zaznacza wiersz (``single-row``) tylko polem po lewej stronie, więc tabele wybierają
komórkę (``ROW_CLICK``), a wiersz bierzemy z niej.
"""

from typing import Literal

import streamlit as st

ROW_CLICK: Literal["single-cell"] = "single-cell"
"""``selection_mode`` dla ``st.dataframe``, którego ``on_select`` woła ``take_clicked_row``."""


def take_clicked_row(key: str) -> int | None:
    """Numer klikniętego wiersza tabeli ``key``; czyści zaznaczenie, żeby po powrocie tabela
    była zwykła. ``None``, gdy zaznaczenie tylko zniknęło."""
    cells = st.session_state[key].selection.cells
    del st.session_state[key]
    return int(cells[0][0]) if cells else None
