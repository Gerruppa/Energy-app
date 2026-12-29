"""Kontrakt Repository: każdy adapter zachowuje się tak samo."""

import json
import sqlite3
from collections.abc import Iterator
from dataclasses import replace
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

import pytest

from pv_app.domain.daily_total import DailyTotal
from pv_app.domain.debit_note import DebitNote
from pv_app.domain.hourly_profile import HourlyReading
from pv_app.domain.invoice import DateRange, DocumentKind, Invoice
from pv_app.domain.metering_point import MeteringPoint, SiteIcon
from pv_app.ingest import import_document
from pv_app.ingest.raw import RawDocument
from pv_app.storage.codec import to_json
from pv_app.storage.in_memory import InMemoryRepository
from pv_app.storage.repository import (
    FOLDER_IMPORT_LIMIT,
    FolderImport,
    FolderImportOutcome,
    Repository,
    SourceFile,
)
from pv_app.storage.sqlite import SqliteRepository

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture(params=["in_memory", "sqlite"])
def repository(request: pytest.FixtureRequest, tmp_path: Path) -> Iterator[Repository]:
    if request.param == "in_memory":
        yield InMemoryRepository()
    else:
        repo = SqliteRepository(tmp_path / "pv.sqlite3")
        yield repo
        repo.close()


HOME = MeteringPoint(
    ppe_number="590000000000000001",
    name="Dom",
    slug="dom",
    icon=SiteIcon.HOUSE,
    charges_car=True,
    address="UL. PRZYKŁADOWA 1, 00-001 TESTOWO",
    net_metering=True,
)


def fixture_invoice(name: str) -> Invoice:
    invoice = import_document(RawDocument.from_json(FIXTURES / f"{name}.json")).invoice
    assert invoice is not None
    return invoice


def test_new_repository_has_no_metering_points(repository: Repository) -> None:
    assert repository.list_metering_points() == []


def test_added_metering_point_can_be_listed(repository: Repository) -> None:
    repository.add_metering_point(HOME)

    assert repository.list_metering_points() == [HOME]


def test_saved_invoice_comes_back_with_everything_read_from_it(repository: Repository) -> None:
    invoice = fixture_invoice("new_layout_net_metering_monthly")
    repository.add_metering_point(HOME)

    repository.add_invoice(invoice)

    assert repository.list_invoices(HOME.ppe_number) == [invoice]


def test_invoices_are_listed_per_metering_point_in_period_order(repository: Repository) -> None:
    october = fixture_invoice("new_layout_net_metering_monthly")
    september = replace(
        october,
        header=replace(
            october.header,
            number="T/K1/BN000001/0003/26",
            billing_period=DateRange(date(2026, 9, 1), date(2026, 9, 30)),
        ),
    )
    other_point = fixture_invoice("new_layout_standard_half_year")
    for invoice in (october, other_point, september):
        repository.add_invoice(invoice)

    assert repository.list_invoices(october.header.ppe_number) == [september, october]
    assert repository.list_invoices(other_point.header.ppe_number) == [other_point]
    assert repository.list_invoices("590000000000000099") == []


def test_database_from_previous_version_gets_new_columns_and_tables(tmp_path: Path) -> None:
    path = tmp_path / "old.sqlite3"
    old = sqlite3.connect(path)
    old.execute(
        "CREATE TABLE metering_point (ppe_number TEXT PRIMARY KEY, name TEXT NOT NULL,"
        " slug TEXT NOT NULL UNIQUE)"
    )
    old.close()

    repo = SqliteRepository(path)
    repo.add_metering_point(HOME)
    repo.add_invoice(fixture_invoice("new_layout_net_metering_monthly"))

    assert repo.list_metering_points() == [HOME]
    repo.close()


def test_knows_whether_an_invoice_number_is_saved(repository: Repository) -> None:
    invoice = fixture_invoice("new_layout_net_metering_monthly")
    repository.add_invoice(invoice)

    assert repository.has_invoice(invoice.number)
    assert not repository.has_invoice("T/K1/BN000001/0099/26")


def test_source_file_is_found_by_its_hash(repository: Repository) -> None:
    source_file = SourceFile(
        sha256="ab" * 32,
        file_name="faktura.pdf",
        archive_name="abababababab-faktura.pdf",
        invoice_number="T/K1/BN000001/0004/26",
        ppe_number=HOME.ppe_number,
    )

    repository.add_source_file(source_file)

    assert repository.find_source_file("ab" * 32) == source_file
    assert repository.find_source_file("cd" * 32) is None


def test_source_file_is_found_by_the_number_of_its_document(repository: Repository) -> None:
    source_file = SourceFile(
        sha256="ab" * 32,
        file_name="faktura.pdf",
        archive_name="abababababab-faktura.pdf",
        invoice_number="T/K1/BN000001/0004/26",
        ppe_number=HOME.ppe_number,
    )

    repository.add_source_file(source_file)

    assert repository.find_source_file_for("T/K1/BN000001/0004/26") == source_file
    assert repository.find_source_file_for("T/K1/BN000001/0099/26") is None


def fixture_debit_note() -> DebitNote:
    note = import_document(RawDocument.from_json(FIXTURES / "debit_note_correction.json"))
    assert note.debit_note is not None
    return note.debit_note


def test_saved_debit_note_comes_back_for_its_metering_point(repository: Repository) -> None:
    note = fixture_debit_note()

    repository.add_debit_note(note)

    assert repository.list_debit_notes(note.ppe_number) == [note]
    assert repository.list_debit_notes("590000000000000099") == []
    assert repository.has_debit_note(note.number)
    assert not repository.has_debit_note("TM3NBN000002/099")


def test_correcting_invoice_comes_back_with_its_correction(repository: Repository) -> None:
    invoice = fixture_invoice("old_layout_correcting_net_metering")

    repository.add_invoice(invoice)

    assert repository.list_invoices(invoice.header.ppe_number) == [invoice]


def test_invoice_saved_before_corrections_existed_is_read_back(tmp_path: Path) -> None:
    invoice = fixture_invoice("new_layout_net_metering_monthly")
    payload = json.loads(to_json(invoice))
    del payload["correction"]
    del payload["summary"]["discount"]
    path = tmp_path / "pv.sqlite3"
    repo = SqliteRepository(path)
    repo.add_invoice(invoice)
    repo.close()
    with sqlite3.connect(path) as connection:
        connection.execute("UPDATE invoice SET payload = ?", (json.dumps(payload),))
    connection.close()

    repo = SqliteRepository(path)
    assert repo.list_invoices(invoice.header.ppe_number) == [invoice]
    repo.close()


def hour(
    day: int, hour_end: int, imported: str, *, extra: bool = False, ppe: str = HOME.ppe_number
) -> HourlyReading:
    return HourlyReading(
        ppe_number=ppe,
        hour_end=datetime(2025, 10, day, hour_end),
        extra_hour=extra,
        imported_kwh=Decimal(imported),
        exported_kwh=Decimal("1.25"),
        unbalanced_imported_kwh=Decimal(imported),
        unbalanced_exported_kwh=Decimal("1.5"),
    )


def test_hourly_readings_are_listed_per_metering_point_in_time_order(
    repository: Repository,
) -> None:
    later, extra, earlier = hour(26, 3, "0.4", extra=True), hour(26, 3, "0.3"), hour(1, 1, "0.1")
    other = hour(1, 1, "0.9", ppe="590000000000000002")

    added = repository.add_hourly_readings([later, extra, earlier, other])

    assert added == 4
    assert repository.list_hourly_readings(HOME.ppe_number) == [earlier, extra, later]


def test_newer_report_replaces_values_of_the_same_hour(repository: Repository) -> None:
    repository.add_hourly_readings([hour(1, 1, "0.1"), hour(1, 2, "0.2")])

    added = repository.add_hourly_readings([hour(1, 2, "0.25"), hour(1, 3, "0.3")])

    assert added == 1
    assert [r.imported_kwh for r in repository.list_hourly_readings(HOME.ppe_number)] == [
        Decimal("0.1"),
        Decimal("0.25"),
        Decimal("0.3"),
    ]


def source_file_for(number: str, sha: str, *, ppe: str = HOME.ppe_number) -> SourceFile:
    return SourceFile(sha * 32, f"{sha}.pdf", f"{sha * 6}-{sha}.pdf", number, ppe)


def test_deleted_invoice_is_gone_together_with_its_source_file(repository: Repository) -> None:
    october = fixture_invoice("new_layout_net_metering_monthly")
    other = fixture_invoice("new_layout_standard_half_year")
    for invoice, sha in ((october, "ab"), (other, "cd")):
        repository.add_invoice(invoice)
        repository.add_source_file(source_file_for(invoice.number, sha))

    deleted = repository.delete_invoice(october.number)

    assert deleted == source_file_for(october.number, "ab")
    assert not repository.has_invoice(october.number)
    assert repository.find_source_file("ab" * 32) is None
    assert repository.has_invoice(other.number)
    assert repository.find_source_file("cd" * 32) == source_file_for(other.number, "cd")


def test_document_is_saved_together_with_its_source_file(repository: Repository) -> None:
    invoice = fixture_invoice("new_layout_net_metering_monthly")
    note = fixture_debit_note()
    report = source_file_for("01.10.2025 – 01.10.2025", "12")

    repository.add_invoice(invoice, source_file=source_file_for(invoice.number, "ab"))
    repository.add_debit_note(note, source_file=source_file_for(note.number, "cd"))
    added = repository.add_hourly_readings([hour(1, 1, "0.1")], source_file=report)

    assert repository.has_invoice(invoice.number)
    assert repository.has_debit_note(note.number)
    assert added == 1
    assert repository.list_source_files() == [
        source_file_for(invoice.number, "ab"),
        source_file_for(note.number, "cd"),
        report,
    ]


def test_sqlite_saves_no_document_when_its_source_file_cannot_be_saved(tmp_path: Path) -> None:
    repository = SqliteRepository(tmp_path / "pv.sqlite3")
    taken = source_file_for("X/1", "ab")
    repository.add_source_file(taken)
    invoice = fixture_invoice("new_layout_net_metering_monthly")
    note = fixture_debit_note()

    # Ten sam hash co zapisany plik: zapis wpisu kończy się błędem.
    with pytest.raises(sqlite3.IntegrityError):
        repository.add_invoice(invoice, source_file=taken)
    with pytest.raises(sqlite3.IntegrityError):
        repository.add_debit_note(note, source_file=taken)
    with pytest.raises(sqlite3.IntegrityError):
        repository.add_hourly_readings([hour(1, 1, "0.1")], source_file=taken)

    assert not repository.has_invoice(invoice.number)
    assert not repository.has_debit_note(note.number)
    assert not repository.has_hourly_readings(HOME.ppe_number)
    assert repository.list_source_files() == [taken]
    repository.close()


def test_source_files_are_listed_in_the_order_they_were_added(repository: Repository) -> None:
    files = [
        source_file_for("B/1", "ff"),
        source_file_for("A/1", "00"),
        source_file_for("C/1", "aa"),
    ]
    for source_file in files:
        repository.add_source_file(source_file)

    assert repository.list_source_files() == files


def test_clearing_documents_keeps_metering_points(repository: Repository) -> None:
    invoice = fixture_invoice("new_layout_net_metering_monthly")
    repository.add_metering_point(HOME)
    repository.add_invoice(invoice)
    repository.add_debit_note(fixture_debit_note())
    repository.add_source_file(source_file_for(invoice.number, "ab"))
    repository.add_hourly_readings([hour(1, 1, "0.1")])

    repository.clear_documents()

    assert repository.list_metering_points() == [HOME]
    assert repository.list_invoices(HOME.ppe_number) == []
    assert repository.list_debit_notes(fixture_debit_note().ppe_number) == []
    assert repository.list_source_files() == []
    assert repository.list_hourly_readings(HOME.ppe_number) == []


def test_changed_settings_replace_those_of_the_same_metering_point(
    repository: Repository,
) -> None:
    flat = replace(HOME, ppe_number="590000000000000002", name="Mieszkanie", slug="mieszkanie")
    repository.add_metering_point(HOME)
    repository.add_metering_point(flat)
    renamed = replace(HOME, name="Dom rodziców", icon=SiteIcon.OTHER, charges_car=False)

    repository.update_metering_point(renamed)

    assert repository.list_metering_points() == [renamed, flat]


def test_knows_whether_a_metering_point_has_hourly_profile(repository: Repository) -> None:
    repository.add_hourly_readings([hour(1, 1, "0.1")])

    assert repository.has_hourly_readings(HOME.ppe_number)
    assert not repository.has_hourly_readings("590000000000000002")


def test_deleted_metering_point_takes_all_its_documents_and_source_files(
    repository: Repository,
) -> None:
    october = fixture_invoice("new_layout_net_metering_monthly")
    other = fixture_invoice("new_layout_standard_half_year")
    note = replace(fixture_debit_note(), ppe_number=HOME.ppe_number)
    flat = replace(HOME, ppe_number=other.header.ppe_number, name="Mieszkanie", slug="mieszkanie")
    repository.add_metering_point(HOME)
    repository.add_metering_point(flat)
    for invoice, sha in ((october, "ab"), (other, "cd")):
        repository.add_invoice(invoice)
        repository.add_source_file(
            source_file_for(invoice.number, sha, ppe=invoice.header.ppe_number)
        )
    repository.add_debit_note(note)
    repository.add_source_file(source_file_for(note.number, "ef"))
    repository.add_hourly_readings([hour(1, 1, "0.1"), hour(1, 1, "0.2", ppe=flat.ppe_number)])
    repository.add_source_file(source_file_for("01.10.2025 – 31.10.2025", "12"))

    deleted = repository.delete_metering_point(HOME.ppe_number)

    assert deleted == [
        source_file_for(october.number, "ab"),
        source_file_for(note.number, "ef"),
        source_file_for("01.10.2025 – 31.10.2025", "12"),
    ]
    assert repository.list_metering_points() == [flat]
    assert repository.list_invoices(HOME.ppe_number) == []
    assert repository.list_debit_notes(HOME.ppe_number) == []
    assert not repository.has_hourly_readings(HOME.ppe_number)
    assert repository.list_invoices(flat.ppe_number) == [other]
    assert repository.has_hourly_readings(flat.ppe_number)
    assert repository.list_source_files() == [
        source_file_for(other.number, "cd", ppe=other.header.ppe_number)
    ]


def test_source_files_saved_before_they_knew_their_metering_point_get_it_on_migration(
    tmp_path: Path,
) -> None:
    path = tmp_path / "old.sqlite3"
    repo = SqliteRepository(path)
    invoice = fixture_invoice("new_layout_net_metering_monthly")
    repo.add_invoice(invoice)
    repo.add_hourly_readings([hour(1, 1, "0.1")])
    repo.close()
    old = sqlite3.connect(path)
    with old:
        old.execute("ALTER TABLE source_file DROP COLUMN ppe_number")
        old.execute("DROP TABLE daily_total")
        old.execute("DROP TABLE folder_import")
        old.execute("DROP TABLE charging_session")
        old.execute("PRAGMA user_version = 5")
        for number, sha in ((invoice.number, "ab"), ("01.10.2025 – 31.10.2025", "cd")):
            old.execute(
                "INSERT INTO source_file VALUES (?, ?, ?, ?)",
                (sha * 32, f"{sha}.pdf", f"{sha}-{sha}.pdf", number),
            )
    old.close()

    repo = SqliteRepository(path)

    # Raport wartości godzinowych bez numeru: PPE jedynego Profilu godzinowego w bazie.
    assert [f.ppe_number for f in repo.list_source_files()] == [HOME.ppe_number] * 2
    repo.close()


def test_hourly_profile_days_span_first_to_last_day_of_the_metering_point(
    repository: Repository,
) -> None:
    assert repository.hourly_profile_days(HOME.ppe_number) is None
    # Godzina kończąca się o 0:00 należy do poprzedniego dnia.
    repository.add_hourly_readings(
        [hour(26, 3, "0.1"), hour(2, 0, "0.1"), hour(5, 0, "0.1", ppe="590000000000000002")]
    )

    assert repository.hourly_profile_days(HOME.ppe_number) == DateRange(
        date(2025, 10, 1), date(2025, 10, 26)
    )


def daily(day: int, imported: str, *, ppe: str = HOME.ppe_number) -> DailyTotal:
    """Suma dzienna z dziennego Eksportu eLicznika, październik 2025."""
    return DailyTotal(
        ppe_number=ppe,
        day=date(2025, 10, day),
        imported_kwh=Decimal(imported),
        exported_kwh=Decimal("7.5"),
        unbalanced_imported_kwh=Decimal(imported) + 1,
        unbalanced_exported_kwh=Decimal("8.5"),
    )


OCTOBER_2025 = DateRange(date(2025, 10, 1), date(2025, 10, 31))


def test_daily_totals_come_back_in_the_date_range(repository: Repository) -> None:
    first, second, third = daily(1, "1.1"), daily(2, "2.2"), daily(3, "3.3")
    other = daily(2, "9.9", ppe="590000000000000002")

    added = repository.add_daily_totals([third, first, second, other])

    assert added == 4
    assert repository.list_daily_totals(
        HOME.ppe_number, DateRange(date(2025, 10, 2), date(2025, 10, 3))
    ) == [second, third]
    assert repository.has_daily_totals(HOME.ppe_number)
    assert not repository.has_daily_totals("590000000000000003")


def test_daily_export_days_span_first_to_last_daily_total_of_the_metering_point(
    repository: Repository,
) -> None:
    assert repository.daily_export_days(HOME.ppe_number) is None

    repository.add_daily_totals(
        [daily(7, "1"), daily(3, "1"), daily(20, "1", ppe="590000000000000002")]
    )

    assert repository.daily_export_days(HOME.ppe_number) == DateRange(
        date(2025, 10, 3), date(2025, 10, 7)
    )


def test_newer_export_replaces_values_of_the_same_day(repository: Repository) -> None:
    repository.add_daily_totals([daily(1, "1.1"), daily(2, "2.2")])

    added = repository.add_daily_totals([daily(2, "2.5"), daily(3, "3.3")])

    assert added == 1
    assert [
        t.imported_kwh for t in repository.list_daily_totals(HOME.ppe_number, OCTOBER_2025)
    ] == [
        Decimal("1.1"),
        Decimal("2.5"),
        Decimal("3.3"),
    ]


def full_day(day: int, imported: str) -> list[HourlyReading]:
    """Pełna doba (24 godziny) Profilu godzinowego; ``imported`` w każdej godzinie."""
    return [hour(day, h, imported) for h in range(1, 24)] + [
        replace(hour(day, 0, imported), hour_end=datetime(2025, 10, day + 1, 0))
    ]


def test_full_day_of_hourly_profile_wins_over_daily_total_and_partial_day_does_not(
    repository: Repository,
) -> None:
    repository.add_daily_totals([daily(1, "1.1"), daily(2, "2.2"), daily(3, "3.3")])
    repository.add_hourly_readings(full_day(2, "0.5") + full_day(4, "0.25") + [hour(3, 1, "0.1")])

    totals = repository.list_daily_totals(HOME.ppe_number, OCTOBER_2025)

    assert [(t.day.day, t.imported_kwh, t.has_hours) for t in totals] == [
        (1, Decimal("1.1"), False),
        (2, Decimal("12.0"), True),
        (3, Decimal("3.3"), False),
        (4, Decimal("6.00"), True),
    ]
    assert totals[1].exported_kwh == Decimal("30.00")
    assert totals[1].unbalanced_exported_kwh == Decimal("36.0")


def test_daily_totals_go_with_cleared_documents_and_deleted_metering_point(
    repository: Repository,
) -> None:
    repository.add_daily_totals([daily(1, "1.1"), daily(1, "9.9", ppe="590000000000000002")])

    repository.delete_metering_point(HOME.ppe_number)

    assert not repository.has_daily_totals(HOME.ppe_number)
    assert repository.has_daily_totals("590000000000000002")

    repository.clear_documents()

    assert not repository.has_daily_totals("590000000000000002")


def test_day_with_extra_hour_is_full_at_25_hours_and_partial_day_alone_has_no_total(
    repository: Repository,
) -> None:
    # 26.10.2025: zmiana czasu na zimowy, 25 godzin z podwójną 3:00.
    hours = full_day(26, "0.5") + [hour(26, 3, "0.5", extra=True), hour(27, 1, "0.1")]
    repository.add_hourly_readings(hours)

    totals = repository.list_daily_totals(HOME.ppe_number, OCTOBER_2025)

    assert [(t.day.day, t.imported_kwh, t.has_hours) for t in totals] == [
        (26, Decimal("12.5"), True)
    ]


def folder_import(
    minute: int,
    file_name: str = "faktura.pdf",
    outcome: FolderImportOutcome = FolderImportOutcome.IMPORTED,
    *,
    ppe: str = HOME.ppe_number,
) -> FolderImport:
    return FolderImport(
        imported_at=datetime(2026, 11, 3, 8, minute),
        file_name=file_name,
        outcome=outcome,
        reason="" if outcome is FolderImportOutcome.IMPORTED else "Powód.",
        ppe_number=ppe,
        document_number="T/K1/BN000001/0004/26",
        kind=DocumentKind.SETTLEMENT_INVOICE,
    )


def test_folder_imports_come_back_newest_first(repository: Repository) -> None:
    first = [folder_import(1, "a.pdf"), folder_import(1, "b.pdf", FolderImportOutcome.REJECTED)]
    second = [folder_import(5, "c.pdf", FolderImportOutcome.DUPLICATE, ppe="")]

    repository.add_folder_imports(first)
    repository.add_folder_imports(second)

    assert repository.list_folder_imports() == [second[0], first[1], first[0]]


def test_only_the_newest_folder_imports_are_kept(repository: Repository) -> None:
    entries = [folder_import(0, f"{n}.pdf") for n in range(FOLDER_IMPORT_LIMIT + 3)]

    repository.add_folder_imports(entries[:10])
    repository.add_folder_imports(entries[10:])

    assert repository.list_folder_imports() == entries[:2:-1]


def test_deleted_metering_point_takes_its_folder_imports_and_rebuild_keeps_them(
    repository: Repository,
) -> None:
    repository.add_metering_point(HOME)
    other = folder_import(2, "inny.pdf", ppe="590000000000000002")
    rejected = folder_import(3, "zly.pdf", FolderImportOutcome.REJECTED, ppe="")
    repository.add_folder_imports([folder_import(1), other, rejected])

    repository.clear_documents()
    repository.delete_metering_point(HOME.ppe_number)

    assert repository.list_folder_imports() == [rejected, other]


def test_database_from_before_folder_imports_gets_them_and_keeps_its_documents(
    tmp_path: Path,
) -> None:
    path = tmp_path / "old.sqlite3"
    invoice = fixture_invoice("new_layout_net_metering_monthly")
    repo = SqliteRepository(path)
    repo.add_metering_point(HOME)
    repo.add_invoice(invoice)
    repo.close()
    old = sqlite3.connect(path)
    with old:
        old.execute("DROP TABLE folder_import")
        old.execute("DROP TABLE charging_session")
        old.execute("PRAGMA user_version = 7")
    old.close()

    repo = SqliteRepository(path)
    repo.add_folder_imports([folder_import(1)])

    assert repo.list_invoices(HOME.ppe_number) == [invoice]
    assert repo.list_folder_imports() == [folder_import(1)]
    repo.close()
