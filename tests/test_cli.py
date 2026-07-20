"""CLI-level tests for the non-exec commands (list, show, env)."""

import json

from typer.testing import CliRunner

from ocenv.cli import app

runner = CliRunner()


def test_list(ocenv_fixture):
    result = runner.invoke(app, ["--config", str(ocenv_fixture.config_path), "list"])
    assert result.exit_code == 0
    assert "personal" in result.stdout
    assert "work" in result.stdout
    assert "solo" in result.stdout


def test_show_composes_layers(ocenv_fixture):
    result = runner.invoke(
        app,
        ["--config", str(ocenv_fixture.config_path), "--profile", "work", "show"],
    )
    assert result.exit_code == 0
    composed = json.loads(result.stdout)
    assert composed["model"] == "anthropic/claude-sonnet-4-6"
    assert composed["instructions"] == ["global.md", "company.md", "project.md"]
    assert set(composed["provider"]) == {"anthropic", "company"}
    assert composed["provider"]["company"]["name"] == "Company Override"


def test_env_reports_xdg_and_profile_env(ocenv_fixture):
    result = runner.invoke(
        app,
        ["--config", str(ocenv_fixture.config_path), "--profile", "work", "env"],
    )
    assert result.exit_code == 0
    out = result.stdout
    work_root = str(ocenv_fixture.root / "identities" / "work")
    for var in ("XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_STATE_HOME", "XDG_CACHE_HOME"):
        assert f"export {var}={work_root}" in out
    assert "export SOME_TOKEN_ENV=abc123" in out
    assert "unset OPENCODE_CONFIG" in out


def test_show_requires_profile(ocenv_fixture):
    result = runner.invoke(app, ["--config", str(ocenv_fixture.config_path), "show"])
    assert result.exit_code == 1
    assert "no profile selected" in result.stderr


def test_unknown_profile_is_clean_error(ocenv_fixture):
    result = runner.invoke(
        app,
        ["--config", str(ocenv_fixture.config_path), "--profile", "nope", "show"],
    )
    assert result.exit_code == 1
    assert "unknown profile" in result.stderr


def test_missing_config_is_clean_error(tmp_path):
    result = runner.invoke(
        app, ["--config", str(tmp_path / "missing.toml"), "list"]
    )
    assert result.exit_code == 1
    assert "not found" in result.stderr
