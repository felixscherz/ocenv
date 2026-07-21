"""Per-identity path resolution and the isolated env it maps to.

Isolation is intentionally narrow (see :class:`ocenv.models.Identity`). opencode reads its
storage locations from the raw ``XDG_*`` env vars, and those are inherited by every child
process opencode spawns - so overriding all four would redirect nvim et al. too. We
therefore redirect only ``XDG_DATA_HOME`` (the sole store for ``auth.json``, which opencode
offers no other override for) and inject the composed config through the opencode-specific
``OPENCODE_CONFIG`` file pointer, which never touches XDG.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from .models import Identity

DEFAULT_ROOT = Path.home() / ".local" / "share" / "ocenv" / "identities"


@dataclass(frozen=True)
class IdentityPaths:
    """The managed paths for an identity and the env vars they map to."""

    root: Path
    data: Path
    config_file: Path
    empty_config_dir: Path
    isolate_config: bool

    def as_env(self) -> dict[str, str]:
        """The ocenv-managed env delta for this identity."""
        env = {
            "XDG_DATA_HOME": str(self.data),
            "OPENCODE_CONFIG": str(self.config_file),
        }
        if self.isolate_config:
            # Point XDG_CONFIG_HOME at an empty dir so opencode's global base (which it
            # always reads from $XDG_CONFIG_HOME/opencode) finds nothing, suppressing the
            # shared ~/.config/opencode. The composed config still arrives via
            # OPENCODE_CONFIG. This does redirect XDG_CONFIG_HOME for child tools too, so
            # it is opt-in; the default leaves config shared and untouched.
            env["XDG_CONFIG_HOME"] = str(self.empty_config_dir)
        return env


def identity_root(identity: Identity, name: str) -> Path:
    """Resolve an identity's root dir, defaulting to the managed location."""
    if identity.root is not None:
        return Path(identity.root).expanduser()
    return DEFAULT_ROOT / name


def identity_paths(identity: Identity, name: str) -> IdentityPaths:
    """Resolve (without creating) the managed paths for an identity."""
    root = identity_root(identity, name)
    return IdentityPaths(
        root=root,
        data=root / "data",
        config_file=root / "opencode.json",
        empty_config_dir=root / "empty",
        isolate_config=identity.isolate_config,
    )


def materialize(paths: IdentityPaths) -> None:
    """Create the directories an identity needs (idempotent)."""
    paths.data.mkdir(parents=True, exist_ok=True)
    paths.config_file.parent.mkdir(parents=True, exist_ok=True)
    if paths.isolate_config:
        paths.empty_config_dir.mkdir(parents=True, exist_ok=True)
