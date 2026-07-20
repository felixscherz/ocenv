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


def test_layer_rejects_both_sources():
    with pytest.raises(ValidationError, match="exactly one"):
        Layer(file="~/providers.json", config={"model": "x"})


def test_layer_rejects_neither_source():
    with pytest.raises(ValidationError, match="exactly one"):
        Layer()


def test_layer_rejects_stray_opencode_keys_at_top_level():
    # opencode keys must go under `config`, not directly on the layer table
    with pytest.raises(ValidationError):
        Layer(model="x")
