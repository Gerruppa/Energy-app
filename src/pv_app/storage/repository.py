from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Protocol

from pv_app.domain.charging import ChargingSession
from pv_app.domain.daily_total import DailyTotal
from pv_app.domain.debit_note import DebitNote
from pv_app.domain.hourly_profile import HourlyReading
from pv_app.domain.invoice import DateRange, DocumentKind, Invoice
from pv_app.domain.metering_point import MeteringPoint


@dataclass(frozen=True)
class SourceFile:
    """Wgrany plik, z którego pochodzi Faktura albo Nota obciążeniowa; rozpoznawany po hashu."""

    sha256: str
    file_name: str
    """Nazwa pliku przy wgraniu."""
    archive_name: str
    """Nazwa kopii w archiwum (``FileArchive``)."""
    invoice_number: str
    """Numer Faktury albo Noty obciążeniowej z tego pliku; dla Raportu wartości godzinowych
    jego zakres dni (``HourlyValuesReport.label``)."""
    ppe_number: str
    """PPE dokumentu z tego pliku (usunięcie PPE usuwa też jego pliki). Pusty tylko przy
    Raporcie wartości godzinowych zapisanym przed tą kolumną, gdy Profil godzinowy miało kilka
    PPE: usunięcie PPE go nie znajdzie (kopia zostaje w archiwum, a przebudowa odrzuca ją jako
    raport nieznanego PPE); każda przebudowa bazy uzupełnia to pole."""


class FolderImportOutcome(StrEnum):
    IMPORTED = "zaimportowany"
    DUPLICATE = "duplikat"
    REJECTED = "odrzucony"


FOLDER_IMPORT_LIMIT = 50
"""Tyle ostatnich wpisów ``FolderImport`` zostaje w bazie; starsze znikają przy zapisie."""


@dataclass(frozen=True)
class FolderImport:
    """Plik wzięty z Folderu do importu: co się z nim stało (strona „Dane”, „Ostatnie importy
    z folderu”). Plik czekający na dodanie PPE nie ma wpisu, dopóki nie trafi do bazy."""

    imported_at: datetime
    file_name: str
    outcome: FolderImportOutcome
    reason: str = ""
    """Duplikat albo odrzucony: dlaczego (po polsku, jak w podsumowaniu importu)."""
    ppe_number: str = ""
    """PPE zaimportowanego dokumentu; pusty, gdy plik nie trafił do bazy (usunięcie PPE usuwa
    tylko wpisy z jego numerem)."""
    document_number: str = ""
    """Numer Faktury albo Noty obciążeniowej; dla Raportu wartości godzinowych i Eksportu
    eLicznika zakres dni."""
    kind: DocumentKind | None = None


class Repository(Protocol):
    """Zapis obiektów domeny i zapytania potrzebne funkcjom dashboardu."""

    def add_metering_point(self, metering_point: MeteringPoint) -> None: ...

    def list_metering_points(self) -> list[MeteringPoint]: ...

    def update_metering_point(self, metering_point: MeteringPoint) -> None:
        """Zapisuje nowe ustawienia (nazwa, ikona, ładowanie auta) PPE o tym numerze PPE."""
        ...

    def delete_metering_point(self, ppe_number: str) -> list[SourceFile]:
        """Usuwa PPE z jego Fakturami, Notami obciążeniowymi, Profilem godzinowym, Sumami
        dziennymi, Ładowaniami, wpisami wgranych plików i wpisami ``FolderImport`` z jego
        numerem; zwraca usunięte wpisy wgranych plików w kolejności wgrania (kopie w archiwum
        usuwa wywołujący)."""
        ...

    def add_invoice(self, invoice: Invoice, *, source_file: SourceFile | None = None) -> None:
        """Zapisuje Fakturę; z ``source_file`` razem z wpisem jej wgranego pliku, oba albo
        żadne (w SQLite jedna transakcja)."""
        ...

    def has_invoice(self, number: str) -> bool: ...

    def list_invoices(self, ppe_number: str) -> list[Invoice]:
        """Faktury PPE (także korygujące i zastąpione) od najstarszego Okresu rozliczeniowego."""
        ...

    def delete_invoice(self, number: str) -> SourceFile | None:
        """Usuwa Fakturę i wpis jej wgranego pliku; zwraca usunięty wpis (kopię w archiwum
        usuwa wywołujący) albo ``None``, gdy Faktura nie miała pliku."""
        ...

    def add_debit_note(self, note: DebitNote, *, source_file: SourceFile | None = None) -> None:
        """Zapisuje Notę obciążeniową; z ``source_file`` jak ``add_invoice``."""
        ...

    def has_debit_note(self, number: str) -> bool: ...

    def list_debit_notes(self, ppe_number: str) -> list[DebitNote]:
        """Noty obciążeniowe PPE od najstarszej daty wystawienia."""
        ...

    def add_source_file(self, source_file: SourceFile) -> None: ...

    def find_source_file(self, sha256: str) -> SourceFile | None: ...

    def list_source_files(self) -> list[SourceFile]:
        """Wgrane pliki w kolejności zapisu (przebudowa bazy wgrywa je w tej kolejności)."""
        ...

    def find_source_file_for(self, document_number: str) -> SourceFile | None:
        """Wgrany plik Faktury albo Noty obciążeniowej o tym numerze."""
        ...

    def add_hourly_readings(
        self, readings: Iterable[HourlyReading], *, source_file: SourceFile | None = None
    ) -> int:
        """Zapisuje godziny Profilu godzinowego; godzina już zapisana (ten sam PPE, koniec
        godziny i ``extra_hour``) dostaje nowe wartości. Zwraca liczbę nowych godzin.
        Z ``source_file`` (Raport wartości godzinowych) godziny i wpis pliku zapisują się
        razem albo wcale."""
        ...

    def list_hourly_readings(self, ppe_number: str) -> list[HourlyReading]:
        """Profil godzinowy PPE od najstarszej godziny."""
        ...

    def has_hourly_readings(self, ppe_number: str) -> bool:
        """Czy PPE ma choć jedną godzinę Profilu godzinowego (bez czytania całego Profilu)."""
        ...

    def hourly_profile_days(self, ppe_number: str) -> DateRange | None:
        """Od pierwszego do ostatniego dnia Profilu godzinowego PPE (bez czytania całego
        Profilu); ``None`` bez Profilu."""
        ...

    def add_daily_totals(
        self, totals: Iterable[DailyTotal], *, source_file: SourceFile | None = None
    ) -> int:
        """Zapisuje Sumy dzienne z dziennego Eksportu eLicznika; dzień już zapisany (ten sam
        PPE i dzień) dostaje nowe wartości. Zwraca liczbę nowych dni. Z ``source_file`` Sumy
        i wpis pliku zapisują się razem albo wcale."""
        ...

    def list_daily_totals(self, ppe_number: str, days: DateRange) -> list[DailyTotal]:
        """Sumy dzienne PPE w zakresie dni, od najstarszego, z obu źródeł: dzień z pełną dobą
        Profilu godzinowego — suma godzin (``has_hours``), inny dzień — Suma dzienna
        z Eksportu eLicznika (``combine_daily_totals``)."""
        ...

    def has_daily_totals(self, ppe_number: str) -> bool:
        """Czy PPE ma choć jedną Sumę dzienną z dziennego Eksportu eLicznika."""
        ...

    def daily_export_days(self, ppe_number: str) -> DateRange | None:
        """Od pierwszego do ostatniego dnia z Sumą dzienną z dziennego Eksportu eLicznika PPE
        (jak ``hourly_profile_days``); ``None`` bez Sum z eksportu."""
        ...

    def clear_documents(self) -> None:
        """Usuwa Faktury, Noty obciążeniowe, wpisy wgranych plików, Profil godzinowy i Sumy
        dzienne przed przebudową bazy z archiwum; PPE, ich ustawienia, Ładowania i wpisy
        ``FolderImport`` zostają."""
        ...

    def add_charging_session(self, session: ChargingSession) -> None: ...

    def update_charging_session(self, session: ChargingSession) -> None:
        """Zapisuje nową treść Ładowania o tym identyfikatorze."""
        ...

    def delete_charging_session(self, session_id: str) -> None: ...

    def list_charging_sessions(self, ppe_number: str) -> list[ChargingSession]:
        """Ładowania PPE od najstarszego dnia, w jednym dniu w kolejności dodania."""
        ...

    def add_folder_imports(self, entries: Iterable[FolderImport]) -> None:
        """Zapisuje wpisy o plikach z Folderu do importu; zostaje ``FOLDER_IMPORT_LIMIT``
        najnowszych."""
        ...

    def list_folder_imports(self) -> list[FolderImport]:
        """Wpisy o plikach z Folderu do importu od najnowszego (wpisy zapisane razem: od
        ostatniego na liście)."""
        ...
