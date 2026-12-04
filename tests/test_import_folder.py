"""Seam Folderu do importu: pliki w folderze → ``import_files`` → porządek w folderze.

Pliki to zrzuty wierszy z ``tests/fixtures/`` (ADR 0005) zapisane na ``tmp_path`` i czytane
wstrzykniętym czytnikiem zamiast PDF-a; liczby w nich są wymyślone.
"""

import os
import time
from dataclasses import replace
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

import pytest

from pv_app.app.batch_import import ImportSummary, UploadedFile, read_file
from pv_app.app.import_folder import (
    REJECTED_FOLDER,
    LeftInFolder,
    add_metering_point_from_folder,
    folder_message,
    import_from_folder,
    import_waiting_export,
    prepare_import_folder,
    waiting_exports,
)
from pv_app.domain.daily_total import DailyTotal
from pv_app.domain.invoice import DocumentKind
from pv_app.domain.metering_point import MeteringPoint, SiteIcon
from pv_app.ingest import ImportResult, import_document
from pv_app.ingest.raw import RawDocument
from pv_app.storage.archive import FileArchive
from pv_app.storage.in_memory import InMemoryRepository
from pv_app.storage.repository import FolderImport, FolderImportOutcome

FIXTURES = Path(__file__).parent / "fixtures"
MONTHLY = "new_layout_net_metering_monthly"
MONTHLY_NUMBER = "T/K1/BN000001/0004/26"

HOME = MeteringPoint(
    ppe_number="590000000000000001",
    name="Dom",
    slug="dom",
    icon=SiteIcon.HOUSE,
    charges_car=False,
    address="UL. PRZYKŁADOWA 1, 00-001 TESTOWO",
    net_metering=True,
)


def read_fixture(file: UploadedFile) -> ImportResult:
    return import_document(RawDocument.loads(file.content), file.name)


def fixture_text(fixture: str = MONTHLY) -> str:
    return (FIXTURES / f"{fixture}.json").read_text(encoding="utf-8")


@pytest.fixture
def repository() -> InMemoryRepository:
    repo = InMemoryRepository()
    repo.add_metering_point(HOME)
    return repo


@pytest.fixture
def archive(tmp_path: Path) -> FileArchive:
    return FileArchive(tmp_path / "archive")


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    folder = tmp_path / "Do importu"
    prepare_import_folder(folder)
    return folder


def broken_invoice() -> str:
    """Faktura, której Pozycje nie dają Wyniku rozliczenia: odrzucona przez kontrolę sum."""
    return fixture_text().replace("Razem (3-4) 0,00", "Razem (3-4) 5,00")


def put(folder: Path, name: str, text: str | None = None, *, age: float = 60) -> Path:
    """Zapisuje plik do folderu, zmieniony ``age`` sekund temu."""
    path = folder / name
    path.write_text(fixture_text() if text is None else text, encoding="utf-8")
    stamp = time.time() - age
    os.utime(path, (stamp, stamp))
    return path


def run(
    repository: InMemoryRepository,
    archive: FileArchive,
    folder: Path,
    left: LeftInFolder | None = None,
) -> ImportSummary | None:
    return import_from_folder(
        repository,
        archive,
        folder,
        read=read_fixture,
        left=LeftInFolder() if left is None else left,
    )


def names(folder: Path) -> set[str]:
    return {p.name for p in folder.iterdir() if p.is_file()}


def test_prepare_creates_folder_with_rejected_subfolder(tmp_path: Path) -> None:
    folder = tmp_path / "Do importu"

    prepare_import_folder(folder)
    prepare_import_folder(folder)

    assert (folder / REJECTED_FOLDER).is_dir()


def test_imported_invoice_disappears_from_folder(
    repository: InMemoryRepository, archive: FileArchive, folder: Path
) -> None:
    put(folder, "faktura.pdf")

    summary = run(repository, archive, folder)

    assert summary is not None
    assert [f.file_name for f in summary.imported] == ["faktura.pdf"]
    assert [i.number for i in repository.list_invoices(HOME.ppe_number)] == [MONTHLY_NUMBER]
    assert names(folder) == set()


def test_empty_folder_imports_nothing(
    repository: InMemoryRepository, archive: FileArchive, folder: Path
) -> None:
    assert run(repository, archive, folder) is None


def test_duplicate_disappears_from_folder(
    repository: InMemoryRepository, archive: FileArchive, folder: Path
) -> None:
    put(folder, "faktura.pdf")
    run(repository, archive, folder)
    put(folder, "ta sama faktura.pdf")

    summary = run(repository, archive, folder)

    assert summary is not None
    assert [f.file_name for f in summary.duplicates] == ["ta sama faktura.pdf"]
    assert names(folder) == set()


def test_rejected_file_moves_to_rejected_folder_with_reason(
    repository: InMemoryRepository, archive: FileArchive, folder: Path
) -> None:
    broken = broken_invoice()
    put(folder, "zepsuta.pdf", broken)

    summary = run(repository, archive, folder)

    assert summary is not None
    [rejected] = summary.rejected
    assert names(folder) == set()
    rejected_folder = folder / REJECTED_FOLDER
    assert (rejected_folder / "zepsuta.pdf").read_text(encoding="utf-8") == broken
    assert (rejected_folder / "zepsuta.pdf.txt").read_text(encoding="utf-8") == rejected.reason


def test_rejected_file_with_taken_name_gets_a_number(
    repository: InMemoryRepository, archive: FileArchive, folder: Path
) -> None:
    rejected_folder = folder / REJECTED_FOLDER
    (rejected_folder / "zepsuta.pdf").write_text("wcześniejsza", encoding="utf-8")
    (rejected_folder / "zepsuta (2).pdf").write_text("jeszcze wcześniejsza", encoding="utf-8")
    put(folder, "zepsuta.pdf", broken_invoice())

    run(repository, archive, folder)

    assert (rejected_folder / "zepsuta.pdf").read_text(encoding="utf-8") == "wcześniejsza"
    assert (rejected_folder / "zepsuta (3).pdf").read_text(encoding="utf-8") == broken_invoice()
    assert (rejected_folder / "zepsuta (3).pdf.txt").exists()


@pytest.mark.parametrize(
    "name",
    [
        "faktura.pdf.crdownload",
        "faktura.pdf.part",
        "faktura.tmp",
        "~$raport.xlsx",
        ".faktura.pdf",
        "notatka.txt",
        "eksport.csv.crdownload",
    ],
)
def test_temporary_hidden_and_other_files_stay_untouched(
    repository: InMemoryRepository, archive: FileArchive, folder: Path, name: str
) -> None:
    put(folder, name)

    assert run(repository, archive, folder) is None
    assert names(folder) == {name}


def test_freshly_changed_file_waits_for_next_check(
    repository: InMemoryRepository, archive: FileArchive, folder: Path
) -> None:
    put(folder, "faktura.pdf", age=1)

    assert run(repository, archive, folder) is None
    assert names(folder) == {"faktura.pdf"}


NEW_PPE = "590000000000000099"


def new_point_invoice() -> str:
    return fixture_text().replace(HOME.ppe_number, NEW_PPE)


def test_invoice_of_new_metering_point_stays_reported_and_is_not_read_again(
    repository: InMemoryRepository, archive: FileArchive, folder: Path
) -> None:
    put(folder, "nowy.pdf", new_point_invoice())
    left = LeftInFolder()
    reads: list[str] = []

    def counting_read(file: UploadedFile) -> ImportResult:
        reads.append(file.name)
        return read_fixture(file)

    first = import_from_folder(repository, archive, folder, read=counting_read, left=left)
    second = import_from_folder(repository, archive, folder, read=counting_read, left=left)

    assert first is not None
    assert [p.file_names for p in first.new_metering_points] == [("nowy.pdf",)]
    assert second is None
    assert reads == ["nowy.pdf"]
    assert names(folder) == {"nowy.pdf"}
    [point] = left.new_metering_points
    assert (point.ppe_number, point.address, point.file_names) == (
        NEW_PPE,
        HOME.address,
        ("nowy.pdf",),
    )


def test_adding_new_metering_point_imports_its_invoices_and_clears_them_from_folder(
    repository: InMemoryRepository, archive: FileArchive, folder: Path
) -> None:
    put(folder, "nowy.pdf", new_point_invoice())
    put(folder, "inny.pdf", fixture_text("new_layout_standard_half_year"))
    left = LeftInFolder()
    run(repository, archive, folder, left)
    point = next(p for p in left.new_metering_points if p.ppe_number == NEW_PPE)

    added = add_metering_point_from_folder(
        repository, archive, folder, point, name="Działka", icon=SiteIcon.OTHER, charges_car=False
    )

    assert added.point.name == "Działka"
    assert [f.file_name for f in added.summary.imported] == ["nowy.pdf"]
    assert [i.number for i in repository.list_invoices(NEW_PPE)] == [MONTHLY_NUMBER]
    assert names(folder) == {"inny.pdf"}
    assert run(repository, archive, folder, left) is not None  # lista PPE się zmieniła
    assert [p.ppe_number for p in left.new_metering_points] == ["590000000000000002"]


def test_file_replaced_while_wizard_is_open_stays_in_folder(
    repository: InMemoryRepository, archive: FileArchive, folder: Path
) -> None:
    put(folder, "nowy.pdf", new_point_invoice())
    left = LeftInFolder()
    run(repository, archive, folder, left)
    [point] = left.new_metering_points
    replaced = put(folder, "nowy.pdf", fixture_text("new_layout_standard_half_year"))

    add_metering_point_from_folder(
        repository, archive, folder, point, name="Działka", icon=SiteIcon.OTHER, charges_car=False
    )

    assert replaced.read_text(encoding="utf-8") == fixture_text("new_layout_standard_half_year")


def test_invoice_left_in_folder_goes_to_metering_point_added_another_way(
    repository: InMemoryRepository, archive: FileArchive, folder: Path
) -> None:
    put(folder, "nowy.pdf", new_point_invoice())
    left = LeftInFolder()
    run(repository, archive, folder, left)
    repository.add_metering_point(replace(HOME, ppe_number=NEW_PPE, name="Działka", slug="dzialka"))

    summary = run(repository, archive, folder, left)

    assert summary is not None
    assert [f.file_name for f in summary.imported] == ["nowy.pdf"]
    assert names(folder) == set()
    assert left.new_metering_points == []


def test_new_metering_point_is_forgotten_when_its_invoice_leaves_the_folder(
    repository: InMemoryRepository, archive: FileArchive, folder: Path
) -> None:
    path = put(folder, "nowy.pdf", new_point_invoice())
    left = LeftInFolder()
    run(repository, archive, folder, left)
    path.unlink()

    run(repository, archive, folder, left)

    assert left.new_metering_points == []


def test_file_disappearing_during_import_is_not_an_error(
    repository: InMemoryRepository, archive: FileArchive, folder: Path
) -> None:
    put(folder, "a.pdf")
    put(folder, "b.pdf", fixture_text("new_layout_standard_half_year"))

    def read_while_other_tab_takes_the_rest(file: UploadedFile) -> ImportResult:
        for path in folder.iterdir():
            if path.is_file():
                path.unlink()
        return read_fixture(file)

    summary = import_from_folder(
        repository, archive, folder, read=read_while_other_tab_takes_the_rest, left=LeftInFolder()
    )

    assert summary is not None
    assert len(summary.imported) == 1
    assert names(folder) == set()


def test_message_says_how_many_files_were_imported_skipped_and_rejected(
    repository: InMemoryRepository, archive: FileArchive, folder: Path
) -> None:
    put(folder, "a.pdf")
    put(folder, "b.pdf", fixture_text())  # ta sama zawartość: duplikat
    put(folder, "c.pdf", broken_invoice())

    summary = run(repository, archive, folder)

    assert summary is not None
    message = folder_message(summary)
    assert message is not None
    assert message.startswith(
        "Z Folderu do importu: zaimportowano 1 plik, 1 duplikat pominięto, 1 plik odrzucono"
    )
    assert "c.pdf" in message
    assert str(folder) not in message


def test_locked_file_stays_until_next_check(
    repository: InMemoryRepository, archive: FileArchive, folder: Path
) -> None:
    put(folder, "faktura.pdf")
    run(repository, archive, folder)
    locked = put(folder, "ta sama faktura.pdf")

    # Na Windows otwarty plik (np. w przeglądarce) nie daje się usunąć.
    with locked.open("rb"):
        summary = run(repository, archive, folder)

    assert summary is not None
    assert [f.file_name for f in summary.duplicates] == ["ta sama faktura.pdf"]
    run(repository, archive, folder)
    assert names(folder) == set()


ELICZNIK_CSV = FIXTURES / "elicznik_hourly.csv"
FLAT = MeteringPoint(
    ppe_number="590000000000000002",
    name="Mieszkanie",
    slug="mieszkanie",
    icon=SiteIcon.FLAT,
    charges_car=False,
    address="UL. PRZYKŁADOWA 2, 00-001 TESTOWO",
    net_metering=False,
)


def read_fixture_or_csv(file: UploadedFile) -> ImportResult:
    """Eksport eLicznika czyta prawdziwy czytnik CSV, resztę zrzut wierszy."""
    return read_file(file) if file.name.endswith(".csv") else read_fixture(file)


def put_export(folder: Path, name: str = "Dane.csv") -> Path:
    path = folder / name
    path.write_bytes(ELICZNIK_CSV.read_bytes())
    stamp = time.time() - 60
    os.utime(path, (stamp, stamp))
    return path


def give_elicznik_data(repository: InMemoryRepository, point: MeteringPoint) -> None:
    repository.add_daily_totals(
        [DailyTotal(point.ppe_number, date(2026, 9, 1), *(Decimal("0"),) * 4)]
    )


def run_with_csv(
    repository: InMemoryRepository, archive: FileArchive, folder: Path
) -> ImportSummary | None:
    return import_from_folder(
        repository, archive, folder, read=read_fixture_or_csv, left=LeftInFolder()
    )


def test_elicznik_export_goes_to_the_only_metering_point_with_elicznik_data(
    repository: InMemoryRepository, archive: FileArchive, folder: Path
) -> None:
    repository.add_metering_point(FLAT)
    give_elicznik_data(repository, FLAT)
    put_export(folder)

    summary = run_with_csv(repository, archive, folder)

    assert summary is not None
    [imported] = summary.imported
    assert (imported.file_name, imported.ppe_number) == ("Dane.csv", FLAT.ppe_number)
    assert len(repository.list_hourly_readings(FLAT.ppe_number)) == 49
    assert names(folder) == set()


@pytest.mark.parametrize("points_with_data", [0, 2], ids=["none", "two"])
def test_elicznik_export_without_one_metering_point_with_elicznik_data_stays(
    repository: InMemoryRepository, archive: FileArchive, folder: Path, points_with_data: int
) -> None:
    repository.add_metering_point(FLAT)
    for point in [HOME, FLAT][:points_with_data]:
        give_elicznik_data(repository, point)
    put_export(folder)

    assert run_with_csv(repository, archive, folder) is None
    assert names(folder) == {"Dane.csv"}
    assert [p.name for p in waiting_exports(repository, folder)] == ["Dane.csv"]
    assert repository.list_hourly_readings(HOME.ppe_number) == []


def test_waiting_elicznik_export_is_imported_to_the_chosen_metering_point(
    repository: InMemoryRepository, archive: FileArchive, folder: Path
) -> None:
    path = put_export(folder)

    summary = import_waiting_export(repository, archive, path, HOME.ppe_number)

    [imported] = summary.imported
    assert imported.ppe_number == HOME.ppe_number
    assert len(repository.list_hourly_readings(HOME.ppe_number)) == 49
    assert names(folder) == set()
    assert waiting_exports(repository, folder) == []


def test_elicznik_export_is_not_waiting_for_a_choice_when_the_rule_gives_a_metering_point(
    repository: InMemoryRepository, folder: Path
) -> None:
    # Np. plik zablokowany przez inny program: zostanie zaimportowany przy kolejnym przebiegu.
    give_elicznik_data(repository, HOME)
    put_export(folder)

    assert waiting_exports(repository, folder) == []


def test_folder_run_records_what_happened_to_each_file(
    repository: InMemoryRepository, archive: FileArchive, folder: Path
) -> None:
    put(folder, "faktura.pdf")
    run(repository, archive, folder)
    put(folder, "ta sama faktura.pdf")
    put(folder, "zepsuta.pdf", broken_invoice())
    now = time.time()

    summary = import_from_folder(
        repository, archive, folder, read=read_fixture, left=LeftInFolder(), now=now
    )

    assert summary is not None
    [duplicate], [rejected] = summary.duplicates, summary.rejected
    at = datetime.fromtimestamp(now)
    assert repository.list_folder_imports()[:2] == [
        FolderImport(at, "zepsuta.pdf", FolderImportOutcome.REJECTED, rejected.reason),
        FolderImport(at, "ta sama faktura.pdf", FolderImportOutcome.DUPLICATE, duplicate.reason),
    ]
    assert repository.list_folder_imports()[2:] == [
        FolderImport(
            repository.list_folder_imports()[2].imported_at,
            "faktura.pdf",
            FolderImportOutcome.IMPORTED,
            ppe_number=HOME.ppe_number,
            document_number=MONTHLY_NUMBER,
            kind=DocumentKind.SETTLEMENT_INVOICE,
        )
    ]


def test_invoice_of_new_metering_point_is_recorded_once_the_wizard_imports_it(
    repository: InMemoryRepository, archive: FileArchive, folder: Path
) -> None:
    put(folder, "nowy.pdf", new_point_invoice())
    left = LeftInFolder()
    run(repository, archive, folder, left)
    assert repository.list_folder_imports() == []
    [point] = left.new_metering_points

    add_metering_point_from_folder(
        repository, archive, folder, point, name="Działka", icon=SiteIcon.OTHER, charges_car=False
    )

    [entry] = repository.list_folder_imports()
    assert (entry.file_name, entry.outcome, entry.ppe_number) == (
        "nowy.pdf",
        FolderImportOutcome.IMPORTED,
        NEW_PPE,
    )


def test_waiting_elicznik_export_is_recorded_with_the_chosen_metering_point(
    repository: InMemoryRepository, archive: FileArchive, folder: Path
) -> None:
    path = put_export(folder)

    import_waiting_export(repository, archive, path, HOME.ppe_number, read=read_fixture_or_csv)

    [entry] = repository.list_folder_imports()
    assert (entry.file_name, entry.ppe_number, entry.kind) == (
        "Dane.csv",
        HOME.ppe_number,
        DocumentKind.ELICZNIK_EXPORT,
    )


def test_file_that_stays_in_folder_is_recorded_only_once_it_leaves(
    repository: InMemoryRepository, archive: FileArchive, folder: Path
) -> None:
    put(folder, "faktura.pdf")
    run(repository, archive, folder)
    locked = put(folder, "ta sama faktura.pdf")

    with locked.open("rb"):
        run(repository, archive, folder)
        run(repository, archive, folder)
    run(repository, archive, folder)

    assert [(e.file_name, e.outcome) for e in repository.list_folder_imports()] == [
        ("ta sama faktura.pdf", FolderImportOutcome.DUPLICATE),
        ("faktura.pdf", FolderImportOutcome.IMPORTED),
    ]


def test_rejected_file_is_recorded_under_its_name_in_rejected_folder(
    repository: InMemoryRepository, archive: FileArchive, folder: Path
) -> None:
    (folder / REJECTED_FOLDER / "zepsuta.pdf").write_text("wcześniejsza", encoding="utf-8")
    put(folder, "zepsuta.pdf", broken_invoice())

    run(repository, archive, folder)

    [entry] = repository.list_folder_imports()
    assert (entry.file_name, entry.outcome) == ("zepsuta (2).pdf", FolderImportOutcome.REJECTED)
