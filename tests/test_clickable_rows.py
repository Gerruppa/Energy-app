"""Kliknięcie w dowolną komórkę wiersza daje numer wiersza i czyści zaznaczenie."""

from types import SimpleNamespace

import pytest
import streamlit as st

from pv_app.features.clickable_rows import take_clicked_row


@pytest.mark.parametrize(("cells", "row"), [([(2, "Okres")], 2), ([], None)])
def test_clicked_cell_gives_its_row_and_clears_selection(
    monkeypatch: pytest.MonkeyPatch, cells: list[tuple[int, str]], row: int | None
) -> None:
    state: dict[str, object] = {"table": SimpleNamespace(selection=SimpleNamespace(cells=cells))}
    monkeypatch.setattr(st, "session_state", state)

    assert take_clicked_row("table") == row
    assert "table" not in state
