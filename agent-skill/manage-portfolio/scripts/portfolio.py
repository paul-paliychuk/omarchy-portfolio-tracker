#!/usr/bin/env python3
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path


def locate_cli() -> str:
    project_cli = Path(__file__).resolve().parents[3] / "bin" / "portfolio"
    if project_cli.exists():
        return str(project_cli)
    installed = shutil.which("portfolio")
    if installed:
        return installed
    raise SystemExit("portfolio CLI is not installed; run the project's install.sh")


def main() -> int:
    environment = os.environ.copy()
    return subprocess.call([locate_cli(), *sys.argv[1:]], env=environment)


if __name__ == "__main__":
    raise SystemExit(main())
