"""Cienki adapter: plik CSV → surowe wiersze tekstu (ADR 0005).

Eksport eLicznika to CSV w UTF-8 ze średnikiem jako separatorem. Komórki zostają tekstem
(ze spacjami, jak w pliku); liczby i daty zamienia parser.
"""

import csv
import io
from pathlib import Path
from typing import BinaryIO

from pv_app.ingest.raw import CsvRow

_PDF_MAGIC = b"%PDF"
_HEAD_BYTES = 512


def is_csv(file: Path | BinaryIO) -> bool:
    """Plik zaczyna się wierszem tekstu UTF-8 ze średnikiem (PDF zaczyna się od ``%PDF``)."""
    if isinstance(file, Path):
        with file.open("rb") as stream:
            head = stream.read(_HEAD_BYTES)
    else:
        position = file.tell()
        head = file.read(_HEAD_BYTES)
        file.seek(position)
    if head.startswith(_PDF_MAGIC):
        return False
    first_line = head.split(b"\n", 1)[0]
    try:
        return b";" in first_line and bool(first_line.decode("utf-8-sig"))
    except UnicodeDecodeError:
        return False


def read_csv(file: Path | BinaryIO) -> list[CsvRow]:
    content = file.read_bytes() if isinstance(file, Path) else file.read()
    text = content.decode("utf-8-sig")
    return [tuple(row) for row in csv.reader(io.StringIO(text), delimiter=";") if row]
