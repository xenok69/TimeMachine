"""Time Machine package; reads the version from pyproject.toml."""

import tomllib
import sys
from pathlib import Path

def get_version_from_pyproject() -> str:
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[2]))
    pyproject = base / "pyproject.toml"
    if not pyproject.is_file():
        return "failed to load version"
    try:
        with open(pyproject, "rb") as f:
            return tomllib.load(f)["project"]["version"]
    except (OSError, tomllib.TOMLDecodeError, KeyError):
        return "failed to load version"

__version__ = get_version_from_pyproject()