"""Unit tests for env_file / env_command resolution and per-layer env folding."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from ocenv import loader
from ocenv.loader import (
    ConfigError,
    parse_env_lines,
    resolve_env_command,
    resolve_env_file,
    resolve_layer_env,
)
from ocenv.models import Layer


def test_parse_env_lines_basic_and_comments():
    parsed = parse_env_lines(
        "# comment\n"
        "\n"
        "FOO=bar\n"
        "export BAZ=qux\n"
        '  QUOTED = "with spaces"  \n'
        "SINGLE='sq'\n"
    )
    assert parsed == {
        "FOO": "bar",
        "BAZ": "qux",
        "QUOTED": "with spaces",
        "SINGLE": "sq",
    }


def test_parse_env_lines_later_key_wins():
    assert parse_env_lines("K=1\nK=2\n") == {"K": "2"}


def test_parse_env_lines_no_interpolation():
    # values are literal: $VAR and $(...) are not expanded
    assert parse_env_lines("K=$HOME/x\n") == {"K": "$HOME/x"}


def test_parse_env_lines_malformed_raises():
    with pytest.raises(ConfigError, match="malformed env line 1"):
        parse_env_lines("not-a-pair\n")


def test_parse_env_lines_empty_key_raises():
    with pytest.raises(ConfigError, match="malformed env line"):
        parse_env_lines("=value\n")


def test_resolve_env_file(tmp_path: Path):
    f = tmp_path / ".env"
    f.write_text("A=1\nB=2\n")
    assert resolve_env_file(f) == {"A": "1", "B": "2"}


def test_resolve_env_file_missing_raises(tmp_path: Path):
    with pytest.raises(ConfigError, match="env_file not found"):
        resolve_env_file(tmp_path / "nope.env")


def _python_env_command(body: str) -> str:
    """A python -c command that prints the given body to stdout."""
    return f"{sys.executable} -c {body!r}"


def test_resolve_env_command_success():
    cmd = _python_env_command("print('TOKEN=secret')")
    assert resolve_env_command(cmd) == {"TOKEN": "secret"}


def test_resolve_env_command_inherits_environment(monkeypatch):
    monkeypatch.setenv("BW_SESSION", "unlocked")
    cmd = _python_env_command("import os; print('SESSION=' + os.environ['BW_SESSION'])")
    assert resolve_env_command(cmd) == {"SESSION": "unlocked"}


def test_resolve_env_command_nonzero_exit_raises():
    cmd = _python_env_command("import sys; sys.stderr.write('boom'); sys.exit(3)")
    with pytest.raises(ConfigError, match="env_command failed \\(exit 3\\).*boom"):
        resolve_env_command(cmd)


def test_resolve_env_command_missing_binary_raises():
    with pytest.raises(ConfigError, match="env_command not found on PATH"):
        resolve_env_command("definitely-not-a-real-binary-xyz")


def test_resolve_env_command_empty_raises():
    with pytest.raises(ConfigError, match="env_command is empty"):
        resolve_env_command("   ")


def test_resolve_env_command_timeout(monkeypatch):
    monkeypatch.setattr(loader, "ENV_COMMAND_TIMEOUT_SECONDS", 0.2)
    cmd = _python_env_command("import time; time.sleep(5)")
    with pytest.raises(ConfigError, match="env_command timed out"):
        resolve_env_command(cmd)


def test_resolve_layer_env_precedence_inline_wins():
    # env_file and env_command both set SHARED; inline env overrides both.
    cmd = _python_env_command("print('SHARED=from-command\\nONLY_CMD=c')")
    layer = Layer(
        env_command=cmd,
        env={"SHARED": "from-inline", "ONLY_INLINE": "i"},
    )
    resolved = resolve_layer_env(layer)
    assert resolved == {
        "SHARED": "from-inline",
        "ONLY_CMD": "c",
        "ONLY_INLINE": "i",
    }


def test_resolve_layer_env_command_over_file(tmp_path: Path):
    f = tmp_path / ".env"
    f.write_text("SHARED=from-file\nONLY_FILE=f\n")
    cmd = _python_env_command("print('SHARED=from-command')")
    layer = Layer(env_file=str(f), env_command=cmd)
    resolved = resolve_layer_env(layer)
    assert resolved == {"SHARED": "from-command", "ONLY_FILE": "f"}


def test_resolve_layer_env_skips_command_when_disabled():
    cmd = _python_env_command("raise SystemExit('should not run')")
    layer = Layer(env_command=cmd, env={"K": "v"})
    assert resolve_layer_env(layer, run_env_commands=False) == {"K": "v"}


def test_resolve_env_file_multiple_later_wins(tmp_path: Path):
    a = tmp_path / "a.env"
    a.write_text("SHARED=a\nONLY_A=1\n")
    b = tmp_path / "b.env"
    b.write_text("SHARED=b\n")
    layer = Layer(env_file=[str(a), str(b)])
    assert resolve_layer_env(layer) == {"SHARED": "b", "ONLY_A": "1"}


def test_profile_layer_envs_from_fixture(ocenv_fixture):
    config = loader.load_config(ocenv_fixture.config_path)
    envs = loader.resolve_profile_layer_envs(config, "dotenv")
    assert envs == [
        {
            "DOTENV_TOKEN": "filevalue",
            "QUOTED": "with spaces",
            "INLINE_WINS": "from-inline",
        }
    ]
