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

[identities.personal]
[identities.work]
root = "{root / "identities" / "work"}"

[profiles.solo]
identity = "personal"
layers = ["personal-base"]

[profiles.work]
identity = "work"
layers = ["personal-base", "company-providers", "override"]
[profiles.work.env]
SOME_TOKEN_ENV = "abc123"
"""
    )
    return Fixture(config_path=config_path, root=root, providers_file=providers)
