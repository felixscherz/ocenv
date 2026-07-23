"""Tests for `ocenv init`."""

from __future__ import annotations

from typer.testing import CliRunner

from ocenv import loader
from ocenv.cli import app

runner = CliRunner()


def test_init_writes_valid_config(tmp_path):
    target = tmp_path / "nested" / "ocenv.toml"
    result = runner.invoke(app, ["--config", str(target), "init"])
    assert result.exit_code == 0
    assert target.is_file()
    # the scaffold must parse and validate
    config = loader.load_config(target)
    assert "personal" in config.profiles


def test_init_refuses_to_overwrite(tmp_path):
    target = tmp_path / "ocenv.toml"
    target.write_text("# existing\n")
    result = runner.invoke(app, ["--config", str(target), "init"])
    assert result.exit_code == 1
    assert "already exists" in result.stderr
    assert target.read_text() == "# existing\n"


def test_init_force_overwrites(tmp_path):
    target = tmp_path / "ocenv.toml"
    target.write_text("# existing\n")
    result = runner.invoke(app, ["--config", str(target), "init", "--force"])
    assert result.exit_code == 0
    assert "personal" in loader.load_config(target).profiles
