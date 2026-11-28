"""Checks whether Geometry Dash is running."""

import subprocess
import sys

PROCESS_NAME = "GeometryDash.exe"

def is_game_running() -> bool:
    if sys.platform != "win32":
        return False
    try:
        result = subprocess.run(
            ["tasklist", "/FI", f"IMAGENAME eq {PROCESS_NAME}", "/NH", "/FO", "CSV"],
            capture_output=True,
            text=True,
            errors="replace",
            timeout=5,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return PROCESS_NAME.lower() in result.stdout.lower()