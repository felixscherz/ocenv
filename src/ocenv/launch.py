"""Build the isolated environment, materialize the composed config, exec opencode."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from . import compose, loader, paths
from .models import Config, Profile
from .paths import XdgDirs

# opencode config levers that point outside the XDG bases. A stray value in the parent
# shell silently breaks isolation, so ocenv strips them unless a profile opts back in.
SCRUBBED_ENV_VARS = (
    "OPENCODE_CONFIG",
    "OPENCODE_CONFIG_CONTENT",
    "OPENCODE_CONFIG_DIR",
    "OPENCODE_DISABLE_PROJECT_CONFIG",
)


@dataclass(frozen=True)
class Prepared:
    """Everything needed to launch opencode, computed without side effects on exec."""

    profile_name: str
    profile: Profile
    dirs: XdgDirs
    composed: dict[str, Any]
    env: dict[str, str]
    cwd: Path | None


def build_env(profile: Profile, dirs: XdgDirs) -> dict[str, str]:
    """Inherit the parent env, scrub opencode's config levers, set XDG + profile env."""
    env = {k: v for k, v in os.environ.items() if k not in SCRUBBED_ENV_VARS}
    env.update(dirs.as_env())
    env.update(profile.env)
    return env


def compose_profile(config: Config, profile_name: str) -> dict[str, Any]:
    """Compose a profile's layers into a single opencode config fragment."""
    if profile_name not in config.profiles:
        raise loader.ConfigError(f"unknown profile: {profile_name}")
    fragments = loader.resolve_profile_layers(config, profile_name)
    return compose.compose_layers(fragments)


def prepare(config: Config, profile_name: str) -> Prepared:
    """Resolve a profile into a launchable plan (no exec, no chdir)."""
    if profile_name not in config.profiles:
        raise loader.ConfigError(f"unknown profile: {profile_name}")
    profile = config.profiles[profile_name]
    identity = config.identities[profile.identity]
    dirs = paths.identity_dirs(identity, profile.identity)
    composed = compose_profile(config, profile_name)
    env = build_env(profile, dirs)
    cwd = Path(profile.cwd).expanduser() if profile.cwd is not None else None
    return Prepared(
        profile_name=profile_name,
        profile=profile,
        dirs=dirs,
        composed=composed,
        env=env,
        cwd=cwd,
    )


def write_composed_config(dirs: XdgDirs, composed: dict[str, Any]) -> Path:
    """Write the composed config as opencode's global base; return its path."""
    target = dirs.opencode_config_file
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(composed, indent=2) + "\n")
    return target


def launch(config: Config, profile_name: str, args: list[str]) -> None:
    """Materialize the profile and hand the terminal over to opencode via exec."""
    plan = prepare(config, profile_name)
    paths.materialize(plan.dirs)
    write_composed_config(plan.dirs, plan.composed)
    if plan.cwd is not None:
        os.chdir(plan.cwd)
    os.execvpe("opencode", ["opencode", *args], plan.env)
