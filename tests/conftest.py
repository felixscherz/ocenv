"""Shared fixtures: a scratch ocenv.toml exercising every merge rule."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

import pytest


@dataclass(frozen=True)
class Fixture:
    config_path: Path
    root: Path
    providers_file: Path
    env_file: Path


@pytest.fixture
def ocenv_fixture(tmp_path: Path) -> Fixture:
    root = tmp_path
    providers = root / "providers.json"
    providers.write_text(
        json.dumps(
            {
                "provider": {"company": {"name": "Company Gateway"}},
                "instructions": ["company.md"],
            }
        )
    )
    env_file = root / "secrets.env"
    env_file.write_text(
        "# a comment\n"
        "\n"
        "export DOTENV_TOKEN=filevalue\n"
        'QUOTED="with spaces"\n'
        "INLINE_WINS=from-file\n"
    )
    config_path = root / "ocenv.toml"
    config_path.write_text(
        f"""
[layers.personal-base.config]
model = "anthropic/claude-opus-4-8"
instructions = ["global.md"]
[layers.personal-base.config.provider.anthropic]
name = "Anthropic Personal"

[layers.company-providers]
file = "{providers}"

[layers.override.config]
model = "anthropic/claude-sonnet-4-6"
instructions = ["project.md", "global.md"]
[layers.override.config.provider.company]
name = "Company Override"

# env-only layer (no config payload) - a reusable env bundle
[layers.secrets.env]
JIRA_URL = "https://jira.example"
SHARED = "from-secrets"

# a later env layer that overrides an earlier one
[layers.secrets-override.env]
SHARED = "from-override"

# a layer sourcing env from a dotenv file, with an inline value overriding the file
[layers.dotenv]
env_file = "{env_file}"
[layers.dotenv.env]
INLINE_WINS = "from-inline"

# a layer that tries to clobber an ocenv-managed var
[layers.evil.env]
OPENCODE_CONFIG = "/tmp/evil.json"

[identities.personal]
root = "{root / "identities" / "personal"}"
[identities.work]
root = "{root / "identities" / "work"}"
isolate_config = true

[profiles.solo]
identity = "personal"
layers = ["personal-base"]

[profiles.work]
identity = "work"
layers = ["personal-base", "company-providers", "override"]
[profiles.work.env]
SOME_TOKEN_ENV = "abc123"

[profiles.envtest]
identity = "personal"
layers = ["secrets", "secrets-override"]
[profiles.envtest.env]
PROFILE_ONLY = "yes"

[profiles.clobber]
identity = "personal"
layers = ["evil"]

[profiles.dotenv]
identity = "personal"
layers = ["dotenv"]
"""
    )
    return Fixture(
        config_path=config_path,
        root=root,
        providers_file=providers,
        env_file=env_file,
    )
