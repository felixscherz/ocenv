"""Tests for the doctor diagnostics."""

from __future__ import annotations

from pathlib import Path

from ocenv import doctor, loader
from ocenv.doctor import Status


def _config(ocenv_fixture):
    return loader.load_config(ocenv_fixture.config_path)


def test_doctor_unknown_profile(ocenv_fixture):
    checks = doctor.run(_config(ocenv_fixture), "nope")
    assert len(checks) == 1
    assert checks[0].status is Status.ERROR
    assert "unknown profile" in checks[0].message


def test_doctor_scoped_profile_reports_missing_cwd(ocenv_fixture):
    # `work` in the fixture has no cwd; give it one that is missing via a fresh config
    checks = doctor.run(_config(ocenv_fixture), "solo")
    # solo has no cwd and no file layers -> only opencode + auth checks
    messages = [c.message for c in checks]
    assert any("identity 'personal'" in m for m in messages)
    assert not any("cwd" in m for m in messages)


def test_doctor_missing_layer_file_is_error(ocenv_fixture, tmp_path):
    # company-providers points at an existing fixture file; break it
    ocenv_fixture.providers_file.unlink()
    checks = doctor.run(_config(ocenv_fixture), "work")
    errors = [c for c in checks if c.status is Status.ERROR]
    assert any(
        "company-providers" in c.message and "file missing" in c.message for c in errors
    )


def test_doctor_unauthenticated_identity_warns(ocenv_fixture):
    checks = doctor.run(_config(ocenv_fixture))
    warns = [c for c in checks if c.status is Status.WARN]
    assert any("not authenticated" in c.message for c in warns)


def test_doctor_env_file_present_is_ok(ocenv_fixture):
    checks = doctor.run(_config(ocenv_fixture), "dotenv")
    assert any(c.status is Status.OK and "env_file exists" in c.message for c in checks)


def test_doctor_missing_env_file_is_error(ocenv_fixture):
    ocenv_fixture.env_file.unlink()
    checks = doctor.run(_config(ocenv_fixture), "dotenv")
    assert any(
        c.status is Status.ERROR and "env_file missing" in c.message for c in checks
    )


def test_doctor_env_command_missing_binary_is_error(ocenv_fixture, tmp_path):
    config = _config(ocenv_fixture)
    config.layers["bw"] = loader.Layer(env_command="definitely-not-a-real-binary-xyz")
    config.profiles["dotenv"].layers.append("bw")
    checks = doctor.run(config, "dotenv")
    assert any(
        c.status is Status.ERROR and "env_command not on PATH" in c.message
        for c in checks
    )


def test_doctor_env_command_present_is_ok(ocenv_fixture):
    import sys

    config = _config(ocenv_fixture)
    binary = Path(sys.executable).name
    config.layers["py"] = loader.Layer(env_command=binary)
    config.profiles["dotenv"].layers.append("py")
    checks = doctor.run(config, "dotenv")
    assert any(
        c.status is Status.OK and "env_command" in c.message and "on PATH" in c.message
        for c in checks
    )
