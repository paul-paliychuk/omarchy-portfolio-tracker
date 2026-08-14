from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
from typing import Any

from .paths import config_path


DEFAULT_CONFIG: dict[str, Any] = {
    "schemaVersion": 1,
    "priceProvider": "yahoo",
    "refreshMinutes": 5,
}


def normalize_currency(value: str) -> str:
    currency = value.strip().upper()
    if len(currency) != 3 or not currency.isalpha():
        raise ValueError("currency must be a three-letter code such as USD, EUR, or JPY")
    return currency


def load_config(path: Path | None = None) -> dict[str, Any]:
    target = path or config_path()
    if not target.exists():
        return dict(DEFAULT_CONFIG)
    with target.open(encoding="utf-8") as handle:
        loaded = json.load(handle)
    config = {**DEFAULT_CONFIG, **loaded}
    if "baseCurrency" not in config:
        raise ValueError("reporting currency is not configured; run portfolio init --base-currency CODE")
    config["baseCurrency"] = normalize_currency(str(config["baseCurrency"]))
    selected = str(config["priceProvider"]).strip().lower()
    if selected not in {"yahoo", "manual", "command"}:
        raise ValueError(f"unknown price provider: {selected}")
    config["priceProvider"] = selected
    if selected == "command" and not str(config.get("providerCommand") or "").strip():
        raise ValueError("command provider requires providerCommand")
    return config


def save_config(config: dict[str, Any], path: Path | None = None) -> Path:
    target = path or config_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    os.chmod(target.parent, 0o700)
    payload = json.dumps(config, indent=2, sort_keys=True) + "\n"
    fd, temporary = tempfile.mkstemp(prefix=".config-", suffix=".json", dir=target.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(payload)
        os.chmod(temporary, 0o600)
        os.replace(temporary, target)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)
    return target


def ensure_config(base_currency: str | None = None, path: Path | None = None) -> dict[str, Any]:
    target = path or config_path()
    if target.exists():
        return load_config(target)
    if base_currency is None:
        raise ValueError("choose a reporting currency with --base-currency CODE")
    config = {**DEFAULT_CONFIG, "baseCurrency": normalize_currency(base_currency)}
    save_config(config, target)
    return config
