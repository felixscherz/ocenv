"""CLI-level tests for the non-exec commands (list, show, env)."""

import json

from typer.testing import CliRunner

from ocenv.cli import app

runner = CliRunner()


def test_version():
    result = runner.invoke(app, ["--version"])
    assert result.exit_code == 0
    assert result.stdout.startswith("ocenv ")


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


def test_env_reports_identity_and_profile_env(ocenv_fixture):
    result = runner.invoke(
        app,
        ["--config", str(ocenv_fixture.config_path), "--profile", "work", "env"],
    )
    assert result.exit_code == 0
    lines = result.stdout.splitlines()
    work_root = ocenv_fixture.root / "identities" / "work"
    # the data dir is redirected via XDG; the composed config comes in via OPENCODE_CONFIG
    assert f"export XDG_DATA_HOME={work_root / 'data'}" in lines
    assert f"export OPENCODE_CONFIG={work_root / 'opencode.json'}" in lines
    assert "export SOME_TOKEN_ENV=abc123" in lines
    # work is a hermetic identity: XDG_CONFIG_HOME points at the empty dir to suppress
    # the shared global config; OPENCODE_CONFIG_DIR is still scrubbed.
    assert f"export XDG_CONFIG_HOME={work_root / 'empty'}" in lines
    assert "unset OPENCODE_CONFIG" not in lines
    assert "unset OPENCODE_CONFIG_CONTENT" in lines
    assert "unset OPENCODE_CONFIG_DIR" in lines


def test_env_composes_layer_env(ocenv_fixture):
    result = runner.invoke(
        app,
        ["--config", str(ocenv_fixture.config_path), "--profile", "envtest", "env"],
    )
    assert result.exit_code == 0
    lines = result.stdout.splitlines()
    # env-only layers compose (later layer wins), then profile env is applied last
    assert "export JIRA_URL=https://jira.example" in lines
    assert "export SHARED=from-override" in lines
    assert "export PROFILE_ONLY=yes" in lines


def test_env_clobbering_managed_var_warns_and_is_ignored(ocenv_fixture):
    result = runner.invoke(
        app,
        ["--config", str(ocenv_fixture.config_path), "--profile", "clobber", "env"],
    )
    assert result.exit_code == 0
    personal_root = ocenv_fixture.root / "identities" / "personal"
    # ocenv's managed value wins over the layer's attempt to set OPENCODE_CONFIG
    assert f"export OPENCODE_CONFIG={personal_root / 'opencode.json'}" in result.stdout
    assert "export OPENCODE_CONFIG=/tmp/evil.json" not in result.stdout
    # and the collision is surfaced as a warning
    assert "warning" in result.stderr.lower()
    assert "OPENCODE_CONFIG" in result.stderr


def test_env_redact_masks_only_secret_sourced_values(ocenv_fixture):
    args = ["--config", str(ocenv_fixture.config_path), "--profile", "dotenv", "env"]
    plain = runner.invoke(app, args)
    assert plain.exit_code == 0
    # without --redact, the env_file values are printed in plaintext
    assert "export DOTENV_TOKEN=filevalue" in plain.stdout

    redacted = runner.invoke(app, [*args, "--redact"])
    assert redacted.exit_code == 0
    lines = redacted.stdout.splitlines()
    # values sourced from the env_file are masked (shlex-quoted, since * globs)
    assert "export DOTENV_TOKEN='***'" in lines
    assert "export QUOTED='***'" in lines
    assert "filevalue" not in redacted.stdout
    assert "with spaces" not in redacted.stdout
    # an inline literal that overrides a file value stays visible (it is not secret)
    assert "export INLINE_WINS=from-inline" in lines
    # managed vars are never redacted
    assert "export OPENCODE_CONFIG=" in redacted.stdout


def test_doctor_validate_fails_with_schema_errors(ocenv_fixture, monkeypatch):
    from ocenv import schema

    monkeypatch.setattr(
        schema, "validate", lambda composed, *, refresh=False: ["model: bad"]
    )
    result = runner.invoke(
        app,
        [
            "--config",
            str(ocenv_fixture.config_path),
            "--profile",
            "work",
            "doctor",
            "--validate",
        ],
    )
    assert result.exit_code == 1
    assert "fails opencode's schema" in result.stdout


def test_env_non_hermetic_identity_unsets_config_dir(ocenv_fixture):
    result = runner.invoke(
        app,
        ["--config", str(ocenv_fixture.config_path), "--profile", "solo", "env"],
    )
    assert result.exit_code == 0
    lines = result.stdout.splitlines()
    # solo's identity is not hermetic: the config dir is scrubbed, not set
    assert "export OPENCODE_CONFIG_DIR" not in result.stdout
    assert "unset OPENCODE_CONFIG_DIR" in lines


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
    result = runner.invoke(app, ["--config", str(tmp_path / "missing.toml"), "list"])
    assert result.exit_code == 1
    assert "not found" in result.stderr
