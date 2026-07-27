"""Build the isolated environment, materialize the composed config, exec opencode."""

from __future__ import annotations

import json
import os
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import compose, loader, paths
from .models import Config, Profile
from .paths import IdentityPaths

# opencode config levers ocenv does not itself set. A stray value in the parent shell
# would silently leak config into an otherwise isolated identity, so they are stripped.
# (OPENCODE_CONFIG is *not* here: ocenv sets it to the composed file, overriding any
# inherited value.)
SCRUBBED_ENV_VARS = (
    "OPENCODE_CONFIG_CONTENT",
    "OPENCODE_CONFIG_DIR",
    "OPENCODE_DISABLE_PROJECT_CONFIG",
)


@dataclass(frozen=True)
class Prepared:
    """Everything needed to launch opencode, computed without side effects on exec."""

    profile_name: str
    profile: Profile
    dirs: IdentityPaths
    composed: dict[str, Any]
    user_env: dict[str, str]
    env: dict[str, str]
    cwd: Path | None
    clobbered: tuple[str, ...] = field(default_factory=tuple)
    secret_keys: frozenset[str] = frozenset()


def managed_delta(user_env: dict[str, str], dirs: IdentityPaths) -> dict[str, str]:
    """The ocenv-applied env delta: composed layer/profile env with the managed vars
    (``dirs.as_env()``) pinned last so they win over any user-provided value."""
    return {**user_env, **dirs.as_env()}


def build_env(user_env: dict[str, str], dirs: IdentityPaths) -> dict[str, str]:
    """Inherit the parent env, scrub stray config levers, apply layer/profile env, then
    pin ocenv's managed vars last so isolation cannot be overridden."""
    env = {k: v for k, v in os.environ.items() if k not in SCRUBBED_ENV_VARS}
    env.update(managed_delta(user_env, dirs))
    return env


def clobbered_managed_vars(
    user_env: dict[str, str], dirs: IdentityPaths
) -> tuple[str, ...]:
    """ocenv-managed vars that layer/profile env tried (and failed) to override."""
    return tuple(sorted(set(user_env) & set(dirs.as_env())))


def compose_profile(config: Config, profile_name: str) -> dict[str, Any]:
    """Compose a profile's layers into a single opencode config fragment."""
    if profile_name not in config.profiles:
        raise loader.ConfigError(f"unknown profile: {profile_name}")
    fragments = loader.resolve_profile_layers(config, profile_name)
    return compose.compose_layers(fragments)


def prepare(
    config: Config, profile_name: str, *, run_env_commands: bool = True
) -> Prepared:
    """Resolve a profile into a launchable plan (no exec, no chdir). ``env_command``s in
    the profile's layers run unless ``run_env_commands`` is false."""
    if profile_name not in config.profiles:
        raise loader.ConfigError(f"unknown profile: {profile_name}")
    profile = config.profiles[profile_name]
    identity = config.identities[profile.identity]
    dirs = paths.identity_paths(identity, profile.identity)
    composed = compose_profile(config, profile_name)
    layer_parts = loader.resolve_profile_layer_env_parts(
        config, profile_name, run_env_commands=run_env_commands
    )
    user_env, secret_keys = compose.compose_env_with_secret_keys(
        layer_parts, profile.env
    )
    env = build_env(user_env, dirs)
    cwd = Path(profile.cwd).expanduser() if profile.cwd is not None else None
    return Prepared(
        profile_name=profile_name,
        profile=profile,
        dirs=dirs,
        composed=composed,
        user_env=user_env,
        env=env,
        cwd=cwd,
        clobbered=clobbered_managed_vars(user_env, dirs),
        secret_keys=secret_keys,
    )


def warn_on_clobber(plan: Prepared) -> None:
    """Warn (to stderr) if layer/profile env tried to override an ocenv-managed var."""
    if plan.clobbered:
        names = ", ".join(plan.clobbered)
        print(
            f"ocenv: warning: env for profile '{plan.profile_name}' sets ocenv-managed "
            f"variable(s) {names}; ocenv's values take precedence and the provided "
            f"values are ignored.",
            file=sys.stderr,
        )


def write_composed_config(dirs: IdentityPaths, composed: dict[str, Any]) -> Path:
    """Write the composed config to the file OPENCODE_CONFIG points at; return its path."""
    target = dirs.config_file
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(composed, indent=2) + "\n")
    return target


def _enter_cwd(cwd: Path | None) -> None:
    """chdir into a profile's cwd, with a clean error if it is missing."""
    if cwd is None:
        return
    if not cwd.is_dir():
        raise loader.ConfigError(f"profile cwd is not an existing directory: {cwd}")
    os.chdir(cwd)


def _materialize(plan: Prepared) -> None:
    """Warn, create dirs, write the composed config, and chdir into the profile cwd."""
    warn_on_clobber(plan)
    paths.materialize(plan.dirs)
    write_composed_config(plan.dirs, plan.composed)
    _enter_cwd(plan.cwd)


def _exec(argv: list[str], env: dict[str, str]) -> None:
    """Replace the current process with ``argv``, mapping a missing binary to a clean
    error instead of an unhandled traceback."""
    try:
        os.execvpe(argv[0], argv, env)
    except FileNotFoundError as exc:
        raise loader.ConfigError(f"command not found on PATH: {argv[0]}") from exc


def launch(config: Config, profile_name: str, args: list[str]) -> None:
    """Materialize the profile and hand the terminal over to opencode via exec."""
    plan = prepare(config, profile_name)
    _materialize(plan)
    _exec(["opencode", *args], plan.env)


def exec_command(config: Config, profile_name: str, args: list[str]) -> None:
    """Materialize the profile and exec an arbitrary command in its isolated env."""
    if not args:
        raise loader.ConfigError(
            "exec requires a command, e.g. `ocenv -p <p> exec -- env`"
        )
    plan = prepare(config, profile_name)
    _materialize(plan)
    _exec(list(args), plan.env)
