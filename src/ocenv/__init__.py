"""ocenv - declarative identities and profiles for layered opencode configs."""

from . import launch
from .compose import compose_layers, merge_deep
from .launch import build_env, compose_profile, prepare
from .loader import ConfigError, load_config
from .models import Config, Identity, Layer, Profile

__all__ = [
    "Config",
    "ConfigError",
    "Identity",
    "Layer",
    "Profile",
    "build_env",
    "compose_layers",
    "compose_profile",
    "launch",  # the submodule; call launch.launch(...) to exec opencode
    "load_config",
    "merge_deep",
    "prepare",
]
