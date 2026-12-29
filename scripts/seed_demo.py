"""Osobny katalog danych z Fakturami, do oglądania ekranów bez ruszania ``data/``.

    uv run python scripts/seed_demo.py KATALOG             # fixture'y z tests/fixtures
    uv run python scripts/seed_demo.py KATALOG --references # prawdziwe pliki z References/

Folder trzyma jeden rodzaj danych (``SEED_KIND_FILE``): wymyślone (``demo-data``) albo prawdziwe
(``demo-data-references``). Do danych innego rodzaju albo nieznanego pochodzenia skrypt nic nie
dopisuje.

Potem (PowerShell): ``$env:PV_APP_DATA_DIR = "KATALOG"; uv run python -m pv_app``.
Pliki przechodzą przez ``import_files`` jak na stronie importu (duplikaty pomijane, kopie
w ``KATALOG/archive``), a każdy nowy PPE powstaje przez ``add_new_metering_point`` jak
w kreatorze. Pliki, które nie przeszły importu, są wypisane z przyczyną.

Na koniec PPE z net-meteringiem i najnowszą Fakturą dostaje syntetyczne Eksporty eLicznika
(wymyślone liczby z prostego modelu doby): bez danych z eLicznika — godzinowy za ostatnie
4 tygodnie Faktur, a po końcu danych z eLicznika — dzienny za kolejne 4 tygodnie (najdalej do
wczoraj). Dzień po dniu pokazuje więc dni z godzinami i dni z samą Sumą dzienną. Ten sam PPE
dostaje wymyślone Ładowania (co 4 dni przez 8 tygodni Faktur i 3 tygodnie po nich, najdalej do
dziś), jeśli nie ma jeszcze żadnych.
"""

import argparse
import math
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from pathlib import Path

from pv_app.app.batch_import import (
    ImportSummary,
    Reader,
    UploadedFile,
    add_new_metering_point,
    import_files,
    read_file,
)
from pv_app.domain.charging import ChargingSession, TimeAndPower
from pv_app.domain.hourly_profile import hours_in_day
from pv_app.domain.invoice import DateRange, SettlementType
from pv_app.domain.metering_point import SiteIcon
from pv_app.features.base import elicznik_extent
from pv_app.ingest import ImportResult, import_document
from pv_app.ingest.raw import RawDocument
from pv_app.storage.archive import FileArchive
from pv_app.storage.sqlite import SqliteRepository

ROOT = Path(__file__).resolve().parent.parent
ELICZNIK_WEEKS = 4
DATABASE = "pv_app.sqlite3"
SEED_KIND_FILE = "RODZAJ-DANYCH.txt"
INVENTED, REAL = "wymyślone (tests/fixtures)", "prawdziwe (References)"
SERIES = (
    "pobór [kWh]",
    "oddanie [kWh]",
    "pobrana po zbilansowaniu [kWh]",
    "oddana po zbilansowaniu [kWh]",
)
"""Kolumna „Rodzaj” Eksportu eLicznika, w kolejności wartości z ``_demo_hour``."""


def read_fixture(file: UploadedFile) -> ImportResult:
    """Zrzut wierszy (JSON z ``tests/fixtures``) zamiast PDF-a."""
    return import_document(RawDocument.loads(file.content), file.name)


def _demo_hour(day: date, start_hour: int) -> tuple[Decimal, ...]:
    """Wymyślona godzina (pobór, oddanie, pobrana i oddana po zbilansowaniu, kWh): panele
    w środku dnia słabnące jesienią, wieczorny szczyt poboru, pogoda zmienna z dnia na dzień."""
    weather = 0.3 + 0.7 * ((day.toordinal() * 37) % 10) / 10
    season = 0.2 + 0.4 * (1 + math.cos((day.timetuple().tm_yday - 172) / 365 * 2 * math.pi))
    sun = max(0.0, math.sin(math.pi * (start_hour - 6) / 12)) * 2.4 * weather * season
    use = 0.3 + (0.6 if 17 <= start_hour <= 21 else 0) + (0.2 if 7 <= start_hour <= 8 else 0)
    net = sun - use
    values = (use + 0.1, sun + 0.1, max(-net, 0.0), max(net, 0.0))
    return tuple(Decimal(f"{v:.3f}") for v in values)


def _kwh(value: Decimal) -> str:
    return f"{value:.3f}".replace(".", ",")


def demo_hourly_export(days: DateRange) -> UploadedFile:
    """Godzinowy Eksport eLicznika: godzina oznaczona końcem (``24:00`` zamyka dzień), przy
    zmianie czasu na zimowy ``3:00`` dwa razy, na letni bez ``3:00``."""
    rows = ["Data; Strefa; Wartość ;Rodzaj;Status;"]
    for index, kind in enumerate(SERIES):
        for day in days.each_day():
            ends = list(range(1, 25))
            if hours_in_day(day) == 25:
                ends.insert(3, 3)
            elif hours_in_day(day) == 23:
                ends.remove(3)
            for end in ends:
                value = _demo_hour(day, (end - 1) % 24)[index]
                rows.append(f"{day} {end}:00;T1;{_kwh(value)};{kind}; licznik; ")
    name = f"Demo_godzinowy_{days.start}_{days.end}.csv"
    return UploadedFile(name, "\n".join(rows).encode())


def demo_daily_export(days: DateRange) -> UploadedFile:
    """Dzienny Eksport eLicznika: Suma dzienna jako suma godzin modelu."""
    rows = ["Data; Wartość ;Rodzaj;"]
    for index, kind in enumerate(SERIES):
        for day in days.each_day():
            total = sum((_demo_hour(day, h)[index] for h in range(24)), Decimal(0))
            rows.append(f"{day};{_kwh(total)};{kind};")
    return UploadedFile(f"Demo_dzienny_{days.start}_{days.end}.csv", "\n".join(rows).encode())


def _demo_point(repository: SqliteRepository) -> tuple[str, date] | None:
    """PPE z net-meteringiem z najnowszą Fakturą i koniec jej Okresu rozliczeniowego."""
    ends = {
        point.ppe_number: max(i.header.billing_period.end for i in invoices)
        for point in repository.list_metering_points()
        if point.net_metering and (invoices := repository.list_invoices(point.ppe_number))
    }
    return max(ends.items(), key=lambda item: item[1]) if ends else None


def demo_charging_sessions(ppe_number: str, days: DateRange) -> list[ChargingSession]:
    """Wymyślone Ładowania co 4 dni: co trzecie z czasu i mocy, reszta z licznika przy gniazdku,
    co drugie ze stanem licznika auta."""
    sessions = []
    for index, day in enumerate(list(days.each_day())[::4]):
        source = TimeAndPower(150 + index * 37 % 180, Decimal("2.3")) if index % 3 == 2 else None
        sessions.append(
            ChargingSession(
                id=f"demo-{day}",
                ppe_number=ppe_number,
                day=day,
                energy_kwh=source.energy_kwh if source else Decimal(60 + index * 29 % 50) / 10,
                changed_at=datetime.combine(day, time(20), tzinfo=UTC),
                estimated_from=source,
                odometer_km=1500 + index * 85 if index % 2 == 0 else None,
                note="po dłuższej trasie" if index % 5 == 1 else "",
            )
        )
    return sessions


def _charging_demo(repository: SqliteRepository, today: date) -> None:
    chosen = _demo_point(repository)
    if chosen is None or repository.list_charging_sessions(chosen[0]):
        return
    ppe_number, last = chosen
    days = DateRange(last - timedelta(weeks=8), min(last + timedelta(weeks=3), today))
    for session in demo_charging_sessions(ppe_number, days):
        repository.add_charging_session(session)


def _elicznik_demo(repository: SqliteRepository, archive: FileArchive, today: date) -> None:
    """Syntetyczne Eksporty eLicznika dla PPE z ``_demo_point``."""
    chosen_point = _demo_point(repository)
    if chosen_point is None:
        return
    ppe_number, invoices_end = chosen_point
    files = []
    extent = elicznik_extent(repository, ppe_number)
    if extent is None:
        start = invoices_end - timedelta(weeks=ELICZNIK_WEEKS) + timedelta(days=1)
        extent = DateRange(start, invoices_end)
        files.append(demo_hourly_export(extent))
    first = extent.end + timedelta(days=1)
    last = min(extent.end + timedelta(weeks=ELICZNIK_WEEKS), today - timedelta(days=1))
    if first <= last:
        files.append(demo_daily_export(DateRange(first, last)))
    chosen = [UploadedFile(f.name, f.content, ppe_number=ppe_number) for f in files]
    _report(import_files(repository, archive, chosen, read=read_file))


def _report(summary: ImportSummary) -> None:
    for skipped in summary.rejected + summary.duplicates:
        print(f"pominięto {skipped.file_name}: {skipped.reason}")


def _claim(data_dir: Path, kind: str) -> str | None:
    """Oznacza folder rodzajem danych; opis przyczyny, gdy są w nim dane innego rodzaju."""
    marker = data_dir / SEED_KIND_FILE
    found = marker.read_text(encoding="utf-8").strip() if marker.is_file() else None
    if found is None and (data_dir / DATABASE).exists():
        found = "nieznanego pochodzenia"
    if found is not None and found != kind:
        return f"{data_dir} ma już dane {found}, a te są {kind}. Podaj inny katalog."
    data_dir.mkdir(parents=True, exist_ok=True)
    marker.write_text(f"{kind}\n", encoding="utf-8")
    return None


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("data_dir", type=Path)
    parser.add_argument("--references", action="store_true", help="prawdziwe pliki z References/")
    args = parser.parse_args()
    refusal = _claim(args.data_dir, REAL if args.references else INVENTED)
    if refusal is not None:
        parser.error(refusal)

    paths: list[Path]
    read: Reader
    if args.references:
        references = ROOT / "References"
        paths = sorted([*references.rglob("*.pdf"), *references.rglob("*.xlsx")])
        read = read_file
    else:
        paths, read = sorted((ROOT / "tests" / "fixtures").glob("*.json")), read_fixture
    files = [UploadedFile(p.name, p.read_bytes()) for p in paths]

    repository = SqliteRepository(args.data_dir / DATABASE)
    archive = FileArchive(args.data_dir / "archive")
    try:
        summary = import_files(repository, archive, files, read=read)
        _report(summary)
        for new_point in summary.new_metering_points:
            net_metering = new_point.first_invoice.header.settlement_type is (
                SettlementType.NET_METERING
            )
            count = len(repository.list_metering_points()) + 1
            added = add_new_metering_point(
                repository,
                archive,
                new_point,
                name=f"{'Dom' if net_metering else 'Mieszkanie'} {count}",
                icon=SiteIcon.HOUSE if net_metering else SiteIcon.FLAT,
                charges_car=net_metering,
            )
            _report(added.summary)
        # Raport wartości godzinowych nieznanego PPE jest odrzucany; PPE dodaje dopiero kreator.
        rejected = {skipped.file_name for skipped in summary.rejected}
        retry = [f for f in files if f.name in rejected and f.name.endswith(".xlsx")]
        _report(import_files(repository, archive, retry, read=read))
        _elicznik_demo(repository, archive, date.today())
        _charging_demo(repository, date.today())
        for point in repository.list_metering_points():
            invoices = len(repository.list_invoices(point.ppe_number))
            notes = len(repository.list_debit_notes(point.ppe_number))
            hours = len(repository.list_hourly_readings(point.ppe_number))
            extent = elicznik_extent(repository, point.ppe_number)
            daily = len(repository.list_daily_totals(point.ppe_number, extent)) if extent else 0
            charging = len(repository.list_charging_sessions(point.ppe_number))
            print(
                f"{point.name} (?ppe={point.slug}): {invoices} Faktur, "
                f"{notes} Not obciążeniowych, {hours} godzin Profilu godzinowego, "
                f"{daily} dni z Sumą dzienną, {charging} Ładowań"
            )
    finally:
        repository.close()


if __name__ == "__main__":
    main()
