"""Unit tests for merge semantics, asserted against opencode's documented behaviour."""

from ocenv.compose import (
    compose_env,
    compose_env_with_secret_keys,
    compose_layers,
    merge_deep,
)


def test_object_deep_merge():
    base = {"provider": {"a": {"name": "A"}}}
    overlay = {"provider": {"b": {"name": "B"}}}
    assert merge_deep(base, overlay) == {
        "provider": {"a": {"name": "A"}, "b": {"name": "B"}}
    }


def test_scalar_overlay_wins():
    assert merge_deep({"model": "x"}, {"model": "y"}) == {"model": "y"}


def test_non_instructions_array_is_replaced():
    base = {"tools": ["a", "b"]}
    overlay = {"tools": ["c"]}
    assert merge_deep(base, overlay) == {"tools": ["c"]}


def test_instructions_concat_and_dedup():
    base = {"instructions": ["global.md"]}
    overlay = {"instructions": ["project.md", "global.md"]}
    assert merge_deep(base, overlay) == {"instructions": ["global.md", "project.md"]}


def test_inputs_not_mutated():
    base = {"provider": {"a": {"name": "A"}}}
    overlay = {"provider": {"a": {"name": "A2"}}}
    merge_deep(base, overlay)
    assert base == {"provider": {"a": {"name": "A"}}}


def test_compose_layers_later_wins_and_deep_merges():
    composed = compose_layers(
        [
            {
                "model": "opus",
                "instructions": ["global.md"],
                "provider": {"anthropic": {"name": "P"}},
            },
            {"instructions": ["company.md"], "provider": {"company": {"name": "E"}}},
            {
                "model": "sonnet",
                "instructions": ["project.md", "global.md"],
                "provider": {"company": {"name": "E2"}},
            },
        ]
    )
    assert composed["model"] == "sonnet"
    assert composed["instructions"] == ["global.md", "company.md", "project.md"]
    assert composed["provider"] == {
        "anthropic": {"name": "P"},
        "company": {"name": "E2"},
    }


def test_compose_empty():
    assert compose_layers([]) == {}


def test_compose_env_later_wins_then_profile_last():
    composed = compose_env(
        [{"FOO": "a", "SHARED": "layer1"}, {"SHARED": "layer2"}],
        {"BAZ": "profile", "SHARED": "profile"},
    )
    assert composed == {"FOO": "a", "SHARED": "profile", "BAZ": "profile"}


def test_compose_env_empty():
    assert compose_env([], {}) == {}


def test_compose_env_with_secret_keys_marks_sourced_values():
    composed, secret = compose_env_with_secret_keys(
        [({"TOKEN": "from-file"}, {"INLINE": "lit"})],
        {"PROFILE": "lit"},
    )
    assert composed == {"TOKEN": "from-file", "INLINE": "lit", "PROFILE": "lit"}
    assert secret == {"TOKEN"}


def test_compose_env_with_secret_keys_inline_override_makes_public():
    # a key sourced from a secret-bearing source but overridden inline (same layer,
    # a later layer, or the profile) ends up public
    composed, secret = compose_env_with_secret_keys(
        [
            ({"A": "file1", "B": "file1", "C": "file1"}, {"A": "inline1"}),
            ({"B": "file2"}, {"D": "inline2"}),
        ],
        {"C": "profile"},
    )
    assert composed == {"A": "inline1", "B": "file2", "C": "profile", "D": "inline2"}
    assert secret == {"B"}


def test_compose_env_with_secret_keys_later_layer_rescretes():
    # a sourced value from a later layer overrides an inline literal from an earlier
    # one (flat left-to-right order), so the key is secret again
    composed, secret = compose_env_with_secret_keys(
        [({"K": "ignored"}, {"K": "inline"}), ({"K": "from-file"}, {})],
        {},
    )
    assert composed == {"K": "from-file"}
    assert secret == {"K"}


def test_compose_env_with_secret_keys_empty():
    assert compose_env_with_secret_keys([], {}) == ({}, frozenset())
