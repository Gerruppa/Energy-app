"""Kontrola wydruku „Faktura po ludzku” i Podsumowania roku: strona → PDF → liczba stron.

    uv run python scripts/print_check.py KATALOG [--url http://localhost:8502] [--ppe dom-1]
        [--keep KATALOG_PDF [--png]] [--podsumowanie]

Bez ``--podsumowanie``: każda Faktura z katalogu danych musi drukować się na 1 stronie A4.
Z ``--podsumowanie``: Podsumowanie roku każdego PPE i każdego roku z danymi musi drukować się
na dokładnie 2 stronach A4.

Wymaga działającej aplikacji na tych samych danych (podgląd „demo” z ``.claude/launch.json``
albo ``python -m pv_app --data-dir KATALOG --port 8502``). Drukuje headless Edge (albo
Chrome) przez DevTools Protocol: czeka, aż strona Faktury się wyrenderuje, i drukuje ją jak
Ctrl+P, z pełną listą Pozycji faktury zwiniętą. Kod wyjścia 1, gdy któraś strona ma inną
liczbę stron albo się nie wyrenderowała.

Nowa karta, jak ta z wydruku, dostaje kod sprzed zmiany: po zmianie kodu zrestartuj serwer.

``--keep`` zapisuje PDF-y jako ``SLUG-podsumowanie-RRRR.pdf`` albo ``SLUG-faktura-NUMER.pdf``
(``/`` w numerze zamienione na ``_``); ``--png`` dokłada obok PNG każdej strony
(``…-s1.png``), żeby obejrzeć wydruk bez przeglądarki.
"""

import argparse
import asyncio
import base64
import itertools
import json
import subprocess
import sys
import tempfile
import time
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pdfplumber
from websockets.asyncio.client import ClientConnection, connect

from pv_app.app import settings
from pv_app.features.year_summary.analysis import year_summary
from pv_app.storage.repository import Repository
from pv_app.storage.sqlite import SqliteRepository

BROWSERS = (
    Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"),
    Path(r"C:\Program Files\Microsoft\Edge\Application\msedge.exe"),
    Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe"),
)
RENDER_TIMEOUT_S = 30
PRINT_ATTEMPTS = 3
PNG_DPI = 110
"""Rozdzielczość PNG z ``--png``: czytelne tabele i opisy osi przy małym pliku."""
RENDERED = """(() => {
  const title = document.querySelector("h1");
  const ready = %s;
  const printStyle = [...document.querySelectorAll("style")].some(
    s => s.textContent.includes(%s));
  return !!title && title.innerText.includes(%s) && ready && printStyle
    && document.fonts.status === "loaded";
})()"""
"""Strona gotowa: tytuł, ostatnia sekcja strony, styl druku i czcionki (bez nich pierwszy
wydruk po starcie przeglądarki wychodzi na kilka stron)."""
INVOICE_READY = """[...document.querySelectorAll("h3")].some(
    h => h.innerText.startsWith("Ten sam okres rok wcześniej"))"""
"""Ostatnia sekcja przed listą Pozycji faktury."""
SUMMARY_READY = """[...document.querySelectorAll("p")].some(
    p => p.innerText.startsWith("Faktury i Noty obciążeniowe, z których złożono rok"))
    && document.querySelectorAll(".stPlotlyChart").length >= 2
    && [...document.querySelectorAll(".stPlotlyChart")].every(c => c.querySelector(".main-svg"))"""
"""Lista źródeł na końcu i wszystkie wykresy narysowane (z Magazynem energii trzy)."""


@dataclass(frozen=True)
class PrintedPage:
    """Strona do wydruku i oczekiwana liczba stron A4."""

    label: str
    query: dict[str, str]
    title: str
    """Fragment tytułu strony (``h1``)."""
    ready: str
    """Wyrażenie JS: ostatnia część strony już jest."""
    print_style: str
    """Fragment stylu druku tej strony."""
    pages: int
    file_name: str
    """Nazwa PDF-a bez PPE i rozszerzenia, np. ``podsumowanie-2025``."""


class DevTools:
    """Jedna karta przeglądarki sterowana przez DevTools Protocol."""

    def __init__(self, connection: ClientConnection) -> None:
        self._connection = connection
        self._ids = itertools.count(1)

    async def call(self, method: str, **params: Any) -> dict[str, Any]:
        message_id = next(self._ids)
        await self._connection.send(
            json.dumps({"id": message_id, "method": method, "params": params})
        )
        while True:
            reply = json.loads(await self._connection.recv())
            if reply.get("id") == message_id:
                if "error" in reply:
                    raise RuntimeError(f"{method}: {reply['error']}")
                result: dict[str, Any] = reply["result"]
                return result

    async def print_page(self, url: str, page: PrintedPage) -> bytes | None:
        """PDF strony; ``None``, gdy strona się nie wyrenderowała."""
        await self.call("Page.navigate", url=url)
        check = RENDERED % (page.ready, json.dumps(page.print_style), json.dumps(page.title))
        deadline = time.monotonic() + RENDER_TIMEOUT_S
        while time.monotonic() < deadline:
            result = await self.call("Runtime.evaluate", expression=check)
            if result["result"].get("value") is True:
                await asyncio.sleep(1)  # dorysowanie tabel i czcionek
                return await self._print_to_pdf()
            await asyncio.sleep(0.5)
        return None

    async def _print_to_pdf(self) -> bytes:
        """Wydruk jak Ctrl+P; przeglądarka czasem chwilowo odpowiada „Printing is not available”."""
        for attempt in range(PRINT_ATTEMPTS):
            try:
                pdf = await self.call(
                    "Page.printToPDF", preferCSSPageSize=True, displayHeaderFooter=False
                )
                return base64.b64decode(pdf["data"])
            except RuntimeError:
                if attempt == PRINT_ATTEMPTS - 1:
                    raise
                await asyncio.sleep(2)
        raise AssertionError("nieosiągalne")


def _browser() -> Path:
    found = next((b for b in BROWSERS if b.exists()), None)
    if found is None:
        sys.exit("Nie znaleziono Edge ani Chrome.")
    return found


def _read_port(port_file: Path) -> str | None:
    """Port DevTools z pliku, który przeglądarka zapisuje po starcie (w trakcie zapisu
    Windows blokuje go do odczytu)."""
    try:
        lines = port_file.read_text().splitlines()
    except OSError:
        return None
    return lines[0] if lines else None


def _start_browser(profile: Path) -> tuple[subprocess.Popen[bytes], str]:
    """Headless przeglądarka i adres websocket jej karty."""
    process = subprocess.Popen(
        [
            str(_browser()),
            "--headless=new",
            "--disable-gpu",
            "--no-first-run",
            "--disable-sync",
            "--disable-extensions",
            "--remote-debugging-port=0",
            "--remote-allow-origins=*",
            f"--user-data-dir={profile}",
            "--window-size=1200,1600",
            "about:blank",
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    port_file = profile / "DevToolsActivePort"
    deadline = time.monotonic() + 30
    while not (port := _read_port(port_file)):
        if time.monotonic() > deadline:
            process.kill()
            sys.exit("Przeglądarka nie wystartowała.")
        time.sleep(0.2)
    with urllib.request.urlopen(f"http://127.0.0.1:{port}/json/list") as response:
        targets = json.load(response)
    # Edge potrafi otworzyć własne okna (np. edge://sync-confirmation-dialog/); karta do
    # wydruku to ta pusta, otwarta przy starcie.
    page = next(t for t in targets if t["type"] == "page" and t["url"] == "about:blank")
    return process, str(page["webSocketDebuggerUrl"])


def _invoice_pages(repository: Repository, ppe_number: str) -> list[PrintedPage]:
    return [
        PrintedPage(
            label=invoice.number,
            query={"faktura": invoice.number},
            title=invoice.number,
            ready=INVOICE_READY,
            print_style="st-key-invoice-lines",
            pages=1,
            file_name=f"faktura-{invoice.number.replace('/', '_')}",
        )
        for invoice in repository.list_invoices(ppe_number)
    ]


def _summary_pages(repository: Repository, ppe_number: str) -> list[PrintedPage]:
    """Podsumowanie roku dla każdego roku, który ma liczby (jak przycisk w aplikacji)."""
    invoices = repository.list_invoices(ppe_number)
    if not invoices:
        return []
    first = min(i.header.billing_period.start.year for i in invoices)
    last = max(i.header.billing_period.end.year for i in invoices)
    return [
        PrintedPage(
            label=f"Podsumowanie roku {year}",
            query={"podsumowanie": str(year)},
            title=f"Podsumowanie roku {year}",
            ready=SUMMARY_READY,
            print_style="st-key-summary-page-2",
            pages=2,
            file_name=f"podsumowanie-{year}",
        )
        for year in range(first, last + 1)
        if year_summary(repository, ppe_number, year, settings.today()) is not None
    ]


def _pages_word(count: int) -> str:
    if count == 1:
        return "1 strona"
    few = count % 10 in (2, 3, 4) and count % 100 not in (12, 13, 14)
    return f"{count} strony" if few else f"{count} stron"


async def _check(args: argparse.Namespace, work: Path) -> int:
    process, socket_url = _start_browser(work / "profil")
    repository = SqliteRepository(args.data_dir / "pv_app.sqlite3")
    failed = 0
    try:
        async with connect(socket_url, max_size=None) as connection:
            tab = DevTools(connection)
            for point in repository.list_metering_points():
                if args.ppe and point.slug != args.ppe:
                    continue
                pages = (_summary_pages if args.podsumowanie else _invoice_pages)(
                    repository, point.ppe_number
                )
                for page in pages:
                    query = urllib.parse.urlencode({"ppe": point.slug, **page.query})
                    pdf = await tab.print_page(f"{args.url}/?{query}", page)
                    if pdf is None:
                        verdict, ok = "NIE WYRENDEROWANO", False
                    else:
                        out = (args.keep or work) / f"{point.slug}-{page.file_name}.pdf"
                        out.write_bytes(pdf)
                        with pdfplumber.open(out) as document:
                            count = len(document.pages)
                            if args.png:
                                for number, sheet in enumerate(document.pages, start=1):
                                    image = sheet.to_image(resolution=PNG_DPI)
                                    image.save(out.with_name(f"{out.stem}-s{number}.png"))
                        ok = count == page.pages
                        verdict = _pages_word(count) if ok else _pages_word(count).upper()
                    failed += not ok
                    print(f"{point.slug}  {page.label}  {verdict}", flush=True)
    finally:
        repository.close()
        process.kill()
        process.wait()
    return failed


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("data_dir", type=Path)
    parser.add_argument("--url", default="http://localhost:8502")
    parser.add_argument("--ppe", help="tylko ten PPE (wartość ?ppe=…)")
    parser.add_argument("--keep", type=Path, help="zapisz PDF-y w tym katalogu")
    parser.add_argument(
        "--png", action="store_true", help="z --keep: zapisz też PNG każdej strony PDF-a"
    )
    parser.add_argument(
        "--podsumowanie",
        action="store_true",
        help="sprawdź Podsumowanie roku (2 strony A4) zamiast Faktur (1 strona A4)",
    )
    args = parser.parse_args()
    if args.png and not args.keep:
        parser.error("--png wymaga --keep KATALOG_PDF")
    if args.keep:
        args.keep.mkdir(parents=True, exist_ok=True)
    # Procesy potomne przeglądarki potrafią jeszcze chwilę trzymać pliki profilu.
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        failed = asyncio.run(_check(args, Path(tmp)))
    if failed:
        expected = "2 stronach" if args.podsumowanie else "1 stronie"
        sys.exit(f"{failed} stron nie drukuje się na {expected} A4 albo się nie wyrenderowało.")


if __name__ == "__main__":
    main()
