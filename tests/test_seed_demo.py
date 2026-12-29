"""Dane demo (``scripts/seed_demo.py``): wymyślone i prawdziwe nigdy w jednym folderze."""

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "seed_demo.py"


def _seed(target: Path, *options: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-X", "utf8", str(SCRIPT), str(target), *options],
        capture_output=True,
        text=True,
        encoding="utf-8",
    )


def test_real_files_are_not_added_to_invented_data(tmp_path: Path) -> None:
    target = tmp_path / "demo"
    assert _seed(target).returncode == 0
    database = (target / "pv_app.sqlite3").read_bytes()

    refused = _seed(target, "--references")

    assert refused.returncode != 0
    assert "wymyślone" in refused.stderr
    assert (target / "pv_app.sqlite3").read_bytes() == database
    assert _seed(target).returncode == 0


def test_data_the_script_did_not_make_is_left_alone(tmp_path: Path) -> None:
    (tmp_path / "pv_app.sqlite3").write_bytes(b"baza")

    refused = _seed(tmp_path)

    assert refused.returncode != 0
    assert (tmp_path / "pv_app.sqlite3").read_bytes() == b"baza"
    assert [p.name for p in tmp_path.iterdir()] == ["pv_app.sqlite3"]
