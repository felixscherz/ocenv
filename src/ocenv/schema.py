"""Fetch (and cache) opencode's JSON schema and validate a composed config against it.

``jsonschema`` is an optional dependency (the ``validate`` extra); it is imported lazily so
the base install stays lean and only ``ocenv show --validate`` requires it.
"""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from .loader import ConfigError

SCHEMA_URL = "https://opencode.ai/config.json"


def cache_path() -> Path:
    """`$XDG_CACHE_HOME/ocenv/config-schema.json`, falling back to `~/.cache`."""
    base = os.environ.get("XDG_CACHE_HOME")
    root = Path(base) if base else Path.home() / ".cache"
    return root / "ocenv" / "config-schema.json"


def load_schema(*, refresh: bool = False) -> dict[str, Any]:
    """Return opencode's JSON schema, fetching + caching it on first use.

    Uses the on-disk cache unless ``refresh`` is set or the cache is missing/unreadable.
    """
    cache = cache_path()
    if not refresh and cache.is_file():
        try:
            return json.loads(cache.read_text())
        except (OSError, json.JSONDecodeError):
            pass  # fall through to a fresh fetch
    request = urllib.request.Request(SCHEMA_URL, headers={"User-Agent": "ocenv"})
    try:
        with urllib.request.urlopen(request, timeout=15) as resp:
            raw = resp.read().decode()
    except (urllib.error.URLError, TimeoutError) as exc:
        raise ConfigError(
            f"could not fetch opencode schema from {SCHEMA_URL}: {exc}"
        ) from exc
    try:
        schema = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ConfigError(
            f"opencode schema at {SCHEMA_URL} is not valid JSON: {exc}"
        ) from exc
    cache.parent.mkdir(parents=True, exist_ok=True)
    cache.write_text(raw)
    return schema


def validate(composed: dict[str, Any], *, refresh: bool = False) -> list[str]:
    """Validate a composed config against opencode's schema; return error messages."""
    try:
        import jsonschema
    except ModuleNotFoundError as exc:
        raise ConfigError(
            "schema validation requires the 'validate' extra: "
            "install with `pip install ocenv[validate]` (or `uv sync --extra validate`)"
        ) from exc
    schema = load_schema(refresh=refresh)
    validator_cls = jsonschema.validators.validator_for(schema)
    validator = validator_cls(schema)
    errors = sorted(validator.iter_errors(composed), key=lambda e: list(e.path))
    messages: list[str] = []
    for err in errors:
        location = "/".join(str(p) for p in err.path) or "<root>"
        message = _truncate(err.message)
        formatted = f"{location}: {message}"
        if formatted not in messages:  # anyOf/oneOf branches repeat the same message
            messages.append(formatted)
    return messages


def _truncate(message: str, limit: int = 160) -> str:
    """Shorten a validator message; enum errors otherwise dump every allowed value."""
    single_line = " ".join(message.split())
    if len(single_line) <= limit:
        return single_line
    return single_line[:limit].rstrip() + " ..."
