from __future__ import annotations

import os
from pathlib import Path


def data_dir() -> Path:
    override = os.environ.get("PORTFOLIO_TRACKER_HOME")
    if override:
        return Path(override).expanduser()
    return Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local/share")) / "portfolio-tracker"


def config_dir() -> Path:
    override = os.environ.get("PORTFOLIO_TRACKER_CONFIG_HOME")
    if override:
        return Path(override).expanduser()
    return Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "portfolio-tracker"


def database_path() -> Path:
    return data_dir() / "portfolio.sqlite3"


def snapshot_path() -> Path:
    return data_dir() / "snapshot.json"


def config_path() -> Path:
    return config_dir() / "config.json"
