"""Strona „Wgraj pliki”: wiele PDF-ów Faktur, Raportów wartości godzinowych (xlsx)
i Eksportów eLicznika (CSV godzinowe i dzienne, z wyborem PPE) naraz → podsumowanie
i pytanie o nowe PPE. Eksporty eLicznika, które czekają w Folderze do importu na wybór PPE,
importuje się tu jednym przyciskiem."""

from collections.abc import Sequence
from dataclasses import replace
from pathlib import Path

import streamlit as st

from pv_app.app.batch_import import (
    ImportSummary,
    UploadedFile,
    import_files,
    metering_point_for_elicznik_export,
)
from pv_app.app.import_folder import import_waiting_export, waiting_exports
from pv_app.domain.invoice import DocumentKind
from pv_app.domain.metering_point import MeteringPoint
from pv_app.features.navigation import IMPORTING
from pv_app.storage.archive import FileArchive
from pv_app.storage.repository import Repository

__all__ = [
    "EXISTING_METERING_POINT",
    "IMPORTING",
    "IMPORT_SUMMARY",
    "NEW_METERING_POINT",
    "render_import_page",
    "render_summary",
]

IMPORT_SUMMARY = "import_summary"
"""Klucz ``st.session_state``: podsumowanie ostatniej paczki (``ImportSummary``)."""
NEW_METERING_POINT = "new_metering_point"
"""Klucz ``st.session_state``: ``NewMeteringPoint``, dla którego otwarto kreator."""
ADDED_METERING_POINT = "added_metering_point"
"""Klucz ``st.session_state``: nazwa PPE dodanego kreatorem, który prosi o pozostałe Faktury."""
EXISTING_METERING_POINT = "existing_metering_point"
"""Klucz ``st.session_state``: nazwa PPE, który już był w aplikacji, gdy kreator chciał go
dodać; czekające Faktury trafiły do niego."""
_UPLOADER_ROUND = "import_uploader_round"
_CONFIRM_LEAVE = "import_confirm_leave"


def render_import_page(repository: Repository, archive: FileArchive, import_folder: Path) -> None:
    st.title("Wgraj pliki")
    _render_leave_question()
    if (added := st.session_state.get(ADDED_METERING_POINT)) is not None:
        st.success(
            f"Dodano punkt poboru {added} z jego pierwszą Fakturą. Wgraj teraz pozostałe "
            "Faktury (możesz zaznaczyć wiele PDF-ów naraz), żeby zobaczyć pełną historię, "
            "a potem wróć do widoku głównego."
        )
    if (existing := st.session_state.get(EXISTING_METERING_POINT)) is not None:
        st.info(
            f"Punkt poboru {existing} był już w aplikacji. Dodano do niego Faktury z tej "
            "paczki, a jego nazwa i ustawienia się nie zmieniły."
        )
    st.write(
        "Wybierz jeden lub więcej plików: Faktury Tauron (także korygujące) i Noty "
        "obciążeniowe w PDF-ie, Raporty wartości godzinowych (xlsx) od Tauron Dystrybucji "
        "albo Eksporty eLicznika (CSV, godzinowe albo dzienne). Pliki i dokumenty, które już są "
        "w aplikacji, zostaną pominięte; godziny i dni, które już są w aplikacji, dostaną "
        "wartości z nowszego pliku."
    )
    points = repository.list_metering_points()
    _render_waiting_exports(repository, archive, import_folder, points)
    round_ = st.session_state.setdefault(_UPLOADER_ROUND, 0)
    uploads = st.file_uploader(
        "Faktury (PDF), Raporty wartości godzinowych (xlsx) i Eksporty eLicznika (CSV)",
        type=["pdf", "xlsx", "csv"],
        accept_multiple_files=True,
        key=f"uploads_{round_}",
    )
    chosen = _choose_metering_points(repository, points, uploads or [], round_)
    if st.button("Wgraj", type="primary", disabled=not uploads):
        files = [
            UploadedFile(u.name, u.getvalue(), chosen.get(index))
            for index, u in enumerate(uploads or [])
        ]
        previous: ImportSummary | None = st.session_state.get(IMPORT_SUMMARY)
        with st.spinner("Odczytuję pliki…"):
            # Faktury czekające na nowy PPE z poprzedniej paczki dołączają do tej.
            _start_new_summary(
                import_files(
                    repository,
                    archive,
                    files,
                    waiting=previous.new_metering_points if previous else (),
                )
            )
        # Nowy klucz czyści listę wybranych plików, żeby nie wgrać ich drugi raz.
        st.session_state[_UPLOADER_ROUND] = round_ + 1
        st.rerun()
    summary = st.session_state.get(IMPORT_SUMMARY)
    if summary is not None:
        render_summary(summary, points)


def _waiting_file_count() -> int:
    """Pliki z ostatniej paczki, które czekają na dodanie nowego PPE."""
    summary: ImportSummary | None = st.session_state.get(IMPORT_SUMMARY)
    return summary.waiting_file_count if summary is not None else 0


def _render_leave_question() -> None:
    """Pytanie na górze strony, gdy użytkownik wychodzi, a Faktury czekają na nowy PPE."""
    waiting = _waiting_file_count()
    if not st.session_state.get(_CONFIRM_LEAVE) or not waiting:
        return
    st.warning(
        "Faktury czekające na nowy punkt poboru nie są zapisane. Po wyjściu trzeba będzie "
        f"wgrać je ponownie (plików do ponownego wgrania: {waiting})."
    )
    leave, stay = st.columns(2)
    if leave.button("Wyjdź bez dodawania punktu poboru", type="primary"):
        close_import_page()
        st.rerun()
    if stay.button("Zostań"):
        st.session_state.pop(_CONFIRM_LEAVE, None)
        st.rerun()


def _start_new_summary(summary: ImportSummary) -> None:
    st.session_state[IMPORT_SUMMARY] = summary
    st.session_state.pop(EXISTING_METERING_POINT, None)
    st.session_state.pop(_CONFIRM_LEAVE, None)


def _render_waiting_exports(
    repository: Repository,
    archive: FileArchive,
    import_folder: Path,
    points: Sequence[MeteringPoint],
) -> None:
    """Eksporty eLicznika z Folderu do importu, dla których aplikacja nie wie, czyj to PPE:
    lista PPE i przycisk importu przy każdym; zaimportowany plik znika z folderu."""
    exports = waiting_exports(repository, import_folder)
    if not exports:
        return
    st.subheader("Czeka w Folderze do importu")
    if not points:
        st.info(_NO_METERING_POINT_FOR_EXPORT)
        return
    st.write(
        "Eksport eLicznika nie podaje punktu poboru, a z danych w aplikacji nie wynika, "
        "którego dotyczy. Wybierz punkt poboru i zaimportuj plik."
    )
    default = _default_index(repository, points)
    for path in exports:
        with st.container(border=True):
            ppe_number = _metering_point_select(
                path.name, points, default, key=f"folder_ppe_{path.name}"
            )
            if st.button("Importuj", key=f"folder_import_{path.name}", type="primary"):
                previous: ImportSummary | None = st.session_state.get(IMPORT_SUMMARY)
                summary = import_waiting_export(repository, archive, path, ppe_number)
                # Faktury czekające na nowy PPE z poprzedniej paczki nie przepadają.
                if previous is not None:
                    summary = replace(summary, new_metering_points=previous.new_metering_points)
                _start_new_summary(summary)
                st.rerun()


def _metering_point_select(
    file_name: str, points: Sequence[MeteringPoint], default: int, *, key: str
) -> str:
    """Lista PPE przy Eksporcie eLicznika (plik nie ma numeru PPE); zwraca wybrany numer PPE."""
    names = {p.ppe_number: p.name for p in points}
    ppe_number: str = st.selectbox(
        f"Punkt poboru dla {file_name}",
        list(names),
        index=default,
        format_func=names.__getitem__,
        key=key,
        help="Eksport eLicznika nie podaje numeru punktu poboru: wybierz, którego dotyczą dane.",
    )
    return ppe_number


def _default_index(repository: Repository, points: Sequence[MeteringPoint]) -> int:
    """Na start PPE z ``metering_point_for_elicznik_export``; bez niego pierwszy."""
    default = metering_point_for_elicznik_export(repository)
    return next((i for i, p in enumerate(points) if p.ppe_number == default), 0)


_NO_METERING_POINT_FOR_EXPORT = (
    "Eksport eLicznika nie podaje punktu poboru, a w aplikacji nie ma jeszcze żadnego. "
    "Dodaj punkt poboru, wgrywając jego Fakturę, a potem wgraj Eksport eLicznika."
)


def _choose_metering_points(
    repository: Repository, points: Sequence[MeteringPoint], uploads: Sequence[object], round_: int
) -> dict[int, str]:
    """Lista PPE przy każdym Eksporcie eLicznika (plik nie ma numeru PPE): indeks pliku →
    wybrany PPE. Na start PPE z ``metering_point_for_elicznik_export``."""
    csv_files = [
        (index, name)
        for index, upload in enumerate(uploads)
        if (name := str(getattr(upload, "name", ""))).lower().endswith(".csv")
    ]
    if not csv_files:
        return {}
    if not points:
        st.info(_NO_METERING_POINT_FOR_EXPORT)
        return {}
    default = _default_index(repository, points)
    return {
        index: _metering_point_select(name, points, default, key=f"elicznik_ppe_{round_}_{index}")
        for index, name in csv_files
    }


def close_import_page() -> None:
    for key in (
        IMPORTING,
        IMPORT_SUMMARY,
        ADDED_METERING_POINT,
        EXISTING_METERING_POINT,
        _CONFIRM_LEAVE,
    ):
        st.session_state.pop(key, None)


def leave_import_page() -> bool:
    """Zamyka stronę importu; ``False``, gdy Faktury czekają na nowy PPE: strona zostaje
    otwarta i pyta, czy na pewno wyjść."""
    if st.session_state.get(IMPORTING) and _waiting_file_count():
        st.session_state[_CONFIRM_LEAVE] = True
        return False
    close_import_page()
    return True


def render_summary(summary: ImportSummary, points: Sequence[MeteringPoint] = ()) -> None:
    st.subheader("Podsumowanie")
    waiting = summary.waiting_file_count
    columns = st.columns(4 if waiting else 3)
    columns[0].metric("Zaimportowane", len(summary.imported))
    columns[1].metric("Duplikaty", len(summary.duplicates))
    columns[2].metric("Odrzucone", len(summary.rejected))
    if waiting:
        columns[3].metric("Czekają na nowy punkt poboru", waiting)

    for point in summary.new_metering_points:
        count = len(point.files)
        with st.container(border=True):
            st.write(
                f"To Faktura z nowego punktu poboru ({point.address}). Dodać go?"
                if count == 1
                else f"To Faktury ({count}) z nowego punktu poboru ({point.address}). Dodać go?"
            )
            st.caption(", ".join(point.file_names))
            if st.button("Dodaj punkt poboru", key=f"add_{point.ppe_number}", type="primary"):
                st.session_state[NEW_METERING_POINT] = point
                # Po powrocie z kreatora strona nie pyta od razu o wyjście.
                st.session_state.pop(_CONFIRM_LEAVE, None)
                st.rerun()

    for skipped in summary.rejected:
        st.error(f"**{skipped.file_name}**: {skipped.reason}")
    for skipped in summary.duplicates:
        st.info(f"**{skipped.file_name}**: {skipped.reason}")
    names = {p.ppe_number: p.name for p in points}
    for file in summary.imported:
        target = (
            f" do punktu poboru {names.get(file.ppe_number, file.ppe_number)}"
            if file.kind is DocumentKind.ELICZNIK_EXPORT and file.ppe_number is not None
            else ""
        )
        details = ""
        if file.new_hours is not None:
            details = f" (nowe godziny: {file.new_hours:,})".replace(",", " ")
        elif file.new_days is not None:
            details = f" (nowe dni: {file.new_days:,})".replace(",", " ")
        st.success(
            f"**{file.file_name}**: {file.kind.value} {file.invoice_number}{target}{details}"
        )
        for warning in file.warnings:
            st.warning(f"**{file.file_name}**: {warning}")
