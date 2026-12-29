from collections.abc import Iterable
from datetime import date, datetime

from pv_app.domain.charging import ChargingSession
from pv_app.domain.daily_total import DailyTotal, combine_daily_totals
from pv_app.domain.debit_note import DebitNote
from pv_app.domain.hourly_profile import HourlyReading
from pv_app.domain.invoice import DateRange, Invoice
from pv_app.domain.metering_point import MeteringPoint
from pv_app.storage.repository import FOLDER_IMPORT_LIMIT, FolderImport, SourceFile


class InMemoryRepository:
    """Repository w pamięci, do testów funkcji."""

    def __init__(self) -> None:
        self._metering_points: list[MeteringPoint] = []
        self._invoices: list[Invoice] = []
        self._debit_notes: list[DebitNote] = []
        self._source_files: dict[str, SourceFile] = {}
        self._hourly_readings: dict[tuple[str, datetime, bool], HourlyReading] = {}
        self._daily_totals: dict[tuple[str, date], DailyTotal] = {}
        self._folder_imports: list[FolderImport] = []
        self._charging_sessions: list[ChargingSession] = []

    def add_metering_point(self, metering_point: MeteringPoint) -> None:
        self._metering_points.append(metering_point)

    def list_metering_points(self) -> list[MeteringPoint]:
        return list(self._metering_points)

    def update_metering_point(self, metering_point: MeteringPoint) -> None:
        self._metering_points = [
            metering_point if p.ppe_number == metering_point.ppe_number else p
            for p in self._metering_points
        ]

    def delete_metering_point(self, ppe_number: str) -> list[SourceFile]:
        self._metering_points = [p for p in self._metering_points if p.ppe_number != ppe_number]
        self._invoices = [i for i in self._invoices if i.header.ppe_number != ppe_number]
        self._debit_notes = [n for n in self._debit_notes if n.ppe_number != ppe_number]
        self._hourly_readings = {
            k: r for k, r in self._hourly_readings.items() if r.ppe_number != ppe_number
        }
        self._daily_totals = {
            k: t for k, t in self._daily_totals.items() if t.ppe_number != ppe_number
        }
        self._folder_imports = [e for e in self._folder_imports if e.ppe_number != ppe_number]
        self._charging_sessions = [s for s in self._charging_sessions if s.ppe_number != ppe_number]
        deleted = [f for f in self._source_files.values() if f.ppe_number == ppe_number]
        for source_file in deleted:
            del self._source_files[source_file.sha256]
        return deleted

    def add_invoice(self, invoice: Invoice, *, source_file: SourceFile | None = None) -> None:
        self._invoices.append(invoice)
        if source_file is not None:
            self.add_source_file(source_file)

    def has_invoice(self, number: str) -> bool:
        return any(i.number == number for i in self._invoices)

    def list_invoices(self, ppe_number: str) -> list[Invoice]:
        return sorted(
            (i for i in self._invoices if i.header.ppe_number == ppe_number),
            key=lambda i: (i.header.billing_period.start, i.number),
        )

    def delete_invoice(self, number: str) -> SourceFile | None:
        self._invoices = [i for i in self._invoices if i.number != number]
        source_file = self.find_source_file_for(number)
        if source_file is not None:
            del self._source_files[source_file.sha256]
        return source_file

    def add_debit_note(self, note: DebitNote, *, source_file: SourceFile | None = None) -> None:
        self._debit_notes.append(note)
        if source_file is not None:
            self.add_source_file(source_file)

    def has_debit_note(self, number: str) -> bool:
        return any(n.number == number for n in self._debit_notes)

    def list_debit_notes(self, ppe_number: str) -> list[DebitNote]:
        return sorted(
            (n for n in self._debit_notes if n.ppe_number == ppe_number),
            key=lambda n: (n.issue_date, n.number),
        )

    def add_source_file(self, source_file: SourceFile) -> None:
        self._source_files[source_file.sha256] = source_file

    def find_source_file(self, sha256: str) -> SourceFile | None:
        return self._source_files.get(sha256)

    def list_source_files(self) -> list[SourceFile]:
        return list(self._source_files.values())

    def find_source_file_for(self, document_number: str) -> SourceFile | None:
        return next(
            (f for f in self._source_files.values() if f.invoice_number == document_number),
            None,
        )

    def add_hourly_readings(
        self, readings: Iterable[HourlyReading], *, source_file: SourceFile | None = None
    ) -> int:
        before = len(self._hourly_readings)
        for reading in readings:
            self._hourly_readings[reading.key] = reading
        if source_file is not None:
            self.add_source_file(source_file)
        return len(self._hourly_readings) - before

    def list_hourly_readings(self, ppe_number: str) -> list[HourlyReading]:
        return sorted(
            (r for r in self._hourly_readings.values() if r.ppe_number == ppe_number),
            key=lambda r: (r.hour_end, r.extra_hour),
        )

    def has_hourly_readings(self, ppe_number: str) -> bool:
        return any(r.ppe_number == ppe_number for r in self._hourly_readings.values())

    def hourly_profile_days(self, ppe_number: str) -> DateRange | None:
        days = [r.day for r in self._hourly_readings.values() if r.ppe_number == ppe_number]
        return DateRange(min(days), max(days)) if days else None

    def add_daily_totals(
        self, totals: Iterable[DailyTotal], *, source_file: SourceFile | None = None
    ) -> int:
        before = len(self._daily_totals)
        for total in totals:
            self._daily_totals[total.key] = total
        if source_file is not None:
            self.add_source_file(source_file)
        return len(self._daily_totals) - before

    def list_daily_totals(self, ppe_number: str, days: DateRange) -> list[DailyTotal]:
        return combine_daily_totals(
            (
                r
                for r in self._hourly_readings.values()
                if r.ppe_number == ppe_number and days.start <= r.day <= days.end
            ),
            (
                t
                for t in self._daily_totals.values()
                if t.ppe_number == ppe_number and days.start <= t.day <= days.end
            ),
        )

    def has_daily_totals(self, ppe_number: str) -> bool:
        return any(t.ppe_number == ppe_number for t in self._daily_totals.values())

    def daily_export_days(self, ppe_number: str) -> DateRange | None:
        days = [t.day for t in self._daily_totals.values() if t.ppe_number == ppe_number]
        return DateRange(min(days), max(days)) if days else None

    def clear_documents(self) -> None:
        self._invoices = []
        self._debit_notes = []
        self._source_files = {}
        self._hourly_readings = {}
        self._daily_totals = {}

    def add_charging_session(self, session: ChargingSession) -> None:
        self._charging_sessions.append(session)

    def update_charging_session(self, session: ChargingSession) -> None:
        self._charging_sessions = [
            session if s.id == session.id else s for s in self._charging_sessions
        ]

    def delete_charging_session(self, session_id: str) -> None:
        self._charging_sessions = [s for s in self._charging_sessions if s.id != session_id]

    def list_charging_sessions(self, ppe_number: str) -> list[ChargingSession]:
        return sorted(
            (s for s in self._charging_sessions if s.ppe_number == ppe_number),
            key=lambda s: s.day,
        )

    def add_folder_imports(self, entries: Iterable[FolderImport]) -> None:
        self._folder_imports = [*self._folder_imports, *entries][-FOLDER_IMPORT_LIMIT:]

    def list_folder_imports(self) -> list[FolderImport]:
        return list(reversed(self._folder_imports))
