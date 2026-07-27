"""Tests for JSON/JSONC config-fragment loading in the loader."""

import pytest

from ocenv.loader import (
    ConfigError,
    discover_config_path,
    load_config,
    load_config_file,
)

_VALID_TOML = """\
[identities.personal]
[profiles.personal]
identity = "personal"
"""


def test_load_plain_json(tmp_path):
    path = tmp_path / "fragment.json"
    path.write_text('{"model": "anthropic/claude-opus-4-8"}')
    assert load_config_file(path) == {"model": "anthropic/claude-opus-4-8"}


def test_load_jsonc_with_comment_and_url(tmp_path):
    """The regression case: a comment plus a URL inside a string must both survive."""
    path = tmp_path / "providers.jsonc"
    path.write_text(
        "{\n"
        "  // company gateway\n"
        '  "provider": {"company": {"options": {"baseURL": "https://api.example.com/v1"}}}\n'
        "}\n"
    )
    loaded = load_config_file(path)
    assert (
        loaded["provider"]["company"]["options"]["baseURL"]
        == "https://api.example.com/v1"
    )


def test_load_jsonc_with_block_comments_and_trailing_commas(tmp_path):
    path = tmp_path / "fragment.jsonc"
    path.write_text(
        "{\n"
        "  /* multi\n"
        "     line */\n"
        '  "a": [1, 2,],\n'
        '  "b": {"c": 3,}, /* inline */\n'
        "}\n"
    )
    assert load_config_file(path) == {"a": [1, 2], "b": {"c": 3}}


def test_load_jsonc_keeps_comment_like_sequences_inside_strings(tmp_path):
    path = tmp_path / "fragment.jsonc"
    path.write_text('{"a": "x // y", "b": "x /* y */ z"}')
    assert load_config_file(path) == {"a": "x // y", "b": "x /* y */ z"}


def test_load_config_file_missing(tmp_path):
    with pytest.raises(ConfigError, match="not found"):
        load_config_file(tmp_path / "missing.json")


def test_load_config_file_invalid_json(tmp_path):
    path = tmp_path / "bad.json"
    path.write_text("{not json")
    with pytest.raises(ConfigError, match="failed to parse"):
        load_config_file(path)


def test_discover_finds_config_in_cwd(tmp_path, monkeypatch):
    (tmp_path / "ocenv.toml").write_text(_VALID_TOML)
    monkeypatch.chdir(tmp_path)
    assert discover_config_path() == tmp_path / "ocenv.toml"
    assert "personal" in load_config().profiles


def test_discover_walks_up_to_nearest_config(tmp_path, monkeypatch):
    (tmp_path / "ocenv.toml").write_text(_VALID_TOML)
    nested = tmp_path / "a" / "b"
    nested.mkdir(parents=True)
    assert discover_config_path(nested) == tmp_path / "ocenv.toml"


def test_discover_prefers_closer_config(tmp_path, monkeypatch):
    (tmp_path / "ocenv.toml").write_text(_VALID_TOML.replace("personal", "outer"))
    inner = tmp_path / "proj"
    inner.mkdir()
    (inner / "ocenv.toml").write_text(_VALID_TOML)
    nested = inner / "sub"
    nested.mkdir()
    assert discover_config_path(nested) == inner / "ocenv.toml"


def test_discover_falls_back_to_global(tmp_path, monkeypatch):
    homeless = tmp_path / "somewhere"
    homeless.mkdir()
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    monkeypatch.chdir(homeless)
    # nothing local, so the global XDG path is the fallback (even though missing)
    assert discover_config_path() == tmp_path / "xdg" / "ocenv" / "ocenv.toml"


def test_load_config_not_found_mentions_search(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    monkeypatch.chdir(tmp_path)
    with pytest.raises(ConfigError, match="no ocenv.toml in this directory"):
        load_config()
