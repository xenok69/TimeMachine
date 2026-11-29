"""Asks GitHub whether a newer release exists."""

import json
import re
from http.client import HTTPException
from urllib.request import urlopen


LATEST_API = "https://api.github.com/repos/xenok69/TimeMachine/releases/latest"
LATEST_PAGE = "https://github.com/xenok69/TimeMachine/releases/latest"
TIMEOUT = 5


def parse_version(text: str) -> tuple[int, ...] | None:
    match = re.fullmatch(r"[vV]?(\d+(?:\.\d+){0,2})", text.strip())
    if match is None:
        return None
    parts = [int(part) for part in match[1].split(".")]
    return tuple(parts + [0] * (3 - len(parts)))

def different_release(current: str) -> tuple[str, bool] | None:
    try:
        with urlopen(LATEST_API, timeout=TIMEOUT) as response:
            title = json.load(response)["name"].strip()
    except (OSError, HTTPException, ValueError, KeyError, TypeError,
            AttributeError, RecursionError):
        return None
    installed, latest = parse_version(current), parse_version(title)
    if installed is None or latest is None or latest == installed:
        return None
    return title, latest > installed
