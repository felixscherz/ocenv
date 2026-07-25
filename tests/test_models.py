"""Validation rules for ocenv.toml models."""

import pytest
from pydantic import ValidationError

from ocenv.models import Layer


def test_layer_inline_config():
    layer = Layer(config={"model": "x"})
    assert layer.inline == {"model": "x"}


def test_layer_file_reference():
    layer = Layer(file="~/providers.json")
    assert layer.file == "~/providers.json"
    assert layer.inline == {}


def test_layer_env_only():
    layer = Layer(env={"FOO": "bar"})
    assert layer.env == {"FOO": "bar"}
    assert layer.inline == {}


def test_layer_config_and_env():
    layer = Layer(config={"model": "x"}, env={"FOO": "bar"})
    assert layer.inline == {"model": "x"}
    assert layer.env == {"FOO": "bar"}


def test_layer_env_file_only_is_valid():
    layer = Layer(env_file="~/.env")
    assert layer.env_files == ["~/.env"]
    assert layer.inline == {}


def test_layer_env_command_only_is_valid():
    layer = Layer(env_command="bw-secrets")
    assert layer.env_command == "bw-secrets"


def test_layer_env_file_list_normalized():
    layer = Layer(env_file=["a.env", "b.env"])
    assert layer.env_files == ["a.env", "b.env"]


def test_layer_env_files_empty_when_unset():
    assert Layer(env={"FOO": "bar"}).env_files == []


def test_layer_rejects_both_config_sources():
    with pytest.raises(ValidationError, match="not set both"):
        Layer(file="~/providers.json", config={"model": "x"})


def test_layer_rejects_empty_layer():
    with pytest.raises(ValidationError, match="at least one"):
        Layer()


def test_layer_rejects_stray_opencode_keys_at_top_level():
    # opencode keys must go under `config`, not directly on the layer table
    with pytest.raises(ValidationError):
        Layer(model="x")  # type: ignore
