from __future__ import annotations

import os
from collections.abc import Iterator
from pathlib import Path

import pytest

from esci_search.config import Settings, get_settings

REPO_ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(autouse=True)
def _isolate(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[None]:
    """Every test: no ESCI_* env vars, empty working dir, fresh settings cache."""
    for key in list(os.environ):
        if key.upper().startswith("ESCI_"):
            monkeypatch.delenv(key)
    monkeypatch.chdir(tmp_path)
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.fixture
def repo_root() -> Path:
    return REPO_ROOT


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return Settings(_env_file=None, data_dir=tmp_path / "data", results_dir=tmp_path / "results")
