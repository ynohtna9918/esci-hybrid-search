from __future__ import annotations

import copy
import json
from collections.abc import Mapping
from functools import lru_cache
from pathlib import Path
from typing import Any, Final, Literal
from urllib.parse import quote

import yaml
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    SecretStr,
    ValidationError,
    field_validator,
    model_validator,
)
from pydantic_settings import BaseSettings, SettingsConfigDict

from esci_search.errors import ConfigError

_DEFAULT_DSN: Final = "postgresql://esci:esci@localhost:5432/esci"
_SECRET_KEYS: Final = ("host", "port", "username", "password")


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="ESCI_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="forbid",
        frozen=True,
        hide_input_in_errors=True,
    )

    data_dir: Path = Path("data")
    results_dir: Path = Path("results")
    pg_dsn: SecretStr = SecretStr(_DEFAULT_DSN)
    pg_secret_json: SecretStr | None = None
    pg_pool_min: int = Field(default=1, ge=1)
    pg_pool_max: int = Field(default=10, ge=1)
    ddb_table: str = "esci-search-cache"
    ddb_endpoint_url: str | None = None
    aws_region: str = "us-west-2"
    cache_enabled: bool = True
    seed: int = Field(default=42, ge=0)
    log_json: bool = False

    @model_validator(mode="after")
    def _pool_bounds(self) -> Settings:
        if self.pg_pool_min > self.pg_pool_max:
            raise ValueError(f"pg_pool_min ({self.pg_pool_min}) > pg_pool_max ({self.pg_pool_max})")
        return self

    def effective_pg_dsn(self) -> str:
        if self.pg_secret_json is None:
            return self.pg_dsn.get_secret_value()

        try:
            data = json.loads(self.pg_secret_json.get_secret_value())
        except json.JSONDecodeError as e:
            raise ConfigError("ESCI_PG_SECRET_JSON is not valid JSON") from e

        if not isinstance(data, dict):
            raise ConfigError("ESCI_PG_SECRET_JSON must be a JSON object")

        missing = [k for k in _SECRET_KEYS if k not in data]
        if missing:
            raise ConfigError(f"ESCI_PG_SECRET_JSON is missing keys: {missing}")

        user = quote(str(data["username"]), safe="")
        pw = quote(str(data["password"]), safe="")
        dbname = data.get("dbname", "esci")
        return f"postgresql://{user}:{pw}@{data['host']}:{data['port']}/{dbname}"


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    try:
        return Settings()
    except ValidationError as e:
        raise ConfigError(f"invalid settings: {e}") from e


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

    @field_validator("tracks")
    @classmethod
    def _check_tracks(cls, v: tuple[Track, ...]) -> tuple[Track, ...]:
        if len(set(v)) != len(v):
            raise ValueError(f"tracks should have no duplicate: {v}")
        return v

def _read_yaml(path: Path) -> dict[str, Any]:
    if not path.exists():
        raise ConfigError(f"config file not found: {path}")
    text = path.read_text(encoding="utf-8")
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as e:
        raise ConfigError(f"invalid YAML in {path}: {e}") from e
    if data is None:
        return {}
    if not isinstance(data, dict):
        raise ConfigError(f"top level of {path} must be a mapping, got {type(data).__name__}")
    return data

def deep_merge(base: Mapping[str, Any], override: Mapping[str, Any]) -> dict[str, Any]:
    result: dict[str, Any] = {}

    for key, base_val in base.items():
        if key in override:
            override_val = override[key]
            if isinstance(base_val, Mapping) and isinstance(override_val, Mapping):
                result[key] = deep_merge(base_val, override_val)
            else:
                result[key] = copy.deepcopy(override_val)
        else:
            result[key] = copy.deepcopy(base_val)

    for key, override_val in override.items():
        if key not in base:
            result[key] = copy.deepcopy(override_val)

    return result

def load_experiment(path: Path, *, base_path: Path | None = None) -> ExperimentConfig:
    if base_path is None:
        base_file = path.parent.parent / "base.yaml"
        base = _read_yaml(base_file) if base_file.exists() else {}
    else:
        base_file = base_path
        base = _read_yaml(base_file)

    bad = set(base) - BASE_ALLOWED_KEYS
    if bad:
        raise ConfigError(f"keys {sorted(bad)} are not allowed in {base_file}")
    
    merged = deep_merge(base, _read_yaml(path))

    try:
        cfg = ExperimentConfig.model_validate(merged)
    except ValidationError as e: 
        raise ConfigError(f"invalid experiment config {path}:\n{e}") from e
    
    if cfg.name != path.stem:
        raise ConfigError(f"name {cfg.name!r} does not match file name {path.stem!r} ({path})")
    
    return cfg
