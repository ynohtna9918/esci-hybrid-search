"""Canonical data/results directories (SPEC-00c §4).

The ``*_dir`` functions are pure: they compute a path and never create anything.
Call ``ensure_dir`` explicitly when a directory must exist.
"""

from __future__ import annotations

from pathlib import Path

from esci_search.config import Settings, get_settings


def _s(settings: Settings | None) -> Settings:
    return get_settings() if settings is None else settings


def raw_dir(settings: Settings | None = None) -> Path:
    return _s(settings).data_dir / "raw"


def processed_dir(settings: Settings | None = None) -> Path:
    return _s(settings).data_dir / "processed"


def index_dir(settings: Settings | None = None) -> Path:
    return _s(settings).data_dir / "index"


def runs_dir(settings: Settings | None = None) -> Path:
    return _s(settings).results_dir / "runs"


def ensure_dir(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    return path
