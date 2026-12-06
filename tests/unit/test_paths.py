from __future__ import annotations

from pathlib import Path

import pytest

from esci_search.config import Settings
from esci_search.paths import ensure_dir, index_dir, processed_dir, raw_dir, runs_dir


def test_dirs_from_settings(settings: Settings, tmp_path: Path) -> None:  # P1
    assert raw_dir(settings) == tmp_path / "data" / "raw"
    assert processed_dir(settings) == tmp_path / "data" / "processed"
    assert index_dir(settings) == tmp_path / "data" / "index"
    assert runs_dir(settings) == tmp_path / "results" / "runs"


def test_dirs_have_no_side_effects(settings: Settings, tmp_path: Path) -> None:  # P2
    raw_dir(settings)
    processed_dir(settings)
    index_dir(settings)
    runs_dir(settings)
    assert list(tmp_path.iterdir()) == []


# P3
def test_dirs_default_to_get_settings(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("ESCI_DATA_DIR", str(tmp_path / "d"))
    assert raw_dir() == tmp_path / "d" / "raw"


def test_ensure_dir(tmp_path: Path) -> None:  # P4
    target = tmp_path / "a" / "b" / "c"
    assert ensure_dir(target) == target
    assert target.is_dir()
    assert ensure_dir(target) == target  # second call does not fail
