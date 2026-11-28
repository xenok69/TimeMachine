"""Starts Time Machine straight from a source checkout."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))

try:
    from timemachine.__main__ import main
except ModuleNotFoundError as error:
    if (error.name or "").startswith("timemachine"):
        raise
    sys.exit(f"Missing dependency: {error.name}. Start Time Machine with: uv run timemachine")

if __name__ == "__main__":
    main()
