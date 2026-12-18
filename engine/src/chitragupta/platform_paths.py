"""Where things live on each platform. macOS keeps its existing locations; Linux follows the XDG base directories.

Only paths are decided here; everything else in the engine is platform-neutral.
"""

import os
import sys
from pathlib import Path

LINUX = sys.platform.startswith("linux")


def default_app_home() -> Path:
    """Chitragupta's own folder (config, projects registry, spend log, models). $CHITRAGUPTA_HOME still wins."""
    if LINUX:
        base = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
        return Path(base) / "chitragupta"
    return Path.home() / "Library" / "Application Support" / "Chitragupta"


def chrome_hosts_dirs() -> list[Path]:
    """Folders Chrome-family browsers read native-messaging host manifests from (the first is the main one).
    Per user, so every profile of that browser sees the same helper."""
    if LINUX:
        config = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
        return [config / name / "NativeMessagingHosts"
                for name in ("google-chrome", "chromium", "BraveSoftware/Brave-Browser", "microsoft-edge")]
    support = Path.home() / "Library" / "Application Support"
    return [support / "Google" / "Chrome" / "NativeMessagingHosts"]


def logs_dir() -> Path:
    """Where the worker writes its log."""
    if LINUX:
        base = os.environ.get("XDG_STATE_HOME") or str(Path.home() / ".local" / "state")
        return Path(base) / "chitragupta"
    return Path.home() / "Library" / "Logs" / "Chitragupta"
