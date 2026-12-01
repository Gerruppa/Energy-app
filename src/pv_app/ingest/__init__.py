"""Pliki (Faktury PDF, Raporty wartości godzinowych xlsx, Eksporty eLicznika CSV) → obiekty
domeny.

Jedno wejście: ``import_file`` (plik PDF, xlsx albo CSV), a dla surowych wierszy (ADR 0005)
``import_document`` (PDF), ``import_sheet`` (arkusz xlsx) i ``import_csv`` (CSV).
"""

from pv_app.ingest.importer import import_csv, import_document, import_file, import_sheet
from pv_app.ingest.result import ImportResult

__all__ = ["ImportResult", "import_csv", "import_document", "import_file", "import_sheet"]
