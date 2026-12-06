from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import yaml
from pydantic import ValidationError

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


def minimal(name: str = "a", **extra: Any) -> dict[str, Any]:
    """Smallest valid experiment body, plus any overrides."""
    return {"name": name, "pipeline": "bm25", **extra}


# --- Settings (SPEC-00c §2, C1-C13) -------------------------------------------


def test_settings_defaults() -> None:  # C1
    s = Settings(_env_file=None)
    assert s.seed == 42
    assert s.aws_region == "us-west-2"
    assert s.cache_enabled is True
    assert s.data_dir == Path("data")
    assert s.pg_pool_max == 10


def test_settings_from_env(monkeypatch: pytest.MonkeyPatch) -> None:  # C2
    monkeypatch.setenv("ESCI_SEED", "7")
    monkeypatch.setenv("ESCI_CACHE_ENABLED", "false")
    s = Settings(_env_file=None)
    assert s.seed == 7
    assert s.cache_enabled is False


def test_kwarg_beats_env(monkeypatch: pytest.MonkeyPatch) -> None:  # C3
    monkeypatch.setenv("ESCI_SEED", "7")
    assert Settings(_env_file=None, seed=3).seed == 3


def test_env_file_typo_rejected(tmp_path: Path) -> None:  # C4
    env = tmp_path / ".env"
    env.write_text("ESCI_PG_DNS=x\n", encoding="utf-8")
    with pytest.raises(ValidationError):
        Settings(_env_file=env)
    # cwd is tmp_path (conftest), so get_settings() reads this .env too
    with pytest.raises(ConfigError):
        get_settings()


def test_env_example_is_valid(repo_root: Path) -> None:  # C5
    Settings(_env_file=repo_root / ".env.example")


def test_secret_not_in_repr() -> None:  # C6
    s = Settings(_env_file=None)
    assert "esci:esci" not in repr(s)
    assert "esci:esci" not in str(s)


def test_pool_min_gt_max_rejected() -> None:  # C7
    with pytest.raises(ValidationError):
        Settings(_env_file=None, pg_pool_min=5, pg_pool_max=2)


def test_effective_dsn_default() -> None:  # C8
    assert Settings(_env_file=None).effective_pg_dsn() == DEFAULT_DSN


def test_effective_dsn_from_secret_json() -> None:  # C9
    secret = '{"host":"h","port":5432,"username":"u","password":"p@ss/w:rd"}'
    s = Settings(_env_file=None, pg_secret_json=secret)
    assert s.effective_pg_dsn() == "postgresql://u:p%40ss%2Fw%3Ard@h:5432/esci"


def test_secret_json_missing_key() -> None:  # C10
    s = Settings(_env_file=None, pg_secret_json='{"host":"h","port":1,"password":"topsecret"}')
    with pytest.raises(ConfigError) as exc_info:
        s.effective_pg_dsn()
    msg = str(exc_info.value)
    assert "username" in msg
    assert "topsecret" not in msg


def test_secret_json_invalid() -> None:  # C11
    s = Settings(_env_file=None, pg_secret_json="{nope")
    with pytest.raises(ConfigError):
        s.effective_pg_dsn()


def test_get_settings_cached() -> None:  # C12
    first = get_settings()
    assert get_settings() is first
    get_settings.cache_clear()
    assert get_settings() is not first


def test_settings_frozen() -> None:  # C13
    s = Settings(_env_file=None)
    with pytest.raises(ValidationError):
        s.seed = 1  # type: ignore[misc]


# --- deep_merge (SPEC-00c §3.3, M1-M4) -----------------------------------------


def test_merge_nested() -> None:  # M1
    assert deep_merge({"params": {"a": 1, "b": 2}}, {"params": {"b": 3}}) == {
        "params": {"a": 1, "b": 3}
    }


def test_merge_lists_replaced() -> None:  # M2
    assert deep_merge({"tracks": ["R", "F"]}, {"tracks": ["R"]}) == {"tracks": ["R"]}


def test_merge_no_mutation_no_sharing() -> None:  # M3
    base: dict[str, Any] = {"p": {"xs": [1]}, "only_base": [1]}
    override: dict[str, Any] = {"p": {"ys": [2]}, "only_over": [2]}
    result = deep_merge(base, override)

    result["p"]["xs"].append(99)
    result["p"]["ys"].append(99)
    result["only_base"].append(99)
    result["only_over"].append(99)

    assert base == {"p": {"xs": [1]}, "only_base": [1]}
    assert override == {"p": {"ys": [2]}, "only_over": [2]}


def test_merge_type_change() -> None:  # M4
    assert deep_merge({"p": {"a": 1}}, {"p": 5}) == {"p": 5}
    assert deep_merge({"p": 5}, {"p": {"a": 1}}) == {"p": {"a": 1}}


# --- load_experiment (SPEC-00c §3.4-3.5, L1-L15) -------------------------------


def test_load_valid(tmp_path: Path) -> None:  # L1
    cfg = load_experiment(write_exp(tmp_path, "a", minimal()))
    assert isinstance(cfg, ExperimentConfig)
    assert cfg.tracks == ("R", "F")
    assert isinstance(cfg.tracks, tuple)
    assert cfg.split == "dev"


def test_base_merged_under(tmp_path: Path) -> None:  # L2
    write_base(tmp_path, {"seed": 7, "params": {"a": 1, "b": 2}})

    cfg = load_experiment(write_exp(tmp_path, "a", minimal("a", params={"b": 3})))
    assert cfg.seed == 7
    assert cfg.params == {"a": 1, "b": 3}

    cfg9 = load_experiment(write_exp(tmp_path, "b", minimal("b", seed=9)))
    assert cfg9.seed == 9


def test_default_base_missing_ok(tmp_path: Path) -> None:  # L3
    cfg = load_experiment(write_exp(tmp_path, "a", minimal()))
    assert cfg.seed == 42


def test_explicit_base_missing_raises(tmp_path: Path) -> None:  # L4
    p = write_exp(tmp_path, "a", minimal())
    with pytest.raises(ConfigError, match="not found"):
        load_experiment(p, base_path=tmp_path / "nope.yaml")


def test_name_must_match_file(tmp_path: Path) -> None:  # L5
    p = write_exp(tmp_path, "a", minimal("b"))
    with pytest.raises(ConfigError, match="does not match"):
        load_experiment(p)


def test_unknown_key_rejected(tmp_path: Path) -> None:  # L6
    p = write_exp(tmp_path, "a", {"name": "a", "pipline": "bm25"})
    with pytest.raises(ConfigError, match="pipline"):
        load_experiment(p)


def test_unknown_pipeline_rejected(tmp_path: Path) -> None:  # L7
    p = write_exp(tmp_path, "a", {"name": "a", "pipeline": "bm52"})
    with pytest.raises(ConfigError, match="unknown pipeline"):
        load_experiment(p)


def test_test_split_rejected(tmp_path: Path) -> None:  # L8
    p = write_exp(tmp_path, "a", minimal(split="test"))
    with pytest.raises(ConfigError):
        load_experiment(p)


@pytest.mark.parametrize("tracks", [[], ["R", "R"], ["X"]])
def test_bad_tracks(tmp_path: Path, tracks: list[str]) -> None:  # L9
    p = write_exp(tmp_path, "a", minimal(tracks=tracks))
    with pytest.raises(ConfigError):
        load_experiment(p)


@pytest.mark.parametrize(
    "text",
    ["name: [unclosed", "- a\n- b\n"],
    ids=["syntax_error", "top_level_list"],
)
def test_bad_yaml(tmp_path: Path, text: str) -> None:  # L10
    p = tmp_path / "configs" / "experiments" / "a.yaml"
    p.parent.mkdir(parents=True)
    p.write_text(text, encoding="utf-8")
    with pytest.raises(ConfigError):
        load_experiment(p)


def test_missing_file(tmp_path: Path) -> None:  # L10
    with pytest.raises(ConfigError, match="not found"):
        load_experiment(tmp_path / "configs" / "experiments" / "nope.yaml")


@pytest.mark.parametrize("bad_key", ["name", "pipeline", "sead"])
def test_base_disallowed_key(tmp_path: Path, bad_key: str) -> None:  # L11
    write_base(tmp_path, {bad_key: "x"})
    p = write_exp(tmp_path, "a", minimal())
    with pytest.raises(ConfigError, match="not allowed"):
        load_experiment(p)


def test_experiment_frozen(tmp_path: Path) -> None:  # L12
    cfg = load_experiment(write_exp(tmp_path, "a", minimal()))
    with pytest.raises(ValidationError):
        cfg.seed = 1  # type: ignore[misc]


def test_repo_base_yaml_valid(tmp_path: Path, repo_root: Path) -> None:  # L13
    p = write_exp(tmp_path, "a", minimal())
    cfg = load_experiment(p, base_path=repo_root / "configs" / "base.yaml")
    assert cfg.seed == 42


@pytest.mark.parametrize("name", ["P1", "p-1", "p 1", ""])
def test_name_pattern(name: str) -> None:  # L14
    with pytest.raises(ValidationError):
        ExperimentConfig(name=name, pipeline="bm25")


def test_negative_seed_rejected(tmp_path: Path) -> None:  # L15
    p = write_exp(tmp_path, "a", minimal(seed=-1))
    with pytest.raises(ConfigError):
        load_experiment(p)
