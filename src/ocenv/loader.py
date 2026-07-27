"""Locate and parse ``ocenv.toml``, and resolve layer references."""

from __future__ import annotations

import os
import shlex
import subprocess
import tomllib
from pathlib import Path
from typing import Any

import json5
from pydantic import ValidationError

from .models import Config, Layer

# An env_command that hangs (e.g. a locked vault waiting on input) must not wedge a
# launch forever, so its run is bounded.
ENV_COMMAND_TIMEOUT_SECONDS = 30


class ConfigError(Exception):
    """Raised for missing/invalid ocenv configuration."""


def default_config_path() -> Path:
    """`$XDG_CONFIG_HOME/ocenv/ocenv.toml`, falling back to `~/.config/...`."""
    base = os.environ.get("XDG_CONFIG_HOME")
    root = Path(base) if base else Path.home() / ".config"
    return root / "ocenv" / "ocenv.toml"


def discover_config_path(start: Path | None = None) -> Path:
    """Find the applicable ``ocenv.toml``.

    A project-local ``ocenv.toml`` wins: walk up from ``start`` (default: the current
    working directory) and take the first one found. Otherwise fall back to the global
    :func:`default_config_path`. An explicit ``--config`` always overrides discovery.
    """
    here = (start or Path.cwd()).resolve()
    for directory in (here, *here.parents):
        candidate = directory / "ocenv.toml"
        if candidate.is_file():
            return candidate
    return default_config_path()


def load_config_file(path: Path) -> dict[str, Any]:
    """Load a JSON or JSONC config fragment from disk.

    JSONC support comes from the ``json5`` library: JSON5 is a superset of JSONC
    (comments and trailing commas included), so it parses any JSONC file without
    a hand-rolled comment stripper. ocenv only ever writes the composed result
    out as strict JSON, so accepting a superset on input is benign.
    """
    if not path.is_file():
        raise ConfigError(f"layer file not found: {path}")
    text = path.read_text()
    try:
        return json5.loads(text)
    except ValueError as exc:
        raise ConfigError(f"failed to parse layer file {path}: {exc}") from exc


def load_config(path: Path | None = None) -> Config:
    """Locate, read and validate an ``ocenv.toml`` into a :class:`Config`.

    Without an explicit ``path``, a project-local ``ocenv.toml`` is discovered by
    walking up from the cwd, falling back to the global config path.
    """
    config_path = path or discover_config_path()
    if not config_path.is_file():
        raise ConfigError(
            f"ocenv config not found: {config_path} "
            "(no ocenv.toml in this directory or any parent)"
        )
    with config_path.open("rb") as fh:
        try:
            raw = tomllib.load(fh)
        except tomllib.TOMLDecodeError as exc:
            raise ConfigError(f"invalid TOML in {config_path}: {exc}") from exc
    try:
        return Config.model_validate(raw)
    except ValidationError as exc:
        raise ConfigError(f"invalid ocenv config in {config_path}:\n{exc}") from exc


def resolve_layer(config: Config, name: str) -> dict[str, Any]:
    """Resolve a named layer to its config fragment (loading a file if referenced)."""
    layer = config.layers[name]
    if layer.file is not None:
        return load_config_file(Path(layer.file).expanduser())
    return layer.inline


def resolve_profile_layers(config: Config, profile_name: str) -> list[dict[str, Any]]:
    """Resolve every layer's config payload for a profile, in listed order."""
    profile = config.profiles[profile_name]
    return [resolve_layer(config, name) for name in profile.layers]


def parse_env_lines(text: str) -> dict[str, str]:
    """Parse dotenv-style ``KEY=VALUE`` lines into a dict.

    Blank lines and ``#`` comments are ignored; an optional leading ``export `` is
    stripped; and a single pair of matching surrounding quotes is removed from the value.
    Values are taken literally - no ``$VAR`` interpolation or command substitution - so
    the file/command output is pure data, not a mini shell. Later keys overwrite earlier
    ones. A non-comment line without ``=`` (or with an empty key) is an error.
    """
    result: dict[str, str] = {}
    for lineno, raw in enumerate(text.splitlines(), start=1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[len("export ") :].lstrip()
        key, sep, value = line.partition("=")
        key = key.strip()
        if not sep or not key:
            raise ConfigError(f"malformed env line {lineno}: {raw!r}")
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
            value = value[1:-1]
        result[key] = value
    return result


def resolve_env_file(path: Path) -> dict[str, str]:
    """Load ``KEY=VALUE`` pairs from a dotenv-style file."""
    if not path.is_file():
        raise ConfigError(f"env_file not found: {path}")
    return parse_env_lines(path.read_text())


def resolve_env_command(command: str, cwd: Path | None = None) -> dict[str, str]:
    """Run ``command`` and parse its stdout as ``KEY=VALUE`` lines.

    The command is split with :func:`shlex.split` and run without a shell (no injection
    surface from config); put any pipeline/substitution in a script and point at that.
    It inherits the current environment, so a secrets-manager session (e.g.
    ``BW_SESSION``) flows through from the launching shell. A missing binary, nonzero
    exit, or timeout raises :class:`ConfigError`.
    """
    argv = shlex.split(command)
    if not argv:
        raise ConfigError("env_command is empty")
    try:
        proc = subprocess.run(
            argv,
            cwd=cwd,
            capture_output=True,
            text=True,
            timeout=ENV_COMMAND_TIMEOUT_SECONDS,
        )
    except FileNotFoundError as exc:
        raise ConfigError(f"env_command not found on PATH: {argv[0]}") from exc
    except subprocess.TimeoutExpired as exc:
        raise ConfigError(
            f"env_command timed out after {ENV_COMMAND_TIMEOUT_SECONDS}s: {command}"
        ) from exc
    if proc.returncode != 0:
        stderr = proc.stderr.strip()
        detail = f"\n{stderr}" if stderr else ""
        raise ConfigError(
            f"env_command failed (exit {proc.returncode}): {command}{detail}"
        )
    return parse_env_lines(proc.stdout)


def resolve_layer_env_parts(
    layer: Layer, cwd: Path | None = None, run_env_commands: bool = True
) -> tuple[dict[str, str], dict[str, str]]:
    """Resolve a layer's env into ``(sourced, inline)`` parts.

    ``sourced`` folds the secret-bearing sources - ``env_file``(s), then
    ``env_command`` - and ``inline`` holds the ``env`` literals, which win over sourced
    values for the same key. ``env_command`` execution is skipped when
    ``run_env_commands`` is false (e.g. inert inspection).
    """
    sourced: dict[str, str] = {}
    for ref in layer.env_files:
        sourced.update(resolve_env_file(Path(ref).expanduser()))
    if layer.env_command is not None and run_env_commands:
        sourced.update(resolve_env_command(layer.env_command, cwd))
    return sourced, dict(layer.env)


def resolve_layer_env(
    layer: Layer, cwd: Path | None = None, run_env_commands: bool = True
) -> dict[str, str]:
    """Fold a layer's env sources into one dict: ``env_file``(s), then ``env_command``,
    then inline ``env`` last (an explicit inline literal wins). ``env_command`` execution
    is skipped when ``run_env_commands`` is false (e.g. inert inspection)."""
    sourced, inline = resolve_layer_env_parts(layer, cwd, run_env_commands)
    return {**sourced, **inline}


def resolve_profile_layer_env_parts(
    config: Config, profile_name: str, *, run_env_commands: bool = True
) -> list[tuple[dict[str, str], dict[str, str]]]:
    """The ``(sourced, inline)`` env parts of every layer of a profile, in listed
    order. ``env_command``s run with the profile's ``cwd`` (or none) unless
    ``run_env_commands`` is false."""
    profile = config.profiles[profile_name]
    cwd = Path(profile.cwd).expanduser() if profile.cwd is not None else None
    return [
        resolve_layer_env_parts(config.layers[name], cwd, run_env_commands)
        for name in profile.layers
    ]


def resolve_profile_layer_envs(
    config: Config, profile_name: str, *, run_env_commands: bool = True
) -> list[dict[str, str]]:
    """The resolved env of every layer of a profile, in listed order. ``env_command``s
    run with the profile's ``cwd`` (or none) unless ``run_env_commands`` is false."""
    return [
        {**sourced, **inline}
        for sourced, inline in resolve_profile_layer_env_parts(
            config, profile_name, run_env_commands=run_env_commands
        )
    ]
