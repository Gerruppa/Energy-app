"""Folder do importu: pliki zapisane do folderu importują się same, bez Streamlita.

Powłoka sprawdza folder przy każdym przebiegu strony: sam odczyt listy plików, a import
(``import_files``, te same reguły co strona „Wgraj pliki”) tylko wtedy, gdy są pliki do
wzięcia. Po imporcie: zaimportowany plik i duplikat znikają z folderu (kopia zaimportowanego
jest w archiwum), odrzucony trafia do podfolderu ``Odrzucone`` z plikiem ``<nazwa>.txt``
z powodem. Faktury (i Noty) nowego PPE zostają w folderze i trafiają do ``LeftInFolder``:
kolejny przebieg nie czyta ich znowu, dopóki plik się nie zmieni, a powłoka proponuje dodanie
PPE kreatorem (``LeftInFolder.new_metering_points``, ``add_metering_point_from_folder``).

Eksport eLicznika (CSV) nie podaje PPE: trafia do PPE z tej samej reguły co domyślny wybór
na stronie „Wgraj pliki” (``metering_point_for_elicznik_export``). Gdy reguła nie wskazuje
PPE, plik zostaje w folderze (``waiting_exports``), a użytkownik wybiera PPE na stronie
„Wgraj pliki” (``import_waiting_export``).

Pomijane bez zmian: pliki tymczasowe, ukryte, zmienione w ostatnich ``SETTLE_SECONDS``
sekundach (jeszcze zapisywane) i z innym rozszerzeniem niż PDF, xlsx i CSV. Plik, który
zniknął w trakcie (np. zabrała go druga karta przeglądarki), nie jest błędem, a plik
zablokowany przez inny program (przeglądarka, synchronizacja) czeka do kolejnego przebiegu.
"""

import hashlib
import stat
import time
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from pv_app.app.batch_import import (
    AddedMeteringPoint,
    ImportSummary,
    NewMeteringPoint,
    Reader,
    UploadedFile,
    WaitingFile,
    add_new_metering_point,
    import_files,
    metering_point_for_elicznik_export,
    read_file,
)
from pv_app.domain.metering_point import SiteIcon
from pv_app.storage.archive import FileArchive
from pv_app.storage.repository import FolderImport, FolderImportOutcome, Repository

REJECTED_FOLDER = "Odrzucone"
SETTLE_SECONDS = 5.0
"""Plik zmieniony tak niedawno może być jeszcze zapisywany (przeglądarka, synchronizacja)."""

_EXPORT_SUFFIX = ".csv"
_IMPORTED_SUFFIXES = {".pdf", ".xlsx", _EXPORT_SUFFIX}
_TEMPORARY_SUFFIXES = {".crdownload", ".part", ".tmp"}


@dataclass(frozen=True)
class FileStamp:
    """Plik w folderze w danej wersji: zmiana zawartości daje inny ``FileStamp``."""

    name: str
    size: int
    modified_ns: int


@dataclass
class LeftInFolder:
    """Faktury (i Noty) nowych PPE zostawione w folderze, odczytane raz. Wywołujący trzyma
    go między przebiegami. Gdy zmieni się lista PPE (PPE dodany kreatorem albo inną drogą),
    ``import_from_folder`` zapomina te pliki i czyta je znowu, więc trafiają do dodanego PPE.
    """

    files: dict[FileStamp, WaitingFile] = field(default_factory=dict)
    known_points: frozenset[str] | None = None

    @property
    def new_metering_points(self) -> list[NewMeteringPoint]:
        """Nowe PPE z Fakturami w folderze, w kolejności nazw plików; Noty bez Faktury
        swojego PPE w folderze nie tworzą PPE (kreator potrzebuje Faktury)."""
        points: dict[str, list[WaitingFile]] = {}
        for waiting in self.files.values():
            points.setdefault(waiting.ppe_number, []).append(waiting)
        return [
            NewMeteringPoint(files)
            for files in points.values()
            if any(w.result.invoice is not None for w in files)
        ]

    def _sync(self, known_points: frozenset[str], in_folder: Iterable[FileStamp]) -> None:
        """Zapomina wszystko, gdy zmieniła się lista PPE, a pliki, których nie ma już
        w folderze (albo się zmieniły), zawsze."""
        if known_points != self.known_points:
            self.files.clear()
            self.known_points = known_points
        present = set(in_folder)
        self.files = {s: w for s, w in self.files.items() if s in present}

    def _record(self, files: Iterable[tuple[FileStamp, WaitingFile]]) -> None:
        self.files = dict(sorted([*self.files.items(), *files], key=lambda f: f[0].name))


def prepare_import_folder(folder: Path) -> None:
    """Tworzy Folder do importu z podfolderem ``Odrzucone``, jeśli ich nie ma."""
    (folder / REJECTED_FOLDER).mkdir(parents=True, exist_ok=True)


def _files_in_folder(folder: Path, now: float) -> dict[str, tuple[Path, FileStamp]]:
    """Pliki, które da się importować (bez tymczasowych, ukrytych i świeżych), po nazwie."""
    found: dict[str, tuple[Path, FileStamp]] = {}
    if not folder.is_dir():
        return found
    for path in sorted(folder.iterdir()):
        name = path.name
        suffix = path.suffix.lower()
        if (
            name.startswith((".", "~$"))
            or suffix in _TEMPORARY_SUFFIXES
            or suffix not in _IMPORTED_SUFFIXES
        ):
            continue
        try:
            info = path.stat()
        except OSError:
            continue
        hidden = getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_HIDDEN
        if not stat.S_ISREG(info.st_mode) or hidden or now - info.st_mtime < SETTLE_SECONDS:
            continue
        found[name] = (path, FileStamp(name, info.st_size, info.st_mtime_ns))
    return found


def _is_export(name: str) -> bool:
    return Path(name).suffix.lower() == _EXPORT_SUFFIX


def waiting_exports(
    repository: Repository, folder: Path, *, now: float | None = None
) -> list[Path]:
    """Eksporty eLicznika czekające w folderze na wybór PPE; pusta lista, gdy reguła wskazuje
    PPE (wtedy plik weźmie ``import_from_folder``, np. po zdjęciu blokady)."""
    if metering_point_for_elicznik_export(repository) is not None:
        return []
    found = _files_in_folder(folder, _now(now))
    return [path for name, (path, _stamp) in found.items() if _is_export(name)]


def _now(now: float | None) -> float:
    return time.time() if now is None else now


def _uploads(paths: Iterable[Path], export_ppe_number: str | None) -> Iterator[UploadedFile]:
    """Czyta pliki dopiero w trakcie importu; plik, który zniknął albo jest zablokowany, jest
    pomijany. Eksport eLicznika dostaje ``export_ppe_number``."""
    for path in paths:
        try:
            content = path.read_bytes()
        except OSError:
            continue
        ppe_number = export_ppe_number if _is_export(path.name) else None
        yield UploadedFile(path.name, content, ppe_number)


def _free_name(folder: Path, name: str) -> Path:
    target = folder / name
    stem, suffix = Path(name).stem, Path(name).suffix
    number = 2
    while target.exists():
        target = folder / f"{stem} ({number}){suffix}"
        number += 1
    return target


def _move_to_rejected(path: Path, reason: str) -> str | None:
    """Nazwa pliku w ``Odrzucone``; ``None``, gdy plik zniknął albo jest zablokowany (zostaje
    do kolejnego przebiegu)."""
    target = _free_name(path.parent / REJECTED_FOLDER, path.name)
    try:
        path.rename(target)
    except OSError:
        return None
    target.with_name(f"{target.name}.txt").write_text(reason, encoding="utf-8")
    return target.name


def _remove(path: Path) -> bool:
    """Zablokowany plik zostaje (``False``); przy kolejnym przebiegu wróci jako duplikat."""
    try:
        path.unlink(missing_ok=True)
    except OSError:
        return False
    return True


def import_from_folder(
    repository: Repository,
    archive: FileArchive,
    folder: Path,
    *,
    left: LeftInFolder,
    read: Reader = read_file,
    now: float | None = None,
) -> ImportSummary | None:
    """Importuje pliki z Folderu do importu i porządkuje folder; ``None``, gdy nie było nic
    do wzięcia albo wszystko zniknęło w trakcie.

    ``left``: pliki zostawione przez wcześniejsze przebiegi (Faktury nowego PPE); funkcja
    dopisuje do niego pliki zostawione teraz i usuwa te, których nie ma już w folderze.
    Eksporty eLicznika bez PPE z reguły nie są czytane, więc nie trafiają do ``left``.
    """
    in_folder = _files_in_folder(folder, _now(now))
    left._sync(
        frozenset(p.ppe_number for p in repository.list_metering_points()),
        (stamp for _path, stamp in in_folder.values()),
    )
    export_ppe_number = metering_point_for_elicznik_export(repository)
    to_take = {
        name: found
        for name, found in in_folder.items()
        if found[1] not in left.files and (export_ppe_number is not None or not _is_export(name))
    }
    if not to_take:
        return None
    paths = {name: path for name, (path, _stamp) in to_take.items()}
    summary = import_files(
        repository, archive, _uploads(paths.values(), export_ppe_number), read=read
    )
    cleared = _clear_taken_files(summary, paths)
    _log_folder_imports(repository, summary, cleared, now)
    left._record(
        (to_take[waiting.file.name][1], waiting)
        for point in summary.new_metering_points
        for waiting in point.files
    )
    return None if summary.is_empty else summary


def import_waiting_export(
    repository: Repository,
    archive: FileArchive,
    path: Path,
    ppe_number: str,
    *,
    read: Reader = read_file,
    now: float | None = None,
) -> ImportSummary:
    """Importuje czekający w folderze Eksport eLicznika do PPE wybranego przez użytkownika
    i porządkuje folder jak ``import_from_folder``; plik, który zniknął, daje puste
    podsumowanie."""
    summary = import_files(repository, archive, _uploads([path], ppe_number), read=read)
    cleared = _clear_taken_files(summary, {path.name: path})
    _log_folder_imports(repository, summary, cleared, now)
    return summary


def add_metering_point_from_folder(
    repository: Repository,
    archive: FileArchive,
    folder: Path,
    new_point: NewMeteringPoint,
    *,
    name: str,
    icon: SiteIcon,
    charges_car: bool,
    now: float | None = None,
) -> AddedMeteringPoint:
    """Dodaje PPE z kreatora (``add_new_metering_point``) z Fakturami czekającymi w folderze
    i porządkuje folder jak ``import_from_folder``. Plik podmieniony pod tą samą nazwą, gdy
    kreator był otwarty, zostaje: kolejny przebieg przeczyta go jak nowy."""
    added = add_new_metering_point(
        repository, archive, new_point, name=name, icon=icon, charges_car=charges_car
    )
    unchanged = {
        w.file.name: folder / w.file.name
        for w in new_point.files
        if _content_hash(folder / w.file.name) == w.file.sha256
    }
    cleared = _clear_taken_files(added.summary, unchanged)
    _log_folder_imports(repository, added.summary, cleared, now)
    return added


def _content_hash(path: Path) -> str | None:
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError:
        return None


def _clear_taken_files(summary: ImportSummary, paths: dict[str, Path]) -> dict[str, str]:
    """Zaimportowane i duplikaty znikają z folderu, odrzucone trafiają do ``Odrzucone``.
    Zwraca pliki, które opuściły folder: nazwa w folderze → nazwa w ``Odrzucone`` (dla
    usuniętych ta sama nazwa)."""
    cleared: dict[str, str] = {}
    taken = [f.file_name for f in summary.imported] + [f.file_name for f in summary.duplicates]
    for name in taken:
        if name in paths and _remove(paths[name]):
            cleared[name] = name
    for rejected in summary.rejected:
        if rejected.file_name in paths:
            moved = _move_to_rejected(paths[rejected.file_name], rejected.reason)
            if moved is not None:
                cleared[rejected.file_name] = moved
    return cleared


def _log_folder_imports(
    repository: Repository, summary: ImportSummary, cleared: dict[str, str], now: float | None
) -> None:
    """Zapisuje w ``Repository`` (``FolderImport``), co stało się z każdym plikiem. Duplikat
    i odrzucony mają wpis tylko, gdy opuściły folder (``cleared``; odrzucony pod nazwą
    w ``Odrzucone``): zablokowany plik nie dopisuje wpisu przy każdym przebiegu. Zaimportowany
    ma wpis zawsze (jest w bazie), a czekający na dodanie PPE jeszcze go nie ma."""
    at = datetime.fromtimestamp(_now(now))
    repository.add_folder_imports(
        [
            *(
                FolderImport(
                    at,
                    f.file_name,
                    FolderImportOutcome.IMPORTED,
                    ppe_number=f.ppe_number or "",
                    document_number=f.invoice_number,
                    kind=f.kind,
                )
                for f in summary.imported
            ),
            *(
                FolderImport(at, f.file_name, FolderImportOutcome.DUPLICATE, f.reason)
                for f in summary.duplicates
                if f.file_name in cleared
            ),
            *(
                FolderImport(at, cleared[f.file_name], FolderImportOutcome.REJECTED, f.reason)
                for f in summary.rejected
                if f.file_name in cleared
            ),
        ]
    )


def _plural(count: int, one: str, few: str, many: str) -> str:
    if count == 1:
        word = one
    elif count % 10 in (2, 3, 4) and count % 100 not in (12, 13, 14):
        word = few
    else:
        word = many
    return f"{count} {word}"


def folder_message(summary: ImportSummary) -> str | None:
    """Krótki komunikat po imporcie z folderu, prostym językiem i bez ścieżek plików;
    ``None``, gdy nic nie zaimportowano, nie pominięto ani nie odrzucono."""
    parts = []
    if summary.imported:
        parts.append(f"zaimportowano {_plural(len(summary.imported), 'plik', 'pliki', 'plików')}")
    if summary.duplicates:
        duplicates = _plural(len(summary.duplicates), "duplikat", "duplikaty", "duplikatów")
        parts.append(f"{duplicates} pominięto")
    if summary.rejected:
        parts.append(f"{_plural(len(summary.rejected), 'plik', 'pliki', 'plików')} odrzucono")
    if not parts:
        return None
    message = "Z Folderu do importu: " + ", ".join(parts) + "."
    if summary.rejected:
        reasons = "\n".join(f"- {r.file_name}: {r.reason}" for r in summary.rejected)
        lie = "Odrzucony plik leży" if len(summary.rejected) == 1 else "Odrzucone pliki leżą"
        message += f" {lie} w podfolderze {REJECTED_FOLDER}:\n\n{reasons}"
    return message
