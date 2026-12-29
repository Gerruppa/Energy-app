"""Strona „Dane” wybranego PPE: oś czasu Faktur (kompletność i wiarygodność danych), dane
z eLicznika a Faktury, usunięcie Faktury, ostatnie importy z Folderu do importu i przebudowa
bazy z archiwum plików.

Otwierana z paska bocznego, nie jest zakładką: narzędzia porządkowe są dla osoby, która wgrywa
pliki, a nie dla oglądających dashboard.
"""

from datetime import date
from decimal import Decimal
from functools import partial

import streamlit as st

from pv_app.app.data_maintenance import delete_invoice, rebuild
from pv_app.app.import_folder import REJECTED_FOLDER
from pv_app.app.import_page import render_summary
from pv_app.domain.invoice import DocumentKind, SettlementBasis
from pv_app.domain.metering_point import MeteringPoint
from pv_app.domain.view_period import month_index, month_label
from pv_app.features import formatting as fmt
from pv_app.features.base import FeatureContext
from pv_app.features.clickable_rows import ROW_CLICK, take_clicked_row
from pv_app.features.elicznik_comparison.analysis import (
    THRESHOLD_PERCENT,
    ElicznikComparison,
    EnergyComparison,
    PeriodComparison,
    elicznik_comparison,
)
from pv_app.features.invoice_timeline.analysis import (
    InvoiceTimeline,
    TimelinePeriod,
    invoice_timeline,
)
from pv_app.features.invoice_timeline.chart import timeline_figure
from pv_app.features.navigation import (
    DATA_PAGE,
    METERING_POINT_QUERY_KEY,
    forget_view,
    open_invoice,
)
from pv_app.storage.archive import FileArchive
from pv_app.storage.repository import FOLDER_IMPORT_LIMIT, FolderImport, FolderImportOutcome

__all__ = ["DATA_PAGE", "close_data_page", "render_data_page"]

_TIMELINE_KEY = "data_timeline"
_INVOICE_LIST_KEY = "data_invoice_list"
_FOLDER_IMPORTS_KEY = "data_folder_imports"
_PENDING_DELETE = "data_pending_delete"
_CONFIRM_REBUILD = "data_confirm_rebuild"
_REBUILD_SUMMARY = "data_rebuild_summary"
_DELETED = "data_deleted"


def close_data_page() -> None:
    for key in (DATA_PAGE, _PENDING_DELETE, _CONFIRM_REBUILD, _REBUILD_SUMMARY, _DELETED):
        st.session_state.pop(key, None)


def _open(number: str) -> None:
    """Otwiera Fakturę nad stroną „Dane”: pytania i komunikaty strony znikają, a „Wróć”
    z Faktury wraca na nią."""
    close_data_page()
    st.session_state[DATA_PAGE] = True
    open_invoice(number)


def _open_from_timeline() -> None:
    points = st.session_state[_TIMELINE_KEY].selection.points
    del st.session_state[_TIMELINE_KEY]
    number = next((p.get("customdata") for p in points if p.get("customdata")), None)
    if number:
        _open(str(number))


def _open_from_list(numbers: list[str]) -> None:
    row = take_clicked_row(_INVOICE_LIST_KEY)
    if row is not None:
        _open(numbers[row])


def render_data_page(context: FeatureContext, archive: FileArchive) -> None:
    point, today = context.metering_point, context.today
    st.title(f"Dane: {point.icon.emoji} {point.name}")
    st.caption(
        "Skąd biorą się liczby w aplikacji: które okresy mają Fakturę i na jakim odczycie się "
        "ona opiera. Są tu też narzędzia do porządkowania danych."
    )
    if (deleted := st.session_state.pop(_DELETED, None)) is not None:
        st.success(f"Usunięto Fakturę {deleted}.")

    timeline = invoice_timeline(context.repository, point.ppe_number, today)
    if timeline is None:
        st.info("Ten punkt poboru nie ma jeszcze Faktur.")
    else:
        _render_timeline(timeline, today)
        _render_invoices(context, archive, timeline)
        comparison = elicznik_comparison(context.repository, point.ppe_number)
        if comparison is not None:
            _render_elicznik_comparison(comparison)
    _render_folder_imports(context)
    _render_rebuild(context, archive)


def _render_timeline(timeline: InvoiceTimeline, today: date) -> None:
    st.subheader("Oś czasu Faktur")
    st.plotly_chart(
        timeline_figure(timeline, today),
        config={"displayModeBar": False},
        key=_TIMELINE_KEY,
        on_select=_open_from_timeline,
        selection_mode="points",
    )
    estimate = timeline.estimated_months
    window = (
        f"{month_label(month_index(estimate.window.start))} – "
        f"{month_label(month_index(estimate.window.end))}"
    )
    count = len(estimate.months)
    without_invoice = len(estimate.without_invoice)
    verb = "nie mają" if without_invoice in (2, 3, 4) else "nie ma"
    missing = (
        f" {without_invoice} z 12 miesięcy {verb} Faktury, więc nie wiadomo, jaki był odczyt."
        if without_invoice
        else ""
    )
    if count:
        months = ", ".join(month_label(m) for m in estimate.months)
        st.warning(
            f"🟡 Ostatnie 12 miesięcy ({window}): {count} z 12 na odczycie szacunkowym "
            f"({months}). Tauron oszacował stan licznika; kolejna Faktura albo korekta go "
            f"wyrównuje, ale okres zostaje oznaczony.{missing}"
        )
    elif missing:
        st.info(f"Ostatnie 12 miesięcy ({window}): żaden na odczycie szacunkowym.{missing}")
    else:
        st.success(f"🟢 Ostatnie 12 miesięcy ({window}): żaden miesiąc na odczycie szacunkowym.")
    for gap in timeline.gaps:
        st.error(
            f"Luka: brak Faktury {fmt.for_period(gap)} ({fmt.days(gap.days)}). "
            "Wgraj brakującą Fakturę, żeby sumy obejmowały cały okres."
        )
    for overlap in timeline.overlaps:
        first, second = overlap.invoice_numbers
        st.warning(
            f"Nakładanie się: Faktury {first} i {second} rozliczają te same dni "
            f"({fmt.period(overlap.period)}), więc liczą się w sumach dwa razy. "
            "Jeśli jedna z nich jest błędna, usuń ją niżej."
        )
    st.caption(
        "Kliknij okres, żeby otworzyć Fakturę po ludzku. Kolor to Podstawa rozliczenia: "
        "🟢 odczyt rzeczywisty, 🟡 odczyt szacunkowy; ⚪ Prognozy (przerywany kontur) to "
        "zaliczki z harmonogramu, nie wchodzą do sum. Pas „Zastąpione”: Faktury, które "
        "zastąpiła Faktura korygująca (liczy się korekta). ◆ Nota obciążeniowa w dniu sprzedaży."
    )


def _entry(period: TimelinePeriod) -> dict[str, object]:
    document = f"{period.kind.value} {period.number}"
    if period.corrects:
        document += f" (koryguje {period.corrects})"
    if period.superseded_by:
        document += f" — zastąpiona przez {period.superseded_by}"
    return {
        "Okres": fmt.period(period.period),
        "Dokument": document,
        "Podstawa rozliczenia": fmt.BASIS_BADGES[period.basis],
        "Koszt okresu": fmt.zl(period.period_cost),
    }


def _render_invoices(
    context: FeatureContext, archive: FileArchive, timeline: InvoiceTimeline
) -> None:
    st.subheader("Faktury")
    periods = list(reversed(timeline.periods))
    numbers = [p.number for p in periods]
    st.dataframe(
        [_entry(p) for p in periods],
        hide_index=True,
        key=_INVOICE_LIST_KEY,
        on_select=partial(_open_from_list, numbers),
        selection_mode=ROW_CLICK,
    )
    st.caption("Kliknij wiersz, żeby otworzyć Fakturę po ludzku.")

    with st.expander("Usuń Fakturę"):
        st.write(
            "Usuń Fakturę wgraną omyłkowo albo odczytaną błędnie. Znika z bazy i z archiwum "
            "plików, więc przebudowa jej nie przywróci; jej plik można wgrać ponownie."
        )
        number = st.selectbox(
            "Faktura",
            numbers,
            index=None,
            placeholder="Wybierz Fakturę",
            format_func=lambda n: next(
                f"{fmt.period(p.period)} · {p.kind.value} {p.number}"
                for p in periods
                if p.number == n
            ),
        )
        if st.button("Usuń Fakturę…", disabled=number is None):
            st.session_state[_PENDING_DELETE] = number
        pending = st.session_state.get(_PENDING_DELETE)
        if pending is not None:
            chosen = next(p for p in periods if p.number == pending)
            if _confirmed(_PENDING_DELETE, _delete_question(chosen), "Tak, usuń"):
                delete_invoice(context.repository, archive, pending)
                st.session_state[_DELETED] = pending
                st.rerun()


def _delete_question(period: TimelinePeriod) -> str:
    question = f"Na pewno usunąć Fakturę {period.number}? Tego nie da się cofnąć."
    if period.corrects:
        question += (
            f" To Faktura korygująca: po jej usunięciu w sumach znów będzie liczona "
            f"Faktura {period.corrects}."
        )
    if period.superseded_by:
        question += f" Koryguje ją Faktura {period.superseded_by}, która zostaje w aplikacji."
    return question


def _confirmed(key: str, question: str, yes: str) -> bool:
    """Pytanie z przyciskami „tak” i „Anuluj” pod kluczem ``key`` w ``st.session_state``;
    ``True`` po potwierdzeniu (klucz jest już usunięty)."""
    st.warning(question)
    confirm, cancel = st.columns(2)
    if confirm.button(yes, type="primary", key=f"{key}_yes"):
        st.session_state.pop(key, None)
        return True
    if cancel.button("Anuluj", key=f"{key}_cancel"):
        st.session_state.pop(key, None)
        st.rerun()
    return False


def _kwh(value: Decimal) -> str:
    return fmt.kwh(value, decimals=1)


def _difference(comparison: EnergyComparison | None) -> str:
    if comparison is None:
        return ""
    sign = "+" if comparison.difference_kwh > 0 else ""
    text = f"{sign}{_kwh(comparison.difference_kwh)}"
    if (percent := comparison.difference_percent) is not None:
        rounded = round(percent, 1)
        shown = f"{rounded:+.1f}" if rounded else "0.0"
        text += f" ({shown.replace('.', ',')}%)"
    return text


def _status(period: PeriodComparison) -> str:
    if period.missing_days:
        days = "dnia" if period.missing_days == 1 else "dni"
        return f"brakuje {period.missing_days} {days} w danych z eLicznika"
    return "🔴 do sprawdzenia" if period.to_check else "🟢 zgodne"


def _both(comparison: EnergyComparison | None) -> str:
    """„120,0 / 121,5 kWh”: z Faktury, z eLicznika."""
    if comparison is None:
        return ""
    invoice = _kwh(comparison.invoice_kwh).removesuffix(" kWh")
    return f"{invoice} / {_kwh(comparison.elicznik_kwh)}"


def _comparison_entry(period: PeriodComparison) -> dict[str, object]:
    return {
        "Okres rozliczeniowy": fmt.period(period.period),
        "Energia pobrana: Faktura / eLicznik": _both(period.imported),
        "Różnica pobranej": _difference(period.imported),
        "Energia oddana: Faktura / eLicznik": _both(period.exported),
        "Różnica oddanej": _difference(period.exported),
        "Porównanie": _status(period),
    }


def _to_check_message(period: PeriodComparison) -> str:
    parts = [
        f"{name} {_difference(c)}"
        for name, c in (("Energia pobrana", period.imported), ("Energia oddana", period.exported))
        if c is not None and c.exceeds_threshold
    ]
    causes = [
        "granice okresu (Faktura liczy od odczytu licznika, który nie musi przypadać o północy)",
        "brakujące albo powtórzone godziny w danych z eLicznika",
    ]
    if period.basis is SettlementBasis.ESTIMATED_READING:
        causes.insert(0, "odczyt szacunkowy: Tauron oszacował stan licznika na tej Fakturze")
    else:
        causes.append("odczyt szacunkowy na sąsiedniej Fakturze, wyrównany w tym okresie")
    return (
        f"Do sprawdzenia: {fmt.period(period.period)}, Faktura {period.invoice_number} "
        f"({fmt.source(period.energy_source)}): różnica między eLicznikiem a Fakturą: "
        f"{'; '.join(parts)}. Możliwe przyczyny: {'; '.join(causes)}."
    )


def _render_elicznik_comparison(comparison: ElicznikComparison) -> None:
    st.subheader("Dane z eLicznika a Faktury")
    st.caption(
        "Energia pobrana i oddana z Faktury obok Sum dziennych z eLicznika (pełne doby Profilu "
        "godzinowego albo dzienny eksport) po Zbilansowaniu godzinowym, dla każdego Okresu "
        "rozliczeniowego (bez Faktur zastąpionych). Aplikacja bierze kWh z Faktur; "
        "różnicy nie wyrównuje, tylko ją pokazuje. "
        f"Różnica powyżej {fmt.decimal_pl(THRESHOLD_PERCENT)}% oznacza okres do sprawdzenia."
    )
    if comparison.periods:
        st.dataframe([_comparison_entry(p) for p in reversed(comparison.periods)], hide_index=True)
    else:
        st.info(
            "Wszystkie Okresy rozliczeniowe kończą się przed pierwszym dniem danych z eLicznika."
        )
    for period in comparison.periods:
        if period.to_check:
            st.warning(_to_check_message(period))
    if comparison.before_elicznik:
        st.caption(
            f"Okresy rozliczeniowe sprzed pierwszego dnia danych z eLicznika: "
            f"{comparison.before_elicznik} (pominięte)."
        )


_OUTCOMES = {
    FolderImportOutcome.IMPORTED: "✅ zaimportowany",
    FolderImportOutcome.DUPLICATE: "duplikat",
    FolderImportOutcome.REJECTED: "❌ odrzucony",
}
_INVOICE_KINDS = (DocumentKind.SETTLEMENT_INVOICE, DocumentKind.CORRECTING_INVOICE)


def _folder_import_entry(entry: FolderImport, points: dict[str, MeteringPoint]) -> dict[str, str]:
    point = points.get(entry.ppe_number)
    details = entry.reason
    if entry.outcome is FolderImportOutcome.REJECTED:
        details += f" Plik leży w podfolderze {REJECTED_FOLDER}."
    return {
        "Kiedy": f"{entry.imported_at:%d.%m.%Y %H:%M}",
        "Wynik": _OUTCOMES[entry.outcome],
        "Szczegóły": details.strip(),
        "Plik": entry.file_name,
        "Punkt poboru": f"{point.icon.emoji} {point.name}" if point else "",
        "Dokument": f"{entry.kind.value} {entry.document_number}" if entry.kind else "",
    }


def _opens_invoice(entry: FolderImport, context: FeatureContext) -> bool:
    return (
        entry.outcome is FolderImportOutcome.IMPORTED
        and entry.kind in _INVOICE_KINDS
        and context.repository.has_invoice(entry.document_number)
    )


def _open_from_folder_imports(targets: list[tuple[str, str] | None]) -> None:
    """Zaimportowana Faktura otwiera się w widoku Faktury swojego PPE (też innego niż
    oglądany: folder jest wspólny dla wszystkich PPE)."""
    row = take_clicked_row(_FOLDER_IMPORTS_KEY)
    target = targets[row] if row is not None else None
    if target is None:
        return
    slug, number = target
    forget_view()
    st.query_params[METERING_POINT_QUERY_KEY] = slug
    _open(number)


def _render_folder_imports(context: FeatureContext) -> None:
    st.subheader("Ostatnie importy z folderu")
    entries = context.repository.list_folder_imports()
    if not entries:
        st.info(
            "Nie zaimportowano jeszcze żadnego pliku z Folderu do importu. Pliki zapisane do "
            "niego importują się same przy otwarciu strony."
        )
        return
    points = {p.ppe_number: p for p in context.repository.list_metering_points()}
    targets = [
        (points[e.ppe_number].slug, e.document_number)
        if e.ppe_number in points and _opens_invoice(e, context)
        else None
        for e in entries
    ]
    st.dataframe(
        [_folder_import_entry(e, points) for e in entries],
        hide_index=True,
        # Powód odrzucenia obok wyniku; długa nazwa pliku (np. Raportu) nie spycha go w bok.
        column_config={
            "Szczegóły": st.column_config.TextColumn(width="large"),
            "Plik": st.column_config.TextColumn(width="medium"),
        },
        key=_FOLDER_IMPORTS_KEY,
        on_select=partial(_open_from_folder_imports, targets),
        selection_mode=ROW_CLICK,
    )
    st.caption(
        f"Ostatnie {FOLDER_IMPORT_LIMIT} plików wziętych z Folderu do importu, dla "
        "wszystkich punktów poboru, od najnowszego. Kliknij zaimportowaną Fakturę, żeby "
        f"otworzyć ją po ludzku. Odrzucony plik leży w podfolderze {REJECTED_FOLDER} razem "
        "z plikiem tekstowym z powodem."
    )


def _render_rebuild(context: FeatureContext, archive: FileArchive) -> None:
    st.subheader("Przebudowa bazy")
    st.write(
        "Odczytuje od nowa wszystkie pliki z archiwum (Faktury, Noty obciążeniowe, Raporty "
        "wartości godzinowych, Eksporty eLicznika) wszystkich punktów poboru, np. po "
        "poprawce odczytu Faktur. Punkty poboru i ich ustawienia zostają. Plik, którego nie uda "
        "się odczytać, zostaje w archiwum i wraca przy kolejnej przebudowie; tylko Eksport "
        "eLicznika trzeba wtedy wgrać ponownie, bo sam nie podaje punktu poboru."
    )
    if st.button("Przebuduj bazę z archiwum…"):
        st.session_state[_CONFIRM_REBUILD] = True
    if st.session_state.get(_CONFIRM_REBUILD) and _confirmed(
        _CONFIRM_REBUILD,
        "Przebudować bazę? To może potrwać kilkadziesiąt sekund. Dokumenty z plików, których "
        "nie uda się odczytać, znikną z aplikacji do kolejnej udanej przebudowy.",
        "Tak, przebuduj",
    ):
        with st.spinner("Odczytuję pliki z archiwum…"):
            st.session_state[_REBUILD_SUMMARY] = rebuild(context.repository, archive)
        st.rerun()
    summary = st.session_state.get(_REBUILD_SUMMARY)
    if summary is not None:
        render_summary(summary, context.repository.list_metering_points())
