"""Where the app keeps what it fetched and may fetch again, such as
ThrustCurve.org's catalogue of motors.

It is ``ROCKETPY_STUDIO_CACHE_DIR`` when that is set, else ``RocketPyStudio``
in the user's cache directory for the system: ``$XDG_CACHE_HOME`` or
``~/.cache`` on Linux, ``~/Library/Caches`` on macOS, ``%LOCALAPPDATA%`` on
Windows. The directory is not made here: whoever writes to it makes it.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Mapping, Optional

ENVIRONMENT_VARIABLE = "ROCKETPY_STUDIO_CACHE_DIR"
APP_NAME = "RocketPyStudio"


def cache_dir(
    platform: Optional[str] = None,
    environ: Optional[Mapping[str, str]] = None,
) -> Path:
    """The app's cache directory; ``platform`` (as ``sys.platform``) and
    ``environ`` default to this process's."""
    platform = sys.platform if platform is None else platform
    environ = os.environ if environ is None else environ
    chosen = environ.get(ENVIRONMENT_VARIABLE)
    if chosen:
        return Path(chosen).expanduser()
    if platform.startswith("win"):
        local = environ.get("LOCALAPPDATA")
        base = Path(local) if local else Path.home() / "AppData" / "Local"
    elif platform == "darwin":
        base = Path.home() / "Library" / "Caches"
    else:
        xdg = environ.get("XDG_CACHE_HOME")
        # The XDG rule: a relative path is ignored.
        base = Path(xdg) if xdg and Path(xdg).is_absolute() else None
        base = base or Path.home() / ".cache"
    return base / APP_NAME
