"""Waar Liner instellingen, gegevens en cache bewaart, per besturingssysteem.

Linux (en de Flatpak): de XDG-mappen, bijv. ~/.config/liner.
Windows: %APPDATA%\\Liner (instellingen en gegevens) en %LOCALAPPDATA%\\Liner\\cache.
"""

import os
import sys

_NAME = "liner"


def _xdg(var, fallback):
    return os.path.join(os.environ.get(var) or os.path.expanduser(fallback), _NAME)


def config_dir():
    if sys.platform == "win32":
        return os.path.join(os.environ.get("APPDATA") or os.path.expanduser("~"), "Liner")
    return _xdg("XDG_CONFIG_HOME", "~/.config")


def data_dir():
    if sys.platform == "win32":
        return config_dir()
    return _xdg("XDG_DATA_HOME", "~/.local/share")


def cache_dir(*parts):
    if sys.platform == "win32":
        base = os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), "Liner", "cache")
    else:
        base = _xdg("XDG_CACHE_HOME", "~/.cache")
    return os.path.join(base, *parts)
