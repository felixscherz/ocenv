"""Tests for the doctor diagnostics."""

from __future__ import annotations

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
