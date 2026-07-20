"""Per-identity XDG base directory resolution and materialization."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from .models import Identity

DEFAULT_ROOT = Path.home() / ".local" / "share" / "ocenv" / "identities"


@dataclass(frozen=True)
class XdgDirs:
    """The four XDG base directories owned by an identity."""

    config: Path
    data: Path
    state: Path
    cache: Path

    @property
    def opencode_config_file(self) -> Path:
        """Where the composed global-base config is materialized."""
        return self.config / "opencode" / "opencode.json"

    def as_env(self) -> dict[str, str]:
        return {
            "XDG_CONFIG_HOME": str(self.config),
            "XDG_DATA_HOME": str(self.data),
            "XDG_STATE_HOME": str(self.state),
            "XDG_CACHE_HOME": str(self.cache),
        }


def identity_root(identity: Identity, name: str) -> Path:
    """Resolve an identity's root dir, defaulting to the managed location."""
    if identity.root is not None:
        return Path(identity.root).expanduser()
    return DEFAULT_ROOT / name


def identity_dirs(identity: Identity, name: str) -> XdgDirs:
    """Resolve (without creating) the four XDG base dirs for an identity."""
    root = identity_root(identity, name)
    return XdgDirs(
        config=root / "config",
        data=root / "data",
        state=root / "state",
        cache=root / "cache",
    )


def materialize(dirs: XdgDirs) -> None:
    """Create the four base dirs (idempotent)."""
    for path in (dirs.config, dirs.data, dirs.state, dirs.cache):
        path.mkdir(parents=True, exist_ok=True)
