"""Deep-merge of opencode config fragments.

Mirrors opencode's ``mergeConfig`` (remeda ``mergeDeep``) so that ocenv's composed
output matches what opencode itself would resolve:

- objects deep-merge, recursively;
- source (overlay) arrays *replace* target (base) arrays;
- the single special case is ``instructions``, which is concatenated and de-duplicated
  (opencode's ``mergeConfigConcatArrays``).
"""

from __future__ import annotations

from typing import Any

INSTRUCTIONS_KEY = "instructions"


def _concat_dedup(base: list[Any], overlay: list[Any]) -> list[Any]:
    """Concatenate two lists, dropping later duplicates (first occurrence wins)."""
    merged: list[Any] = []
    for item in (*base, *overlay):
        if item not in merged:
            merged.append(item)
    return merged


def merge_deep(base: dict[str, Any], overlay: dict[str, Any]) -> dict[str, Any]:
    """Return a new dict of ``base`` deep-merged with ``overlay`` (overlay wins).

    Neither input is mutated.
    """
    result = dict(base)
    for key, overlay_value in overlay.items():
        base_value = result.get(key)
        if (
            key == INSTRUCTIONS_KEY
            and isinstance(base_value, list)
            and isinstance(overlay_value, list)
        ):
            result[key] = _concat_dedup(base_value, overlay_value)
        elif isinstance(base_value, dict) and isinstance(overlay_value, dict):
            result[key] = merge_deep(base_value, overlay_value)
        else:
            # scalars, and arrays: overlay replaces base
            result[key] = overlay_value
    return result


def compose_layers(fragments: list[dict[str, Any]]) -> dict[str, Any]:
    """Fold config fragments left-to-right through :func:`merge_deep`.

    Later fragments win, matching the order layers are listed on a profile.
    """
    composed: dict[str, Any] = {}
    for fragment in fragments:
        composed = merge_deep(composed, fragment)
    return composed


def compose_env(
    layer_envs: list[dict[str, str]], profile_env: dict[str, str]
) -> dict[str, str]:
    """Fold env fragments left-to-right, then apply the profile's own env last.

    Env is a flat namespace, so later values simply replace earlier ones (no deep merge).
    """
    composed: dict[str, str] = {}
    for env in layer_envs:
        composed.update(env)
    composed.update(profile_env)
    return composed


def compose_env_with_secret_keys(
    layer_parts: list[tuple[dict[str, str], dict[str, str]]],
    profile_env: dict[str, str],
) -> tuple[dict[str, str], frozenset[str]]:
    """Compose env like :func:`compose_env`, but also report which keys in the result
    came from secret-bearing sources (``env_file`` / ``env_command``).

    Each layer contributes ``(sourced, inline)`` parts (see
    ``loader.resolve_layer_env_parts``). A key counts as secret iff its *winning* value
    came from a sourced part: an inline literal (in a layer or the profile) that
    overrides a sourced value makes the key public again.
    """
    composed: dict[str, str] = {}
    secret: set[str] = set()
    for sourced, inline in layer_parts:
        for key in sourced:
            secret.add(key)
        for key in inline:
            secret.discard(key)
        composed.update(sourced)
        composed.update(inline)
    for key in profile_env:
        secret.discard(key)
    composed.update(profile_env)
    return composed, frozenset(secret)
