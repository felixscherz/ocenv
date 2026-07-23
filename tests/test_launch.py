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


def test_exec_missing_binary_raises_clean_error(monkeypatch):
    def boom(*_a, **_k):
        raise FileNotFoundError

    monkeypatch.setattr(launch.os, "execvpe", boom)
    with pytest.raises(ConfigError, match="command not found on PATH: nope-binary"):
        launch._exec(["nope-binary", "--x"], {})


def test_exec_command_requires_args(ocenv_fixture):
    from ocenv import loader

    config = loader.load_config(ocenv_fixture.config_path)
    with pytest.raises(ConfigError, match="exec requires a command"):
        launch.exec_command(config, "solo", [])
