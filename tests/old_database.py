"""Baza sprzed kolejnych migracji, do testów migracji."""

import sqlite3
from pathlib import Path

from pv_app.domain.invoice import Invoice
from pv_app.domain.metering_point import MeteringPoint
from pv_app.storage.codec import to_json
from pv_app.storage.sqlite import MIGRATIONS


class OldDatabase:
    """Baza w wersji ``version``: schemat z pierwszych ``version`` migracji, bez późniejszych
    tabel i kolumn. Wiersze dopisuje SQL, bo ``SqliteRepository`` od razu by ją zmigrowało."""

    def __init__(self, path: Path, version: int) -> None:
        self.connection = sqlite3.connect(path)
        for script in MIGRATIONS[:version]:
            self.connection.executescript(script)
        self.connection.execute(f"PRAGMA user_version = {version}")

    def add_metering_point(self, point: MeteringPoint) -> None:
        self._insert(
            "metering_point",
            ppe_number=point.ppe_number,
            name=point.name,
            slug=point.slug,
            icon=point.icon.value,
            charges_car=point.charges_car,
            address=point.address,
            net_metering=point.net_metering,
        )

    def add_invoice(self, invoice: Invoice) -> None:
        period = invoice.header.billing_period
        self._insert(
            "invoice",
            number=invoice.number,
            ppe_number=invoice.header.ppe_number,
            period_start=period.start.isoformat(),
            period_end=period.end.isoformat(),
            payload=to_json(invoice),
        )

    def _insert(self, table: str, **values: str | bool) -> None:
        columns, marks = ", ".join(values), ", ".join("?" * len(values))
        self.connection.execute(
            f"INSERT INTO {table} ({columns}) VALUES ({marks})", tuple(values.values())
        )

    def close(self) -> None:
        self.connection.commit()
        self.connection.close()
