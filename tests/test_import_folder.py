"""Seam Folderu do importu: pliki w folderze → ``import_files`` → porządek w folderze.

Pliki to zrzuty wierszy z ``tests/fixtures/`` (ADR 0005) zapisane na ``tmp_path`` i czytane
wstrzykniętym czytnikiem zamiast PDF-a; liczby w nich są wymyślone.
"""

import os
import time
from pathlib import Path

import pytest

from pv_app.app.batch_import import ImportSummary, UploadedFile
from pv_app.app.import_folder import (
    REJECTED_FOLDER,
    FileStamp,
    folder_message,
    import_from_folder,
    prepare_import_folder,
)
from pv_app.domain.metering_point import MeteringPoint, SiteIcon
from pv_app.ingest import ImportResult, import_document
from pv_app.ingest.raw import RawDocument
from pv_app.storage.archive import FileArchive
from pv_app.storage.in_memory import InMemoryRepository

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
    left: set[FileStamp] | None = None,
) -> ImportSummary | None:
    return import_from_folder(
        repository, archive, folder, read=read_fixture, left=set() if left is None else left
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
        "eksport.csv",
    ],
)
def test_temporary_hidden_other_and_csv_files_stay_untouched(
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


def test_invoice_of_new_metering_point_stays_and_is_not_read_again(
    repository: InMemoryRepository, archive: FileArchive, folder: Path
) -> None:
    put(folder, "nowy.pdf", fixture_text().replace(HOME.ppe_number, "590000000000000099"))

    left: set[FileStamp] = set()

    first = run(repository, archive, folder, left)

    assert first is not None
    assert [p.file_names for p in first.new_metering_points] == [("nowy.pdf",)]
    assert names(folder) == {"nowy.pdf"}
    assert run(repository, archive, folder, left) is None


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
        repository, archive, folder, read=read_while_other_tab_takes_the_rest, left=set()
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
