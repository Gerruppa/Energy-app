import sqlite3
from collections.abc import Iterable
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

from pv_app.domain.charging import ChargingSession, TimeAndPower
from pv_app.domain.daily_total import DailyTotal, combine_daily_totals
from pv_app.domain.debit_note import DebitNote
from pv_app.domain.hourly_profile import HourlyReading, day_of_hour
from pv_app.domain.invoice import DateRange, DocumentKind, Invoice
from pv_app.domain.metering_point import MeteringPoint, SiteIcon
from pv_app.storage.codec import from_json, to_json
from pv_app.storage.repository import (
    FOLDER_IMPORT_LIMIT,
    FolderImport,
    FolderImportOutcome,
    SourceFile,
)

_MIGRATIONS = (
    """
    CREATE TABLE IF NOT EXISTS metering_point (
        ppe_number TEXT PRIMARY KEY,
        name       TEXT NOT NULL,
        slug       TEXT NOT NULL UNIQUE
    );
    """,
    """
    ALTER TABLE metering_point ADD COLUMN icon TEXT NOT NULL DEFAULT 'inne';
    ALTER TABLE metering_point ADD COLUMN charges_car INTEGER NOT NULL DEFAULT 0;
    ALTER TABLE metering_point ADD COLUMN address TEXT NOT NULL DEFAULT '';
    ALTER TABLE metering_point ADD COLUMN net_metering INTEGER NOT NULL DEFAULT 0;
    CREATE TABLE invoice (
        number       TEXT PRIMARY KEY,
        ppe_number   TEXT NOT NULL,
        period_start TEXT NOT NULL,
        period_end   TEXT NOT NULL,
        payload      TEXT NOT NULL
    );
    CREATE INDEX invoice_by_ppe ON invoice (ppe_number, period_start);
    """,
    """
    CREATE TABLE source_file (
        sha256         TEXT PRIMARY KEY,
        file_name      TEXT NOT NULL,
        archive_name   TEXT NOT NULL,
        invoice_number TEXT NOT NULL
    );
    """,
    """
    CREATE TABLE debit_note (
        number     TEXT PRIMARY KEY,
        ppe_number TEXT NOT NULL,
        issue_date TEXT NOT NULL,
        payload    TEXT NOT NULL
    );
    CREATE INDEX debit_note_by_ppe ON debit_note (ppe_number, issue_date);
    """,
    """
    CREATE TABLE hourly_reading (
        ppe_number              TEXT NOT NULL,
        hour_end                TEXT NOT NULL,
        extra_hour              INTEGER NOT NULL,
        imported_kwh            TEXT NOT NULL,
        exported_kwh            TEXT NOT NULL,
        unbalanced_imported_kwh TEXT NOT NULL,
        unbalanced_exported_kwh TEXT NOT NULL,
        PRIMARY KEY (ppe_number, hour_end, extra_hour)
    ) WITHOUT ROWID;
    """,
    # PPE pliku: z Faktury albo Noty obciążeniowej o jego numerze; Raport wartości godzinowych
    # nie zostawia numeru, więc dostaje PPE Profilu godzinowego, gdy ten jest tylko jeden
    # (inaczej zostaje pusty do przebudowy bazy).
    """
    ALTER TABLE source_file ADD COLUMN ppe_number TEXT NOT NULL DEFAULT '';
    UPDATE source_file SET ppe_number = COALESCE(
        (SELECT ppe_number FROM invoice WHERE number = source_file.invoice_number),
        (SELECT ppe_number FROM debit_note WHERE number = source_file.invoice_number),
        CASE WHEN (SELECT COUNT(DISTINCT ppe_number) FROM hourly_reading) = 1
            THEN (SELECT ppe_number FROM hourly_reading LIMIT 1) END,
        ''
    );
    """,
    """
    CREATE TABLE daily_total (
        ppe_number              TEXT NOT NULL,
        day                     TEXT NOT NULL,
        imported_kwh            TEXT NOT NULL,
        exported_kwh            TEXT NOT NULL,
        unbalanced_imported_kwh TEXT NOT NULL,
        unbalanced_exported_kwh TEXT NOT NULL,
        PRIMARY KEY (ppe_number, day)
    ) WITHOUT ROWID;
    """,
    """
    CREATE TABLE folder_import (
        imported_at     TEXT NOT NULL,
        file_name       TEXT NOT NULL,
        outcome         TEXT NOT NULL,
        reason          TEXT NOT NULL,
        ppe_number      TEXT NOT NULL,
        document_number TEXT NOT NULL,
        kind            TEXT
    );
    """,
    # Czas i moc (``minutes``, ``power_kw``) są tylko przy Energii ładowania z szacunku.
    """
    CREATE TABLE charging_session (
        id          TEXT PRIMARY KEY,
        ppe_number  TEXT NOT NULL,
        day         TEXT NOT NULL,
        energy_kwh  TEXT NOT NULL,
        minutes     INTEGER,
        power_kw    TEXT,
        odometer_km INTEGER,
        note        TEXT NOT NULL,
        changed_at  TEXT NOT NULL
    );
    CREATE INDEX charging_session_by_ppe ON charging_session (ppe_number, day);
    """,
)
"""Kolejne wersje schematu; ``PRAGMA user_version`` mówi, ile już wykonano."""


_SOURCE_FILE_COLUMNS = "sha256, file_name, archive_name, invoice_number, ppe_number"


def _charging_row(session: ChargingSession) -> tuple[str | int | None, ...]:
    """Kolumny ``charging_session`` z identyfikatorem na końcu, wspólne dla dodania i zmiany."""
    source = session.estimated_from
    return (
        session.ppe_number,
        session.day.isoformat(),
        str(session.energy_kwh),
        None if source is None else source.minutes,
        None if source is None else str(source.power_kw),
        session.odometer_km,
        session.note,
        session.changed_at.isoformat(),
        session.id,
    )


class SqliteRepository:
    """Repository w pliku SQLite, używane przez aplikację.

    Faktura jest zapisana w całości jako JSON (``payload``); kolumny obok służą zapytaniom.
    """

    def __init__(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self._connection = sqlite3.connect(path)
        self._migrate()

    def _migrate(self) -> None:
        (version,) = self._connection.execute("PRAGMA user_version").fetchone()
        for number, script in enumerate(_MIGRATIONS[version:], version + 1):
            with self._connection:
                self._connection.executescript(script)
                self._connection.execute(f"PRAGMA user_version = {number}")

    def close(self) -> None:
        self._connection.close()

    def add_metering_point(self, metering_point: MeteringPoint) -> None:
        with self._connection:
            self._connection.execute(
                "INSERT INTO metering_point"
                " (ppe_number, name, slug, icon, charges_car, address, net_metering)"
                " VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    metering_point.ppe_number,
                    metering_point.name,
                    metering_point.slug,
                    metering_point.icon.value,
                    metering_point.charges_car,
                    metering_point.address,
                    metering_point.net_metering,
                ),
            )

    def list_metering_points(self) -> list[MeteringPoint]:
        rows = self._connection.execute(
            "SELECT ppe_number, name, slug, icon, charges_car, address, net_metering"
            " FROM metering_point ORDER BY rowid"
        ).fetchall()
        return [
            MeteringPoint(
                ppe_number=r[0],
                name=r[1],
                slug=r[2],
                icon=SiteIcon(r[3]),
                charges_car=bool(r[4]),
                address=r[5],
                net_metering=bool(r[6]),
            )
            for r in rows
        ]

    def update_metering_point(self, metering_point: MeteringPoint) -> None:
        with self._connection:
            self._connection.execute(
                "UPDATE metering_point SET name = ?, slug = ?, icon = ?, charges_car = ?,"
                " address = ?, net_metering = ? WHERE ppe_number = ?",
                (
                    metering_point.name,
                    metering_point.slug,
                    metering_point.icon.value,
                    metering_point.charges_car,
                    metering_point.address,
                    metering_point.net_metering,
                    metering_point.ppe_number,
                ),
            )

    def delete_metering_point(self, ppe_number: str) -> list[SourceFile]:
        rows = self._connection.execute(
            f"SELECT {_SOURCE_FILE_COLUMNS} FROM source_file WHERE ppe_number = ? ORDER BY rowid",
            (ppe_number,),
        ).fetchall()
        with self._connection:
            for table in (
                "metering_point",
                "invoice",
                "debit_note",
                "hourly_reading",
                "daily_total",
                "source_file",
                "folder_import",
                "charging_session",
            ):
                self._connection.execute(f"DELETE FROM {table} WHERE ppe_number = ?", (ppe_number,))
        return [SourceFile(*r) for r in rows]

    def add_invoice(self, invoice: Invoice, *, source_file: SourceFile | None = None) -> None:
        period = invoice.header.billing_period
        with self._connection:
            self._connection.execute(
                "INSERT INTO invoice (number, ppe_number, period_start, period_end, payload)"
                " VALUES (?, ?, ?, ?, ?)",
                (
                    invoice.number,
                    invoice.header.ppe_number,
                    period.start.isoformat(),
                    period.end.isoformat(),
                    to_json(invoice),
                ),
            )
            self._insert_source_file(source_file)

    def has_invoice(self, number: str) -> bool:
        row = self._connection.execute(
            "SELECT 1 FROM invoice WHERE number = ?", (number,)
        ).fetchone()
        return row is not None

    def list_invoices(self, ppe_number: str) -> list[Invoice]:
        rows = self._connection.execute(
            "SELECT payload FROM invoice WHERE ppe_number = ? ORDER BY period_start, number",
            (ppe_number,),
        ).fetchall()
        return [from_json(Invoice, r[0]) for r in rows]

    def delete_invoice(self, number: str) -> SourceFile | None:
        source_file = self.find_source_file_for(number)
        with self._connection:
            self._connection.execute("DELETE FROM invoice WHERE number = ?", (number,))
            if source_file is not None:
                self._connection.execute(
                    "DELETE FROM source_file WHERE sha256 = ?", (source_file.sha256,)
                )
        return source_file

    def add_debit_note(self, note: DebitNote, *, source_file: SourceFile | None = None) -> None:
        with self._connection:
            self._connection.execute(
                "INSERT INTO debit_note (number, ppe_number, issue_date, payload)"
                " VALUES (?, ?, ?, ?)",
                (note.number, note.ppe_number, note.issue_date.isoformat(), to_json(note)),
            )
            self._insert_source_file(source_file)

    def has_debit_note(self, number: str) -> bool:
        row = self._connection.execute(
            "SELECT 1 FROM debit_note WHERE number = ?", (number,)
        ).fetchone()
        return row is not None

    def list_debit_notes(self, ppe_number: str) -> list[DebitNote]:
        rows = self._connection.execute(
            "SELECT payload FROM debit_note WHERE ppe_number = ? ORDER BY issue_date, number",
            (ppe_number,),
        ).fetchall()
        return [from_json(DebitNote, r[0]) for r in rows]

    def add_source_file(self, source_file: SourceFile) -> None:
        with self._connection:
            self._insert_source_file(source_file)

    def _insert_source_file(self, source_file: SourceFile | None) -> None:
        """Wpis pliku w bieżącej transakcji: błąd cofa też zapisany z nim dokument."""
        if source_file is not None:
            self._connection.execute(
                f"INSERT INTO source_file ({_SOURCE_FILE_COLUMNS}) VALUES (?, ?, ?, ?, ?)",
                (
                    source_file.sha256,
                    source_file.file_name,
                    source_file.archive_name,
                    source_file.invoice_number,
                    source_file.ppe_number,
                ),
            )

    def find_source_file(self, sha256: str) -> SourceFile | None:
        row = self._connection.execute(
            f"SELECT {_SOURCE_FILE_COLUMNS} FROM source_file WHERE sha256 = ?",
            (sha256,),
        ).fetchone()
        return SourceFile(*row) if row else None

    def list_source_files(self) -> list[SourceFile]:
        rows = self._connection.execute(
            f"SELECT {_SOURCE_FILE_COLUMNS} FROM source_file ORDER BY rowid"
        ).fetchall()
        return [SourceFile(*r) for r in rows]

    def find_source_file_for(self, document_number: str) -> SourceFile | None:
        row = self._connection.execute(
            f"SELECT {_SOURCE_FILE_COLUMNS} FROM source_file"
            " WHERE invoice_number = ? ORDER BY rowid LIMIT 1",
            (document_number,),
        ).fetchone()
        return SourceFile(*row) if row else None

    def add_hourly_readings(
        self, readings: Iterable[HourlyReading], *, source_file: SourceFile | None = None
    ) -> int:
        with self._connection:
            before = self._count_hourly_readings()
            self._connection.executemany(
                "INSERT INTO hourly_reading (ppe_number, hour_end, extra_hour, imported_kwh,"
                " exported_kwh, unbalanced_imported_kwh, unbalanced_exported_kwh)"
                " VALUES (?, ?, ?, ?, ?, ?, ?)"
                " ON CONFLICT (ppe_number, hour_end, extra_hour) DO UPDATE SET"
                " imported_kwh = excluded.imported_kwh, exported_kwh = excluded.exported_kwh,"
                " unbalanced_imported_kwh = excluded.unbalanced_imported_kwh,"
                " unbalanced_exported_kwh = excluded.unbalanced_exported_kwh",
                (
                    (
                        r.ppe_number,
                        r.hour_end.isoformat(),
                        r.extra_hour,
                        str(r.imported_kwh),
                        str(r.exported_kwh),
                        str(r.unbalanced_imported_kwh),
                        str(r.unbalanced_exported_kwh),
                    )
                    for r in readings
                ),
            )
            self._insert_source_file(source_file)
            return self._count_hourly_readings() - before

    def _count_hourly_readings(self) -> int:
        (count,) = self._connection.execute("SELECT COUNT(*) FROM hourly_reading").fetchone()
        return int(count)

    def list_hourly_readings(self, ppe_number: str) -> list[HourlyReading]:
        return self._hourly_readings("WHERE ppe_number = ?", (ppe_number,))

    def _hourly_readings(self, where: str, parameters: tuple[str, ...]) -> list[HourlyReading]:
        rows = self._connection.execute(
            "SELECT ppe_number, hour_end, extra_hour, imported_kwh, exported_kwh,"
            f" unbalanced_imported_kwh, unbalanced_exported_kwh FROM hourly_reading {where}"
            " ORDER BY hour_end, extra_hour",
            parameters,
        ).fetchall()
        return [
            HourlyReading(
                ppe_number=r[0],
                hour_end=datetime.fromisoformat(r[1]),
                extra_hour=bool(r[2]),
                imported_kwh=Decimal(r[3]),
                exported_kwh=Decimal(r[4]),
                unbalanced_imported_kwh=Decimal(r[5]),
                unbalanced_exported_kwh=Decimal(r[6]),
            )
            for r in rows
        ]

    def has_hourly_readings(self, ppe_number: str) -> bool:
        row = self._connection.execute(
            "SELECT 1 FROM hourly_reading WHERE ppe_number = ? LIMIT 1", (ppe_number,)
        ).fetchone()
        return row is not None

    def hourly_profile_days(self, ppe_number: str) -> DateRange | None:
        first, last = self._connection.execute(
            "SELECT MIN(hour_end), MAX(hour_end) FROM hourly_reading WHERE ppe_number = ?",
            (ppe_number,),
        ).fetchone()
        if first is None:
            return None
        return DateRange(
            day_of_hour(datetime.fromisoformat(first)), day_of_hour(datetime.fromisoformat(last))
        )

    def add_daily_totals(
        self, totals: Iterable[DailyTotal], *, source_file: SourceFile | None = None
    ) -> int:
        with self._connection:
            before = self._count_daily_totals()
            self._connection.executemany(
                "INSERT INTO daily_total (ppe_number, day, imported_kwh, exported_kwh,"
                " unbalanced_imported_kwh, unbalanced_exported_kwh) VALUES (?, ?, ?, ?, ?, ?)"
                " ON CONFLICT (ppe_number, day) DO UPDATE SET"
                " imported_kwh = excluded.imported_kwh, exported_kwh = excluded.exported_kwh,"
                " unbalanced_imported_kwh = excluded.unbalanced_imported_kwh,"
                " unbalanced_exported_kwh = excluded.unbalanced_exported_kwh",
                (
                    (
                        t.ppe_number,
                        t.day.isoformat(),
                        str(t.imported_kwh),
                        str(t.exported_kwh),
                        str(t.unbalanced_imported_kwh),
                        str(t.unbalanced_exported_kwh),
                    )
                    for t in totals
                ),
            )
            self._insert_source_file(source_file)
            return self._count_daily_totals() - before

    def _count_daily_totals(self) -> int:
        (count,) = self._connection.execute("SELECT COUNT(*) FROM daily_total").fetchone()
        return int(count)

    def list_daily_totals(self, ppe_number: str, days: DateRange) -> list[DailyTotal]:
        # Godziny dnia kończą się po jego północy, najpóźniej o 0:00 dnia następnego.
        midnight = datetime.min.time()
        readings = self._hourly_readings(
            "WHERE ppe_number = ? AND hour_end > ? AND hour_end <= ?",
            (
                ppe_number,
                datetime.combine(days.start, midnight).isoformat(),
                datetime.combine(days.end + timedelta(days=1), midnight).isoformat(),
            ),
        )
        rows = self._connection.execute(
            "SELECT ppe_number, day, imported_kwh, exported_kwh, unbalanced_imported_kwh,"
            " unbalanced_exported_kwh FROM daily_total"
            " WHERE ppe_number = ? AND day BETWEEN ? AND ?",
            (ppe_number, days.start.isoformat(), days.end.isoformat()),
        ).fetchall()
        from_exports = [
            DailyTotal(
                ppe_number=r[0],
                day=date.fromisoformat(r[1]),
                imported_kwh=Decimal(r[2]),
                exported_kwh=Decimal(r[3]),
                unbalanced_imported_kwh=Decimal(r[4]),
                unbalanced_exported_kwh=Decimal(r[5]),
            )
            for r in rows
        ]
        return combine_daily_totals(readings, from_exports)

    def has_daily_totals(self, ppe_number: str) -> bool:
        row = self._connection.execute(
            "SELECT 1 FROM daily_total WHERE ppe_number = ? LIMIT 1", (ppe_number,)
        ).fetchone()
        return row is not None

    def daily_export_days(self, ppe_number: str) -> DateRange | None:
        first, last = self._connection.execute(
            "SELECT MIN(day), MAX(day) FROM daily_total WHERE ppe_number = ?", (ppe_number,)
        ).fetchone()
        if first is None:
            return None
        return DateRange(date.fromisoformat(first), date.fromisoformat(last))

    def clear_documents(self) -> None:
        with self._connection:
            for table in ("invoice", "debit_note", "source_file", "hourly_reading", "daily_total"):
                self._connection.execute(f"DELETE FROM {table}")

    def add_charging_session(self, session: ChargingSession) -> None:
        with self._connection:
            self._connection.execute(
                "INSERT INTO charging_session (ppe_number, day, energy_kwh, minutes, power_kw,"
                " odometer_km, note, changed_at, id) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                _charging_row(session),
            )

    def update_charging_session(self, session: ChargingSession) -> None:
        with self._connection:
            self._connection.execute(
                "UPDATE charging_session SET ppe_number = ?, day = ?, energy_kwh = ?,"
                " minutes = ?, power_kw = ?, odometer_km = ?, note = ?, changed_at = ?"
                " WHERE id = ?",
                _charging_row(session),
            )

    def delete_charging_session(self, session_id: str) -> None:
        with self._connection:
            self._connection.execute("DELETE FROM charging_session WHERE id = ?", (session_id,))

    def list_charging_sessions(self, ppe_number: str) -> list[ChargingSession]:
        rows = self._connection.execute(
            "SELECT id, ppe_number, day, energy_kwh, minutes, power_kw, odometer_km, note,"
            " changed_at FROM charging_session WHERE ppe_number = ? ORDER BY day, rowid",
            (ppe_number,),
        ).fetchall()
        return [
            ChargingSession(
                id=r[0],
                ppe_number=r[1],
                day=date.fromisoformat(r[2]),
                energy_kwh=Decimal(r[3]),
                estimated_from=None if r[4] is None else TimeAndPower(r[4], Decimal(r[5])),
                odometer_km=r[6],
                note=r[7],
                changed_at=datetime.fromisoformat(r[8]),
            )
            for r in rows
        ]

    def add_folder_imports(self, entries: Iterable[FolderImport]) -> None:
        with self._connection:
            self._connection.executemany(
                "INSERT INTO folder_import (imported_at, file_name, outcome, reason, ppe_number,"
                " document_number, kind) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    (
                        e.imported_at.isoformat(),
                        e.file_name,
                        e.outcome.value,
                        e.reason,
                        e.ppe_number,
                        e.document_number,
                        None if e.kind is None else e.kind.value,
                    )
                    for e in entries
                ),
            )
            self._connection.execute(
                "DELETE FROM folder_import WHERE rowid NOT IN"
                " (SELECT rowid FROM folder_import ORDER BY rowid DESC LIMIT ?)",
                (FOLDER_IMPORT_LIMIT,),
            )

    def list_folder_imports(self) -> list[FolderImport]:
        rows = self._connection.execute(
            "SELECT imported_at, file_name, outcome, reason, ppe_number, document_number, kind"
            " FROM folder_import ORDER BY rowid DESC"
        ).fetchall()
        return [
            FolderImport(
                imported_at=datetime.fromisoformat(r[0]),
                file_name=r[1],
                outcome=FolderImportOutcome(r[2]),
                reason=r[3],
                ppe_number=r[4],
                document_number=r[5],
                kind=None if r[6] is None else DocumentKind(r[6]),
            )
            for r in rows
        ]
