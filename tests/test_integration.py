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


def _seed_global_config(tmp_path):
    """A fake shared ~/.config/opencode with a distinctive provider, via XDG_CONFIG_HOME."""
    cfg_home = tmp_path / "xdg-config"
    (cfg_home / "opencode").mkdir(parents=True)
    (cfg_home / "opencode" / "opencode.json").write_text(
        json.dumps({"provider": {"SHARED_GLOBAL": {"name": "from-global"}}})
    )
    return cfg_home


def test_shared_global_config_applies_by_default(ocenv_fixture, tmp_path):
    cfg_home = _seed_global_config(tmp_path)
    # solo's identity is not hermetic -> the shared global base still applies
    result = _run_ocenv(
        ocenv_fixture.config_path,
        "solo",
        "debug",
        "config",
        extra_env={"XDG_CONFIG_HOME": str(cfg_home)},
    )
    assert result.returncode == 0, result.stderr
    resolved = json.loads(result.stdout)
    assert "SHARED_GLOBAL" in resolved.get("provider", {})


def test_hermetic_identity_suppresses_shared_global_config(ocenv_fixture, tmp_path):
    cfg_home = _seed_global_config(tmp_path)
    # work's identity sets isolate_config -> XDG_CONFIG_HOME is redirected to an empty
    # dir, so the shared global base is suppressed while the composed config still applies
    result = _run_ocenv(
        ocenv_fixture.config_path,
        "work",
        "debug",
        "config",
        extra_env={"XDG_CONFIG_HOME": str(cfg_home)},
    )
    assert result.returncode == 0, result.stderr
    resolved = json.loads(result.stdout)
    assert "SHARED_GLOBAL" not in resolved.get("provider", {})
    assert resolved["model"] == "anthropic/claude-sonnet-4-6"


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
