"""Locate and parse ``ocenv.toml``, and resolve layer references."""

from __future__ import annotations

import json
import os
import re
import tomllib
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from .models import Config


class ConfigError(Exception):
    """Raised for missing/invalid ocenv configuration."""


def default_config_path() -> Path:
    """`$XDG_CONFIG_HOME/ocenv/ocenv.toml`, falling back to `~/.config/...`."""
    base = os.environ.get("XDG_CONFIG_HOME")
    root = Path(base) if base else Path.home() / ".config"
    return root / "ocenv" / "ocenv.toml"


def _strip_jsonc(text: str) -> str:
    """Remove `//` and `/* */` comments and trailing commas from JSONC text."""
    # strip block comments
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.DOTALL)
    # strip line comments (naive: ignores `//` inside strings, acceptable for config)
    text = re.sub(r"(?m)//.*$", "", text)
    # strip trailing commas before } or ]
    text = re.sub(r",(\s*[}\]])", r"\1", text)
    return text


def load_config_file(path: Path) -> dict[str, Any]:
    """Load a JSON or JSONC config fragment from disk."""
    if not path.is_file():
        raise ConfigError(f"layer file not found: {path}")
    text = path.read_text()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        try:
            return json.loads(_strip_jsonc(text))
        except json.JSONDecodeError as exc:
            raise ConfigError(f"failed to parse layer file {path}: {exc}") from exc


def load_config(path: Path | None = None) -> Config:
    """Locate, read and validate an ``ocenv.toml`` into a :class:`Config`."""
    config_path = path or default_config_path()
    if not config_path.is_file():
        raise ConfigError(f"ocenv config not found: {config_path}")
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


def resolve_profile_layer_envs(
    config: Config, profile_name: str
) -> list[dict[str, str]]:
    """The env fragment of every layer of a profile, in listed order."""
    profile = config.profiles[profile_name]
    return [dict(config.layers[name].env) for name in profile.layers]
