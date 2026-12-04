"""Folder do importu: pliki zapisane do folderu importują się same, bez Streamlita.

Powłoka sprawdza folder przy każdym przebiegu strony: sam odczyt listy plików, a import
(``import_files``, te same reguły co strona „Wgraj pliki”) tylko wtedy, gdy są pliki do
wzięcia. Po imporcie: zaimportowany plik i duplikat znikają z folderu (kopia zaimportowanego
jest w archiwum), odrzucony trafia do podfolderu ``Odrzucone`` z plikiem ``<nazwa>.txt``
z powodem. Faktury (i Noty) nowego PPE zostają w folderze; ich ``FileStamp`` trafia do
``left``, żeby kolejny przebieg nie czytał ich znowu, dopóki plik się nie zmieni.

Eksport eLicznika (CSV) nie podaje PPE: trafia do PPE z tej samej reguły co domyślny wybór
na stronie „Wgraj pliki” (``metering_point_for_elicznik_export``). Gdy reguła nie wskazuje
PPE, plik zostaje w folderze (``waiting_exports``), a użytkownik wybiera PPE na stronie
„Wgraj pliki” (``import_waiting_export``).

Pomijane bez zmian: pliki tymczasowe, ukryte, zmienione w ostatnich ``SETTLE_SECONDS``
sekundach (jeszcze zapisywane) i z innym rozszerzeniem niż PDF, xlsx i CSV. Plik, który
zniknął w trakcie (np. zabrała go druga karta przeglądarki), nie jest błędem, a plik
zablokowany przez inny program (przeglądarka, synchronizacja) czeka do kolejnego przebiegu.
"""

import stat
import time
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from pathlib import Path

from pv_app.app.batch_import import (
    ImportSummary,
    Reader,
    UploadedFile,
    import_files,
    metering_point_for_elicznik_export,
    read_file,
)
from pv_app.storage.archive import FileArchive
from pv_app.storage.repository import Repository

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


def prepare_import_folder(folder: Path) -> None:
    """Tworzy Folder do importu z podfolderem ``Odrzucone``, jeśli ich nie ma."""
    (folder / REJECTED_FOLDER).mkdir(parents=True, exist_ok=True)


def _waiting_in_folder(
    folder: Path, left: set[FileStamp], now: float
) -> dict[str, tuple[Path, FileStamp]]:
    """Pliki do wzięcia, po nazwie."""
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
        stamp = FileStamp(name, info.st_size, info.st_mtime_ns)
        if stamp not in left:
            found[name] = (path, stamp)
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
    found = _waiting_in_folder(folder, set(), _now(now))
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


def _move_to_rejected(path: Path, reason: str) -> None:
    target = _free_name(path.parent / REJECTED_FOLDER, path.name)
    try:
        path.rename(target)
    except OSError:  # zniknął albo jest zablokowany: zostaje do kolejnego przebiegu
        return
    target.with_name(f"{target.name}.txt").write_text(reason, encoding="utf-8")


def _remove(path: Path) -> None:
    """Zablokowany plik zostaje; przy kolejnym przebiegu wróci jako duplikat."""
    try:
        path.unlink(missing_ok=True)
    except OSError:
        pass


def import_from_folder(
    repository: Repository,
    archive: FileArchive,
    folder: Path,
    *,
    left: set[FileStamp],
    read: Reader = read_file,
    now: float | None = None,
) -> ImportSummary | None:
    """Importuje pliki z Folderu do importu i porządkuje folder; ``None``, gdy nie było nic
    do wzięcia albo wszystko zniknęło w trakcie.

    ``left``: pliki zostawione przez wcześniejsze przebiegi (Faktury nowego PPE); funkcja
    dopisuje do niego pliki zostawione teraz. Wywołujący trzyma go między przebiegami.
    Eksporty eLicznika bez PPE z reguły nie są czytane, więc nie trafiają do ``left``.
    """
    export_ppe_number = metering_point_for_elicznik_export(repository)
    to_take = {
        name: found
        for name, found in _waiting_in_folder(folder, left, _now(now)).items()
        if export_ppe_number is not None or not _is_export(name)
    }
    if not to_take:
        return None
    paths = {name: path for name, (path, _stamp) in to_take.items()}
    summary = import_files(
        repository, archive, _uploads(paths.values(), export_ppe_number), read=read
    )
    _clear_taken_files(summary, paths)
    for point in summary.new_metering_points:
        left.update(to_take[name][1] for name in point.file_names)
    return None if summary.is_empty else summary


def import_waiting_export(
    repository: Repository,
    archive: FileArchive,
    path: Path,
    ppe_number: str,
    *,
    read: Reader = read_file,
) -> ImportSummary:
    """Importuje czekający w folderze Eksport eLicznika do PPE wybranego przez użytkownika
    i porządkuje folder jak ``import_from_folder``; plik, który zniknął, daje puste
    podsumowanie."""
    summary = import_files(repository, archive, _uploads([path], ppe_number), read=read)
    _clear_taken_files(summary, {path.name: path})
    return summary


def _clear_taken_files(summary: ImportSummary, paths: dict[str, Path]) -> None:
    """Zaimportowane i duplikaty znikają z folderu, odrzucone trafiają do ``Odrzucone``."""
    taken = [f.file_name for f in summary.imported] + [f.file_name for f in summary.duplicates]
    for name in taken:
        _remove(paths[name])
    for rejected in summary.rejected:
        _move_to_rejected(paths[rejected.file_name], rejected.reason)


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
        message += f" Odrzucone leżą w podfolderze {REJECTED_FOLDER}:\n\n{reasons}"
    return message
