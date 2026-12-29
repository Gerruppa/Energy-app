"""Powłoka Streamlit. Uruchamiana przez ``Start.bat`` (``python -m pv_app``)."""

import os

import streamlit as st

from pv_app.app.data_page import DATA_PAGE, close_data_page, render_data_page
from pv_app.app.feature_tabs import render_feature_tabs
from pv_app.app.home_button import render_home_button
from pv_app.app.import_folder import (
    LeftInFolder,
    folder_message,
    import_from_folder,
    prepare_import_folder,
    waiting_exports,
)
from pv_app.app.import_page import IMPORTING, NEW_METERING_POINT, render_import_page
from pv_app.app.settings import archive_dir, database_path, import_folder_dir, today
from pv_app.app.settings_page import (
    DELETED_METERING_POINT,
    SETTINGS_PAGE,
    close_settings_page,
    render_settings_page,
)
from pv_app.app.streamlit_texts import render_polish_streamlit_texts
from pv_app.app.view_period_switcher import current_view_period, render_view_period_switcher
from pv_app.app.wizard_page import (
    ADDED_FROM_IMPORT_FOLDER,
    ADDING_METERING_POINT,
    FROM_IMPORT_FOLDER,
    render_naming_step,
    render_wizard,
)
from pv_app.domain.view_period import ViewPeriodKind
from pv_app.features import available_features
from pv_app.features.base import FeatureContext, invoice_extent, view_extent
from pv_app.features.invoice_view.page import render_invoice_page
from pv_app.features.navigation import (
    METERING_POINT_QUERY_KEY,
    close_invoice,
    forget_view,
    open_year_summary,
    requested_invoice,
    requested_year_summary,
)
from pv_app.features.year_summary.page import render_year_summary_page
from pv_app.storage.archive import FileArchive
from pv_app.storage.sqlite import SqliteRepository

st.set_page_config(page_title="PV app", page_icon="⚡", layout="wide")
render_polish_streamlit_texts()

repository = SqliteRepository(database_path())
archive = FileArchive(archive_dir())
import_folder = import_folder_dir()

# Faktury nowych PPE zostawione w Folderze do importu (``LeftInFolder``), odczytane raz.
LEFT_IN_IMPORT_FOLDER = "left_in_import_folder"
CHECK_IMPORT_FOLDER = "check_import_folder"


def _close_pages() -> None:
    close_data_page()
    close_settings_page()


def _left_in_import_folder() -> LeftInFolder:
    left = st.session_state.get(LEFT_IN_IMPORT_FOLDER)
    if left is None:
        left = st.session_state[LEFT_IN_IMPORT_FOLDER] = LeftInFolder()
    return left


def _check_import_folder() -> None:
    """Import z Folderu do importu przy każdym przebiegu strony; komunikat na górze strony."""
    prepare_import_folder(import_folder)
    summary = import_from_folder(repository, archive, import_folder, left=_left_in_import_folder())
    message = folder_message(summary) if summary is not None else None
    if summary is None or message is None:
        if st.session_state.get(CHECK_IMPORT_FOLDER):
            waiting = waiting_exports(repository, import_folder)
            st.info(
                "W Folderze do importu nie ma nic nowego poza plikami, o które aplikacja pyta "
                "niżej."
                if waiting or _left_in_import_folder().new_metering_points
                else "W Folderze do importu nie ma nowych plików."
            )
    elif summary.rejected:
        st.warning(message)
    else:
        st.success(message)


def _ask_about_waiting_exports() -> None:
    """Eksport eLicznika bez PPE czeka w folderze: komunikat z przyciskiem do „Wgraj pliki”,
    gdzie użytkownik wybiera PPE (strona „Wgraj pliki” pokazuje te pliki sama)."""
    exports = waiting_exports(repository, import_folder)
    if not exports:
        return
    count = len(exports)
    st.warning(
        f"W Folderze do importu czeka Eksport eLicznika ({exports[0].name}), a aplikacja nie "
        "wie, do którego punktu poboru go dodać."
        if count == 1
        else f"W Folderze do importu czekają Eksporty eLicznika ({count}), a aplikacja nie "
        "wie, do którego punktu poboru je dodać."
    )
    if st.button("Wybierz punkt poboru", key="choose_point_for_waiting_exports"):
        _close_pages()
        st.session_state[IMPORTING] = True
        st.rerun()


def _offer_new_metering_points() -> None:
    """Faktura nowego PPE czeka w folderze: komunikat z adresem i przycisk do kroku nazwy
    kreatora, który zaimportuje Faktury tego PPE z folderu."""
    for new_point in _left_in_import_folder().new_metering_points:
        st.info(
            "W Folderze do importu jest Faktura z nowego punktu poboru "
            f"({new_point.address}). Dodać go?"
        )
        if st.button("Dodaj ten punkt poboru", key=f"add_from_folder_{new_point.ppe_number}"):
            _close_pages()
            st.session_state[NEW_METERING_POINT] = new_point
            st.session_state[FROM_IMPORT_FOLDER] = new_point.ppe_number
            st.rerun()


def _open_import_folder() -> None:
    """Otwiera Folder do importu w Eksploratorze Windows."""
    startfile = getattr(os, "startfile", None)
    if startfile is not None:
        startfile(import_folder)


def _switch_to(slug: str) -> None:
    """Inny PPE ma własny adres strony; Okres widoku, zakładka i otwarta Faktura go nie
    dotyczą, więc otwiera się Przegląd."""
    _close_pages()
    forget_view()
    st.query_params[METERING_POINT_QUERY_KEY] = slug


try:
    _check_import_folder()
    metering_points = repository.list_metering_points()
    if (deleted := st.session_state.pop(DELETED_METERING_POINT, None)) is not None:
        st.success(f"Usunięto punkt poboru {deleted} z jego danymi.")
    if (added := st.session_state.pop(ADDED_FROM_IMPORT_FOLDER, None)) is not None:
        message, with_rejected = added
        (st.warning if with_rejected else st.success)(message)

    if (new_point := st.session_state.get(NEW_METERING_POINT)) is not None:
        render_home_button()
        from_folder = st.session_state.get(FROM_IMPORT_FOLDER) == new_point.ppe_number
        render_naming_step(
            repository, archive, new_point, import_folder=import_folder if from_folder else None
        )
    elif st.session_state.get(ADDING_METERING_POINT):
        render_home_button()
        render_wizard(repository, archive)
    elif st.session_state.get(IMPORTING):
        render_home_button()
        render_import_page(repository, archive, import_folder)
    elif not metering_points:
        st.title("Witaj!")
        st.write(
            "Aplikacja pokazuje koszty i energię z Twoich Faktur Tauron. "
            "Zacznij od dodania punktu poboru — wystarczy dowolna jego Faktura."
        )
        _offer_new_metering_points()
        if st.button("Dodaj punkt poboru", type="primary"):
            st.session_state[ADDING_METERING_POINT] = True
            st.rerun()
    else:
        requested = st.query_params.get(METERING_POINT_QUERY_KEY)
        point = next((p for p in metering_points if p.slug == requested), metering_points[0])
        if requested != point.slug:
            if requested:
                st.info(
                    f"Nie ma punktu poboru o adresie ?{METERING_POINT_QUERY_KEY}={requested} "
                    f"(może został usunięty); pokazuję {point.name}."
                )
                forget_view()
            # Adres strony zawsze wskazuje oglądany PPE, więc da się go zapisać w zakładkach.
            st.query_params[METERING_POINT_QUERY_KEY] = point.slug
        _offer_new_metering_points()
        _ask_about_waiting_exports()
        if st.sidebar.button("Wgraj pliki", type="primary"):
            _close_pages()
            st.session_state[IMPORTING] = True
            st.rerun()
        st.sidebar.button(
            "Otwórz folder do importu",
            help="Pliki zapisane do tego folderu aplikacja importuje sama przy otwarciu strony.",
            on_click=_open_import_folder,
        )
        st.sidebar.button(
            "Sprawdź folder",
            key=CHECK_IMPORT_FOLDER,
            help="Importuje pliki, które pojawiły się w Folderze do importu.",
        )
        if st.sidebar.button("Dane", help="Oś czasu Faktur, usuwanie Faktur, przebudowa bazy"):
            close_settings_page()
            close_invoice()
            st.session_state[DATA_PAGE] = True
            st.rerun()
        if st.sidebar.button(
            "Ustawienia", help="Nazwa, ikona, ładowanie auta, adres strony, usunięcie punktu poboru"
        ):
            close_data_page()
            st.session_state[SETTINGS_PAGE] = True
            st.rerun()
        st.sidebar.subheader("Punkty poboru")
        for other in metering_points:
            # Każdy PPE osobno, bez sum ani porównań między nimi.
            if st.sidebar.button(
                f"{other.icon.emoji} {other.name}",
                key=f"ppe_{other.slug}",
                disabled=other == point,
                width="stretch",
            ):
                _switch_to(other.slug)
                st.rerun()
        if st.sidebar.button("Dodaj punkt poboru"):
            _close_pages()
            st.session_state[ADDING_METERING_POINT] = True
            st.rerun()
        # Widok na start z Faktur; strzałki ◀ ▶ sięgają też do końca Profilu godzinowego.
        view_period = current_view_period(invoice_extent(repository, point.ppe_number))
        extent = view_extent(repository, point.ppe_number)
        context = FeatureContext(
            repository=repository, metering_point=point, view_period=view_period, today=today()
        )
        if st.session_state.get(SETTINGS_PAGE):
            render_home_button()
            render_settings_page(repository, archive, point)
        elif (invoice_number := requested_invoice()) is not None:
            # Przed „Danymi”: Faktura otwarta z tej strony ją zasłania, a „Wróć” do niej wraca.
            render_home_button()
            render_invoice_page(context, archive, invoice_number)
        elif st.session_state.get(DATA_PAGE):
            render_home_button()
            render_data_page(context, archive)
        elif (summary_year := requested_year_summary()) is not None:
            render_home_button()
            render_year_summary_page(context, summary_year)
        else:
            st.title(f"{point.icon.emoji} {point.name}")
            st.caption(point.address)
            render_view_period_switcher(view_period, extent)
            if view_period.kind is ViewPeriodKind.YEAR:
                st.button(
                    "Podsumowanie roku do druku",
                    on_click=open_year_summary,
                    args=(view_period.year,),
                    help="Podsumowanie tego roku do wydruku na A4 (Ctrl+P).",
                )
            render_feature_tabs(available_features(repository, point), context)
finally:
    repository.close()
