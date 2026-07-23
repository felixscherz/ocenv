"""Unit tests for launch-time behavior that does not exec opencode."""

from __future__ import annotations

from pathlib import Path

import pytest

from ocenv import launch
from ocenv.loader import ConfigError


def test_enter_cwd_none_is_noop(tmp_path: Path, monkeypatch):
    calls: list[Path] = []
    monkeypatch.setattr(launch.os, "chdir", lambda p: calls.append(Path(p)))
    launch._enter_cwd(None)
    assert calls == []


def test_enter_cwd_existing_dir_chdirs(tmp_path: Path, monkeypatch):
    calls: list[Path] = []
    monkeypatch.setattr(launch.os, "chdir", lambda p: calls.append(Path(p)))
    launch._enter_cwd(tmp_path)
    assert calls == [tmp_path]


def test_enter_cwd_missing_dir_raises_clean_error(tmp_path: Path):
    missing = tmp_path / "does-not-exist"
    with pytest.raises(ConfigError, match="not an existing directory"):
        launch._enter_cwd(missing)
