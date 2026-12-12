__all__ = [
    "USER_AGENT",
    "__project__",
    "__version__",
    "get_cache_home",
    "get_config_home",
    "get_state_home",
]
__project__ = "lumora"
__version__ = "1.3.0"

import os
import platform
from pathlib import Path
from typing import Final

USER_AGENT: Final[str] = (
    f"{__project__}/{__version__} ({platform.system()}: {platform.release()}; Python v{platform.python_version()})"  # noqa: E501
)


def _xdg_home(env: str, fallback: str) -> Path:
    folder = Path(os.getenv(env) or Path.home() / fallback).resolve() / __project__
    folder.mkdir(exist_ok=True, parents=True)
    return folder


def get_cache_home() -> Path:
    return _xdg_home("XDG_CACHE_HOME", ".cache")


def get_config_home() -> Path:
    return _xdg_home("XDG_CONFIG_HOME", ".config")


def get_state_home() -> Path:
    return _xdg_home("XDG_STATE_HOME", ".local/state")
