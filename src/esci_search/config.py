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
        raise ConfigError(f"invalid settings: {e}")