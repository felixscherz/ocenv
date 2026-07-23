"""Unit tests for merge semantics, asserted against opencode's documented behaviour."""

from ocenv.compose import compose_env, compose_layers, merge_deep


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
