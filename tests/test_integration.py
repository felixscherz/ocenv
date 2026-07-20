"""End-to-end tests: let opencode itself resolve the composed environment.

These exec the real `opencode` binary, so they are skipped when it is not installed.
"""

import json
import os
import shutil
import subprocess
import sys

import pytest

pytestmark = pytest.mark.skipif(
    shutil.which("opencode") is None, reason="opencode not on PATH"
)


def _run_ocenv(config_path, profile, *args, extra_env=None):
    env = dict(os.environ)
    if extra_env:
        env.update(extra_env)
    return subprocess.run(
        [
            sys.executable,
            "-m",
            "ocenv.cli",
            "--config",
            str(config_path),
            "--profile",
            profile,
            "opencode",
            "--",
            *args,
        ],
        capture_output=True,
        text=True,
        env=env,
    )


def test_opencode_resolves_composed_config(ocenv_fixture):
    result = _run_ocenv(ocenv_fixture.config_path, "work", "debug", "config")
    assert result.returncode == 0, result.stderr
    resolved = json.loads(result.stdout)
    # opencode's own resolver reproduces ocenv's composition
    assert resolved["model"] == "anthropic/claude-sonnet-4-6"
    assert resolved["instructions"] == ["global.md", "company.md", "project.md"]
    assert resolved["provider"]["anthropic"]["name"] == "Anthropic Personal"
    assert resolved["provider"]["company"]["name"] == "Company Override"


def test_parent_opencode_config_is_scrubbed(ocenv_fixture, tmp_path):
    leak = tmp_path / "leak.json"
    leak.write_text(json.dumps({"provider": {"LEAKED": {"name": "nope"}}}))
    result = _run_ocenv(
        ocenv_fixture.config_path,
        "work",
        "debug",
        "config",
        extra_env={"OPENCODE_CONFIG": str(leak)},
    )
    assert result.returncode == 0, result.stderr
    resolved = json.loads(result.stdout)
    assert "LEAKED" not in resolved.get("provider", {})


def test_identities_are_isolated(ocenv_fixture):
    solo = _run_ocenv(ocenv_fixture.config_path, "solo", "debug", "paths")
    work = _run_ocenv(ocenv_fixture.config_path, "work", "debug", "paths")
    assert solo.returncode == 0 and work.returncode == 0

    def data_dir(output):
        for line in output.splitlines():
            if line.startswith("data"):
                return line.split(None, 1)[1]
        raise AssertionError("no data path in debug paths output")

    assert data_dir(solo.stdout) != data_dir(work.stdout)
    assert str(ocenv_fixture.root / "identities" / "work") in data_dir(work.stdout)
