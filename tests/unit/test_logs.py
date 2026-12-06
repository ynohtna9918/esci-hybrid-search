from __future__ import annotations

import json
import logging
import sys
from collections.abc import Iterator
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest

from esci_search import logs
from esci_search.logs import (
    HANDLER_NAME,
    JsonFormatter,
    bind_request_id,
    configure_logging,
    get_logger,
    reset_request_id,
)


@pytest.fixture(autouse=True)
def _restore_root_logger() -> Iterator[None]:
    root = logging.getLogger()
    old_level = root.level
    yield
    for h in list(root.handlers):
        if h.name == HANDLER_NAME:
            root.removeHandler(h)
    root.setLevel(old_level)


def make_record(
    msg: str = "hello",
    args: tuple[Any, ...] = (),
    *,
    extra: dict[str, Any] | None = None,
    exc_info: Any = None,
) -> logging.LogRecord:
    return logging.getLogger("t").makeRecord(
        "t", logging.INFO, "f.py", 1, msg, args, exc_info, extra=extra
    )


def fmt(record: logging.LogRecord) -> dict[str, Any]:
    out: dict[str, Any] = json.loads(JsonFormatter().format(record))
    return out


def test_get_logger() -> None:  # G1
    log = get_logger("esci_search.x")
    assert isinstance(log, logging.Logger)
    assert log.name == "esci_search.x"


def test_json_core_fields() -> None:  # G2
    line = JsonFormatter().format(make_record("hello %s", ("x",)))
    assert "\n" not in line
    d = json.loads(line)
    assert d["level"] == "INFO"
    assert d["logger"] == "t"
    assert d["msg"] == "hello x"
    assert d["ts"].endswith("Z")
    datetime.fromisoformat(d["ts"].replace("Z", "+00:00"))


def test_json_args_interpolated() -> None:  # G3
    assert fmt(make_record("rows=%d", (5,)))["msg"] == "rows=5"


def test_json_extras() -> None:  # G4
    d = fmt(make_record(extra={"rows": 5, "path": Path("/x")}))
    assert d["rows"] == 5
    assert d["path"] == "/x"


def test_extra_cannot_overwrite_core() -> None:  # G5
    assert fmt(make_record(extra={"level": "FAKE"}))["level"] == "INFO"


def test_request_id_bound_and_reset() -> None:  # G6
    assert "request_id" not in fmt(make_record())
    token = bind_request_id("r-1")
    try:
        assert logs.current_request_id() == "r-1"
        assert fmt(make_record())["request_id"] == "r-1"
    finally:
        reset_request_id(token)
    assert logs.current_request_id() is None
    assert "request_id" not in fmt(make_record())


def test_exception_included() -> None:  # G7
    try:
        1 / 0  # noqa: B018
    except ZeroDivisionError:
        record = make_record("boom", exc_info=sys.exc_info())
    assert "ZeroDivisionError" in fmt(record)["exc"]


def test_unicode_not_escaped() -> None:  # G8
    line = JsonFormatter().format(make_record("query=%s", ("耳机",)))
    assert "耳机" in line


def test_configure_idempotent() -> None:  # G9
    root = logging.getLogger()
    others = [h for h in root.handlers if h.name != HANDLER_NAME]

    configure_logging(json_format=True)
    configure_logging(json_format=True)

    ours = [h for h in root.handlers if h.name == HANDLER_NAME]
    rest = [h for h in root.handlers if h.name != HANDLER_NAME]
    assert len(ours) == 1
    assert len(rest) == len(others)
    assert all(a is b for a, b in zip(rest, others, strict=True))


def test_configure_bad_level() -> None:  # G10
    with pytest.raises(ValueError, match="LOUD"):
        configure_logging(json_format=True, level="LOUD")


def test_configure_json_end_to_end(capsys: pytest.CaptureFixture[str]) -> None:  # G11
    configure_logging(json_format=True, level="debug")
    get_logger("e2e").debug("loaded %d rows", 3, extra={"rows": 3})
    last = capsys.readouterr().err.strip().splitlines()[-1]
    d = json.loads(last)
    assert d["msg"] == "loaded 3 rows"
    assert d["rows"] == 3
    assert d["level"] == "DEBUG"


def test_configure_text_format(capsys: pytest.CaptureFixture[str]) -> None:  # G12
    configure_logging(json_format=False)
    get_logger("txt").warning("careful")
    err = capsys.readouterr().err
    assert "WARNING" in err
    assert "txt: careful" in err


def test_level_filters(capsys: pytest.CaptureFixture[str]) -> None:  # G13
    configure_logging(json_format=False, level="WARNING")
    get_logger("quiet").info("should-not-appear")
    assert "should-not-appear" not in capsys.readouterr().err
