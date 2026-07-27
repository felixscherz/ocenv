"""Preflight diagnostics: is opencode installed, do referenced paths exist, is each
identity authenticated. Pure checks returning structured results; the CLI renders them."""

from __future__ import annotations

import shlex
import shutil
from dataclasses import dataclass
from enum import Enum
from pathlib import Path

from . import launch, paths, schema
from .loader import ConfigError
from .models import Config


class Status(str, Enum):
    OK = "ok"
    WARN = "warn"
    ERROR = "error"


@dataclass(frozen=True)
class Check:
    status: Status
    message: str


def _check_opencode() -> Check:
    found = shutil.which("opencode")
    if found:
        return Check(Status.OK, f"opencode found on PATH ({found})")
    return Check(Status.ERROR, "opencode not found on PATH")


def _check_identity_auth(config: Config, name: str) -> Check:
    identity = config.identities[name]
    dirs = paths.identity_paths(identity, name)
    auth = dirs.data / "opencode" / "auth.json"
    if auth.is_file():
        return Check(Status.OK, f"identity '{name}': authenticated ({auth})")
    return Check(
        Status.WARN,
        f"identity '{name}': not authenticated; run "
        f"`ocenv -p <profile> opencode -- auth login`",
    )


def _check_profile(config: Config, name: str) -> list[Check]:
    profile = config.profiles[name]
    checks: list[Check] = []
    if profile.cwd is not None:
        cwd = Path(profile.cwd).expanduser()
        if cwd.is_dir():
            checks.append(Check(Status.OK, f"profile '{name}': cwd exists ({cwd})"))
        else:
            checks.append(Check(Status.ERROR, f"profile '{name}': cwd missing ({cwd})"))
    for layer_name in profile.layers:
        layer = config.layers[layer_name]
        prefix = f"profile '{name}': layer '{layer_name}'"
        if layer.file is not None:
            path = Path(layer.file).expanduser()
            if path.is_file():
                checks.append(Check(Status.OK, f"{prefix} file exists"))
            else:
                checks.append(Check(Status.ERROR, f"{prefix} file missing ({path})"))
        for ref in layer.env_files:
            path = Path(ref).expanduser()
            if path.is_file():
                checks.append(Check(Status.OK, f"{prefix} env_file exists ({path})"))
            else:
                checks.append(
                    Check(Status.ERROR, f"{prefix} env_file missing ({path})")
                )
        if layer.env_command is not None:
            # A static preflight only: check the binary resolves, never run the command
            # (it may hit a secrets manager). Actual execution happens at launch.
            argv = shlex.split(layer.env_command)
            binary = argv[0] if argv else ""
            if binary and shutil.which(binary):
                checks.append(
                    Check(Status.OK, f"{prefix} env_command '{binary}' on PATH")
                )
            else:
                checks.append(
                    Check(
                        Status.ERROR,
                        f"{prefix} env_command not on PATH ({binary or layer.env_command})",
                    )
                )
    return checks


def _check_schema(config: Config, name: str, *, refresh_schema: bool = False) -> Check:
    """Validate a profile's composed config against opencode's published JSON schema."""
    prefix = f"profile '{name}'"
    try:
        composed = launch.compose_profile(config, name)
    except ConfigError as exc:
        return Check(Status.ERROR, f"{prefix}: could not compose config: {exc}")
    try:
        errors = schema.validate(composed, refresh=refresh_schema)
    except ConfigError as exc:
        # explicitly requested but unavailable (missing extra, schema fetch failed)
        return Check(Status.ERROR, f"{prefix}: schema validation unavailable: {exc}")
    if errors:
        preview = "; ".join(errors[:3])
        more = f" (+{len(errors) - 3} more)" if len(errors) > 3 else ""
        return Check(
            Status.ERROR,
            f"{prefix}: composed config fails opencode's schema "
            f"({len(errors)} error(s)): {preview}{more}",
        )
    return Check(Status.OK, f"{prefix}: composed config matches opencode's schema")


def run(
    config: Config,
    profile: str | None = None,
    *,
    validate: bool = False,
    refresh_schema: bool = False,
) -> list[Check]:
    """Collect diagnostics. Scoped to one profile (and its identity) when given,
    otherwise across opencode + every identity and profile. With ``validate``, each
    in-scope profile's composed config is also checked against opencode's JSON schema."""
    checks = [_check_opencode()]
    if profile is not None:
        if profile not in config.profiles:
            return [Check(Status.ERROR, f"unknown profile: {profile}")]
        checks.append(_check_identity_auth(config, config.profiles[profile].identity))
        checks.extend(_check_profile(config, profile))
        if validate:
            checks.append(_check_schema(config, profile, refresh_schema=refresh_schema))
        return checks
    for name in sorted(config.identities):
        checks.append(_check_identity_auth(config, name))
    for name in sorted(config.profiles):
        checks.extend(_check_profile(config, name))
        if validate:
            checks.append(_check_schema(config, name, refresh_schema=refresh_schema))
    return checks
