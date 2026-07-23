"""Tests for schema fetch/cache and composed-config validation (offline)."""

from __future__ import annotations

import json

import pytest

from ocenv import schema
from ocenv.loader import ConfigError

pytest.importorskip("jsonschema")

_TOY_SCHEMA = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "type": "object",
    "additionalProperties": False,
    "properties": {"model": {"type": "string"}},
}


def test_validate_reports_errors(monkeypatch):
    monkeypatch.setattr(schema, "load_schema", lambda *, refresh=False: _TOY_SCHEMA)
    errors = schema.validate({"model": 123, "nope": True})
    assert any("model" in e for e in errors)
    assert any("nope" in e for e in errors)


def test_validate_passes_clean_config(monkeypatch):
    monkeypatch.setattr(schema, "load_schema", lambda *, refresh=False: _TOY_SCHEMA)
    assert schema.validate({"model": "anthropic/claude-opus-4-8"}) == []


def test_load_schema_uses_cache_without_network(monkeypatch, tmp_path):
    cache = tmp_path / "ocenv" / "config-schema.json"
    cache.parent.mkdir(parents=True)
    cache.write_text(json.dumps(_TOY_SCHEMA))
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path))

    def no_network(*_a, **_k):
        raise AssertionError("should not hit the network when cache is present")

    monkeypatch.setattr(schema.urllib.request, "urlopen", no_network)
    assert schema.load_schema() == _TOY_SCHEMA


def test_load_schema_fetch_failure_is_clean_error(monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path))  # empty -> must fetch

    def boom(*_a, **_k):
        raise schema.urllib.error.URLError("no network")

    monkeypatch.setattr(schema.urllib.request, "urlopen", boom)
    with pytest.raises(ConfigError, match="could not fetch opencode schema"):
        schema.load_schema()


def test_truncate_shortens_long_messages():
    long = "x " * 200
    out = schema._truncate(long, limit=40)
    assert out.endswith("...")
    assert len(out) <= 44
