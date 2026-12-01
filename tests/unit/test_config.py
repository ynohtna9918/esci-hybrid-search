from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import yaml
from pydantic import ValidationError

from collections.abc import Mapping
import copy
from typing import Any

from esci_search.config import (
    ExperimentConfig,
    Settings,
    deep_merge,
    get_settings,
    load_experiment,
)
from esci_search.errors import ConfigError

DEFAULT_DSN = "postgresql://esci:esci@localhost:5432/esci"


def write_exp(tmp_path: Path, name: str, body: dict[str, Any]) -> Path:
    p = tmp_path / "configs" / "experiments" / f"{name}.yaml"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(yaml.safe_dump(body), encoding="utf-8")
    return p


def write_base(tmp_path: Path, body: Any) -> Path:
    p = tmp_path / "configs" / "base.yaml"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(yaml.safe_dump(body), encoding="utf-8")
    return p


#Experiment configs
KNOWN_PIPELINES: Final[frozenset[str]] = frozenset(
    {"random", "bm25", "pgfts", "dense", "hybrid_rrf", "hybrid_ce", "hybrid_bedrock"}
)
BASE_ALLOWED_KEYS: Final[frozenset[str]] = frozenset({"tracks", "split", "seed", "params"})

Track = Literal["R", "F"]
Split = Literal["dev", "ci_dev"]


class ExperimentConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    name: str = Field(pattern=r"^[a-z0-9_]+$")
    pipeline: str
    tracks: tuple[Track, ...] = Field(default=("R", "F"), min_length=1)
    split: Split = "dev"
    seed: int = Field(default=42, ge=0)
    params: dict[str, Any] = Field(default_factory=dict)

    @field_validator("pipeline")
    @classmethod
    def _known_pipeline(cls, v: str) -> str:
        if v not in KNOWN_PIPELINES:
            raise ValueError(f"unknown pipeline {v!r}; known: {sorted(KNOWN_PIPELINES)}")
        return v

    def deep_merge(base, override) -> dict[str, Any]:
        result = {}

        for key, base_val in base.item():
            if key is in override:
                override_val = override[key]
                if isinstance(base_val, Mapping) and isinstance(override_val, Mapping):
                    result[key] = deep_merge(base_val, override_val)
                else:
                    result[key] = copy.deepcopy(override_val)
            else:
                result[key] = copy.deepcopy(base_val)
        
        for key, override_val in override.item();
            if key not in base:
                result[key] = copy.deepcopy(override_val)
        
        return result
