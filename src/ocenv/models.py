"""Pydantic models for ``ocenv.toml``."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field, model_validator


class Layer(BaseModel):
    """A reusable, composable fragment: an opencode config payload and/or env vars.

    The config *payload* has one source: an inline fragment under a ``config`` subtable,
    or a reference to an external JSON/JSONC file via ``file`` (never both). Independently,
    the environment is contributed from three sources that fold together (later wins):
    ``env_file`` (dotenv-style ``KEY=VALUE`` file(s)), ``env_command`` (a command whose
    stdout is parsed the same way, e.g. a secrets-manager fetch), and inline ``env``
    (explicit literals, applied last so they win). A layer must carry at least one source;
    an env-only layer (no config payload) is a valid, reusable env bundle.
    """

    model_config = ConfigDict(extra="forbid")

    file: str | None = None
    config: dict[str, Any] | None = None
    env: dict[str, str] = Field(default_factory=dict)
    env_file: str | list[str] | None = None
    env_command: str | None = None

    @model_validator(mode="after")
    def _validate_sources(self) -> Layer:
        if self.file is not None and self.config is not None:
            raise ValueError("layer must not set both 'file' and 'config'")
        if (
            self.file is None
            and self.config is None
            and not self.env
            and self.env_file is None
            and self.env_command is None
        ):
            raise ValueError(
                "layer must set at least one of 'file', 'config', 'env', "
                "'env_file', or 'env_command'"
            )
        return self

    @property
    def inline(self) -> dict[str, Any]:
        """The inline config fragment (empty when this is a file reference)."""
        return dict(self.config or {})

    @property
    def env_files(self) -> list[str]:
        """``env_file`` normalized to a list (empty when unset). Earlier entries are
        overlaid by later ones."""
        if self.env_file is None:
            return []
        if isinstance(self.env_file, str):
            return [self.env_file]
        return list(self.env_file)


class Identity(BaseModel):
    """An isolated opencode footprint.

    Isolation is deliberately minimal: only ``XDG_DATA_HOME`` is redirected (so auth and
    the session db are per-identity), and the composed config is injected via
    ``OPENCODE_CONFIG``. State and cache stay shared, and the user's global
    ``~/.config/opencode`` still applies as opencode's base. This keeps the redirect from
    leaking into other XDG-aware tools (e.g. nvim) launched from inside opencode.

    Set ``isolate_config = true`` for a hermetic identity: ``XDG_CONFIG_HOME`` is then
    pointed at a managed empty directory, so opencode's global base (always read from
    ``$XDG_CONFIG_HOME/opencode``) finds nothing and the shared global config is
    suppressed. This redirect is inherited by child tools too, so it is opt-in.
    """

    model_config = ConfigDict(extra="forbid")

    root: str | None = None
    isolate_config: bool = False


class Profile(BaseModel):
    """The launchable unit: an identity + ordered layers + extra env + cwd."""

    model_config = ConfigDict(extra="forbid")

    identity: str
    layers: list[str] = Field(default_factory=list)
    cwd: str | None = None
    env: dict[str, str] = Field(default_factory=dict)


class Config(BaseModel):
    """The parsed ``ocenv.toml``."""

    model_config = ConfigDict(extra="forbid")

    layers: dict[str, Layer] = Field(default_factory=dict)
    identities: dict[str, Identity] = Field(default_factory=dict)
    profiles: dict[str, Profile] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _check_references(self) -> Config:
        for name, profile in self.profiles.items():
            if profile.identity not in self.identities:
                raise ValueError(
                    f"profile '{name}' references unknown identity '{profile.identity}'"
                )
            for layer in profile.layers:
                if layer not in self.layers:
                    raise ValueError(
                        f"profile '{name}' references unknown layer '{layer}'"
                    )
        return self
