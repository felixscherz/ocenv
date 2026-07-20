"""Pydantic models for ``ocenv.toml``."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field, model_validator


class Layer(BaseModel):
    """A reusable opencode config fragment.

    Exactly one source: an inline fragment under a ``config`` subtable, or a reference to
    an external JSON/JSONC file via ``file``. ocenv directives (``file``) and the opencode
    payload (``config``) never share a table.
    """

    model_config = ConfigDict(extra="forbid")

    file: str | None = None
    config: dict[str, Any] | None = None

    @model_validator(mode="after")
    def _require_exactly_one_source(self) -> Layer:
        if (self.file is None) == (self.config is None):
            raise ValueError("layer must set exactly one of 'file' or 'config'")
        return self

    @property
    def inline(self) -> dict[str, Any]:
        """The inline config fragment (empty when this is a file reference)."""
        return dict(self.config or {})


class Identity(BaseModel):
    """An isolated opencode installation footprint (four XDG base dirs)."""

    model_config = ConfigDict(extra="forbid")

    root: str | None = None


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
                    f"profile '{name}' references unknown identity "
                    f"'{profile.identity}'"
                )
            for layer in profile.layers:
                if layer not in self.layers:
                    raise ValueError(
                        f"profile '{name}' references unknown layer '{layer}'"
                    )
        return self
